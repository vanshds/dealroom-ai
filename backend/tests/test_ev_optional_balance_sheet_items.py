"""Tests for the EV/equity-value preferred-stock and minority-interest
policy (Phase A finalization): these two are OPTIONAL balance-sheet items
- an issuer with none of either never tags the XBRL concept at all, so
their absence is treated as $0 for the EV/equity-value formula only. This
is a deliberate, narrow exception to "never assume 0", and is distinct
from total_debt/cash_and_equivalents/revenue/net_income, which every
operating company reports and where absence still means unavailable."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.models.company import Company
from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.models.market_data import MarketSnapshot, Security
from app.schemas.company import CompanyCreate
from app.services import company_service
from app.services.financial_analysis_service import compute_company_metrics

_STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "net_income": "income_statement",
    "operating_income": "income_statement",
    "gross_profit": "income_statement",
    "costs_and_expenses": "income_statement",
    "pretax_income": "income_statement",
    "interest_expense": "income_statement",
    "cost_of_revenue": "income_statement",
    "total_debt": "balance_sheet",
    "long_term_debt": "balance_sheet",
    "current_debt": "balance_sheet",
    "cash_and_equivalents": "balance_sheet",
    "preferred_stock": "balance_sheet",
    "minority_interest": "balance_sheet",
    "stockholders_equity": "balance_sheet",
    "depreciation_and_amortization": "cash_flow",
    "depreciation": "cash_flow",
    "amortization_of_intangibles": "cash_flow",
}


def _new_company(db_session, name: str) -> Company:
    return company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD", ticker=name[:4].upper(), exchange="NASDAQ", is_public=True)
    )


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
        company_id=company_id, fiscal_year=fiscal_year, fiscal_period="FY", period_type="annual",
        period_start=date(fiscal_year, 1, 1), period_end=date(fiscal_year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()

    statements: dict[str, FinancialStatement] = {}
    for code in values:
        stmt_type = _STATEMENT_TYPE_BY_CODE[code]
        if stmt_type not in statements:
            stmt = FinancialStatement(period_id=period.id, statement_type=stmt_type, source="test", source_reference="t")
            db_session.add(stmt)
            db_session.flush()
            statements[stmt_type] = stmt

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, _STATEMENT_TYPE_BY_CODE[code], code)
        db_session.add(FinancialValue(statement_id=statements[_STATEMENT_TYPE_BY_CODE[code]].id, line_item_id=line_item.id, value=value))
    db_session.flush()


def _add_market_snapshot(db_session, company_id: int, as_of_date: date, share_price: Decimal, shares_outstanding: Decimal) -> None:
    security = Security(
        company_id=company_id, security_id=f"test_{company_id}", ticker="TST", provider_symbol="TST",
        mapping_confidence="high", mapping_source="test",
    )
    db_session.add(security)
    db_session.flush()
    db_session.add(
        MarketSnapshot(
            company_id=company_id, security_id=security.id, as_of_date=as_of_date,
            share_price=share_price, shares_outstanding=shares_outstanding,
            market_cap=share_price * shares_outstanding, source_provider="test",
        )
    )
    db_session.flush()


def test_ev_computes_when_preferred_stock_and_minority_interest_are_absent(db_session) -> None:
    """Most real companies never tag these concepts because they have
    neither preferred stock nor a non-controlling interest - EV must still
    compute for them, treating the absent concepts as $0."""
    company = _new_company(db_session, "NoPfd Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"),
            "total_debt": Decimal("200"), "cash_and_equivalents": Decimal("50"),
            "stockholders_equity": Decimal("500"),
            # preferred_stock and minority_interest deliberately absent
        },
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    market_cap = Decimal("10") * Decimal("100")  # 1000
    expected_net_debt = Decimal("200") - Decimal("50")  # 150
    expected_ev = market_cap + expected_net_debt  # 1150, preferred/minority treated as 0
    assert metrics.ev_to_revenue.value is not None
    assert metrics.ev_to_revenue.value == expected_ev / Decimal("1000")
    assert metrics.equity_value.value == expected_ev - Decimal("200") + Decimal("50")  # = market_cap


def test_ev_uses_actual_reported_preferred_stock_and_minority_interest_when_present(db_session) -> None:
    """When these ARE reported, the real values are used, never overridden
    with 0 just because the exception exists for the absent case."""
    company = _new_company(db_session, "WithPfd Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"),
            "total_debt": Decimal("200"), "cash_and_equivalents": Decimal("50"),
            "preferred_stock": Decimal("30"), "minority_interest": Decimal("20"),
            "stockholders_equity": Decimal("500"),
        },
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    market_cap = Decimal("1000")
    net_debt = Decimal("150")
    expected_ev = market_cap + net_debt + Decimal("30") + Decimal("20")  # 1200
    assert metrics.ev_to_revenue.value == expected_ev / Decimal("1000")


def test_ev_still_unavailable_when_total_debt_missing(db_session) -> None:
    """The $0 default is narrow: it never extends to total_debt, cash,
    revenue, or net_income - those remain unavailable-if-absent exactly as
    before this fix."""
    company = _new_company(db_session, "NoDebt Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {"revenue": Decimal("1000"), "net_income": Decimal("100"), "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500")},
        # total_debt deliberately absent
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.ev_to_revenue.value is None
    assert metrics.ev_to_revenue.reason is not None
    assert "Total debt is unavailable for FY2023 (period ended 2023-12-31)" in metrics.ev_to_revenue.reason
    assert "DealRoom does not assume" not in metrics.ev_to_revenue.reason or "unavailable rather than estimated" in metrics.ev_to_revenue.reason
    assert metrics.net_debt.value is None and metrics.net_debt.reason == metrics.ev_to_revenue.reason  # same exact reason everywhere
    assert metrics.equity_value.value is None
    # P/E and P/B don't depend on total_debt/cash - they still compute.
    assert metrics.pe_ratio.value is not None


def test_depreciation_and_amortization_derives_from_separate_components(db_session) -> None:
    """Some issuers (e.g. Abbott Laboratories) never tag a single combined
    D&A concept - only depreciation and intangible-asset amortization
    separately. EBITDA must still derive from whichever components ARE
    present, mirroring the total_debt derivation."""
    company = _new_company(db_session, "Component DA Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"), "operating_income": Decimal("200"),
            "depreciation": Decimal("30"), "amortization_of_intangibles": Decimal("20"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
            # depreciation_and_amortization deliberately absent - only its components are reported
        },
    )

    metrics = compute_company_metrics(db_session, company.id)

    # ebitda = operating_income (200) + D&A (30 + 20) = 250
    assert metrics.ebitda is not None
    assert metrics.ebitda.value == Decimal("250")


def test_depreciation_and_amortization_derives_from_depreciation_alone(db_session) -> None:
    company = _new_company(db_session, "DepreciationOnly Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"), "operating_income": Decimal("200"),
            "depreciation": Decimal("30"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
        },
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.ebitda.value == Decimal("230")


def test_explicit_depreciation_and_amortization_is_never_overridden_by_its_components(db_session) -> None:
    company = _new_company(db_session, "Explicit DA Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"), "operating_income": Decimal("200"),
            "depreciation_and_amortization": Decimal("999"), "depreciation": Decimal("30"), "amortization_of_intangibles": Decimal("20"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
        },
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.ebitda.value == Decimal("1199")  # 200 + 999, not 200 + 50


def test_total_debt_derives_from_long_term_and_current_debt_components(db_session) -> None:
    """Some issuers (e.g. Abbott Laboratories) never tag a single "total
    debt" concept - only LongTermDebtNoncurrent and/or a current-portion
    tag separately. total_debt must derive from whichever components ARE
    present rather than leaving every debt-based metric unavailable."""
    company = _new_company(db_session, "Component Debt Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"),
            "long_term_debt": Decimal("150"), "current_debt": Decimal("50"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
            # total_debt deliberately absent - only its components are reported
        },
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    # net_debt = (150 + 50) - 50 = 150
    assert metrics.net_debt.value == Decimal("150")
    assert metrics.ev_to_revenue.value is not None
    assert metrics.debt_to_equity.value == Decimal("200") / Decimal("500")


def test_total_debt_derives_from_long_term_debt_alone_when_current_debt_absent(db_session) -> None:
    """A company with no current-portion tag at all (genuinely no debt
    maturing within a year) must still get a total_debt from long-term debt
    alone - current_debt's absence is treated as $0, not "missing"."""
    company = _new_company(db_session, "LongTermOnly Debt Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"),
            "long_term_debt": Decimal("200"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
        },
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.net_debt.value == Decimal("150")  # 200 - 50


def test_explicit_total_debt_is_never_overridden_by_its_components(db_session) -> None:
    """When total_debt itself IS reported, it must be used as-is even if
    long_term_debt/current_debt are also present with a different sum -
    the derivation only ever fills a genuine gap, never second-guesses a
    directly-reported figure."""
    company = _new_company(db_session, "Explicit Total Debt Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {
            "revenue": Decimal("1000"), "net_income": Decimal("100"),
            "total_debt": Decimal("999"), "long_term_debt": Decimal("150"), "current_debt": Decimal("50"),
            "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500"),
        },
    )
    _add_market_snapshot(db_session, company.id, date(2023, 12, 31), Decimal("10"), Decimal("100"))

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.net_debt.value == Decimal("949")  # 999 - 50, not (150+50) - 50


def test_ev_unavailable_when_no_market_snapshot_exists(db_session) -> None:
    company = _new_company(db_session, "NoSnapshot Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {"revenue": Decimal("1000"), "net_income": Decimal("100"), "total_debt": Decimal("200"), "cash_and_equivalents": Decimal("50"), "stockholders_equity": Decimal("500")},
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.ev_to_revenue.value is None
    assert metrics.equity_value.value is None


def test_gross_profit_derives_from_revenue_minus_cost_of_revenue(db_session) -> None:
    """Most issuers never tag GrossProfit but do tag revenue and cost of
    revenue; gross profit is an exact identity, so gross margin must derive."""
    company = _new_company(db_session, "Derived GP Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {"revenue": Decimal("1000"), "cost_of_revenue": Decimal("600"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")},
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.gross_profit_margin.value == Decimal("0.4")


def test_reported_gross_profit_is_never_overridden_by_derivation(db_session) -> None:
    company = _new_company(db_session, "Reported GP Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {"revenue": Decimal("1000"), "cost_of_revenue": Decimal("600"), "gross_profit": Decimal("350"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")},
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.gross_profit_margin.value == Decimal("0.35")  # reported 350, not 1000-600


def test_gross_profit_stays_unavailable_without_cost_of_revenue(db_session) -> None:
    company = _new_company(db_session, "No COGS Co.")
    _build_annual_period(
        db_session, company.id, 2023,
        {"revenue": Decimal("1000"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")},
    )

    metrics = compute_company_metrics(db_session, company.id)

    assert metrics.gross_profit_margin.value is None


def test_operating_income_derivation_chain(db_session) -> None:
    a = _new_company(db_session, "Zeta Costs Co.")
    _build_annual_period(db_session, a.id, 2023, {"revenue": Decimal("1000"), "costs_and_expenses": Decimal("800"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")})
    assert compute_company_metrics(db_session, a.id).operating_margin.value == Decimal("0.2")

    b = _new_company(db_session, "Yotta Ebit Co.")
    _build_annual_period(db_session, b.id, 2023, {"revenue": Decimal("1000"), "pretax_income": Decimal("150"), "interest_expense": Decimal("50"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")})
    assert compute_company_metrics(db_session, b.id).operating_margin.value == Decimal("0.2")

    c = _new_company(db_session, "Xeno Reported Co.")
    _build_annual_period(db_session, c.id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("300"), "costs_and_expenses": Decimal("800"), "net_income": Decimal("100"), "stockholders_equity": Decimal("500")})
    assert compute_company_metrics(db_session, c.id).operating_margin.value == Decimal("0.3")
