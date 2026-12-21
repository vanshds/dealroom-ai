"""Evidence-grounded due diligence Q&A (M7.2) and the shared grounding
helpers every other M7 extraction service builds on.

The core safety invariant lives here, in exactly one place: an LLM's own
claim about how well-grounded its answer is can only ever be *downgraded*
by validation against the real retrieved evidence, never upgraded. A
citation that references evidence the model was not actually given is
dropped, not trusted - so a hallucinated citation can only cost grounding
confidence, never manufacture it.
"""

from __future__ import annotations

import logging
import time
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.prompts import render_evidence
from app.prompts.qa import SYSTEM_PROMPT as QA_SYSTEM_PROMPT
from app.prompts.qa import build_user_message as build_qa_user_message
from app.schemas.deal_document import DealDocumentRead
from app.schemas.document_retrieval import RetrievalResult
from app.schemas.due_diligence import Citation, DueDiligenceAnswer, LLMQAOutput
from app.services import deal_document_service
from app.services.document_retrieval_service import search_by_text
from app.services.llm_provider import LLMProvider, get_llm_provider

logger = logging.getLogger("dealroom.due_diligence")

T = TypeVar("T", bound=BaseModel)


def ensure_document_belongs_to_company(db: Session, company_id: int, document_id: int) -> DealDocumentRead:
    """Security boundary (M7.14): a document_id supplied by a caller must
    belong to the requested company_id, or it is treated as not found -
    never as a cross-company hint that the document exists elsewhere."""
    document = deal_document_service.get_document(db, document_id)
    if document.company_id != company_id:
        raise NotFoundError(f"Document {document_id} not found for company {company_id}.")
    return document


def build_evidence_text(evidence: list[RetrievalResult]) -> str:
    return render_evidence(
        [(e.document_title, e.document_type, e.page_start, e.page_end, e.text) for e in evidence]
    )


def validate_cited_indices(indices: list[int], evidence: list[RetrievalResult]) -> list[RetrievalResult]:
    """Keeps only indices that actually exist in the evidence the model was
    given, in first-cited order, de-duplicated. This is the sole mechanism
    by which a citation can never point at a document/page/chunk that
    wasn't really retrieved (M7.3)."""
    valid: list[RetrievalResult] = []
    seen: set[int] = set()
    for index in indices:
        if 0 <= index < len(evidence) and index not in seen:
            valid.append(evidence[index])
            seen.add(index)
    return valid


def to_citations(evidence_subset: list[RetrievalResult]) -> list[Citation]:
    return [
        Citation(
            document_id=e.document_id,
            document_title=e.document_title,
            document_type=e.document_type,
            chunk_id=e.chunk_id,
            page_start=e.page_start,
            page_end=e.page_end,
            source_reference=e.source_reference,
            relevance_score=e.similarity_score,
        )
        for e in evidence_subset
    ]


def downgrade_ungrounded_claims(status: str, citations: list[Citation]) -> str:
    """An answer/finding that claims to be grounded or partially grounded
    but ends up with zero *validated* citations is downgraded to
    insufficient_evidence - a model cannot claim grounding it cannot back
    with real, verifiable evidence."""
    if status in ("grounded", "partially_grounded") and not citations:
        return "insufficient_evidence"
    return status


def run_grounded_extraction(
    provider: LLMProvider,
    *,
    system_prompt: str,
    user_message: str,
    output_schema: type[T],
) -> tuple[T | None, str | None]:
    """Shared call+error-handling wrapper used by every M7 extraction
    service. Returns (parsed_output, error_message) - exactly one is set.
    A provider or parsing failure never raises past this point; it becomes
    an explicit `provider_error` state for the caller to report."""
    try:
        result = provider.generate_structured(
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
            output_schema=output_schema,
        )
        return result, None
    except Exception as exc:  # noqa: BLE001 - any provider/parsing failure must become a controlled provider_error, never an unhandled 500
        return None, str(exc)


def answer_question(
    db: Session,
    *,
    company_id: int,
    question: str,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    provider: LLMProvider | None = None,
) -> DueDiligenceAnswer:
    start = time.monotonic()
    if document_id is not None:
        ensure_document_belongs_to_company(db, company_id, document_id)

    provider = provider or get_llm_provider()

    evidence = search_by_text(
        db,
        company_id=company_id,
        query_text=question,
        document_type=document_type,
        document_id=document_id,
        top_k=top_k,
    )

    if not evidence:
        # No evidence at all: never ask the LLM to guess. Missing evidence
        # is reported as missing, not as a negative answer.
        result = DueDiligenceAnswer(
            company_id=company_id,
            question=question,
            answer=None,
            grounding_status="insufficient_evidence",
            citations=[],
            evidence=[],
            model_name=None,
        )
        _log_qa(company_id, question, evidence, result, start)
        return result

    evidence_text = build_evidence_text(evidence)
    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=QA_SYSTEM_PROMPT,
        user_message=build_qa_user_message(question, evidence_text),
        output_schema=LLMQAOutput,
    )

    if error is not None:
        result = DueDiligenceAnswer(
            company_id=company_id,
            question=question,
            answer=None,
            grounding_status="provider_error",
            citations=[],
            evidence=evidence,
            model_name=None,
            error=error,
        )
        _log_qa(company_id, question, evidence, result, start)
        return result

    validated_evidence = validate_cited_indices(llm_output.cited_evidence_indices, evidence)
    citations = to_citations(validated_evidence)
    grounding_status = downgrade_ungrounded_claims(llm_output.grounding_assessment, citations)

    result = DueDiligenceAnswer(
        company_id=company_id,
        question=question,
        answer=llm_output.answer,
        grounding_status=grounding_status,
        citations=citations,
        evidence=evidence,
        model_name=provider.model_name,
    )
    _log_qa(company_id, question, evidence, result, start)
    return result


def _log_qa(
    company_id: int,
    question: str,
    evidence: list[RetrievalResult],
    result: DueDiligenceAnswer,
    start_time: float,
) -> None:
    """Observability (M7.15): structured, low-cardinality fields only -
    never the question text's full document content, never credentials."""
    logger.info(
        "due_diligence.ask",
        extra={
            "company_id": company_id,
            "request_type": "ask",
            "retrieval_count": len(evidence),
            "document_ids": sorted({e.document_id for e in evidence}),
            "chunk_ids": [e.chunk_id for e in evidence],
            "model_name": result.model_name,
            "grounding_status": result.grounding_status,
            "latency_ms": round((time.monotonic() - start_time) * 1000, 1),
            "provider_error": result.error,
        },
    )
