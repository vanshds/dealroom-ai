"""Deal Scenario & Sensitivity Engine (M4.4).

Pure orchestration: builds a DealModelResult (M4.1), a ProFormaPnLResult
(M4.2), and an AccretionDilutionResult (M4.3) for one scenario, and can
sweep a grid of scenarios varying offer price and synergy realization.
None of the M4.1-M4.3 services or schemas are modified - this module only
composes them, translating scenario inputs into each one's own assumptions
schema.

Synergies: M4.2's ProFormaAssumptions has no synergy-specific field, so
this module tax-effects the realized synergy amount itself
(synergy_amount x synergy_realization_percent x (1 - tax_rate)) and passes
it through M4.2's existing other_net_income_adjustments slot. This keeps
M4.2 unmodified while still flowing synergies through to combined net
income (and, downstream via M4.3, into pro forma EPS).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.accretion_dilution import AccretionDilutionAssumptions
from app.schemas.deal_model import TransactionAssumptions
from app.schemas.deal_scenario import (
    DealScenarioInputs,
    DealScenarioResult,
    ScenarioSensitivityCell,
    ScenarioSensitivityResult,
)
from app.schemas.pro_forma import ProFormaAssumptions
from app.services.accretion_dilution_service import build_accretion_dilution
from app.services.deal_model_service import build_deal_model
from app.services.pro_forma_service import build_pro_forma_pnl


def build_deal_scenario(db: Session, inputs: DealScenarioInputs) -> DealScenarioResult:
    transaction_assumptions = TransactionAssumptions(
        offer_price_per_share=inputs.offer_price_per_share,
        target_shares_outstanding=inputs.target_shares_outstanding,
        cash_consideration_percent=inputs.cash_consideration_percent,
        stock_consideration_percent=inputs.stock_consideration_percent,
        transaction_fees_percent=inputs.transaction_fees_percent,
    )
    deal = build_deal_model(db, inputs.buyer_company_id, inputs.target_company_id, transaction_assumptions)

    realized_synergies_after_tax = (
        inputs.synergy_amount * inputs.synergy_realization_percent * (1 - inputs.tax_rate)
    )

    pro_forma_assumptions = ProFormaAssumptions(
        new_debt_amount=inputs.financing_amount,
        new_debt_interest_rate=inputs.interest_rate,
        tax_rate=inputs.tax_rate,
        other_net_income_adjustments=realized_synergies_after_tax,
    )
    pro_forma = build_pro_forma_pnl(db, inputs.buyer_company_id, inputs.target_company_id, pro_forma_assumptions)

    accretion_dilution_assumptions = AccretionDilutionAssumptions(
        buyer_shares_outstanding=inputs.buyer_shares_outstanding,
        acquirer_share_price=inputs.acquirer_share_price,
    )
    accretion_dilution = build_accretion_dilution(deal, pro_forma, accretion_dilution_assumptions)

    return DealScenarioResult(
        inputs=inputs,
        deal=deal,
        pro_forma=pro_forma,
        accretion_dilution=accretion_dilution,
        realized_synergies_after_tax=realized_synergies_after_tax,
        transaction_value=deal.transaction_value,
        financing_interest_expense_after_tax=pro_forma.after_tax_interest_expense,
        pro_forma_net_income=pro_forma.combined_net_income,
        pro_forma_eps=accretion_dilution.pro_forma_eps,
        eps_accretion_dilution_percent=accretion_dilution.eps_accretion_dilution_percent,
    )


def build_scenario_sensitivity(
    db: Session,
    base_inputs: DealScenarioInputs,
    offer_prices: list[Decimal],
    synergy_realization_percents: list[Decimal],
) -> ScenarioSensitivityResult:
    """Runs one scenario per (offer_price, synergy_realization_percent)
    combination. An individual combination that fails assumption
    validation produces one invalid cell, not a failed entire grid -
    matching M3.3's sensitivity-grid behavior."""
    cells: list[ScenarioSensitivityCell] = []
    for price in offer_prices:
        for synergy_pct in synergy_realization_percents:
            try:
                scenario_inputs = base_inputs.model_copy(
                    update={"offer_price_per_share": price, "synergy_realization_percent": synergy_pct}
                )
            except ValueError as exc:
                cells.append(
                    ScenarioSensitivityCell(
                        offer_price_per_share=price, synergy_realization_percent=synergy_pct,
                        valid=False, error=str(exc),
                    )
                )
                continue

            try:
                result = build_deal_scenario(db, scenario_inputs)
            except ValueError as exc:
                cells.append(
                    ScenarioSensitivityCell(
                        offer_price_per_share=price, synergy_realization_percent=synergy_pct,
                        valid=False, error=str(exc),
                    )
                )
                continue

            cells.append(
                ScenarioSensitivityCell(
                    offer_price_per_share=price,
                    synergy_realization_percent=synergy_pct,
                    valid=True,
                    pro_forma_eps=result.pro_forma_eps.value,
                    eps_accretion_dilution_percent=result.eps_accretion_dilution_percent.value,
                )
            )
    return ScenarioSensitivityResult(cells=cells)
