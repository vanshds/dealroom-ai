"""Tests for the deterministic DCF valuation engine (M3.3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.dcf import DCFAssumptions
from app.services import company_service
from app.services.dcf_service import historical_free_cash_flow, run_dcf, run_sensitivity

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "operating_cash_flow": "cash_flow",
    "capital_expenditures": "cash_flow",
    "total_debt": "balance_sheet",
    "cash_and_equivalents": "balance_sheet",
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

    statements: dict[str, FinancialStatement] = {}
    for code in values:
        stmt_type = STATEMENT_TYPE_BY_CODE[code]
        if stmt_type not in statements:
            stmt = FinancialStatement(
                period_id=period.id, statement_type=stmt_type, source="test", source_reference=f"test-{company_id}-{fiscal_year}-{stmt_type}"
            )
            db_session.add(stmt)
            db_session.flush()
            statements[stmt_type] = stmt

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, STATEMENT_TYPE_BY_CODE[code], code)
        db_session.add(
            FinancialValue(statement_id=statements[STATEMENT_TYPE_BY_CODE[code]].id, line_item_id=line_item.id, value=value)
        )
    db_session.flush()


def _standard_assumptions(**overrides) -> dict:
    base = dict(
        projection_years=5,
        revenue_growth=Decimal("0.08"),
        operating_margin=Decimal("0.20"),
        tax_rate=Decimal("0.21"),
        da_percent_of_revenue=Decimal("0.04"),
        capex_percent_of_revenue=Decimal("0.05"),
        wc_change_percent_of_revenue=Decimal("0.01"),
        terminal_growth=Decimal("0.025"),
        wacc=Decimal("0.09"),
    )
    base.update(overrides)
    return base


# --- Normal case ---


def test_normal_dcf_computes_full_projection_and_enterprise_value(db_session) -> None:
    company_id = _new_company(db_session, "DCF Normal Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    assumptions = DCFAssumptions(**_standard_assumptions())
    result = run_dcf(db_session, company_id, assumptions)

    assert result.valid
    assert result.error is None
    assert result.base_revenue == Decimal("1000")
    assert len(result.projections) == 5

    # Year 1 revenue = 1000 * 1.08
    assert result.projections[0].revenue == Decimal("1000") * Decimal("1.08")
    # Revenue compounds - year 5 > year 1
    assert result.projections[4].revenue > result.projections[0].revenue
    # Discount factors shrink over time
    assert result.projections[0].discount_factor > result.projections[4].discount_factor

    assert result.terminal_value is not None
    assert result.present_value_of_terminal_value is not None
    assert result.enterprise_value is not None
    assert result.enterprise_value > 0
    # Auditability: sum of discounted FCFs + PV(terminal) == enterprise value
    assert result.enterprise_value == result.sum_of_present_value_of_fcf + result.present_value_of_terminal_value


def test_year_projection_arithmetic_is_internally_consistent(db_session) -> None:
    company_id = _new_company(db_session, "DCF Arithmetic Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("2000")})
    assumptions = DCFAssumptions(**_standard_assumptions(projection_years=1))

    result = run_dcf(db_session, company_id, assumptions)
    year1 = result.projections[0]

    expected_revenue = Decimal("2000") * (1 + assumptions.revenue_growth)
    assert year1.revenue == expected_revenue
    expected_ebit = expected_revenue * assumptions.operating_margin
    assert year1.ebit == expected_ebit
    expected_nopat = expected_ebit * (1 - assumptions.tax_rate)
    assert year1.nopat == expected_nopat
    expected_fcf = (
        expected_nopat
        + expected_revenue * assumptions.da_percent_of_revenue
        - expected_revenue * assumptions.capex_percent_of_revenue
        - expected_revenue * assumptions.wc_change_percent_of_revenue
    )
    assert year1.unlevered_free_cash_flow == expected_fcf


# --- Missing data ---


def test_no_financial_data_returns_invalid(db_session) -> None:
    company_id = _new_company(db_session, "DCF No Data Co.")
    assumptions = DCFAssumptions(**_standard_assumptions())

    result = run_dcf(db_session, company_id, assumptions)

    assert not result.valid
    assert "no annual financial period" in result.error
    assert result.projections == []


def test_missing_revenue_returns_invalid(db_session) -> None:
    company_id = _new_company(db_session, "DCF No Revenue Co.")
    _build_annual_period(db_session, company_id, 2023, {"operating_cash_flow": Decimal("100"), "capital_expenditures": Decimal("20")})
    assumptions = DCFAssumptions(**_standard_assumptions())

    result = run_dcf(db_session, company_id, assumptions)

    assert not result.valid
    assert "revenue" in result.error


def test_zero_base_revenue_returns_invalid(db_session) -> None:
    company_id = _new_company(db_session, "DCF Zero Revenue Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("0")})
    assumptions = DCFAssumptions(**_standard_assumptions())

    result = run_dcf(db_session, company_id, assumptions)

    assert not result.valid
    assert "positive" in result.error


def test_equity_value_unavailable_without_total_debt(db_session) -> None:
    company_id = _new_company(db_session, "DCF No Debt Data Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})
    assumptions = DCFAssumptions(**_standard_assumptions())

    result = run_dcf(db_session, company_id, assumptions)

    assert result.valid  # enterprise value is still fully computable
    assert result.enterprise_value is not None
    assert result.net_debt.value is None
    assert "Total debt is unavailable for FY2023 (period ended 2023-12-31)" in result.net_debt.reason
    assert "DebtInstrumentCarryingAmount" in result.net_debt.reason  # names the SEC concepts actually read
    assert "tracked concept" not in result.net_debt.reason  # the stale wording is gone
    assert result.equity_value.reason == result.net_debt.reason
    assert result.equity_value.value is None


def test_equity_value_computed_when_total_debt_present(db_session) -> None:
    company_id = _new_company(db_session, "DCF With Debt Data Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {"revenue": Decimal("1000"), "total_debt": Decimal("300"), "cash_and_equivalents": Decimal("50")},
    )
    assumptions = DCFAssumptions(**_standard_assumptions())

    result = run_dcf(db_session, company_id, assumptions)

    assert result.net_debt.value == Decimal("250")  # 300 - 50
    assert result.equity_value.value == result.enterprise_value - Decimal("250")


# --- Invalid assumptions ---


def test_wacc_equal_to_terminal_growth_rejected() -> None:
    with pytest.raises(ValidationError, match="wacc"):
        DCFAssumptions(**_standard_assumptions(wacc=Decimal("0.025"), terminal_growth=Decimal("0.025")))


def test_wacc_less_than_terminal_growth_rejected() -> None:
    with pytest.raises(ValidationError, match="wacc"):
        DCFAssumptions(**_standard_assumptions(wacc=Decimal("0.02"), terminal_growth=Decimal("0.05")))


def test_wacc_at_or_below_negative_one_rejected() -> None:
    with pytest.raises(ValidationError):
        DCFAssumptions(**_standard_assumptions(wacc=Decimal("-1"), terminal_growth=Decimal("-2")))


# --- Negative FCF ---


def test_negative_operating_margin_produces_real_negative_fcf_not_error(db_session) -> None:
    company_id = _new_company(db_session, "DCF Loss Making Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})
    assumptions = DCFAssumptions(
        **_standard_assumptions(operating_margin=Decimal("-0.10"), projection_years=3)
    )

    result = run_dcf(db_session, company_id, assumptions)

    assert result.valid
    assert all(p.ebit < 0 for p in result.projections)
    assert all(p.unlevered_free_cash_flow < 0 for p in result.projections)
    # Enterprise value can legitimately be negative for a structurally
    # unprofitable forecast - must not be clamped to zero or hidden.
    assert result.enterprise_value < 0


def test_negative_revenue_growth_declining_forecast_not_error(db_session) -> None:
    company_id = _new_company(db_session, "DCF Declining Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})
    assumptions = DCFAssumptions(**_standard_assumptions(revenue_growth=Decimal("-0.05"), projection_years=3))

    result = run_dcf(db_session, company_id, assumptions)

    assert result.valid
    assert result.projections[0].revenue < Decimal("1000")
    assert result.projections[1].revenue < result.projections[0].revenue
    assert result.projections[2].revenue < result.projections[1].revenue


# --- Historical FCF extraction ---


def test_historical_fcf_extracted_across_periods_with_missing_years_flagged(db_session) -> None:
    company_id = _new_company(db_session, "DCF Historical Co.")
    _build_annual_period(
        db_session, company_id, 2021, {"operating_cash_flow": Decimal("100"), "capital_expenditures": Decimal("30")}
    )
    _build_annual_period(db_session, company_id, 2022, {"revenue": Decimal("500")})  # no OCF/capex this year
    _build_annual_period(
        db_session, company_id, 2023, {"operating_cash_flow": Decimal("150"), "capital_expenditures": Decimal("40")}
    )

    points = historical_free_cash_flow(db_session, company_id)

    assert len(points) == 3
    assert points[0].period.fiscal_year == 2021
    assert points[0].free_cash_flow == Decimal("70")
    assert points[1].period.fiscal_year == 2022
    assert points[1].free_cash_flow is None
    assert points[1].reason is not None
    assert points[2].free_cash_flow == Decimal("110")


# --- Sensitivity analysis ---


def test_sensitivity_grid_mixes_valid_and_invalid_cells(db_session) -> None:
    company_id = _new_company(db_session, "DCF Sensitivity Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    base_kwargs = {k: v for k, v in _standard_assumptions().items() if k not in ("wacc", "terminal_growth")}
    result = run_sensitivity(
        db_session,
        company_id,
        base_kwargs,
        wacc_values=[Decimal("0.06"), Decimal("0.10")],
        terminal_growth_values=[Decimal("0.02"), Decimal("0.08")],
    )

    assert len(result.cells) == 4
    # wacc=0.06, g=0.08 -> invalid (wacc <= g)
    invalid_cell = next(c for c in result.cells if c.wacc == Decimal("0.06") and c.terminal_growth == Decimal("0.08"))
    assert not invalid_cell.valid
    assert invalid_cell.enterprise_value is None

    # wacc=0.10, g=0.02 and wacc=0.06, g=0.02 are both valid
    valid_low_wacc = next(c for c in result.cells if c.wacc == Decimal("0.06") and c.terminal_growth == Decimal("0.02"))
    valid_high_wacc = next(c for c in result.cells if c.wacc == Decimal("0.10") and c.terminal_growth == Decimal("0.02"))
    assert valid_low_wacc.valid and valid_high_wacc.valid
    # Higher WACC discounts future cash flows more -> lower enterprise value
    assert valid_high_wacc.enterprise_value < valid_low_wacc.enterprise_value


def test_sensitivity_grid_with_no_company_data_marks_all_cells_invalid(db_session) -> None:
    company_id = _new_company(db_session, "DCF Sensitivity No Data Co.")
    base_kwargs = {k: v for k, v in _standard_assumptions().items() if k not in ("wacc", "terminal_growth")}

    result = run_sensitivity(
        db_session, company_id, base_kwargs, wacc_values=[Decimal("0.08")], terminal_growth_values=[Decimal("0.02")]
    )

    assert len(result.cells) == 1
    assert not result.cells[0].valid
    assert "no annual financial period" in result.cells[0].error


def test_missing_cash_makes_net_debt_unavailable_instead_of_assuming_zero_cash(db_session) -> None:
    company_id = _new_company(db_session, "DCF Debt No Cash Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000"), "total_debt": Decimal("300")})

    result = run_dcf(db_session, company_id, DCFAssumptions(**_standard_assumptions()))

    assert result.valid and result.enterprise_value is not None
    assert result.net_debt.value is None and result.equity_value.value is None  # NOT 300 - 0
    assert "Cash and cash equivalents is not reported for FY2023" in result.net_debt.reason
    assert "Total debt is unavailable" not in result.net_debt.reason  # debt itself was fine


def test_missing_debt_reason_names_other_periods_but_never_substitutes_them(db_session) -> None:
    company_id = _new_company(db_session, "DCF Older Debt Co.")
    _build_annual_period(db_session, company_id, 2022, {"revenue": Decimal("900"), "total_debt": Decimal("400"), "cash_and_equivalents": Decimal("50")})
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000"), "cash_and_equivalents": Decimal("60")})

    result = run_dcf(db_session, company_id, DCFAssumptions(**_standard_assumptions()))

    assert result.net_debt.value is None and result.equity_value.value is None
    assert "FY2023" in result.net_debt.reason and "FY2022" in result.net_debt.reason and "$400" in result.net_debt.reason
    assert "not substituted" in result.net_debt.reason
