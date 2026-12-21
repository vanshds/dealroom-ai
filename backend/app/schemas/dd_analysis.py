"""Schemas for due diligence category analysis (M7.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.document_retrieval import RetrievalResult
from app.schemas.due_diligence import Citation, GroundingStatus

DDCategory = Literal[
    "business_overview",
    "revenue_drivers",
    "customer_concentration",
    "supplier_concentration",
    "competitive_position",
    "management",
    "litigation",
    "regulatory_risk",
    "operational_risk",
    "financial_risk",
    "debt_and_liquidity",
    "capital_expenditure",
    "related_party_transactions",
    "material_contracts",
    "risks_and_uncertainties",
    "accounting_policies",
    "segment_performance",
    "guidance_and_outlook",
    "acquisition_history",
    "other",
]

# One guiding retrieval question per category - deliberately plain-language
# so semantic search finds relevant chunks even when the document doesn't
# use the category's own name.
CATEGORY_QUESTIONS: dict[str, str] = {
    "business_overview": "What does the business do, and what are its core products, services, and markets?",
    "revenue_drivers": "What are the primary drivers of revenue?",
    "customer_concentration": "How concentrated is the customer base, and how much revenue comes from the largest customers?",
    "supplier_concentration": "How concentrated is the supplier base, and how dependent is the business on key suppliers?",
    "competitive_position": "Who are the competitors, and how is the business positioned competitively?",
    "management": "Who is the management team, and what is their background and track record?",
    "litigation": "What litigation, legal proceedings, or disputes is the company involved in?",
    "regulatory_risk": "What regulatory risks or compliance requirements affect the business?",
    "operational_risk": "What operational risks does the business face?",
    "financial_risk": "What financial risks does the business face?",
    "debt_and_liquidity": "What is the company's debt structure and liquidity position?",
    "capital_expenditure": "What capital expenditures has the company made or planned?",
    "related_party_transactions": "What related party transactions does the company disclose?",
    "material_contracts": "What material contracts does the company have?",
    "risks_and_uncertainties": "What risks and uncertainties does the company disclose?",
    "accounting_policies": "What significant accounting policies does the company use?",
    "segment_performance": "How do the company's business segments perform?",
    "guidance_and_outlook": "What guidance or outlook has management provided?",
    "acquisition_history": "What acquisitions has the company made historically?",
    "other": "What other significant information does the document disclose?",
}


class LLMCategoryAnalysisOutput(BaseModel):
    summary: str
    key_findings: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    grounding_assessment: Literal["grounded", "partially_grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = Field(default_factory=list)


class CategoryAnalysisResult(BaseModel):
    category: DDCategory
    summary: str | None
    key_findings: list[str]
    risks: list[str]
    evidence: list[RetrievalResult]
    citations: list[Citation]
    grounding_status: GroundingStatus
    model_name: str | None
    error: str | None = None


class CategoryAnalysisRequest(BaseModel):
    company_id: int
    category: DDCategory
    document_type: str | None = None
    document_id: int | None = None
    top_k: int = Field(default=10, ge=1, le=50)
