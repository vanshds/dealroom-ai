"""Request shape for deal-scoped M7/M8 generation endpoints.

Identical to app.schemas.deal_analyst.DealAnalystRequest (which
DealMemoRequest/ManagementCallRequest/ICMaterialRequest all inherit
unchanged) minus `company_id` - the deal-scoped endpoint derives that from
the Deal row's target_company_id itself, and auto-fills
`transaction_scenario` from the deal's latest saved DealScenario when the
caller doesn't supply one explicitly.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.comparable_companies import PeerFilters
from app.schemas.dcf import DCFAssumptions
from app.schemas.deal_scenario import DealScenarioInputs
from app.schemas.synergy import SynergyItem


class DealScopedGenerationRequest(BaseModel):
    peer_filters: PeerFilters | None = None
    dcf_assumptions: DCFAssumptions | None = None
    transaction_scenario: DealScenarioInputs | None = None
    synergy_items: list[SynergyItem] | None = None
    synergy_projection_years: int = Field(default=5, ge=1, le=20)
    dd_question: str | None = None
    document_type: str | None = None
    document_id: int | None = None
    top_k: int = Field(default=10, ge=1, le=50)
