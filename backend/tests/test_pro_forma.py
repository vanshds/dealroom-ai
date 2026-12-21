"""Tests for the deterministic Pro Forma P&L engine (M4.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.pro_forma import ProFormaAssumptions
from app.services import company_service
from app.services.pro_forma_service import build_pro_forma_pnl

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "operating_income": "income_statement",
    "net_income": "income_statement",
}


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _get_or_create_line_item(db_session, statement_type: str, code: str) -> FinancialLineItem:
    existing = (
        db_session.query(FinancialLineItem)
        .filter(FinancialLineItem.statement_type == statement_type, FinancialLineItem.code == code)
        .first()
    )
    if existing is not None:
        return existing
    item = FinancialLineItem(statement_type=statement_type, code=code, name=code.replace("_", " ").title())
    db_session.add(item)
    db_session.flush()
    return item


def _build_annual_period(db_session, company_id: int, fiscal_year: int, values: dict[str, Decimal]) -> None:
    period = FinancialPeriod(
        company_id=company_id,
        fiscal_year=fiscal_year,
        fiscal_period="FY",
        period_type="annual",
        period_start=date(fiscal_year, 1, 1),
        period_end=date(fiscal_year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()

    stmt = FinancialStatement(
        period_id=period.id, statement_type="income_statement", source="test", source_reference=f"test-{company_id}-{fiscal_year}"
    )
    db_session.add(stmt)
    db_session.flush()

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, STATEMENT_TYPE_BY_CODE[code], code)
        db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=line_item.id, value=value))
    db_session.flush()


# --- Normal combination ---


def test_normal_combination_sums_buyer_and_target(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Buyer Co.")
    target_id = _new_company(db_session, "ProForma Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("80"), "net_income": Decimal("50")})

    result = build_pro_forma_pnl(db_session, buyer_id, target_id, ProFormaAssumptions())

    assert result.combined_revenue.value == Decimal("1400")
    assert result.combined_operating_income.value == Decimal("280")
    assert result.combined_net_income.value == Decimal("200")
    # No financing/adjustments configured -> zero impact
    assert result.financing_interest_expense == Decimal("0")
    assert result.after_tax_interest_expense == Decimal("0")


# --- Missing target data ---


def test_missing_target_data_makes_combined_figures_unavailable(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Buyer Only Co.")
    target_id = _new_company(db_session, "ProForma No Data Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    # target has no financial data at all

    result = build_pro_forma_pnl(db_session, buyer_id, target_id, ProFormaAssumptions())

    assert result.buyer_revenue.value == Decimal("1000")  # buyer's own figures still shown
    assert result.target_revenue.value is None
    assert result.combined_revenue.value is None
    assert "target" in result.combined_revenue.reason
    assert result.combined_operating_income.value is None
    assert result.combined_net_income.value is None


# --- Missing buyer data ---


def test_missing_buyer_data_makes_combined_figures_unavailable(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma No Data Buyer Co.")
    target_id = _new_company(db_session, "ProForma Target Only Co.")
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("80"), "net_income": Decimal("50")})
    # buyer has no financial data at all

    result = build_pro_forma_pnl(db_session, buyer_id, target_id, ProFormaAssumptions())

    assert result.buyer_revenue.value is None
    assert result.target_revenue.value == Decimal("400")  # target's own figures still shown
    assert result.combined_revenue.value is None
    assert "buyer" in result.combined_revenue.reason


# --- Financing adjustment ---


def test_financing_interest_expense_reduces_combined_net_income(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Financed Buyer Co.")
    target_id = _new_company(db_session, "ProForma Financed Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("80"), "net_income": Decimal("50")})

    assumptions = ProFormaAssumptions(
        new_debt_amount=Decimal("1000"), new_debt_interest_rate=Decimal("0.06"), tax_rate=Decimal("0.25")
    )
    result = build_pro_forma_pnl(db_session, buyer_id, target_id, assumptions)

    assert result.financing_interest_expense == Decimal("60")  # 1000 * 0.06
    assert result.after_tax_interest_expense == Decimal("45")  # 60 * (1 - 0.25)
    # combined_net_income_before_adjustments = 150+50 = 200; after interest: 200 - 45 = 155
    assert result.combined_net_income_before_adjustments.value == Decimal("200")
    assert result.combined_net_income.value == Decimal("155")


def test_explicit_pretax_and_net_income_adjustments_applied(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Adj Buyer Co.")
    target_id = _new_company(db_session, "ProForma Adj Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("80"), "net_income": Decimal("50")})

    assumptions = ProFormaAssumptions(
        other_pretax_adjustments=Decimal("-20"),  # e.g. purchase-accounting depreciation step-up
        other_net_income_adjustments=Decimal("-10"),  # e.g. one-time deal costs, net of tax
    )
    result = build_pro_forma_pnl(db_session, buyer_id, target_id, assumptions)

    assert result.combined_operating_income_before_adjustments.value == Decimal("280")
    assert result.combined_operating_income.value == Decimal("260")  # 280 - 20
    assert result.combined_net_income.value == Decimal("190")  # 200 - 0 (no financing) - 10


# --- Negative income ---


def test_negative_target_net_income_combines_correctly(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Profitable Buyer Co.")
    target_id = _new_company(db_session, "ProForma Loss Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("-30"), "net_income": Decimal("-80")})

    result = build_pro_forma_pnl(db_session, buyer_id, target_id, ProFormaAssumptions())

    assert result.combined_operating_income.value == Decimal("170")  # 200 + (-30)
    assert result.combined_net_income.value == Decimal("70")  # 150 + (-80)
    # A real negative target contribution is not clamped or hidden.
    assert result.target_net_income.value == Decimal("-80")


# --- Reconciliation invariant ---


def test_reconciliation_lines_are_internally_consistent(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Recon Buyer Co.")
    target_id = _new_company(db_session, "ProForma Recon Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("400"), "operating_income": Decimal("80"), "net_income": Decimal("50")})

    assumptions = ProFormaAssumptions(
        new_debt_amount=Decimal("500"),
        new_debt_interest_rate=Decimal("0.05"),
        tax_rate=Decimal("0.20"),
        other_pretax_adjustments=Decimal("-15"),
        other_net_income_adjustments=Decimal("5"),
    )
    result = build_pro_forma_pnl(db_session, buyer_id, target_id, assumptions)

    assert len(result.reconciliation) == 3
    for line in result.reconciliation:
        assert line.is_consistent is True
        assert line.buyer + line.target + line.adjustments == line.combined


def test_reconciliation_reports_none_when_a_side_is_missing(db_session) -> None:
    buyer_id = _new_company(db_session, "ProForma Recon Missing Buyer Co.")
    target_id = _new_company(db_session, "ProForma Recon Missing Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("1000")})
    # target has no data

    result = build_pro_forma_pnl(db_session, buyer_id, target_id, ProFormaAssumptions())

    revenue_line = next(line for line in result.reconciliation if line.label == "revenue")
    assert revenue_line.is_consistent is None
    assert revenue_line.buyer == Decimal("1000")
    assert revenue_line.target is None
    assert revenue_line.combined is None
