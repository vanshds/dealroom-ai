"""Schemas for evidence-grounded due diligence Q&A (M7.2) and the citation
system (M7.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.deal_document import DocumentType
from app.schemas.document_retrieval import RetrievalResult

GroundingStatus = Literal["grounded", "partially_grounded", "insufficient_evidence", "provider_error"]


class Citation(BaseModel):
    """Every field here is copied verbatim from a real retrieved chunk -
    never generated or guessed by the LLM (see
    due_diligence_service._validate_cited_indices)."""

    document_id: int
    document_title: str
    document_type: str
    chunk_id: int
    page_start: int
    page_end: int
    source_reference: str | None
    relevance_score: float


class LLMQAOutput(BaseModel):
    """The LLM's own raw structured output for one question. Not returned
    to API callers directly - due_diligence_service validates
    `cited_evidence_indices` against the real evidence list and only then
    builds the public `DueDiligenceAnswer`."""

    answer: str
    grounding_assessment: Literal["grounded", "partially_grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class DueDiligenceQuestionRequest(BaseModel):
    company_id: int
    question: str = Field(min_length=1)
    document_type: DocumentType | None = None
    document_id: int | None = None
    top_k: int = Field(default=10, ge=1, le=50)


class DueDiligenceAnswer(BaseModel):
    company_id: int
    question: str
    answer: str | None
    grounding_status: GroundingStatus
    citations: list[Citation]
    evidence: list[RetrievalResult]
    model_name: str | None
    error: str | None = None
