"""Schemas for the deal DD summary (M7.9)."""

from __future__ import annotations

from pydantic import BaseModel

from app.schemas.dd_followup import FollowUpQuestion
from app.schemas.due_diligence import Citation


class DDSummarySection(BaseModel):
    title: str
    summary: str | None
    key_findings: list[str]
    citations: list[Citation]
    grounding_status: str


class InformationGap(BaseModel):
    category: str
    question: str


class DDSummaryRequest(BaseModel):
    company_id: int
    document_type: str | None = None


class DDSummaryResult(BaseModel):
    company_id: int
    executive_summary: str
    business: DDSummarySection
    financial: DDSummarySection
    customers: DDSummarySection
    suppliers: DDSummarySection
    operations: DDSummarySection
    management: DDSummarySection
    legal_regulatory: DDSummarySection
    strategic: DDSummarySection
    key_risks: list[str]
    information_gaps: list[InformationGap]
    follow_up_questions: list[FollowUpQuestion]
