"""Deterministic Pro Forma P&L engine (M4.2).

Combines buyer and target standalone financials (from the existing M2.1
tables, via financial_data_access - the same read path M3.1-M3.4 use) with
explicit, caller-supplied transaction adjustments. No LLM, no synergies
(that's a later milestone), no accretion/dilution math here.

A missing buyer or target concept makes every combined figure that depends
on it explicitly unavailable (MetricResult(None, reason)) rather than
silently treating the missing side as zero - a buyer with no reported
revenue is not the same thing as a buyer with zero revenue, and this
engine does not conflate the two.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.financial_analysis import MetricResult
from app.schemas.pro_forma import ProFormaAssumptions, ProFormaPnLResult, ReconciliationLine
from app.services.financial_data_access import latest_annual_values

REVENUE = "revenue"
OPERATING_INCOME = "operating_income"
NET_INCOME = "net_income"


def _concept(values: dict[str, Decimal], code: str, label: str) -> MetricResult:
    if code not in values:
        return MetricResult(value=None, reason=f"missing concept: {label}")
    return MetricResult(value=values[code])


def _combine(buyer: MetricResult, target: MetricResult, adjustment: Decimal, missing_label: str) -> MetricResult:
    if buyer.value is None or target.value is None:
        missing_side = "buyer" if buyer.value is None else "target"
        return MetricResult(
            value=None, reason=f"cannot combine {missing_label}: {missing_side} figure is unavailable"
        )
    return MetricResult(value=buyer.value + target.value + adjustment)


def _reconcile(label: str, buyer: MetricResult, target: MetricResult, adjustments: Decimal, combined: MetricResult) -> ReconciliationLine:
    is_consistent = None
    if buyer.value is not None and target.value is not None and combined.value is not None:
        is_consistent = (buyer.value + target.value + adjustments) == combined.value
    return ReconciliationLine(
        label=label,
        buyer=buyer.value,
        target=target.value,
        adjustments=adjustments,
        combined=combined.value,
        is_consistent=is_consistent,
    )


def build_pro_forma_pnl(
    db: Session, buyer_company_id: int, target_company_id: int, assumptions: ProFormaAssumptions
) -> ProFormaPnLResult:
    _, buyer_values = latest_annual_values(db, buyer_company_id)
    _, target_values = latest_annual_values(db, target_company_id)

    buyer_revenue = _concept(buyer_values, REVENUE, "buyer revenue")
    buyer_operating_income = _concept(buyer_values, OPERATING_INCOME, "buyer operating income")
    buyer_net_income = _concept(buyer_values, NET_INCOME, "buyer net income")

    target_revenue = _concept(target_values, REVENUE, "target revenue")
    target_operating_income = _concept(target_values, OPERATING_INCOME, "target operating income")
    target_net_income = _concept(target_values, NET_INCOME, "target net income")

    combined_revenue = _combine(buyer_revenue, target_revenue, Decimal(0), "revenue")

    combined_oi_before = _combine(buyer_operating_income, target_operating_income, Decimal(0), "operating income")
    combined_operating_income = (
        MetricResult(value=combined_oi_before.value + assumptions.other_pretax_adjustments)
        if combined_oi_before.value is not None
        else combined_oi_before
    )

    financing_interest_expense = assumptions.new_debt_amount * assumptions.new_debt_interest_rate
    after_tax_interest_expense = financing_interest_expense * (1 - assumptions.tax_rate)

    combined_ni_before = _combine(buyer_net_income, target_net_income, Decimal(0), "net income")
    net_income_adjustment = -after_tax_interest_expense + assumptions.other_net_income_adjustments
    combined_net_income = (
        MetricResult(value=combined_ni_before.value + net_income_adjustment)
        if combined_ni_before.value is not None
        else combined_ni_before
    )

    reconciliation = [
        _reconcile("revenue", buyer_revenue, target_revenue, Decimal(0), combined_revenue),
        _reconcile(
            "operating_income", buyer_operating_income, target_operating_income,
            assumptions.other_pretax_adjustments, combined_operating_income,
        ),
        _reconcile(
            "net_income", buyer_net_income, target_net_income, net_income_adjustment, combined_net_income
        ),
    ]

    return ProFormaPnLResult(
        buyer_company_id=buyer_company_id,
        target_company_id=target_company_id,
        assumptions=assumptions,
        buyer_revenue=buyer_revenue,
        buyer_operating_income=buyer_operating_income,
        buyer_net_income=buyer_net_income,
        target_revenue=target_revenue,
        target_operating_income=target_operating_income,
        target_net_income=target_net_income,
        combined_revenue=combined_revenue,
        combined_operating_income_before_adjustments=combined_oi_before,
        combined_operating_income=combined_operating_income,
        financing_interest_expense=financing_interest_expense,
        after_tax_interest_expense=after_tax_interest_expense,
        combined_net_income_before_adjustments=combined_ni_before,
        combined_net_income=combined_net_income,
        reconciliation=reconciliation,
    )
