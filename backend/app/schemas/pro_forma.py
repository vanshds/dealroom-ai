"""Schemas for the deterministic Pro Forma P&L engine (M4.2).

Transaction assumptions (new debt, interest rate, tax rate, explicit
one-time adjustments) are kept in ProFormaAssumptions, entirely separate
from the buyer/target accounting data pulled from the database - per the
explicit requirement to keep transaction assumptions separate from
accounting data. Nothing here is fabricated: a missing buyer/target
concept produces a MetricResult(None, reason), and any combined figure
that depends on it is unavailable too, never approximated.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.financial_analysis import MetricResult


class ProFormaAssumptions(BaseModel):
    """All financing/adjustment inputs are explicit and default to zero -
    "no adjustment" rather than an invented value."""

    new_debt_amount: Decimal = Decimal(0)
    new_debt_interest_rate: Decimal = Field(default=Decimal(0), ge=0)
    tax_rate: Decimal = Field(default=Decimal(0), ge=0, le=1)
    other_pretax_adjustments: Decimal = Decimal(0)  # applied at the operating-income level
    other_net_income_adjustments: Decimal = Decimal(0)  # applied at the net-income level


class ReconciliationLine(BaseModel):
    label: str
    buyer: Decimal | None = None
    target: Decimal | None = None
    adjustments: Decimal = Decimal(0)
    combined: Decimal | None = None
    is_consistent: bool | None = None  # None when any input is unavailable


class ProFormaPnLResult(BaseModel):
    buyer_company_id: int
    target_company_id: int
    assumptions: ProFormaAssumptions

    buyer_revenue: MetricResult = MetricResult()
    buyer_operating_income: MetricResult = MetricResult()
    buyer_net_income: MetricResult = MetricResult()

    target_revenue: MetricResult = MetricResult()
    target_operating_income: MetricResult = MetricResult()
    target_net_income: MetricResult = MetricResult()

    combined_revenue: MetricResult = MetricResult()

    combined_operating_income_before_adjustments: MetricResult = MetricResult()
    combined_operating_income: MetricResult = MetricResult()

    financing_interest_expense: Decimal
    after_tax_interest_expense: Decimal

    combined_net_income_before_adjustments: MetricResult = MetricResult()
    combined_net_income: MetricResult = MetricResult()

    reconciliation: list[ReconciliationLine]
