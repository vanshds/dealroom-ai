"""Schemas for the deterministic Comparable Companies engine (M3.2)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from app.schemas.financial_analysis import MetricResult


class PeerFilters(BaseModel):
    """All fields are optional - None means "no constraint" on that
    dimension. Explicit `bool` for is_public since None must mean
    "either", not "false"."""

    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    is_public: bool | None = None


class ValuationMultiples(BaseModel):
    """P/E, EV/Revenue, EV/EBITDA, P/B. Each is a MetricResult - None with
    a reason whenever the underlying market/enterprise-value data isn't in
    the database (which, as of M3.2, is always - see the module docstring
    in comparable_companies_service for why)."""

    pe_ratio: MetricResult
    ev_to_revenue: MetricResult
    ev_to_ebitda: MetricResult
    pb_ratio: MetricResult


class PeerStatistic(BaseModel):
    metric: str
    sample_size: int
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    median: Decimal | None = None
    mean: Decimal | None = None
    q1: Decimal | None = None
    q3: Decimal | None = None
    reason: str | None = None  # populated when sample_size == 0


class TargetPositioning(BaseModel):
    metric: str
    target_value: Decimal | None = None
    percentile_rank: Decimal | None = None  # 0-100; None if target or peer set lacks the metric
    reason: str | None = None


class ComparableCompaniesResult(BaseModel):
    target_company_id: int
    filters_applied: PeerFilters
    peer_company_ids: list[int]
    peer_count: int
    target_valuation: ValuationMultiples
    peer_statistics: list[PeerStatistic]
    positioning: list[TargetPositioning]
