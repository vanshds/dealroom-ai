"""Deterministic EPS Accretion/Dilution engine (M4.3).

Composes an M4.1 DealModelResult and an M4.2 ProFormaPnLResult - does not
recompute either. combined_net_income here is pro_forma.combined_net_income,
which already reflects M4.2's financing-interest adjustment, satisfying
requirement 6 without duplicating that logic.
"""

from __future__ import annotations

from decimal import Decimal

from app.schemas.accretion_dilution import AccretionDilutionAssumptions, AccretionDilutionResult, ReconciliationStep
from app.schemas.deal_model import DealModelResult
from app.schemas.financial_analysis import MetricResult
from app.schemas.pro_forma import ProFormaPnLResult


def build_accretion_dilution(
    deal: DealModelResult, pro_forma: ProFormaPnLResult, assumptions: AccretionDilutionAssumptions
) -> AccretionDilutionResult:
    buyer_net_income = pro_forma.buyer_net_income

    if buyer_net_income.value is None:
        buyer_eps = MetricResult(value=None, reason=buyer_net_income.reason)
    else:
        buyer_eps = MetricResult(value=buyer_net_income.value / assumptions.buyer_shares_outstanding)

    combined_net_income = pro_forma.combined_net_income

    stock_consideration = deal.stock_consideration_amount
    if stock_consideration == 0:
        new_shares_issued = MetricResult(value=Decimal(0))
    elif assumptions.acquirer_share_price is None:
        new_shares_issued = MetricResult(
            value=None,
            reason="acquirer_share_price was not provided, and this deal has a non-zero stock consideration",
        )
    else:
        new_shares_issued = MetricResult(value=stock_consideration / assumptions.acquirer_share_price)

    if new_shares_issued.value is None:
        pro_forma_shares_outstanding = MetricResult(value=None, reason=new_shares_issued.reason)
    else:
        pro_forma_shares_outstanding = MetricResult(
            value=assumptions.buyer_shares_outstanding + new_shares_issued.value
        )

    if combined_net_income.value is None:
        pro_forma_eps = MetricResult(value=None, reason=combined_net_income.reason)
    elif pro_forma_shares_outstanding.value is None:
        pro_forma_eps = MetricResult(value=None, reason=pro_forma_shares_outstanding.reason)
    else:
        pro_forma_eps = MetricResult(value=combined_net_income.value / pro_forma_shares_outstanding.value)

    if buyer_eps.value is None:
        eps_amount = MetricResult(value=None, reason=f"buyer EPS unavailable: {buyer_eps.reason}")
        eps_percent = MetricResult(value=None, reason=f"buyer EPS unavailable: {buyer_eps.reason}")
    elif pro_forma_eps.value is None:
        eps_amount = MetricResult(value=None, reason=f"pro forma EPS unavailable: {pro_forma_eps.reason}")
        eps_percent = MetricResult(value=None, reason=f"pro forma EPS unavailable: {pro_forma_eps.reason}")
    else:
        amount = pro_forma_eps.value - buyer_eps.value
        eps_amount = MetricResult(value=amount)
        if buyer_eps.value == 0:
            eps_percent = MetricResult(value=None, reason="buyer EPS is zero - percentage change is undefined")
        else:
            eps_percent = MetricResult(value=amount / abs(buyer_eps.value))

    reconciliation = [
        ReconciliationStep(label="buyer_net_income", value=buyer_net_income.value, reason=buyer_net_income.reason),
        ReconciliationStep(label="buyer_shares_outstanding", value=assumptions.buyer_shares_outstanding),
        ReconciliationStep(label="buyer_eps", value=buyer_eps.value, reason=buyer_eps.reason),
        ReconciliationStep(
            label="combined_net_income_pro_forma", value=combined_net_income.value, reason=combined_net_income.reason
        ),
        ReconciliationStep(label="new_shares_issued", value=new_shares_issued.value, reason=new_shares_issued.reason),
        ReconciliationStep(
            label="pro_forma_shares_outstanding",
            value=pro_forma_shares_outstanding.value,
            reason=pro_forma_shares_outstanding.reason,
        ),
        ReconciliationStep(label="pro_forma_eps", value=pro_forma_eps.value, reason=pro_forma_eps.reason),
        ReconciliationStep(
            label="eps_accretion_dilution_amount", value=eps_amount.value, reason=eps_amount.reason
        ),
        ReconciliationStep(
            label="eps_accretion_dilution_percent", value=eps_percent.value, reason=eps_percent.reason
        ),
    ]

    return AccretionDilutionResult(
        buyer_net_income=buyer_net_income,
        buyer_shares_outstanding=assumptions.buyer_shares_outstanding,
        buyer_eps=buyer_eps,
        combined_net_income=combined_net_income,
        new_shares_issued=new_shares_issued,
        pro_forma_shares_outstanding=pro_forma_shares_outstanding,
        pro_forma_eps=pro_forma_eps,
        eps_accretion_dilution_amount=eps_amount,
        eps_accretion_dilution_percent=eps_percent,
        reconciliation=reconciliation,
    )
