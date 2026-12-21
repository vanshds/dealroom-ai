"""Management guidance / forward-looking statement extraction (M7.6).

Every extracted statement is labeled `is_forward_looking` by the model
under an explicit rule (guidance/expectations/plans/projections are always
forward-looking; only a statement of something that already happened is
not) - callers must never present a forward-looking statement as an
achieved, verified result.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts.management_extraction import SYSTEM_PROMPT, build_user_message
from app.schemas.due_diligence import Citation
from app.schemas.management_guidance import (
    LLMManagementExtractionOutput,
    ManagementGuidanceResult,
    ManagementStatement,
)
from app.services.document_retrieval_service import search_by_text
from app.services.due_diligence_service import (
    build_evidence_text,
    ensure_document_belongs_to_company,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider

MANAGEMENT_RETRIEVAL_QUERY = (
    "management guidance, outlook, expectations, strategic priorities, planned investments, "
    "and forward-looking statements"
)


def extract_management_statements(
    db: Session,
    *,
    company_id: int,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 20,
    provider: LLMProvider | None = None,
) -> ManagementGuidanceResult:
    if document_id is not None:
        ensure_document_belongs_to_company(db, company_id, document_id)

    provider = provider or get_llm_provider()

    evidence = search_by_text(
        db,
        company_id=company_id,
        query_text=MANAGEMENT_RETRIEVAL_QUERY,
        document_type=document_type,
        document_id=document_id,
        top_k=top_k,
    )

    if not evidence:
        return ManagementGuidanceResult(statements=[], grounding_status="insufficient_evidence", model_name=None)

    evidence_text = build_evidence_text(evidence)
    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(evidence_text),
        output_schema=LLMManagementExtractionOutput,
    )

    if error is not None:
        return ManagementGuidanceResult(statements=[], grounding_status="provider_error", model_name=None, error=error)

    if llm_output.grounding_assessment == "insufficient_evidence":
        return ManagementGuidanceResult(
            statements=[], grounding_status="insufficient_evidence", model_name=provider.model_name
        )

    statements: list[ManagementStatement] = []
    for extracted in llm_output.statements:
        validated_evidence = validate_cited_indices(extracted.cited_evidence_indices, evidence)
        if not validated_evidence:
            continue  # never keep a statement with no real supporting evidence
        citations: list[Citation] = to_citations(validated_evidence)
        statements.append(
            ManagementStatement(
                statement=extracted.statement,
                statement_type=extracted.statement_type,
                is_forward_looking=extracted.is_forward_looking,
                period=extracted.period or None,
                source=validated_evidence[0].document_title,
                citations=citations,
            )
        )

    grounding_status = "grounded" if statements else "insufficient_evidence"
    return ManagementGuidanceResult(
        statements=statements, grounding_status=grounding_status, model_name=provider.model_name
    )
