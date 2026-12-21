"""Document comparison (M7.7).

Deliberately does NOT use semantic retrieval to gather each document's
content - a similarity search could miss a chunk and make a topic look
"removed" purely because search didn't surface it, which the milestone
explicitly forbids. Instead, both documents' chunks are pulled directly by
document_id, in full chunk order (capped by MAX_CHUNKS_PER_DOCUMENT for very
large documents - see docs/architecture's known limitations), so an
absence the model reports is an absence from the actual text it was given,
not an artifact of search.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.prompts import evidence_block
from app.prompts.comparison import SYSTEM_PROMPT, build_user_message
from app.schemas.document_comparison import (
    ChangeItem,
    DocumentComparisonResult,
    LLMComparisonOutput,
)
from app.schemas.document_retrieval import RetrievalResult
from app.services.due_diligence_service import (
    ensure_document_belongs_to_company,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider
from app.models.deal_document import DealDocument
from app.models.document_chunk import DocumentChunk

MAX_CHUNKS_PER_DOCUMENT = 50


def _load_document_chunks_as_evidence(db: Session, document: DealDocument) -> list[RetrievalResult]:
    stmt = (
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.chunk_index)
        .limit(MAX_CHUNKS_PER_DOCUMENT)
    )
    chunks = db.scalars(stmt).all()
    return [
        RetrievalResult(
            chunk_id=chunk.id,
            document_id=document.id,
            chunk_index=chunk.chunk_index,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            text=chunk.text,
            similarity_score=1.0,  # not a similarity search result - full document pull
            document_title=document.title,
            document_type=document.document_type,
            source_reference=document.source_reference,
        )
        for chunk in chunks
    ]


def _build_change_items(llm_items, combined_evidence: list[RetrievalResult]) -> list[ChangeItem]:
    result = []
    for item in llm_items:
        validated = validate_cited_indices(item.cited_evidence_indices, combined_evidence)
        if not validated:
            continue  # never report a change with no real supporting evidence
        result.append(ChangeItem(description=item.description, citations=to_citations(validated)))
    return result


def compare_documents(
    db: Session,
    *,
    company_id: int,
    document_id_a: int,
    document_id_b: int,
    provider: LLMProvider | None = None,
) -> DocumentComparisonResult:
    document_a = ensure_document_belongs_to_company(db, company_id, document_id_a)
    document_b = ensure_document_belongs_to_company(db, company_id, document_id_b)

    provider = provider or get_llm_provider()

    evidence_a = _load_document_chunks_as_evidence(db, document_a)
    evidence_b = _load_document_chunks_as_evidence(db, document_b)
    combined_evidence = evidence_a + evidence_b

    def _empty(status: str, error: str | None = None, model_name: str | None = None) -> DocumentComparisonResult:
        return DocumentComparisonResult(
            company_id=company_id,
            document_id_a=document_id_a,
            document_id_b=document_id_b,
            newly_mentioned_topics=[],
            removed_topics=[],
            changed_statements=[],
            changed_risks=[],
            changed_guidance=[],
            changed_strategic_priorities=[],
            grounding_status=status,
            model_name=model_name,
            error=error,
        )

    if not evidence_a or not evidence_b:
        return _empty("insufficient_evidence")

    # Document B's evidence indices continue from where A's left off, since
    # the model is given one combined, continuously-indexed evidence list -
    # each block is rendered directly with its real global index (never by
    # slicing rendered text, which could corrupt multi-line chunk content).
    a_blocks = [
        evidence_block(i, e.document_title, e.document_type, e.page_start, e.page_end, e.text)
        for i, e in enumerate(evidence_a)
    ]
    b_blocks = [
        evidence_block(len(evidence_a) + i, e.document_title, e.document_type, e.page_start, e.page_end, e.text)
        for i, e in enumerate(evidence_b)
    ]
    evidence_text_a = "\n\n".join(a_blocks)
    evidence_text_b = "\n\n".join(b_blocks)

    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(evidence_text_a, evidence_text_b),
        output_schema=LLMComparisonOutput,
    )

    if error is not None:
        return _empty("provider_error", error=error)

    if llm_output.grounding_assessment == "insufficient_evidence":
        return _empty("insufficient_evidence", model_name=provider.model_name)

    result = DocumentComparisonResult(
        company_id=company_id,
        document_id_a=document_id_a,
        document_id_b=document_id_b,
        newly_mentioned_topics=_build_change_items(llm_output.newly_mentioned_topics, combined_evidence),
        removed_topics=_build_change_items(llm_output.removed_topics, combined_evidence),
        changed_statements=_build_change_items(llm_output.changed_statements, combined_evidence),
        changed_risks=_build_change_items(llm_output.changed_risks, combined_evidence),
        changed_guidance=_build_change_items(llm_output.changed_guidance, combined_evidence),
        changed_strategic_priorities=_build_change_items(llm_output.changed_strategic_priorities, combined_evidence),
        grounding_status="grounded",
        model_name=provider.model_name,
    )

    has_any_findings = any(
        [
            result.newly_mentioned_topics,
            result.removed_topics,
            result.changed_statements,
            result.changed_risks,
            result.changed_guidance,
            result.changed_strategic_priorities,
        ]
    )
    if not has_any_findings:
        result.grounding_status = "insufficient_evidence"
    return result
