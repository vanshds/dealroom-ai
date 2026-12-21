"""Tests for the Valuation Workbench (M3.4).

Every test uses a distinctive fake sector for peer filtering - the real
499-company universe lives in this shared database, so an unfiltered or
real-sector peer query would pull in hundreds of unrelated companies.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.comparable_companies import PeerFilters
from app.schemas.company import CompanyCreate
from app.schemas.dcf import DCFAssumptions
from app.services import company_service
from app.services.valuation_workbench_service import build_valuation_workbench

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "operating_income": "income_statement",
    "net_income": "income_statement",
    "stockholders_equity": "balance_sheet",
    "cash_and_equivalents": "balance_sheet",
    "market_capitalization": "balance_sheet",
    "total_debt": "balance_sheet",
    "depreciation_and_amortization": "cash_flow",
    "operating_cash_flow": "cash_flow",
    "capital_expenditures": "cash_flow",
}


def _new_company(db_session, name: str, **overrides) -> int:
    data = {"legal_name": name, "country": "US", "currency": "USD"}
    data.update(overrides)
    company = company_service.create_company(db_session, CompanyCreate(**data))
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


def _standard_dcf_assumptions(**overrides) -> DCFAssumptions:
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
    return DCFAssumptions(**base)


# --- DCF-only valuation (no peers) ---


def test_dcf_only_valuation_when_no_peers_match(db_session) -> None:
    company_id = _new_company(db_session, "Workbench Lonely Co.", sector="Zzz Workbench Sector Lonely")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    summary = build_valuation_workbench(
        db_session,
        company_id,
        _standard_dcf_assumptions(),
        peer_filters=PeerFilters(sector="Zzz Workbench Sector Lonely"),
    )

    assert summary.dcf.valid
    assert summary.dcf_enterprise_value is not None
    assert summary.comparable_companies.comparable_companies.peer_count == 0
    assert any("comparable_companies" in u for u in summary.unavailable)
    # Every implied valuation is unavailable with zero peers
    assert all(iv.result.value is None for iv in summary.comparable_companies.implied_valuations)


# --- Comps-only / unavailable market data (peers exist, but no market data anywhere - the real-world case) ---


def test_comps_present_but_valuation_multiples_unavailable_without_market_data(db_session) -> None:
    sector = "Zzz Workbench Sector Comps"
    target_id = _new_company(db_session, "Workbench Target Co.", sector=sector)
    peer_id = _new_company(db_session, "Workbench Peer Co.", sector=sector)
    for cid in (target_id, peer_id):
        _build_annual_period(db_session, cid, 2023, {"revenue": Decimal("1000"), "net_income": Decimal("100")})

    summary = build_valuation_workbench(
        db_session, target_id, _standard_dcf_assumptions(), peer_filters=PeerFilters(sector=sector)
    )

    assert summary.comparable_companies.comparable_companies.peer_count == 1
    # Peers exist, but none have market data -> every multiple still unavailable
    for iv in summary.comparable_companies.implied_valuations:
        assert iv.result.value is None
        assert iv.result.reason is not None
    assert any("implied_" in u for u in summary.unavailable)


# --- Missing inputs (target itself has no financial data) ---


def test_missing_target_data_reports_dcf_unavailable_but_does_not_crash(db_session) -> None:
    company_id = _new_company(db_session, "Workbench No Data Co.", sector="Zzz Workbench Sector NoData")

    summary = build_valuation_workbench(
        db_session,
        company_id,
        _standard_dcf_assumptions(),
        peer_filters=PeerFilters(sector="Zzz Workbench Sector NoData"),
    )

    assert not summary.dcf.valid
    assert summary.dcf_enterprise_value is None
    assert any(u.startswith("dcf:") for u in summary.unavailable)
    # Financial metrics also report their own no-data state, not an exception
    assert summary.financial_metrics.net_margin.value is None


# --- Multiple-method output: DCF + comps-implied valuations side by side, never blended ---


def test_multiple_methods_returned_independently_not_averaged(db_session) -> None:
    sector = "Zzz Workbench Sector Multi"
    target_id = _new_company(db_session, "Workbench Multi Target Co.", sector=sector)
    peer_id = _new_company(db_session, "Workbench Multi Peer Co.", sector=sector)

    _build_annual_period(
        db_session,
        target_id,
        2023,
        {
            "revenue": Decimal("1000"),
            "net_income": Decimal("100"),
            "stockholders_equity": Decimal("500"),
        },
    )
    _build_annual_period(
        db_session,
        peer_id,
        2023,
        {
            "revenue": Decimal("2000"),
            "net_income": Decimal("300"),
            "stockholders_equity": Decimal("1000"),
            "market_capitalization": Decimal("6000"),  # gives the peer a real P/E and P/B
        },
    )

    summary = build_valuation_workbench(
        db_session, target_id, _standard_dcf_assumptions(), peer_filters=PeerFilters(sector=sector)
    )

    # DCF is computed independently of comps.
    assert summary.dcf.valid
    assert summary.dcf_enterprise_value is not None

    # Peer P/E = 6000/300 = 20; applied to target net_income (100) -> implied equity value 2000.
    pe_implied = next(iv for iv in summary.comparable_companies.implied_valuations if iv.method == "pe_ratio")
    assert pe_implied.peer_median_multiple == Decimal("20")
    assert pe_implied.result.value == Decimal("2000")

    # Peer P/B = 6000/1000 = 6; applied to target equity (500) -> implied equity value 3000.
    pb_implied = next(iv for iv in summary.comparable_companies.implied_valuations if iv.method == "pb_ratio")
    assert pb_implied.result.value == Decimal("3000")

    # The two methods disagree (2000 vs 3000 vs whatever DCF produced) and
    # the workbench must not have averaged or reconciled them.
    values = {summary.dcf_enterprise_value, pe_implied.result.value, pb_implied.result.value}
    assert len(values) == 3  # three distinct, independently-reported numbers


# --- Invalid assumptions ---


def test_invalid_dcf_assumptions_rejected_before_workbench_runs() -> None:
    with pytest.raises(ValidationError):
        _standard_dcf_assumptions(wacc=Decimal("0.02"), terminal_growth=Decimal("0.05"))


def test_sensitivity_included_when_requested(db_session) -> None:
    company_id = _new_company(db_session, "Workbench Sensitivity Co.", sector="Zzz Workbench Sector Sens")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    summary = build_valuation_workbench(
        db_session,
        company_id,
        _standard_dcf_assumptions(),
        peer_filters=PeerFilters(sector="Zzz Workbench Sector Sens"),
        sensitivity_wacc_values=[Decimal("0.07"), Decimal("0.10")],
        sensitivity_terminal_growth_values=[Decimal("0.02")],
    )

    assert summary.dcf_sensitivity is not None
    assert len(summary.dcf_sensitivity.cells) == 2
    assert all(c.valid for c in summary.dcf_sensitivity.cells)


def test_methodology_notes_always_present(db_session) -> None:
    company_id = _new_company(db_session, "Workbench Notes Co.", sector="Zzz Workbench Sector Notes")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    summary = build_valuation_workbench(
        db_session,
        company_id,
        _standard_dcf_assumptions(),
        peer_filters=PeerFilters(sector="Zzz Workbench Sector Notes"),
    )

    assert len(summary.methodology_notes) >= 2
    assert any("average" in note.lower() or "best" in note.lower() for note in summary.methodology_notes)
