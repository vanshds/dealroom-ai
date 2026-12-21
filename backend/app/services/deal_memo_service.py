"""Structured Deal Memo (M8.3).

Same composition + grounding discipline as deal_analyst_service: one
`build_deal_intelligence` call supplies every number, one LLM call writes
narrative sections on top of it, and any section with no underlying data
is forced to a fixed unavailable message regardless of what the model
wrote. Risks/gaps/questions are carried through unchanged from
DealIntelligence, never regenerated here.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.prompts import render_evidence
from app.prompts.deal_memo import SYSTEM_PROMPT, build_user_message
from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.deal_memo import DealMemoResult, LLMDealMemoOutput
from app.services.deal_analyst_service import (
    UNAVAILABLE_NO_DATA,
    build_deal_intelligence,
    financial_metrics_all_unavailable,
    render_facts,
    synergy_is_unavailable,
    transaction_is_unavailable,
    valuation_is_unavailable,
)
from app.services.due_diligence_service import (
    downgrade_ungrounded_claims,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider


def generate_deal_memo(
    db: Session, *, request: DealAnalystRequest, provider: LLMProvider | None = None, intelligence_facts: str | None = None
) -> DealMemoResult:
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
    if intelligence_facts:
        facts_text += "\n\n" + intelligence_facts

    llm_output, error = run_grounded_extraction(
        provider, system_prompt=SYSTEM_PROMPT, user_message=build_user_message(facts_text, evidence_text),
        output_schema=LLMDealMemoOutput,
    )

    methodology_assumptions = list(intelligence.methodology_notes)

    if error is not None:
        return DealMemoResult(
            company_id=request.company_id, transaction_overview="", target_overview="", financial_profile="",
            valuation="", transaction_structure="", synergies="", accretion_dilution="", dd_findings="",
            key_risks=intelligence.risk_extraction.risks, information_gaps=intelligence.dd_summary.information_gaps,
            key_questions=intelligence.dd_summary.follow_up_questions, citations=[],
            methodology_assumptions=methodology_assumptions, intelligence=intelligence,
            grounding_status="provider_error", model_name=None, error=error,
        )

    validated_evidence = validate_cited_indices(llm_output.cited_evidence_indices, dd_evidence)
    citations = to_citations(validated_evidence)
    dd_grounding_status = downgrade_ungrounded_claims(llm_output.grounding_assessment, citations)

    financial_all_unavailable = financial_metrics_all_unavailable(intelligence.financial_metrics)
    valuation_unavailable = valuation_is_unavailable(intelligence)
    transaction_unavailable = transaction_is_unavailable(intelligence)
    synergy_unavailable = synergy_is_unavailable(intelligence)

    return DealMemoResult(
        company_id=request.company_id,
        transaction_overview=UNAVAILABLE_NO_DATA if transaction_unavailable else llm_output.transaction_overview,
        target_overview=llm_output.target_overview,
        financial_profile=UNAVAILABLE_NO_DATA if financial_all_unavailable else llm_output.financial_profile,
        valuation=UNAVAILABLE_NO_DATA if valuation_unavailable else llm_output.valuation,
        transaction_structure=UNAVAILABLE_NO_DATA if transaction_unavailable else llm_output.transaction_structure,
        synergies=UNAVAILABLE_NO_DATA if synergy_unavailable else llm_output.synergies,
        accretion_dilution=UNAVAILABLE_NO_DATA if transaction_unavailable else llm_output.accretion_dilution,
        dd_findings=llm_output.dd_findings if dd_grounding_status != "insufficient_evidence" else "",
        key_risks=intelligence.risk_extraction.risks,
        information_gaps=intelligence.dd_summary.information_gaps,
        key_questions=intelligence.dd_summary.follow_up_questions,
        citations=citations,
        methodology_assumptions=methodology_assumptions,
        intelligence=intelligence,
        grounding_status=dd_grounding_status,
        model_name=provider.model_name,
    )
