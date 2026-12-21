"""Schemas for the deterministic DCF valuation engine (M3.3).

Every number in DCFResult is either present or explicitly explained as
missing/invalid via `error`/MetricResult.reason - nothing here is ever
silently defaulted to zero or fabricated from an unrelated concept.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.schemas.financial_analysis import MetricResult, PeriodRef


class DCFAssumptions(BaseModel):
    """All rates are decimals, not percentages (0.08, not 8)."""

    projection_years: int = Field(ge=1, le=20, default=5)
    revenue_growth: Decimal
    operating_margin: Decimal
    tax_rate: Decimal
    da_percent_of_revenue: Decimal
    capex_percent_of_revenue: Decimal
    wc_change_percent_of_revenue: Decimal
    terminal_growth: Decimal
    wacc: Decimal

    @model_validator(mode="after")
    def validate_wacc_vs_terminal_growth(self) -> "DCFAssumptions":
        if self.wacc <= -1:
            raise ValueError("wacc must be greater than -100% (-1) - a discount factor requires 1+wacc > 0")
        if self.wacc <= self.terminal_growth:
            raise ValueError(
                f"wacc ({self.wacc}) must be greater than terminal_growth ({self.terminal_growth}) - "
                "otherwise the terminal value formula divides by zero or a negative number"
            )
        return self


class YearProjection(BaseModel):
    year: int  # 1-indexed projection year
    revenue: Decimal
    ebit: Decimal
    nopat: Decimal
    depreciation_and_amortization: Decimal
    capital_expenditures: Decimal
    working_capital_investment: Decimal
    unlevered_free_cash_flow: Decimal
    discount_factor: Decimal
    present_value: Decimal


class HistoricalFcfPoint(BaseModel):
    period: PeriodRef
    free_cash_flow: Decimal | None = None
    reason: str | None = None  # populated when free_cash_flow is None


class DCFResult(BaseModel):
    company_id: int
    valid: bool
    error: str | None = None

    base_period: PeriodRef | None = None
    base_revenue: Decimal | None = None
    historical_fcf: list[HistoricalFcfPoint] = []

    assumptions: DCFAssumptions | None = None
    projections: list[YearProjection] = []

    terminal_value: Decimal | None = None
    present_value_of_terminal_value: Decimal | None = None
    sum_of_present_value_of_fcf: Decimal | None = None
    enterprise_value: Decimal | None = None

    net_debt: MetricResult = MetricResult()
    equity_value: MetricResult = MetricResult()


class SensitivityCell(BaseModel):
    wacc: Decimal
    terminal_growth: Decimal
    valid: bool
    enterprise_value: Decimal | None = None
    equity_value: Decimal | None = None
    error: str | None = None


class SensitivityResult(BaseModel):
    company_id: int
    cells: list[SensitivityCell]
