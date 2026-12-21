"""Schemas for the deterministic EPS Accretion/Dilution engine (M4.3).

Built directly on top of an already-computed M4.1 DealModelResult (for the
cash/stock consideration split) and M4.2 ProFormaPnLResult (for combined
net income, which already reflects M4.2's financing-interest adjustment) -
this module does not re-derive either, it composes them. Shares outstanding
and the acquirer's own share price are never available in the database
(same limitation as target_shares_outstanding in M4.1) and are required,
explicit caller inputs - never looked up or invented.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.financial_analysis import MetricResult


class AccretionDilutionAssumptions(BaseModel):
    buyer_shares_outstanding: Decimal = Field(gt=0)
    # Only needed when the deal has a stock consideration component - kept
    # optional so a cash-only deal never has to supply an unused value.
    acquirer_share_price: Decimal | None = Field(default=None, gt=0)


class ReconciliationStep(BaseModel):
    label: str
    value: Decimal | None = None
    reason: str | None = None


class AccretionDilutionResult(BaseModel):
    buyer_net_income: MetricResult = MetricResult()
    buyer_shares_outstanding: Decimal
    buyer_eps: MetricResult = MetricResult()

    combined_net_income: MetricResult = MetricResult()
    new_shares_issued: MetricResult = MetricResult()
    pro_forma_shares_outstanding: MetricResult = MetricResult()
    pro_forma_eps: MetricResult = MetricResult()

    eps_accretion_dilution_amount: MetricResult = MetricResult()
    eps_accretion_dilution_percent: MetricResult = MetricResult()

    reconciliation: list[ReconciliationStep]
