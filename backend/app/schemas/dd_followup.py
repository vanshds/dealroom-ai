"""Schemas for follow-up diligence question generation (M7.10)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.schemas.due_diligence import Citation


class LLMFollowUpOutput(BaseModel):
    question: str
    grounding_assessment: Literal["grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = []


class FollowUpQuestion(BaseModel):
    question: str
    source_finding: str
    category: str
    citations: list[Citation]


class FollowUpRequest(BaseModel):
    company_id: int
    document_type: str | None = None


class FollowUpResponse(BaseModel):
    company_id: int
    questions: list[FollowUpQuestion]
