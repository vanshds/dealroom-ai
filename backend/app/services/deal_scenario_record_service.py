"""Persistence for named deal scenarios.

This module never recomputes anything itself - it calls
app.services.deal_scenario_service.build_deal_scenario (M4.4, unmodified)
and stores its input/output. All three named scenarios a deal typically
wants (Base Case, Upside, Downside) are just rows with different `name`
values; nothing about the schema privileges those three names over an
arbitrary custom one.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_scenario import DealScenario
from app.schemas.deal_scenario import DealScenarioInputs
from app.services import market_data_service
from app.services.deal_scenario_service import build_deal_scenario


def _get_deal_or_404(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def _resolve_missing_inputs(db: Session, inputs: DealScenarioInputs) -> tuple[DealScenarioInputs, dict]:
    """Fills in scenario inputs DealRoom already has data for, instead of
    forcing the user to retype something the database already knows (Phase
    B, "automatic buyer/target data resolution"). Only ever fills a field
    the caller left unset (None) - an explicit user-provided value always
    wins and is never touched here.

    Returns a *separate* copy with the resolved value(s) filled in (for
    `build_deal_scenario` to consume) plus a provenance record including the
    resolved value itself. The caller must persist the ORIGINAL `inputs`
    unchanged, not this copy - otherwise a resolved value would look
    identical to a user-typed one on the next read, and re-running this
    resolver on a later recalculation (when market data may have moved)
    would never fire again because the field would no longer look blank.
    """
    resolved: dict = {}
    updates: dict = {}

    if inputs.acquirer_share_price is None:
        snapshot = market_data_service.get_latest_market_snapshot(db, inputs.buyer_company_id)
        if snapshot is not None and snapshot.share_price is not None:
            updates["acquirer_share_price"] = snapshot.share_price
            resolved["acquirer_share_price"] = {
                "value": str(snapshot.share_price),
                "source": snapshot.source_provider,
                "as_of_date": snapshot.as_of_date.isoformat() if snapshot.as_of_date else None,
            }

    resolved_inputs = inputs.model_copy(update=updates) if updates else inputs
    return resolved_inputs, resolved


def create_scenario(db: Session, deal_id: int, *, name: str, inputs: DealScenarioInputs) -> DealScenario:
    _get_deal_or_404(db, deal_id)
    resolved_inputs, resolved_fields = _resolve_missing_inputs(db, inputs)
    result = build_deal_scenario(db, resolved_inputs)

    scenario = DealScenario(
        deal_id=deal_id,
        name=name,
        inputs=inputs.model_dump(mode="json"),
        results=result.model_dump(mode="json"),
        resolved_fields=resolved_fields,
    )
    db.add(scenario)
    db.commit()
    db.refresh(scenario)
    return scenario


def list_scenarios(db: Session, deal_id: int) -> list[DealScenario]:
    _get_deal_or_404(db, deal_id)
    stmt = select(DealScenario).where(DealScenario.deal_id == deal_id).order_by(DealScenario.created_at.asc())
    return list(db.scalars(stmt).all())


def get_scenario(db: Session, deal_id: int, scenario_id: int) -> DealScenario:
    scenario = db.get(DealScenario, scenario_id)
    if scenario is None or scenario.deal_id != deal_id:
        raise NotFoundError(f"Scenario {scenario_id} not found for deal {deal_id}.")
    return scenario


def recalculate_scenario(
    db: Session, deal_id: int, scenario_id: int, *, name: str | None = None, inputs: DealScenarioInputs | None = None
) -> DealScenario:
    scenario = get_scenario(db, deal_id, scenario_id)

    effective_inputs = inputs if inputs is not None else DealScenarioInputs.model_validate(scenario.inputs)
    resolved_inputs, resolved_fields = _resolve_missing_inputs(db, effective_inputs)
    result = build_deal_scenario(db, resolved_inputs)

    if name is not None:
        scenario.name = name
    if inputs is not None:
        scenario.inputs = inputs.model_dump(mode="json")
    scenario.resolved_fields = resolved_fields
    scenario.results = result.model_dump(mode="json")

    db.commit()
    db.refresh(scenario)
    return scenario


def delete_scenario(db: Session, deal_id: int, scenario_id: int) -> None:
    scenario = get_scenario(db, deal_id, scenario_id)
    db.delete(scenario)
    db.commit()
