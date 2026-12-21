"""Schemas for management guidance / forward-looking statement extraction
(M7.6). File/service names weren't specified by the milestone spec, so
these follow the same naming convention as the rest of M7."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.due_diligence import Citation, GroundingStatus

StatementType = Literal[
    "guidance",
    "expectation",
    "strategic_priority",
    "planned_investment",
    "stated_risk",
    "forward_looking_statement",
    "other",
]


class LLMExtractedStatement(BaseModel):
    statement: str
    statement_type: StatementType
    is_forward_looking: bool
    period: str = ""
    cited_evidence_indices: list[int] = Field(default_factory=list)


class LLMManagementExtractionOutput(BaseModel):
    statements: list[LLMExtractedStatement] = Field(default_factory=list)
    grounding_assessment: Literal["grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class ManagementStatement(BaseModel):
    statement: str
    statement_type: StatementType
    is_forward_looking: bool
    period: str | None
    source: str  # document title the statement came from
    citations: list[Citation]


class ManagementGuidanceResult(BaseModel):
    statements: list[ManagementStatement]
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None
