"""Schemas for the Deal Scenario & Sensitivity Engine (M4.4).

Composes M4.1 (DealModelResult), M4.2 (ProFormaPnLResult), and M4.3
(AccretionDilutionResult) - none of those schemas or services are modified
here. Synergies are not a concept M4.2 knows about natively; they're
folded in through M4.2's own existing `other_net_income_adjustments` slot
(tax-effected here, in this module, before being passed down) rather than
adding a synergy-specific field to ProFormaAssumptions.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.schemas.accretion_dilution import AccretionDilutionResult
from app.schemas.deal_model import DealModelResult
from app.schemas.financial_analysis import MetricResult
from app.schemas.pro_forma import ProFormaPnLResult

_PERCENT_SUM_TOLERANCE = Decimal("0.0000001")


class DealScenarioInputs(BaseModel):
    buyer_company_id: int
    target_company_id: int

    # Deal terms (feed M4.1) - shares outstanding/acquirer share price are
    # never in the database (same reasoning as M4.1/M4.3) and must be
    # supplied explicitly.
    offer_price_per_share: Decimal = Field(gt=0)
    target_shares_outstanding: Decimal = Field(gt=0)
    buyer_shares_outstanding: Decimal = Field(gt=0)
    acquirer_share_price: Decimal | None = Field(default=None, gt=0)
    cash_consideration_percent: Decimal = Field(ge=0, le=1)
    stock_consideration_percent: Decimal = Field(ge=0, le=1)
    transaction_fees_percent: Decimal = Field(default=Decimal(0), ge=0)

    # Financing (feeds M4.2)
    financing_amount: Decimal = Field(default=Decimal(0), ge=0)
    interest_rate: Decimal = Field(default=Decimal(0), ge=0)
    tax_rate: Decimal = Field(default=Decimal(0), ge=0, le=1)

    # Synergies (feed M4.2 via other_net_income_adjustments, tax-effected here)
    synergy_amount: Decimal = Field(default=Decimal(0), ge=0)
    synergy_realization_percent: Decimal = Field(default=Decimal(1), ge=0, le=1)

    @model_validator(mode="after")
    def validate_consideration_sums_to_100_percent(self) -> "DealScenarioInputs":
        total = self.cash_consideration_percent + self.stock_consideration_percent
        if abs(total - Decimal(1)) > _PERCENT_SUM_TOLERANCE:
            raise ValueError(
                f"cash_consideration_percent + stock_consideration_percent = {total}, must sum to 1 (100%)"
            )
        return self


class DealScenarioResult(BaseModel):
    inputs: DealScenarioInputs

    deal: DealModelResult
    pro_forma: ProFormaPnLResult
    accretion_dilution: AccretionDilutionResult

    realized_synergies_after_tax: Decimal

    # Convenience top-level pointers - the exact figures requested per
    # scenario - all restating values already present above, never
    # recomputed differently.
    transaction_value: Decimal
    financing_interest_expense_after_tax: Decimal
    pro_forma_net_income: MetricResult
    pro_forma_eps: MetricResult
    eps_accretion_dilution_percent: MetricResult


class ScenarioSensitivityCell(BaseModel):
    offer_price_per_share: Decimal
    synergy_realization_percent: Decimal
    valid: bool
    pro_forma_eps: Decimal | None = None
    eps_accretion_dilution_percent: Decimal | None = None
    error: str | None = None


class ScenarioSensitivityResult(BaseModel):
    cells: list[ScenarioSensitivityCell]
