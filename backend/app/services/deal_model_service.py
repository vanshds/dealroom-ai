"""Deterministic M&A Deal Model Foundation (M4.1).

Pure arithmetic on caller-supplied deal assumptions plus whatever of the
target/buyer's own financial data actually exists in the database. Shares
outstanding, offer price, and consideration mix are inherently deal terms -
not something to look up or invent - so they're required assumptions, not
DB lookups. Net debt (needed for the equity-purchase-price -> enterprise-
value bridge) and cash (needed for the financing requirement) ARE looked up
from the database when available, and reported as an explicit unavailable
MetricResult when not - never fabricated, matching every other engine in
this project (M3.1-M3.4).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.deal_model import DealModelResult, TransactionAssumptions
from app.schemas.financial_analysis import MetricResult
from app.services.financial_data_access import explain_missing_net_debt_inputs, latest_annual_values

TOTAL_DEBT = "total_debt"
CASH_AND_EQUIVALENTS = "cash_and_equivalents"

def _net_debt(db: Session, company_id: int, period, values: dict[str, Decimal]) -> MetricResult:
    if period is None:
        return MetricResult(
            value=None,
            reason="The target has no annual financial period on file, so its net debt (and the implied enterprise value) cannot be computed.",
        )
    reason = explain_missing_net_debt_inputs(db, company_id, period, values)
    if reason is not None:
        return MetricResult(value=None, reason=f"Target net debt: {reason}")
    return MetricResult(value=values[TOTAL_DEBT] - values[CASH_AND_EQUIVALENTS])


def build_deal_model(
    db: Session, buyer_company_id: int, target_company_id: int, assumptions: TransactionAssumptions
) -> DealModelResult:
    target_period, target_values = latest_annual_values(db, target_company_id)
    _, buyer_values = latest_annual_values(db, buyer_company_id)

    equity_purchase_price = assumptions.offer_price_per_share * assumptions.target_shares_outstanding

    target_net_debt = _net_debt(db, target_company_id, target_period, target_values)
    if target_net_debt.value is None:
        implied_enterprise_value = MetricResult(value=None, reason=target_net_debt.reason)
    else:
        implied_enterprise_value = MetricResult(value=equity_purchase_price + target_net_debt.value)

    transaction_fees = equity_purchase_price * assumptions.transaction_fees_percent
    transaction_value = equity_purchase_price + transaction_fees

    cash_consideration_amount = equity_purchase_price * assumptions.cash_consideration_percent
    stock_consideration_amount = equity_purchase_price * assumptions.stock_consideration_percent
    total_consideration = cash_consideration_amount + stock_consideration_amount

    financing_requirement = cash_consideration_amount + transaction_fees

    if CASH_AND_EQUIVALENTS not in buyer_values:
        buyer_available_cash = MetricResult(
            value=None, reason="buyer's cash_and_equivalents is not available in the current financial data"
        )
        additional_financing_needed = MetricResult(
            value=None, reason="cannot net financing requirement against buyer's cash - buyer cash unavailable"
        )
    else:
        buyer_cash = buyer_values[CASH_AND_EQUIVALENTS]
        buyer_available_cash = MetricResult(value=buyer_cash)
        shortfall = financing_requirement - buyer_cash
        additional_financing_needed = MetricResult(value=shortfall if shortfall > 0 else Decimal(0))

    return DealModelResult(
        buyer_company_id=buyer_company_id,
        target_company_id=target_company_id,
        assumptions=assumptions,
        equity_purchase_price=equity_purchase_price,
        target_net_debt=target_net_debt,
        implied_enterprise_value=implied_enterprise_value,
        transaction_fees=transaction_fees,
        transaction_value=transaction_value,
        cash_consideration_amount=cash_consideration_amount,
        stock_consideration_amount=stock_consideration_amount,
        total_consideration=total_consideration,
        financing_requirement=financing_requirement,
        buyer_available_cash=buyer_available_cash,
        additional_financing_needed=additional_financing_needed,
    )
