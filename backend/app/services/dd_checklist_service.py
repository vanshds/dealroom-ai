"""Standardized due diligence checklist (M7.8).

Reuses due_diligence_service.answer_question with each category's own
canned guiding question, one call per category - no separate grounding
logic. A checklist item is only ever marked "answered" when the underlying
Q&A call actually returned grounded citations.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.schemas.dd_analysis import CATEGORY_QUESTIONS
from app.schemas.dd_checklist import ChecklistItemStatus, DDChecklistItem, DDChecklistResult
from app.services.due_diligence_service import answer_question
from app.services.llm_provider import LLMProvider, get_llm_provider

_GROUNDING_TO_STATUS: dict[str, ChecklistItemStatus] = {
    "grounded": "answered",
    "partially_grounded": "partially_answered",
    "insufficient_evidence": "insufficient_evidence",
    "provider_error": "not_reviewed",
}


def build_checklist(
    db: Session,
    *,
    company_id: int,
    document_type: str | None = None,
    provider: LLMProvider | None = None,
) -> DDChecklistResult:
    provider = provider or get_llm_provider()

    items: list[DDChecklistItem] = []
    for category, question in CATEGORY_QUESTIONS.items():
        answer = answer_question(
            db,
            company_id=company_id,
            question=question,
            document_type=document_type,
            provider=provider,
        )
        status = _GROUNDING_TO_STATUS[answer.grounding_status]
        items.append(
            DDChecklistItem(
                category=category,
                question=question,
                status=status,
                evidence_available=bool(answer.citations),
                answer=answer.answer if status in ("answered", "partially_answered") else None,
                citations=answer.citations,
            )
        )

    return DDChecklistResult(company_id=company_id, items=items)
