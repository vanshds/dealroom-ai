"""Deal Scenario & Sensitivity API endpoints.

Thin by design: shapes HTTP request/response around
app.services.deal_scenario_service, which composes M4.1-M4.3. No business
logic here.
"""

from decimal import Decimal

from pydantic import BaseModel

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.deal_scenario import DealScenarioInputs, DealScenarioResult, ScenarioSensitivityResult
from app.services.deal_scenario_service import build_deal_scenario, build_scenario_sensitivity

router = APIRouter()


@router.post("", response_model=DealScenarioResult)
def create_deal_scenario(payload: DealScenarioInputs, db: Session = Depends(get_db)) -> DealScenarioResult:
    return build_deal_scenario(db, payload)


class ScenarioSensitivityRequest(BaseModel):
    base_inputs: DealScenarioInputs
    offer_prices: list[Decimal]
    synergy_realization_percents: list[Decimal]


@router.post("/sensitivity", response_model=ScenarioSensitivityResult)
def create_scenario_sensitivity(
    payload: ScenarioSensitivityRequest, db: Session = Depends(get_db)
) -> ScenarioSensitivityResult:
    return build_scenario_sensitivity(
        db, payload.base_inputs, payload.offer_prices, payload.synergy_realization_percents
    )
