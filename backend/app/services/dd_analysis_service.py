"""Due diligence category analysis (M7.4).

Composes M6 retrieval with the same evidence-grounding safety net used by
due_diligence_service (validate cited indices, downgrade unsupported
grounding claims) - no separate/weaker rules for this analysis path.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts.category_analysis import SYSTEM_PROMPT
from app.prompts.category_analysis import build_user_message
from app.schemas.dd_analysis import CATEGORY_QUESTIONS, CategoryAnalysisResult, LLMCategoryAnalysisOutput
from app.services.document_retrieval_service import search_by_text
from app.services.due_diligence_service import (
    build_evidence_text,
    downgrade_ungrounded_claims,
    ensure_document_belongs_to_company,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider


def analyze_category(
    db: Session,
    *,
    company_id: int,
    category: str,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    provider: LLMProvider | None = None,
) -> CategoryAnalysisResult:
    if document_id is not None:
        ensure_document_belongs_to_company(db, company_id, document_id)

    provider = provider or get_llm_provider()
    category_question = CATEGORY_QUESTIONS.get(category, category)

    evidence = search_by_text(
        db,
        company_id=company_id,
        query_text=category_question,
        document_type=document_type,
        document_id=document_id,
        top_k=top_k,
    )

    if not evidence:
        return CategoryAnalysisResult(
            category=category,
            summary=None,
            key_findings=[],
            risks=[],
            evidence=[],
            citations=[],
            grounding_status="insufficient_evidence",
            model_name=None,
        )

    evidence_text = build_evidence_text(evidence)
    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(category, category_question, evidence_text),
        output_schema=LLMCategoryAnalysisOutput,
    )

    if error is not None:
        return CategoryAnalysisResult(
            category=category,
            summary=None,
            key_findings=[],
            risks=[],
            evidence=evidence,
            citations=[],
            grounding_status="provider_error",
            model_name=None,
            error=error,
        )

    validated_evidence = validate_cited_indices(llm_output.cited_evidence_indices, evidence)
    citations = to_citations(validated_evidence)
    grounding_status = downgrade_ungrounded_claims(llm_output.grounding_assessment, citations)

    # Do not force a conclusion when the model itself found insufficient evidence.
    key_findings = llm_output.key_findings if grounding_status != "insufficient_evidence" else []
    risks = llm_output.risks if grounding_status != "insufficient_evidence" else []
    summary = llm_output.summary if grounding_status != "insufficient_evidence" else None

    return CategoryAnalysisResult(
        category=category,
        summary=summary,
        key_findings=key_findings,
        risks=risks,
        evidence=evidence,
        citations=citations,
        grounding_status=grounding_status,
        model_name=provider.model_name,
    )


ALL_CATEGORIES = list(CATEGORY_QUESTIONS.keys())
