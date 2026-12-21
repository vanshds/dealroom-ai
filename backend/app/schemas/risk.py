"""Schemas for document-supported risk extraction (M7.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.document_retrieval import RetrievalResult
from app.schemas.due_diligence import Citation, GroundingStatus

# Severity is either one of these two transparent fallback labels, or the
# exact characterization word found verbatim in the source evidence (see
# risk_extraction_service._resolve_severity) - never a rating the LLM
# invented from its own judgment.
FALLBACK_SEVERITIES = ("identified", "not_assessed")


class LLMExtractedRisk(BaseModel):
    title: str
    category: str
    description: str
    source_characterization: str = ""  # exact severity word from evidence, or empty
    cited_evidence_indices: list[int] = Field(default_factory=list)


class LLMRiskExtractionOutput(BaseModel):
    risks: list[LLMExtractedRisk] = Field(default_factory=list)
    grounding_assessment: Literal["grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class Risk(BaseModel):
    title: str
    category: str
    description: str
    severity: str  # a FALLBACK_SEVERITIES value, or a verbatim source characterization word
    evidence: list[RetrievalResult]
    citations: list[Citation]


class RiskExtractionResult(BaseModel):
    risks: list[Risk]
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None


class RiskExtractionRequest(BaseModel):
    company_id: int
    document_type: str | None = None
    document_id: int | None = None
    top_k: int = Field(default=20, ge=1, le=50)
