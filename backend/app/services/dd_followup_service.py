"""Follow-up diligence question generation (M7.10).

Each follow-up question is generated from exactly one already-identified
finding (a risk, or a checklist gap) - the underlying fact is never
invented here; the LLM only phrases a clarifying question about a fact
that was already extracted and cited elsewhere. A follow-up question
always carries its source finding's own citations (or none, for a
genuine evidence gap), never a fresh, unvalidated citation of its own.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts.followup import SYSTEM_PROMPT, build_user_message
from app.schemas.dd_checklist import DDChecklistItem
from app.schemas.dd_followup import FollowUpQuestion, LLMFollowUpOutput
from app.schemas.risk import Risk
from app.services.dd_checklist_service import build_checklist
from app.services.due_diligence_service import run_grounded_extraction
from app.services.llm_provider import LLMProvider, get_llm_provider
from app.services.risk_extraction_service import extract_risks


def _followup_from_finding(
    provider: LLMProvider, *, finding_description: str, category: str, citations: list
) -> FollowUpQuestion | None:
    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(finding_description),
        output_schema=LLMFollowUpOutput,
    )
    if error is not None or llm_output.grounding_assessment == "insufficient_evidence" or not llm_output.question:
        return None
    return FollowUpQuestion(question=llm_output.question, source_finding=finding_description, category=category, citations=citations)


def generate_followups_from_risks(
    risks: list[Risk],
    *,
    provider: LLMProvider | None = None,
) -> list[FollowUpQuestion]:
    provider = provider or get_llm_provider()
    results: list[FollowUpQuestion] = []
    for risk in risks:
        finding = f"{risk.title} ({risk.severity}): {risk.description}"
        followup = _followup_from_finding(provider, finding_description=finding, category=risk.category, citations=risk.citations)
        if followup is not None:
            results.append(followup)
    return results


def generate_followups_from_gaps(
    gaps: list[DDChecklistItem],
    *,
    provider: LLMProvider | None = None,
) -> list[FollowUpQuestion]:
    provider = provider or get_llm_provider()
    results: list[FollowUpQuestion] = []
    for item in gaps:
        if item.evidence_available:
            continue  # not a gap - it has supporting evidence
        finding = f"No evidence was found to answer: {item.question}"
        followup = _followup_from_finding(provider, finding_description=finding, category=item.category, citations=[])
        if followup is not None:
            results.append(followup)
    return results


def generate_followups_for_company(
    db: Session,
    *,
    company_id: int,
    document_type: str | None = None,
    provider: LLMProvider | None = None,
) -> list[FollowUpQuestion]:
    """Convenience entry point for the API layer (M7.11): runs a fresh risk
    extraction and checklist pass for the company, then generates follow-up
    questions from whatever risks and evidence gaps that surfaces."""
    provider = provider or get_llm_provider()

    risk_result = extract_risks(db, company_id=company_id, document_type=document_type, provider=provider)
    checklist_result = build_checklist(db, company_id=company_id, document_type=document_type, provider=provider)
    gaps = [item for item in checklist_result.items if not item.evidence_available]

    return generate_followups_from_risks(risk_result.risks, provider=provider) + generate_followups_from_gaps(
        gaps, provider=provider
    )
