"""Schemas for the Valuation Workbench (M3.4) - combines M3.1/M3.2/M3.3
outputs side by side. Never averages or picks a "best" number."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from app.schemas.comparable_companies import ComparableCompaniesResult, PeerFilters
from app.schemas.dcf import DCFAssumptions, DCFResult, SensitivityResult
from app.schemas.financial_analysis import CompanyFinancialMetrics, MetricResult


class ImpliedValuation(BaseModel):
    """One peer-multiple applied to the target's own fundamentals - e.g.
    peer median EV/Revenue x target revenue = an implied enterprise value.
    Distinct from the DCF's enterprise/equity value - never blended with it."""

    method: str  # e.g. "ev_to_revenue"
    value_type: str  # "enterprise_value" | "equity_value"
    peer_median_multiple: Decimal | None = None
    target_base_value: Decimal | None = None
    result: MetricResult


class ComparableValuationOutput(BaseModel):
    comparable_companies: ComparableCompaniesResult
    implied_valuations: list[ImpliedValuation]


class ValuationSummary(BaseModel):
    company_id: int
    methodology_notes: list[str]
    unavailable: list[str]

    dcf_assumptions: DCFAssumptions
    dcf: DCFResult
    dcf_sensitivity: SensitivityResult | None = None

    peer_filters: PeerFilters
    comparable_companies: ComparableValuationOutput

    financial_metrics: CompanyFinancialMetrics

    # Convenience top-level pointers, restating values already present above
    # under dcf/comparable_companies - kept separate per-method, never
    # combined, exactly per requirement 4 and 7.
    dcf_enterprise_value: Decimal | None = None
    dcf_equity_value: MetricResult = MetricResult()
