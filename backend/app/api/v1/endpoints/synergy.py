"""Synergy Simulator API endpoint.

Thin by design: this only shapes the HTTP request/response around
app.services.synergy_service, which does all the calculation. No database
access - synergies are pure caller-supplied assumptions (see M5).
"""

from pydantic import BaseModel, Field

from fastapi import APIRouter

from app.schemas.synergy import SynergyItem, SynergySimulationResult
from app.services.synergy_service import simulate_synergies

router = APIRouter()


class SynergySimulationRequest(BaseModel):
    items: list[SynergyItem]
    projection_years: int = Field(ge=1, le=20)


@router.post("/simulate", response_model=SynergySimulationResult)
def simulate(payload: SynergySimulationRequest) -> SynergySimulationResult:
    return simulate_synergies(payload.items, payload.projection_years)
