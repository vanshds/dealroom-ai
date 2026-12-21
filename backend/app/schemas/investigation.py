"""Schemas for the Autonomous DD Investigator."""

from __future__ import annotations

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai_state import AIState

INVESTIGATION_CATEGORIES: tuple[str, ...] = (
    "financial", "commercial", "customer", "supplier", "operational", "regulatory", "legal", "tax",
    "technology", "cyber", "hr", "management", "synergy", "valuation", "transaction_structure",
)

MAX_ITERATIONS_CAP = 5


class InvestigationConfig(BaseModel):
    categories: list[str] | None = None  # None = all
    max_iterations: int = Field(default=2, ge=1, le=MAX_ITERATIONS_CAP)
    max_hypotheses_per_iteration: int = Field(default=15, ge=1, le=40)
    max_llm_calls: int = Field(default=20, ge=0, le=100)
    top_k: int = Field(default=6, ge=1, le=15)
    use_llm: bool = True


class LLMHypothesisEvaluation(BaseModel):
    """The model's assessment of ONE hypothesis against numbered evidence."""

    assessment: Literal["supported", "partially_supported", "not_supported", "insufficient_evidence"]
    title: str = ""
    description: str = ""
    suggested_severity: Literal["critical", "high", "medium", "low", "info"] = "medium"
    affected_metric: str | None = None
    supporting_evidence_indices: list[int] = Field(default_factory=list)
    contradicting_evidence_indices: list[int] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)


class LLMExtraHypothesis(BaseModel):
    category: str
    title: str
    query: str


class LLMPlanAdditions(BaseModel):
    hypotheses: list[LLMExtraHypothesis] = Field(default_factory=list)


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    investigation_id: int
    deal_id: int
    category: str
    title: str
    description: str
    severity: str
    evidence_strength: str
    financial_exposure: dict | None
    affected_metric: str | None
    supporting_citations: list[dict]
    contradictory_citations: list[dict]
    missing_information: list[str]
    follow_up_questions: list[str]
    status: str
    origin: str
    created_at: datetime.datetime


class StepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    investigation_id: int
    iteration: int
    phase: str
    category: str | None
    description: str
    state: str
    detail: dict
    created_at: datetime.datetime


class InvestigationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    state: AIState
    max_iterations: int
    iterations_run: int
    config: dict
    summary: dict
    error: str | None
    model_name: str | None
    started_at: datetime.datetime | None
    completed_at: datetime.datetime | None
    created_at: datetime.datetime


class InvestigationDetail(InvestigationRead):
    steps: list[StepRead] = Field(default_factory=list)
    findings: list[FindingRead] = Field(default_factory=list)


class FindingStatusUpdate(BaseModel):
    status: Literal["open", "confirmed", "dismissed", "unverified"]
