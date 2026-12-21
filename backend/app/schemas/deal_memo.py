"""Schemas for the structured Deal Memo (M8.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.dd_followup import FollowUpQuestion
from app.schemas.dd_summary import InformationGap
from app.schemas.deal_analyst import DealAnalystRequest, DealIntelligence, IntelligenceFindingRef
from app.schemas.due_diligence import Citation, GroundingStatus
from app.schemas.risk import Risk


class LLMDealMemoOutput(BaseModel):
    transaction_overview: str
    target_overview: str
    financial_profile: str
    valuation: str
    transaction_structure: str
    synergies: str
    accretion_dilution: str
    dd_findings: str
    grounding_assessment: Literal["grounded", "partially_grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class DealMemoRequest(DealAnalystRequest):
    pass


class DealMemoResult(BaseModel):
    company_id: int
    transaction_overview: str
    target_overview: str
    financial_profile: str
    valuation: str
    transaction_structure: str
    synergies: str
    accretion_dilution: str
    dd_findings: str
    key_risks: list[Risk]
    information_gaps: list[InformationGap]
    key_questions: list[FollowUpQuestion]
    citations: list[Citation]
    methodology_assumptions: list[str]
    intelligence: DealIntelligence
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None
    intelligence_findings: list[IntelligenceFindingRef] = Field(default_factory=list)