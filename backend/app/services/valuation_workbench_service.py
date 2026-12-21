"""Valuation Workbench (M3.4) - combines M3.1 (financial analysis), M3.2
(comparable companies), and M3.3 (DCF) into one structured summary.

This module deliberately does NOT average, weight, or otherwise pick a
"best" valuation across methods (see requirement 7 of M3.4) - it returns
the DCF's enterprise/equity value, each comps-implied valuation, and every
unavailable-reason all side by side. A caller (a future API/UI layer) is
free to present them however it wants; this layer never blends them.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.comparable_companies import PeerFilters
from app.schemas.dcf import DCFAssumptions
from app.schemas.financial_analysis import MetricResult
from app.schemas.valuation_workbench import ComparableValuationOutput, ImpliedValuation, ValuationSummary
from app.services.comparable_companies_service import build_comparable_companies_analysis
from app.services.dcf_service import run_dcf, run_sensitivity
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_data_access import latest_annual_values
from app.services.market_data_service import get_latest_market_snapshot

REVENUE = "revenue"
NET_INCOME = "net_income"
STOCKHOLDERS_EQUITY = "stockholders_equity"
OPERATING_INCOME = "operating_income"
DEPRECIATION_AND_AMORTIZATION = "depreciation_and_amortization"
MARKET_CAPITALIZATION = "market_capitalization"
TOTAL_DEBT = "total_debt"

# (metric_name, target base concept(s), value_type) - mirrors the multiples
# defined in comparable_companies_service.
_IMPLIED_VALUATION_SPECS: tuple[tuple[str, str, str], ...] = (
    ("ev_to_revenue", "enterprise_value", "revenue-based"),
    ("ev_to_ebitda", "enterprise_value", "ebitda-based"),
    ("pe_ratio", "equity_value", "net_income-based"),
    ("pb_ratio", "equity_value", "book_value-based"),
)


def _target_base_value(metric_name: str, values: dict[str, Decimal]) -> tuple[Decimal | None, str | None]:
    """Returns (value, missing_reason) for the target-side input a given
    peer multiple would be applied to."""
    if metric_name == "ev_to_revenue":
        if REVENUE not in values:
            return None, "target revenue is unavailable"
        return values[REVENUE], None
    if metric_name == "ev_to_ebitda":
        if OPERATING_INCOME not in values or DEPRECIATION_AND_AMORTIZATION not in values:
            return None, "target EBITDA is unavailable (depreciation_and_amortization not tracked)"
        return values[OPERATING_INCOME] + values[DEPRECIATION_AND_AMORTIZATION], None
    if metric_name == "pe_ratio":
        if NET_INCOME not in values:
            return None, "target net_income is unavailable"
        return values[NET_INCOME], None
    if metric_name == "pb_ratio":
        if STOCKHOLDERS_EQUITY not in values:
            return None, "target stockholders_equity is unavailable"
        return values[STOCKHOLDERS_EQUITY], None
    raise ValueError(f"unknown metric {metric_name}")  # pragma: no cover - internal consistency guard


def build_valuation_workbench(
    db: Session,
    company_id: int,
    dcf_assumptions: DCFAssumptions,
    peer_filters: PeerFilters | None = None,
    sensitivity_wacc_values: list[Decimal] | None = None,
    sensitivity_terminal_growth_values: list[Decimal] | None = None,
) -> ValuationSummary:
    methodology_notes: list[str] = [
        "DCF: unlevered free cash flow projected from caller-supplied revenue "
        "growth/margin/tax/D&A/capex/working-capital assumptions, discounted "
        "at the caller-supplied WACC, plus a Gordon-growth terminal value.",
        "Comparable companies: peers selected by sector/industry/country/"
        "public-status filters; each valuation multiple requires market data "
        "(market capitalization, total debt) for that specific company - "
        "available multiples are shown above, any still missing are listed "
        "under 'Data Gaps' below with the exact reason.",
        "This summary never averages or selects a single 'best' valuation "
        "across methods - each is reported independently with its own "
        "assumptions and audit trail.",
    ]
    unavailable: list[str] = []

    financial_metrics = compute_company_metrics(db, company_id)

    dcf_result = run_dcf(db, company_id, dcf_assumptions)
    if not dcf_result.valid:
        unavailable.append(f"dcf: {dcf_result.error}")
    elif dcf_result.equity_value.value is None:
        unavailable.append(f"dcf_equity_value: {dcf_result.equity_value.reason}")

    dcf_sensitivity = None
    if sensitivity_wacc_values and sensitivity_terminal_growth_values:
        base_kwargs = dcf_assumptions.model_dump(exclude={"wacc", "terminal_growth"})
        dcf_sensitivity = run_sensitivity(
            db, company_id, base_kwargs, sensitivity_wacc_values, sensitivity_terminal_growth_values
        )

    filters = peer_filters if peer_filters is not None else PeerFilters()
    comps_result = build_comparable_companies_analysis(db, company_id, filters)
    if comps_result.peer_count == 0:
        unavailable.append("comparable_companies: no peer companies matched the given filters")

    _, target_values = latest_annual_values(db, company_id)
    target_snapshot = get_latest_market_snapshot(db, company_id)
    if target_snapshot:
        if target_snapshot.market_cap is not None:
            target_values[MARKET_CAPITALIZATION] = target_snapshot.market_cap
        if target_snapshot.debt_total is not None:
            target_values[TOTAL_DEBT] = target_snapshot.debt_total
            
    peer_stats_by_metric = {s.metric: s for s in comps_result.peer_statistics}

    implied_valuations: list[ImpliedValuation] = []
    for metric_name, value_type, _label in _IMPLIED_VALUATION_SPECS:
        stat = peer_stats_by_metric.get(metric_name)
        target_base, missing_reason = _target_base_value(metric_name, target_values)

        if stat is None or stat.median is None:
            reason = stat.reason if stat is not None else "no peer statistic available"
            implied_valuations.append(
                ImpliedValuation(method=metric_name, value_type=value_type, result=MetricResult(value=None, reason=reason))
            )
            unavailable.append(f"implied_{value_type}_from_{metric_name}: {reason}")
            continue

        if target_base is None:
            implied_valuations.append(
                ImpliedValuation(
                    method=metric_name,
                    value_type=value_type,
                    peer_median_multiple=stat.median,
                    result=MetricResult(value=None, reason=missing_reason),
                )
            )
            unavailable.append(f"implied_{value_type}_from_{metric_name}: {missing_reason}")
            continue

        implied_valuations.append(
            ImpliedValuation(
                method=metric_name,
                value_type=value_type,
                peer_median_multiple=stat.median,
                target_base_value=target_base,
                result=MetricResult(value=stat.median * target_base),
            )
        )

    return ValuationSummary(
        company_id=company_id,
        methodology_notes=methodology_notes,
        unavailable=unavailable,
        dcf_assumptions=dcf_assumptions,
        dcf=dcf_result,
        dcf_sensitivity=dcf_sensitivity,
        peer_filters=filters,
        comparable_companies=ComparableValuationOutput(
            comparable_companies=comps_result, implied_valuations=implied_valuations
        ),
        financial_metrics=financial_metrics,
        dcf_enterprise_value=dcf_result.enterprise_value,
        dcf_equity_value=dcf_result.equity_value,
    )
