"""Schemas for Management Call Prep (M8.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.due_diligence import Citation, GroundingStatus

ManagementQuestionCategory = Literal["financial", "commercial", "operational", "legal", "strategic", "transaction"]
QuestionPriority = Literal["high", "medium", "low"]


class LLMManagementQuestion(BaseModel):
    question: str
    rationale: str
    category: ManagementQuestionCategory
    priority: QuestionPriority
    cited_evidence_indices: list[int] = Field(default_factory=list)


class LLMManagementCallOutput(BaseModel):
    questions: list[LLMManagementQuestion] = Field(default_factory=list)
    grounding_assessment: Literal["grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class ManagementQuestion(BaseModel):
    question: str
    rationale: str
    category: ManagementQuestionCategory
    priority: QuestionPriority
    evidence: list[Citation]


class ManagementCallRequest(DealAnalystRequest):
    pass


class ManagementCallResult(BaseModel):
    company_id: int
    questions: list[ManagementQuestion]
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None
