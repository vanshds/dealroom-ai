"""Schemas for Deal Memory / institutional intelligence."""

from __future__ import annotations

import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai_state import AIState


class UserAssumption(BaseModel):
    """An assumption the user explicitly records for institutional memory
    (e.g. category 'procurement_synergy', value 0.15, basis 'addressable spend').
    Memory never invents these."""

    category: str = Field(min_length=1, max_length=60)
    value: Decimal
    unit: str = Field(default="ratio", max_length=20)  # ratio | usd | count
    basis: str | None = Field(default=None, max_length=200)


class MemoryCaptureRequest(BaseModel):
    share_across_deals: bool = False
    assumptions: list[UserAssumption] = Field(default_factory=list)


class MemoryEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    kind: str
    category: str | None
    title: str
    text: str
    attributes: dict
    shareable: bool
    created_at: datetime.datetime


class MemoryCaptureResult(BaseModel):
    deal_id: int
    entries_written: int
    by_kind: dict[str, int]
    shareable: bool
    profile: dict
    semantic_indexing: str


class OutcomeCreate(BaseModel):
    category: str = Field(min_length=1, max_length=60)
    metric: str = Field(min_length=1, max_length=100)
    projected: Decimal
    actual: Decimal
    unit: str = Field(default="usd", max_length=20)
    cause: str | None = Field(default=None, max_length=1000)
    shareable: bool = False


class OutcomeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    category: str
    metric: str
    projected: Decimal
    actual: Decimal
    variance: Decimal
    variance_percent: Decimal | None
    unit: str
    cause: str | None
    shareable: bool
    recorded_at: datetime.datetime


class SimilarDeal(BaseModel):
    deal_id: int
    deal_name: str
    similarity: float
    structured_score: float
    semantic_score: float | None
    matched_on: list[str]
    profile: dict
    outcomes: list[OutcomeRead] = Field(default_factory=list)


class HistoricalPattern(BaseModel):
    category: str
    unit: str
    current_value: str | None
    historical_min: str | None
    historical_max: str | None
    sample_size: int
    statement: str
    caveat: str


class SimilarDealsResponse(BaseModel):
    state: AIState
    message: str | None = None
    current_profile: dict = Field(default_factory=dict)
    similar_deals: list[SimilarDeal] = Field(default_factory=list)
    patterns: list[HistoricalPattern] = Field(default_factory=list)
    lessons: list[str] = Field(default_factory=list)
    semantic_retrieval: str = ""
    deals_in_memory: int = 0
