"""Tests for the deterministic financial analysis engine (M3.1).

Builds synthetic financial data directly (not SEC fixtures) since this
service is agnostic to data source - it only cares about the shape of the
existing M2.1 tables.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.services import company_service
from app.services.financial_analysis_service import (
    NO_CURRENT_ASSETS_LIABILITIES,
    NO_DEPRECIATION_AMORTIZATION,
    NO_TOTAL_DEBT,
    compute_company_metrics,
)

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "gross_profit": "income_statement",
    "operating_income": "income_statement",
    "net_income": "income_statement",
    "total_assets": "balance_sheet",
    "stockholders_equity": "balance_sheet",
    "operating_cash_flow": "cash_flow",
    "capital_expenditures": "cash_flow",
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
                period_id=period.id, statement_type=stmt_type, source="test", source_reference=f"test-{fiscal_year}-{stmt_type}"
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


def test_normal_case_computes_all_available_metrics(db_session) -> None:
    company_id = _new_company(db_session, "Normal Case Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("1000"),
            "gross_profit": Decimal("600"),
            "operating_income": Decimal("300"),
            "net_income": Decimal("200"),
            "total_assets": Decimal("2000"),
            "stockholders_equity": Decimal("800"),
            "operating_cash_flow": Decimal("350"),
            "capital_expenditures": Decimal("100"),
        },
    )
    _build_annual_period(
        db_session,
        company_id,
        2022,
        {
            "revenue": Decimal("800"),
            "net_income": Decimal("150"),
        },
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.latest_period.fiscal_year == 2023
    assert metrics.prior_period.fiscal_year == 2022

    assert metrics.revenue_growth.value == Decimal("0.25")  # (1000-800)/800
    assert metrics.gross_profit_margin.value == Decimal("0.6")  # 600/1000
    assert metrics.operating_margin.value == Decimal("0.3")  # 300/1000
    assert metrics.net_margin.value == Decimal("0.2")  # 200/1000
    assert metrics.roe.value == Decimal("0.25")  # 200/800
    assert metrics.roa.value == Decimal("0.1")  # 200/2000
    assert metrics.free_cash_flow.value == Decimal("250")  # 350-100


def test_missing_concept_returns_none_with_reason_others_still_computed(db_session) -> None:
    company_id = _new_company(db_session, "Missing Concept Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("1000"),
            # gross_profit intentionally omitted
            "operating_income": Decimal("300"),
            "net_income": Decimal("200"),
            "total_assets": Decimal("2000"),
            "stockholders_equity": Decimal("800"),
        },
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.gross_profit_margin.value is None
    assert "gross_profit" in metrics.gross_profit_margin.reason
    # unaffected metrics still compute normally
    assert metrics.operating_margin.value == Decimal("0.3")
    assert metrics.net_margin.value == Decimal("0.2")
    assert metrics.roe.value == Decimal("0.25")


def test_zero_denominator_returns_none_with_reason(db_session) -> None:
    company_id = _new_company(db_session, "Zero Revenue Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("0"),
            "gross_profit": Decimal("0"),
            "operating_income": Decimal("-50"),
            "net_income": Decimal("-50"),
            "total_assets": Decimal("1000"),
            "stockholders_equity": Decimal("400"),
        },
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.gross_profit_margin.value is None
    assert "zero" in metrics.gross_profit_margin.reason
    assert metrics.operating_margin.value is None
    assert "zero" in metrics.operating_margin.reason
    assert metrics.net_margin.value is None
    assert "zero" in metrics.net_margin.reason
    # ROE/ROA don't divide by revenue, so they still compute despite revenue=0
    assert metrics.roe.value == Decimal("-0.125")  # -50/400
    assert metrics.roa.value == Decimal("-0.05")  # -50/1000


def test_negative_values_are_computed_not_treated_as_missing(db_session) -> None:
    company_id = _new_company(db_session, "Loss Making Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("500"),
            "net_income": Decimal("-100"),
            "total_assets": Decimal("1000"),
            "stockholders_equity": Decimal("200"),
            "operating_cash_flow": Decimal("-30"),
            "capital_expenditures": Decimal("20"),
        },
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.net_margin.value == Decimal("-0.2")  # -100/500, a real negative result
    assert metrics.roe.value == Decimal("-0.5")  # -100/200
    assert metrics.roa.value == Decimal("-0.1")  # -100/1000
    assert metrics.free_cash_flow.value == Decimal("-50")  # -30-20, a real negative FCF


def test_company_with_no_annual_period_returns_all_none(db_session) -> None:
    company_id = _new_company(db_session, "No Financial Data Co.")

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.latest_period is None
    assert metrics.revenue_growth.value is None
    assert metrics.gross_profit_margin.value is None
    assert metrics.roe.value is None
    assert metrics.free_cash_flow.value is None
    assert "no annual financial period" in metrics.net_margin.reason


def test_revenue_growth_requires_two_periods(db_session) -> None:
    company_id = _new_company(db_session, "Single Period Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {"revenue": Decimal("1000"), "net_income": Decimal("100")},
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.revenue_growth.value is None
    assert "prior" in metrics.revenue_growth.reason
    # the single period's own margin still computes
    assert metrics.net_margin.value == Decimal("0.1")


def test_structurally_unavailable_metrics_always_return_fixed_reason_never_fabricated(db_session) -> None:
    """EBITDA margin, current ratio, and debt/equity require concepts the
    current financial data model doesn't track at all - they must always
    be None with their documented structural reason, never approximated
    from a different (similarly-named but not equivalent) concept, even
    when every other concept is fully populated."""
    company_id = _new_company(db_session, "Fully Populated Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("1000"),
            "gross_profit": Decimal("600"),
            "operating_income": Decimal("300"),
            "net_income": Decimal("200"),
            "total_assets": Decimal("2000"),
            "stockholders_equity": Decimal("800"),
            "operating_cash_flow": Decimal("350"),
            "capital_expenditures": Decimal("100"),
        },
    )

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.ebitda_margin.value is None
    assert metrics.ebitda_margin.reason == NO_DEPRECIATION_AMORTIZATION
    assert metrics.current_ratio.value is None
    assert metrics.current_ratio.reason == NO_CURRENT_ASSETS_LIABILITIES
    assert metrics.debt_to_equity.value is None
    assert metrics.debt_to_equity.reason == NO_TOTAL_DEBT


def test_uses_latest_two_annual_periods_when_more_than_two_exist(db_session) -> None:
    company_id = _new_company(db_session, "Multi Year Co.")
    _build_annual_period(db_session, company_id, 2021, {"revenue": Decimal("500")})
    _build_annual_period(db_session, company_id, 2022, {"revenue": Decimal("800")})
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    metrics = compute_company_metrics(db_session, company_id)

    assert metrics.latest_period.fiscal_year == 2023
    assert metrics.prior_period.fiscal_year == 2022
    assert metrics.revenue_growth.value == Decimal("0.25")  # (1000-800)/800, not vs 2021
