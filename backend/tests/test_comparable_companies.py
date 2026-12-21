"""Tests for the deterministic Comparable Companies engine (M3.2).

Builds synthetic financial data directly, including hypothetical
market_capitalization/total_debt/depreciation_and_amortization concepts to
prove the valuation-multiple code path is correct - the real database never
has these (see comparable_companies_service's module docstring), so a
"normal" test for those multiples has to inject them itself.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.comparable_companies import PeerFilters
from app.services import company_service
from app.services.comparable_companies_service import (
    REASON_NO_MARKET_CAP,
    build_comparable_companies_analysis,
    compute_valuation_multiples,
)

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "operating_income": "income_statement",
    "net_income": "income_statement",
    "stockholders_equity": "balance_sheet",
    "cash_and_equivalents": "balance_sheet",
    "market_capitalization": "balance_sheet",
    "total_debt": "balance_sheet",
    "depreciation_and_amortization": "cash_flow",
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


# --- Peer selection ---


def test_select_peers_filters_by_sector(db_session) -> None:
    # Distinctive fake sector names - the real 499-company universe already
    # lives in this shared database, so a real GICS sector name would match
    # hundreds of unrelated companies.
    target_id = _new_company(db_session, "Target Tech Co.", sector="Zzz Test Sector Tech")
    peer_id = _new_company(db_session, "Peer Tech Co.", sector="Zzz Test Sector Tech")
    _new_company(db_session, "Unrelated Bank Co.", sector="Zzz Test Sector Finance")

    result = build_comparable_companies_analysis(
        db_session, target_id, PeerFilters(sector="Zzz Test Sector Tech")
    )

    assert result.peer_count == 1
    assert result.peer_company_ids == [peer_id]


def test_select_peers_can_combine_multiple_filters(db_session) -> None:
    sector = "Zzz Test Sector Health"
    target_id = _new_company(db_session, "Target Co.", sector=sector, country="US", is_public=True)
    match_id = _new_company(db_session, "Match Co.", sector=sector, country="US", is_public=True)
    _new_company(db_session, "Wrong Country Co.", sector=sector, country="GB", is_public=True)
    _new_company(db_session, "Wrong Status Co.", sector=sector, country="US", is_public=False)

    result = build_comparable_companies_analysis(
        db_session, target_id, PeerFilters(sector=sector, country="US", is_public=True)
    )

    assert result.peer_company_ids == [match_id]


# --- Valuation multiples: normal case (synthetic market data injected) ---


def test_valuation_multiples_computed_when_market_data_present(db_session) -> None:
    company_id = _new_company(db_session, "Valued Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("1000"),
            "operating_income": Decimal("200"),
            "net_income": Decimal("150"),
            "stockholders_equity": Decimal("500"),
            "cash_and_equivalents": Decimal("100"),
            "market_capitalization": Decimal("3000"),
            "total_debt": Decimal("400"),
            "depreciation_and_amortization": Decimal("50"),
        },
    )
    from app.services.financial_data_access import latest_annual_values

    _, values = latest_annual_values(db_session, company_id)
    multiples = compute_valuation_multiples(values)

    assert multiples.pe_ratio.value == Decimal("20")  # 3000/150
    # EV = 3000 + 400 - 100 = 3300
    assert multiples.ev_to_revenue.value == Decimal("3.3")  # 3300/1000
    # EBITDA = 200 + 50 = 250; EV/EBITDA = 3300/250 = 13.2
    assert multiples.ev_to_ebitda.value == Decimal("13.2")
    assert multiples.pb_ratio.value == Decimal("6")  # 3000/500


# --- Valuation multiples: missing data (the real-world case) ---


def test_valuation_multiples_unavailable_without_market_cap(db_session) -> None:
    company_id = _new_company(db_session, "No Market Data Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("1000"),
            "operating_income": Decimal("200"),
            "net_income": Decimal("150"),
            "stockholders_equity": Decimal("500"),
            "cash_and_equivalents": Decimal("100"),
            # no market_capitalization, total_debt, or D&A - the real situation
        },
    )
    from app.services.financial_data_access import latest_annual_values

    _, values = latest_annual_values(db_session, company_id)
    multiples = compute_valuation_multiples(values)

    assert multiples.pe_ratio.value is None
    assert multiples.pe_ratio.reason == REASON_NO_MARKET_CAP
    assert multiples.ev_to_revenue.value is None
    assert multiples.ev_to_ebitda.value is None
    assert multiples.pb_ratio.value is None
    assert multiples.pb_ratio.reason == REASON_NO_MARKET_CAP


def test_full_analysis_reports_unavailable_multiples_for_real_shaped_data(db_session) -> None:
    """End-to-end: a target with peers, none of whom have market data (the
    actual current state of the real database) - every multiple must come
    back unavailable, at both the target and peer-statistic level, never
    fabricated from unrelated concepts."""
    sector = "Zzz Test Sector Energy"
    target_id = _new_company(db_session, "Target Real Co.", sector=sector)
    peer_id = _new_company(db_session, "Peer Real Co.", sector=sector)
    for cid in (target_id, peer_id):
        _build_annual_period(
            db_session, cid, 2023, {"revenue": Decimal("1000"), "net_income": Decimal("100")}
        )

    result = build_comparable_companies_analysis(db_session, target_id, PeerFilters(sector=sector))

    assert result.peer_count == 1
    assert result.target_valuation.pe_ratio.value is None
    for stat in result.peer_statistics:
        assert stat.sample_size == 0
        assert stat.minimum is None
    for pos in result.positioning:
        assert pos.percentile_rank is None


# --- Zero denominator ---


def test_valuation_multiples_zero_denominator_returns_none(db_session) -> None:
    company_id = _new_company(db_session, "Zero Denominator Co.")
    _build_annual_period(
        db_session,
        company_id,
        2023,
        {
            "revenue": Decimal("0"),
            "operating_income": Decimal("0"),
            "net_income": Decimal("0"),
            "stockholders_equity": Decimal("0"),
            "cash_and_equivalents": Decimal("0"),
            "market_capitalization": Decimal("1000"),
            "total_debt": Decimal("0"),
            "depreciation_and_amortization": Decimal("0"),
        },
    )
    from app.services.financial_data_access import latest_annual_values

    _, values = latest_annual_values(db_session, company_id)
    multiples = compute_valuation_multiples(values)

    assert multiples.pe_ratio.value is None
    assert "zero" in multiples.pe_ratio.reason
    assert multiples.ev_to_revenue.value is None
    assert "zero" in multiples.ev_to_revenue.reason
    assert multiples.pb_ratio.value is None
    assert "zero" in multiples.pb_ratio.reason


# --- Insufficient peers ---


def test_insufficient_peers_reports_empty_statistics_not_error(db_session) -> None:
    target_id = _new_company(db_session, "Lonely Co.", sector="Real Estate", industry="Very Niche Industry XYZ")
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("500"), "net_income": Decimal("50")})

    result = build_comparable_companies_analysis(
        db_session, target_id, PeerFilters(sector="Real Estate", industry="Very Niche Industry XYZ")
    )

    assert result.peer_count == 0
    assert result.peer_company_ids == []
    for stat in result.peer_statistics:
        assert stat.sample_size == 0
        assert stat.reason is not None
    for pos in result.positioning:
        assert pos.reason is not None
        assert pos.percentile_rank is None


# --- Peer statistics correctness ---


def test_peer_statistics_computed_correctly_with_synthetic_market_data(db_session) -> None:
    target_id = _new_company(db_session, "Stats Target Co.", sector="Zzz Test Sector Stats")
    peer_pe_values = [Decimal("10"), Decimal("20"), Decimal("30"), Decimal("40")]
    peer_ids = []
    for i, pe in enumerate(peer_pe_values):
        pid = _new_company(db_session, f"Stats Peer {i} Co.", sector="Zzz Test Sector Stats")
        peer_ids.append(pid)
        net_income = Decimal("100")
        market_cap = pe * net_income
        _build_annual_period(
            db_session,
            pid,
            2023,
            {
                "net_income": net_income,
                "market_capitalization": market_cap,
                "stockholders_equity": Decimal("500"),
            },
        )
    _build_annual_period(
        db_session,
        target_id,
        2023,
        {"net_income": Decimal("100"), "market_capitalization": Decimal("2500"), "stockholders_equity": Decimal("500")},
    )  # target P/E = 25

    result = build_comparable_companies_analysis(db_session, target_id, PeerFilters(sector="Zzz Test Sector Stats"))

    pe_stats = next(s for s in result.peer_statistics if s.metric == "pe_ratio")
    assert pe_stats.sample_size == 4
    assert pe_stats.minimum == Decimal("10")
    assert pe_stats.maximum == Decimal("40")
    assert pe_stats.mean == Decimal("25")
    assert pe_stats.median == Decimal("25")

    pe_position = next(p for p in result.positioning if p.metric == "pe_ratio")
    assert pe_position.target_value == Decimal("25")
    # target (25) is <= 3 of the 4 peers (20 is below it, but target<=30 and target<=40 and target<=25... wait target==25 counts as <=25 too if a peer==25)
    # peers: 10,20,30,40 -> peers <= 25: 10,20 -> 2/4 = 50%
    assert pe_position.percentile_rank == Decimal("50")
