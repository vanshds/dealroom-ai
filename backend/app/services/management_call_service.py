"""Management Call Prep (M8.4).

Each generated question's rationale must trace to either a structured fact
(always trustworthy - it came from deterministic Python) or a cited,
validated document excerpt. A question is never dropped just for lacking a
document citation (many good management-call questions are prompted by a
structured fact, not a document claim), but any *claimed* document
citation is validated the same way as everywhere else in M7/M8 - an
invalid index is silently dropped from that question's evidence list.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts import render_evidence
from app.prompts.management_call import SYSTEM_PROMPT, build_user_message
from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.management_call import LLMManagementCallOutput, ManagementCallResult, ManagementQuestion
from app.services.deal_analyst_service import build_deal_intelligence, render_facts
from app.services.due_diligence_service import run_grounded_extraction, to_citations, validate_cited_indices
from app.services.llm_provider import LLMProvider, get_llm_provider


def generate_management_call_prep(
    db: Session, *, request: DealAnalystRequest, provider: LLMProvider | None = None
) -> ManagementCallResult:
    provider = provider or get_llm_provider()

    intelligence = build_deal_intelligence(
        db, company_id=request.company_id, peer_filters=request.peer_filters,
        dcf_assumptions=request.dcf_assumptions, transaction_scenario=request.transaction_scenario,
        synergy_items=request.synergy_items, synergy_projection_years=request.synergy_projection_years,
        dd_question=request.dd_question, document_type=request.document_type, document_id=request.document_id,
        top_k=request.top_k, provider=provider,
    )

    dd_evidence = intelligence.dd_answer.evidence if intelligence.dd_answer else []
    evidence_text = render_evidence(
        [(e.document_title, e.document_type, e.page_start, e.page_end, e.text) for e in dd_evidence]
    )
    facts_text = render_facts(intelligence)

    llm_output, error = run_grounded_extraction(
        provider, system_prompt=SYSTEM_PROMPT, user_message=build_user_message(facts_text, evidence_text),
        output_schema=LLMManagementCallOutput,
    )

    if error is not None:
        return ManagementCallResult(company_id=request.company_id, questions=[], grounding_status="provider_error", model_name=None, error=error)

    if llm_output.grounding_assessment == "insufficient_evidence" or not llm_output.questions:
        return ManagementCallResult(
            company_id=request.company_id, questions=[], grounding_status="insufficient_evidence", model_name=provider.model_name
        )

    questions = [
        ManagementQuestion(
            question=q.question, rationale=q.rationale, category=q.category, priority=q.priority,
            evidence=to_citations(validate_cited_indices(q.cited_evidence_indices, dd_evidence)),
        )
        for q in llm_output.questions
    ]

    return ManagementCallResult(
        company_id=request.company_id, questions=questions, grounding_status="grounded", model_name=provider.model_name
    )
