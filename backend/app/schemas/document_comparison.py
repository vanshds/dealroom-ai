"""Schemas for document comparison (M7.7)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.due_diligence import Citation, GroundingStatus


class LLMChangeItem(BaseModel):
    description: str
    cited_evidence_indices: list[int] = Field(default_factory=list)


class LLMComparisonOutput(BaseModel):
    newly_mentioned_topics: list[LLMChangeItem] = Field(default_factory=list)
    removed_topics: list[LLMChangeItem] = Field(default_factory=list)
    changed_statements: list[LLMChangeItem] = Field(default_factory=list)
    changed_risks: list[LLMChangeItem] = Field(default_factory=list)
    changed_guidance: list[LLMChangeItem] = Field(default_factory=list)
    changed_strategic_priorities: list[LLMChangeItem] = Field(default_factory=list)
    grounding_assessment: Literal["grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class ChangeItem(BaseModel):
    description: str
    citations: list[Citation]  # may include citations from document A, document B, or both


class DocumentComparisonRequest(BaseModel):
    company_id: int
    document_id_a: int
    document_id_b: int


class DocumentComparisonResult(BaseModel):
    company_id: int
    document_id_a: int
    document_id_b: int
    newly_mentioned_topics: list[ChangeItem]
    removed_topics: list[ChangeItem]
    changed_statements: list[ChangeItem]
    changed_risks: list[ChangeItem]
    changed_guidance: list[ChangeItem]
    changed_strategic_priorities: list[ChangeItem]
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None
