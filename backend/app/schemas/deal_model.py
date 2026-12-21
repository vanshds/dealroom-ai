"""Schemas for the deterministic M&A Deal Model Foundation (M4.1).

Enterprise value, equity purchase price, and transaction value are kept as
three explicitly distinct fields (requirement 8) - never conflated:

- equity_purchase_price: offer_price_per_share x target_shares_outstanding.
  Always computable - depends only on caller-supplied deal terms.
- implied_enterprise_value: equity_purchase_price + target's net debt. Needs
  target total_debt and cash for the target's latest annual period. Both
  are read from SEC data when reported; when either is missing for that
  exact period this is an unavailable MetricResult whose reason names the
  period and what is missing (never an assumed $0).
- transaction_value: equity_purchase_price + transaction_fees - the total
  amount the buyer must fund, independent of the EV bridge above.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.schemas.financial_analysis import MetricResult

_PERCENT_SUM_TOLERANCE = Decimal("0.0000001")


class TransactionAssumptions(BaseModel):
    offer_price_per_share: Decimal = Field(gt=0)
    target_shares_outstanding: Decimal = Field(gt=0)
    cash_consideration_percent: Decimal = Field(ge=0, le=1)
    stock_consideration_percent: Decimal = Field(ge=0, le=1)
    transaction_fees_percent: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def validate_consideration_sums_to_100_percent(self) -> "TransactionAssumptions":
        total = self.cash_consideration_percent + self.stock_consideration_percent
        if abs(total - Decimal(1)) > _PERCENT_SUM_TOLERANCE:
            raise ValueError(
                f"cash_consideration_percent ({self.cash_consideration_percent}) + "
                f"stock_consideration_percent ({self.stock_consideration_percent}) = {total}, "
                "must sum to 1 (100%)"
            )
        return self


class DealModelResult(BaseModel):
    buyer_company_id: int
    target_company_id: int
    assumptions: TransactionAssumptions

    # --- Purchase price / transaction value ---
    equity_purchase_price: Decimal
    target_net_debt: MetricResult = MetricResult()
    implied_enterprise_value: MetricResult = MetricResult()
    transaction_fees: Decimal
    transaction_value: Decimal

    # --- Consideration mix ---
    cash_consideration_amount: Decimal
    stock_consideration_amount: Decimal
    total_consideration: Decimal  # audit check: must equal equity_purchase_price

    # --- Financing ---
    financing_requirement: Decimal  # cash needed: cash consideration + fees
    buyer_available_cash: MetricResult = MetricResult()
    additional_financing_needed: MetricResult = MetricResult()
