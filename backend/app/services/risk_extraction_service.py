"""Document-supported risk extraction (M7.5).

Severity is resolved by a transparent, deterministic rule - never invented
by the LLM's own judgment: the model may only claim a source
characterization (e.g. "material") if that exact word appears in the cited
evidence text; this module re-checks that claim itself and discards it if
the word is not actually present, falling back to the plain "identified"
label. A risk with no evidence that survives citation validation is
dropped outright, never kept with a fabricated severity.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts.risk_extraction import SYSTEM_PROMPT, build_user_message
from app.schemas.document_retrieval import RetrievalResult
from app.schemas.risk import LLMRiskExtractionOutput, Risk, RiskExtractionResult
from app.services.document_retrieval_service import search_by_text
from app.services.due_diligence_service import (
    build_evidence_text,
    ensure_document_belongs_to_company,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider

RISK_RETRIEVAL_QUERY = (
    "risk factors, litigation, regulatory risk, operational risk, financial risk, "
    "material adverse effects, contingencies, and uncertainties"
)


def _resolve_severity(source_characterization: str, cited_evidence: list[RetrievalResult]) -> str:
    word = source_characterization.strip().lower()
    if not word:
        return "identified"
    combined_text = " ".join(e.text for e in cited_evidence).lower()
    if word in combined_text:
        return word
    return "identified"


def extract_risks(
    db: Session,
    *,
    company_id: int,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 20,
    provider: LLMProvider | None = None,
) -> RiskExtractionResult:
    if document_id is not None:
        ensure_document_belongs_to_company(db, company_id, document_id)

    provider = provider or get_llm_provider()

    evidence = search_by_text(
        db,
        company_id=company_id,
        query_text=RISK_RETRIEVAL_QUERY,
        document_type=document_type,
        document_id=document_id,
        top_k=top_k,
    )

    if not evidence:
        return RiskExtractionResult(risks=[], grounding_status="insufficient_evidence", model_name=None)

    evidence_text = build_evidence_text(evidence)
    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(evidence_text),
        output_schema=LLMRiskExtractionOutput,
    )

    if error is not None:
        return RiskExtractionResult(risks=[], grounding_status="provider_error", model_name=None, error=error)

    if llm_output.grounding_assessment == "insufficient_evidence":
        return RiskExtractionResult(risks=[], grounding_status="insufficient_evidence", model_name=provider.model_name)

    risks: list[Risk] = []
    for extracted in llm_output.risks:
        validated_evidence = validate_cited_indices(extracted.cited_evidence_indices, evidence)
        if not validated_evidence:
            continue  # never keep a risk with no real supporting evidence
        severity = _resolve_severity(extracted.source_characterization, validated_evidence)
        risks.append(
            Risk(
                title=extracted.title,
                category=extracted.category,
                description=extracted.description,
                severity=severity,
                evidence=validated_evidence,
                citations=to_citations(validated_evidence),
            )
        )

    grounding_status = "grounded" if risks else "insufficient_evidence"
    return RiskExtractionResult(risks=risks, grounding_status=grounding_status, model_name=provider.model_name)
