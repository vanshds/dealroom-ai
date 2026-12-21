"""Schemas for the Synergy Simulator (M5).

Pure caller-input modeling - no database reads, no dependency on M4.1-M4.4
(a caller who wants synergies inside a deal scenario passes the resulting
tax-effected figures into M4.4's other_net_income_adjustments, exactly as
M4.4 already does for its own single-item synergy field; this module is a
richer, multi-item, multi-year simulator that stands on its own).

Ramp convention (documented, not hidden): each synergy item's
realization_percent is treated as the fraction of its annual run-rate
achieved BY `realization_year`, ramping up LINEARLY from 0% in year 0 to
`realization_percent` at `realization_year`, then holding flat at
`realization_percent` for every year after. This is a common, simple M&A
synergy phase-in convention - not the only possible one, but an explicit,
stated choice rather than an implicit guess.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.financial_analysis import MetricResult

SynergyCategory = Literal["revenue", "cost", "headcount", "procurement", "other"]


class SynergyItem(BaseModel):
    category: SynergyCategory
    name: str = Field(min_length=1)
    annual_run_rate_amount: Decimal = Field(ge=0)
    realization_percent: Decimal = Field(ge=0, le=1)
    realization_year: int = Field(ge=1)
    # Optional and defaultless on purpose - a missing tax rate must produce
    # an explicit unavailable tax-effected figure, never a silent 0% or 100%
    # tax assumption.
    tax_rate: Decimal | None = Field(default=None, ge=0, le=1)


class SynergyYearResult(BaseModel):
    year: int
    realized_fraction: Decimal
    annual_gross_synergy: Decimal
    annual_realized_synergy: Decimal  # pretax, after ramp
    tax_effected_synergy: MetricResult = MetricResult()
    cumulative_tax_effected_synergy: MetricResult = MetricResult()


class SynergyItemResult(BaseModel):
    category: SynergyCategory
    name: str
    annual_run_rate_amount: Decimal
    realization_percent: Decimal
    realization_year: int
    tax_rate: Decimal | None
    years: list[SynergyYearResult]


class SynergySimulationResult(BaseModel):
    projection_years: int
    items: list[SynergyItemResult]
    total_run_rate_by_category: dict[str, Decimal]
    total_realized_synergy_by_year: list[MetricResult]  # pretax, aggregated across items
    total_tax_effected_synergy_by_year: list[MetricResult]  # after-tax, aggregated across items
