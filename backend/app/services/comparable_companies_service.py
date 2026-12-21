"""Deterministic Comparable Companies engine (M3.2).

Peer selection and statistics work today, using only Company attributes
and the fundamental data M2.2A/B actually ingested. The four requested
valuation multiples (P/E, EV/Revenue, EV/EBITDA, P/B) are a different
story: every one of them needs at least one concept - market
capitalization, share price, or total interest-bearing debt - that does
not exist ANYWHERE in this database. Company has no price/market-cap
field, and no financial_line_items row for "market_capitalization" or
"total_debt" has ever been ingested (SEC's Company Facts API doesn't
report market data at all - it's a filer's own fundamentals, not a
market quote).

This module still checks for those concepts by code (MARKET_CAPITALIZATION,
TOTAL_DEBT, DEPRECIATION_AND_AMORTIZATION below) rather than hardcoding
"always unavailable" - if a future ingestion path (e.g. a market-data
adapter) ever lands rows under those codes in financial_line_items /
financial_values, this engine starts producing real multiples with no
code change here. Today, with the actual database, it will not: that is
a data-availability limitation being reported honestly, not a bug.

total_liabilities is deliberately NOT used as a stand-in for total_debt,
and total_assets/stockholders_equity are not used as a stand-in for
market capitalization - either would be exactly the kind of "different
concept wearing the requested concept's name" this project has
consistently refused to do (see financial_analysis_service's module
docstring for the same principle applied to EBITDA/current ratio/D-to-E).
"""

from __future__ import annotations

import statistics
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.schemas.comparable_companies import (
    ComparableCompaniesResult,
    PeerFilters,
    PeerStatistic,
    TargetPositioning,
    ValuationMultiples,
)
from app.schemas.financial_analysis import MetricResult
from app.services.financial_data_access import latest_annual_values
from app.services.market_data_service import get_latest_market_snapshot

REVENUE = "revenue"
NET_INCOME = "net_income"
STOCKHOLDERS_EQUITY = "stockholders_equity"
OPERATING_INCOME = "operating_income"
CASH_AND_EQUIVALENTS = "cash_and_equivalents"

# Concepts that would be required for real valuation multiples, but that
# nothing in this codebase has ever ingested into financial_line_items -
# see the module docstring for why they're checked by name rather than
# assumed unavailable outright.
MARKET_CAPITALIZATION = "market_capitalization"
TOTAL_DEBT = "total_debt"
DEPRECIATION_AND_AMORTIZATION = "depreciation_and_amortization"

REASON_NO_MARKET_CAP = (
    "no market snapshot with a market capitalization exists for this company, so this multiple cannot be computed."
)
REASON_NO_TOTAL_DEBT = (
    "total_debt could not be determined for this company's latest annual period (no SEC debt concept DealRoom reads "
    "was reported for that exact period); DealRoom does not assume $0 debt."
)
REASON_NO_MARKET_CAP_OR_DEBT = REASON_NO_MARKET_CAP + " Enterprise value also requires total_debt for the latest annual period."
REASON_NO_EBITDA_INPUTS = (
    "EV/EBITDA additionally requires depreciation_and_amortization (reported directly or derivable from "
    "depreciation and amortization components) for the latest annual period, which was not available."
)


def select_peers(db: Session, target: Company, filters: PeerFilters) -> list[Company]:
    """Companies matching the given filters, excluding the target itself.

    A filter field left as None imposes no constraint on that dimension -
    the caller decides what "comparable" means for their use case.
    """
    stmt = select(Company).where(Company.id != target.id)
    if filters.sector is not None:
        stmt = stmt.where(Company.sector == filters.sector)
    if filters.industry is not None:
        stmt = stmt.where(Company.industry == filters.industry)
    if filters.country is not None:
        stmt = stmt.where(Company.country == filters.country)
    if filters.is_public is not None:
        stmt = stmt.where(Company.is_public == filters.is_public)
    stmt = stmt.order_by(Company.id)
    return list(db.scalars(stmt).all())


def compute_valuation_multiples(values: dict[str, Decimal]) -> ValuationMultiples:
    """Given one company's latest-annual concept values, compute whichever
    of the four multiples the data actually supports. As of M3.2, with the
    real database, `values` never contains MARKET_CAPITALIZATION or
    TOTAL_DEBT, so all four always come back unavailable - see module
    docstring."""
    has_market_cap = MARKET_CAPITALIZATION in values
    has_debt = TOTAL_DEBT in values
    has_da = DEPRECIATION_AND_AMORTIZATION in values

    # P/E = market cap / net income
    if not has_market_cap:
        pe_ratio = MetricResult(value=None, reason=REASON_NO_MARKET_CAP)
    elif NET_INCOME not in values:
        pe_ratio = MetricResult(value=None, reason="missing concept: net_income")
    elif values[NET_INCOME] == 0:
        pe_ratio = MetricResult(value=None, reason="net_income is zero")
    else:
        pe_ratio = MetricResult(value=values[MARKET_CAPITALIZATION] / values[NET_INCOME])

    # Enterprise value = market cap + total debt - cash
    if not (has_market_cap and has_debt):
        enterprise_value: Decimal | None = None
        ev_missing_reason = REASON_NO_TOTAL_DEBT if has_market_cap else (REASON_NO_MARKET_CAP if has_debt else REASON_NO_MARKET_CAP_OR_DEBT)
    elif CASH_AND_EQUIVALENTS not in values:
        enterprise_value = None
        ev_missing_reason = "missing concept: cash_and_equivalents"
    else:
        enterprise_value = values[MARKET_CAPITALIZATION] + values[TOTAL_DEBT] - values[CASH_AND_EQUIVALENTS]
        ev_missing_reason = None

    if enterprise_value is None:
        ev_to_revenue = MetricResult(value=None, reason=ev_missing_reason)
    elif REVENUE not in values:
        ev_to_revenue = MetricResult(value=None, reason="missing concept: revenue")
    elif values[REVENUE] == 0:
        ev_to_revenue = MetricResult(value=None, reason="revenue is zero")
    else:
        ev_to_revenue = MetricResult(value=enterprise_value / values[REVENUE])

    if enterprise_value is None:
        ev_to_ebitda = MetricResult(value=None, reason=ev_missing_reason)
    elif not has_da:
        ev_to_ebitda = MetricResult(value=None, reason=REASON_NO_EBITDA_INPUTS)
    elif OPERATING_INCOME not in values:
        ev_to_ebitda = MetricResult(value=None, reason="missing concept: operating_income")
    else:
        ebitda = values[OPERATING_INCOME] + values[DEPRECIATION_AND_AMORTIZATION]
        if ebitda == 0:
            ev_to_ebitda = MetricResult(value=None, reason="EBITDA is zero")
        else:
            ev_to_ebitda = MetricResult(value=enterprise_value / ebitda)

    # P/B = market cap / book value (stockholders' equity)
    if not has_market_cap:
        pb_ratio = MetricResult(value=None, reason=REASON_NO_MARKET_CAP)
    elif STOCKHOLDERS_EQUITY not in values:
        pb_ratio = MetricResult(value=None, reason="missing concept: stockholders_equity")
    elif values[STOCKHOLDERS_EQUITY] == 0:
        pb_ratio = MetricResult(value=None, reason="stockholders_equity is zero")
    else:
        pb_ratio = MetricResult(value=values[MARKET_CAPITALIZATION] / values[STOCKHOLDERS_EQUITY])

    return ValuationMultiples(
        pe_ratio=pe_ratio, ev_to_revenue=ev_to_revenue, ev_to_ebitda=ev_to_ebitda, pb_ratio=pb_ratio
    )


def _peer_statistic(metric_name: str, values: list[Decimal]) -> PeerStatistic:
    if not values:
        return PeerStatistic(
            metric=metric_name, sample_size=0, reason="no peers have this metric available"
        )
    sample_size = len(values)
    minimum = min(values)
    maximum = max(values)
    median = statistics.median(values)
    mean = sum(values) / sample_size

    q1 = q3 = None
    if sample_size >= 2:
        quartiles = statistics.quantiles(values, n=4)
        q1, q3 = Decimal(quartiles[0]), Decimal(quartiles[2])

    return PeerStatistic(
        metric=metric_name,
        sample_size=sample_size,
        minimum=minimum,
        maximum=maximum,
        median=median,
        mean=mean,
        q1=q1,
        q3=q3,
    )


def _target_positioning(metric_name: str, target_value: Decimal | None, peer_values: list[Decimal]) -> TargetPositioning:
    if target_value is None:
        return TargetPositioning(
            metric=metric_name, target_value=None, reason="target company does not have this metric available"
        )
    if not peer_values:
        return TargetPositioning(
            metric=metric_name, target_value=target_value, reason="no peers have this metric available for comparison"
        )
    at_or_below = sum(1 for v in peer_values if v <= target_value)
    percentile_rank = Decimal(at_or_below) / Decimal(len(peer_values)) * Decimal(100)
    return TargetPositioning(metric=metric_name, target_value=target_value, percentile_rank=percentile_rank)


_VALUATION_METRIC_NAMES = ("pe_ratio", "ev_to_revenue", "ev_to_ebitda", "pb_ratio")


def build_comparable_companies_analysis(
    db: Session, target_company_id: int, filters: PeerFilters | None = None
) -> ComparableCompaniesResult:
    target = db.get(Company, target_company_id)
    if target is None:
        raise ValueError(f"Company {target_company_id} not found.")

    filters = filters if filters is not None else PeerFilters(sector=target.sector)
    peers = select_peers(db, target, filters)

    _, target_values = latest_annual_values(db, target_company_id)
    target_snapshot = get_latest_market_snapshot(db, target_company_id)
    if target_snapshot:
        if target_snapshot.market_cap is not None:
            target_values[MARKET_CAPITALIZATION] = target_snapshot.market_cap
        if target_snapshot.debt_total is not None:
            target_values[TOTAL_DEBT] = target_snapshot.debt_total
    
    target_valuation = compute_valuation_multiples(target_values)

    peer_valuations: dict[int, ValuationMultiples] = {}
    for peer in peers:
        _, peer_values = latest_annual_values(db, peer.id)
        peer_snapshot = get_latest_market_snapshot(db, peer.id)
        if peer_snapshot:
            if peer_snapshot.market_cap is not None:
                peer_values[MARKET_CAPITALIZATION] = peer_snapshot.market_cap
            if peer_snapshot.debt_total is not None:
                peer_values[TOTAL_DEBT] = peer_snapshot.debt_total
                
        peer_valuations[peer.id] = compute_valuation_multiples(peer_values)

    peer_statistics: list[PeerStatistic] = []
    positioning: list[TargetPositioning] = []
    for metric_name in _VALUATION_METRIC_NAMES:
        peer_metric_values = [
            result.value
            for result in (getattr(v, metric_name) for v in peer_valuations.values())
            if result.value is not None
        ]
        peer_statistics.append(_peer_statistic(metric_name, peer_metric_values))
        target_metric_value = getattr(target_valuation, metric_name).value
        positioning.append(_target_positioning(metric_name, target_metric_value, peer_metric_values))

    return ComparableCompaniesResult(
        target_company_id=target_company_id,
        filters_applied=filters,
        peer_company_ids=[p.id for p in peers],
        peer_count=len(peers),
        target_valuation=target_valuation,
        peer_statistics=peer_statistics,
        positioning=positioning,
    )
