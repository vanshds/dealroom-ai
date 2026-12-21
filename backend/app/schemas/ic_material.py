"""Schemas for structured IC (Investment Committee) materials (M8.5).

Structured data only - no PowerPoint/deck generation yet (explicitly out
of scope per the milestone)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.dd_followup import FollowUpQuestion
from app.schemas.dd_summary import InformationGap
from app.schemas.deal_analyst import DealAnalystRequest, DealIntelligence, IntelligenceFindingRef
from app.schemas.due_diligence import Citation, GroundingStatus
from app.schemas.risk import Risk


class LLMICMaterialOutput(BaseModel):
    transaction_summary: str
    strategic_rationale: str
    financial_profile: str
    valuation: str
    transaction_economics: str
    synergy_case: str
    accretion_dilution: str
    dd_findings: str
    grounding_assessment: Literal["grounded", "partially_grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class ICMaterialRequest(DealAnalystRequest):
    pass


class ICMaterialResult(BaseModel):
    company_id: int
    transaction_summary: str
    strategic_rationale: str
    financial_profile: str
    valuation: str
    transaction_economics: str
    synergy_case: str
    accretion_dilution: str
    dd_findings: str
    key_risks: list[Risk]
    information_gaps: list[InformationGap]
    diligence_questions: list[FollowUpQuestion]
    assumptions: list[str]
    citations: list[Citation]
    intelligence: DealIntelligence
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None
    intelligence_findings: list[IntelligenceFindingRef] = Field(default_factory=list)