"""Schemas for the due diligence checklist (M7.8)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.schemas.dd_analysis import DDCategory
from app.schemas.due_diligence import Citation

ChecklistItemStatus = Literal["answered", "partially_answered", "insufficient_evidence", "not_reviewed"]


class DDChecklistItem(BaseModel):
    category: DDCategory
    question: str
    status: ChecklistItemStatus
    evidence_available: bool
    answer: str | None
    citations: list[Citation]


class DDChecklistRequest(BaseModel):
    company_id: int
    document_type: str | None = None


class DDChecklistResult(BaseModel):
    company_id: int
    items: list[DDChecklistItem]
