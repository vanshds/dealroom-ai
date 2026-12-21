"""Schemas for the Deal Truth Engine."""

from __future__ import annotations

import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai_state import AIState


class ClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    source_type: str
    source_id: int | None
    source_label: str
    entity: str | None
    metric: str
    value: Decimal | None
    unit: str
    period: str | None
    claim_kind: str
    qualifier: str | None
    text: str
    citation: dict | None
    confidence: float
    status: str
    in_deal_truth: bool


class ContradictionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    metric: str
    period: str | None
    kind: str
    severity: str
    claim_ids: list[int]
    comparison: list[dict]
    implication: str | None
    follow_up_question: str | None
    status: str


class DealTruthDashboard(BaseModel):
    state: AIState
    message: str | None = None
    total_claims: int = 0
    verified_claims: int = 0
    conflicting_claims: int = 0
    unsupported_claims: int = 0
    stale_claims: int = 0
    high_impact_inconsistencies: int = 0
    claims_by_source: dict[str, int] = Field(default_factory=dict)
    contradictions: list[ContradictionRead] = Field(default_factory=list)
    last_run_at: datetime.datetime | None = None
    # Set by a run: tables read and any table rows deliberately not interpreted (with the reason).
    extraction_notes: list[str] = Field(default_factory=list)


class DealTruthRunRequest(BaseModel):
    use_llm: bool = False
    max_llm_chunks: int = Field(default=10, ge=0, le=50)


class LLMClaimSuggestions(BaseModel):
    quotes: list[str] = Field(default_factory=list)
