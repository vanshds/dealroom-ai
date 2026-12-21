"""Schemas for the deterministic financial analysis engine (M3.1).

Every number here is a DERIVED calculation, never a SEC-reported fact. If a
future milestone ever persists these into `financial_values`, they must use
`value_type="derived"` - this module itself writes nothing to the database,
it only reads the existing M2.1 tables and computes in memory.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from pydantic import BaseModel


class PeriodRef(BaseModel):
    """Identifies which financial period a metric (or its inputs) came from."""

    fiscal_year: int
    fiscal_period: str
    period_type: str
    period_end: datetime.date


class MetricResult(BaseModel):
    """One computed metric. `value` is None whenever it can't be safely
    computed - `reason` always explains why in that case. A metric is never
    approximated from a different concept just to avoid returning None."""

    value: Decimal | None = None
    reason: str | None = None
    as_of_date: datetime.date | None = None
    source: str | None = None


class CompanyFinancialMetrics(BaseModel):
    company_id: int
    latest_period: PeriodRef | None = None
    prior_period: PeriodRef | None = None  # used only for growth calculations

    # Fundamental Metrics
    revenue_growth: MetricResult
    gross_profit_margin: MetricResult
    operating_margin: MetricResult
    net_margin: MetricResult
    ebitda_margin: MetricResult
    roe: MetricResult
    roa: MetricResult
    current_ratio: MetricResult
    debt_to_equity: MetricResult
    free_cash_flow: MetricResult
    ebitda: MetricResult | None = None

    # Valuation Metrics
    pe_ratio: MetricResult | None = None
    ev_to_revenue: MetricResult | None = None
    ev_to_ebitda: MetricResult | None = None
    price_to_book: MetricResult | None = None
    net_debt: MetricResult | None = None
    equity_value: MetricResult | None = None
