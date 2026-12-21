"""AI Deal Analyst (M8.1, M8.2).

M8.1 (`build_deal_intelligence`) is pure composition of existing M1-M7
services - no LLM, no new calculation. M8.2 (`generate_deal_analysis`) adds
narrative observations on top via the LLM, but a section with no
underlying data never reaches the model with anything to fabricate from -
`render_facts` renders it as an explicit "unavailable" line, and this
module forces that section's observation to a fixed unavailable message
regardless of what the model wrote, the same downgrade-never-upgrade
discipline used throughout M7.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.prompts import render_evidence
from app.prompts.deal_analyst import SYSTEM_PROMPT, build_user_message
from app.schemas.company import CompanyRead
from app.schemas.comparable_companies import ComparableCompaniesResult, PeerFilters
from app.schemas.dcf import DCFAssumptions, DCFResult
from app.schemas.deal_analyst import DealAnalystResult, DealIntelligence, LLMDealAnalystOutput, ReasoningStep
from app.schemas.deal_scenario import DealScenarioInputs, DealScenarioResult
from app.schemas.due_diligence import DueDiligenceAnswer
from app.schemas.financial_analysis import CompanyFinancialMetrics, MetricResult
from app.schemas.synergy import SynergyItem, SynergySimulationResult
from app.services import company_service, deal_document_service
from app.services.comparable_companies_service import build_comparable_companies_analysis
from app.services.dcf_service import run_dcf
from app.services.dd_summary_service import build_summary
from app.services.deal_scenario_service import build_deal_scenario
from app.services.due_diligence_service import (
    answer_question,
    downgrade_ungrounded_claims,
    run_grounded_extraction,
    to_citations,
    validate_cited_indices,
)
from app.services.llm_provider import LLMProvider, get_llm_provider
from app.services.risk_extraction_service import extract_risks
from app.services.synergy_service import simulate_synergies

UNAVAILABLE_NO_DATA = "Unavailable - no underlying data was provided or available for this section."


def _metric_line(label: str, metric: MetricResult) -> str:
    if metric.value is None:
        return f"- {label}: unavailable ({metric.reason})"
    return f"- {label}: {metric.value}"


def financial_metrics_all_unavailable(metrics: CompanyFinancialMetrics) -> bool:
    fields = [
        metrics.revenue_growth, metrics.gross_profit_margin, metrics.operating_margin, metrics.net_margin,
        metrics.ebitda_margin, metrics.roe, metrics.roa, metrics.current_ratio, metrics.debt_to_equity,
        metrics.free_cash_flow,
    ]
    return all(f.value is None for f in fields)


def valuation_is_unavailable(intelligence: DealIntelligence) -> bool:
    """Valuation is available only when the TARGET itself has computed
    values (a comps position or a valid DCF). Peer medians alone don't
    count: with a populated universe they exist even for a company with no
    data of its own, which would let the LLM write valuation prose about
    nothing."""
    comps = intelligence.comparable_companies
    comps_has_target_data = comps is not None and any(
        pos.target_value is not None for pos in comps.positioning
    )
    dcf_unavailable = intelligence.dcf is None or not intelligence.dcf.valid
    return (not comps_has_target_data) and dcf_unavailable


def transaction_is_unavailable(intelligence: DealIntelligence) -> bool:
    return intelligence.deal_scenario is None


def synergy_is_unavailable(intelligence: DealIntelligence) -> bool:
    return intelligence.synergies is None


def _render_financial_facts(metrics: CompanyFinancialMetrics) -> str:
    lines = [
        _metric_line("revenue_growth", metrics.revenue_growth),
        _metric_line("gross_profit_margin", metrics.gross_profit_margin),
        _metric_line("operating_margin", metrics.operating_margin),
        _metric_line("net_margin", metrics.net_margin),
        _metric_line("ebitda_margin", metrics.ebitda_margin),
        _metric_line("roe", metrics.roe),
        _metric_line("roa", metrics.roa),
        _metric_line("current_ratio", metrics.current_ratio),
        _metric_line("debt_to_equity", metrics.debt_to_equity),
        _metric_line("free_cash_flow", metrics.free_cash_flow),
    ]
    return "\n".join(lines)


def _render_valuation_facts(comps: ComparableCompaniesResult | None, dcf: DCFResult | None) -> str:
    lines: list[str] = []
    if comps is None:
        lines.append("- Comparable companies: not computed")
    else:
        lines.append(f"- Comparable companies: {comps.peer_count} peers selected")
        for stat in comps.peer_statistics:
            median = stat.median if stat.median is not None else f"unavailable ({stat.reason})"
            lines.append(f"  - {stat.metric} peer median: {median}")
        for pos in comps.positioning:
            if pos.target_value is None:
                lines.append(f"  - target {pos.metric}: unavailable ({pos.reason})")
            else:
                lines.append(f"  - target {pos.metric}: {pos.target_value} (percentile {pos.percentile_rank})")

    if dcf is None:
        lines.append("- DCF: not computed (no assumptions provided)")
    elif not dcf.valid:
        lines.append(f"- DCF: unavailable ({dcf.error})")
    else:
        lines.append(f"- DCF enterprise_value: {dcf.enterprise_value}")
        lines.append(f"- DCF equity_value: {dcf.equity_value.value if dcf.equity_value.value is not None else f'unavailable ({dcf.equity_value.reason})'}")
    return "\n".join(lines)


def _render_transaction_facts(scenario: DealScenarioResult | None) -> str:
    if scenario is None:
        return "- Transaction scenario: not provided"
    lines = [
        f"- equity_purchase_price: {scenario.deal.equity_purchase_price}",
        f"- transaction_value: {scenario.transaction_value}",
        f"- pro_forma_net_income: {scenario.pro_forma_net_income.value if scenario.pro_forma_net_income.value is not None else 'unavailable'}",
        f"- pro_forma_eps: {scenario.pro_forma_eps.value if scenario.pro_forma_eps.value is not None else 'unavailable'}",
        f"- eps_accretion_dilution_percent: {scenario.eps_accretion_dilution_percent.value if scenario.eps_accretion_dilution_percent.value is not None else 'unavailable'}",
    ]
    return "\n".join(lines)


def _render_synergy_facts(synergies: SynergySimulationResult | None) -> str:
    if synergies is None:
        return "- Synergies: not provided"
    lines = [f"- projection_years: {synergies.projection_years}", f"- run_rate_by_category: {synergies.total_run_rate_by_category}"]
    for i, total in enumerate(synergies.total_tax_effected_synergy_by_year, start=1):
        value = total.value if total.value is not None else f"unavailable ({total.reason})"
        lines.append(f"- year {i} tax-effected synergy: {value}")
    return "\n".join(lines)


def available_fact_labels(facts_text: str) -> set[str]:
    """Labels of facts that actually have a value, parsed from the rendered
    facts block - the whitelist a reasoning step may cite."""
    labels: set[str] = set()
    for line in facts_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- ") or ":" not in stripped:
            continue
        label, _, rest = stripped[2:].partition(":")
        if rest.strip().startswith(("unavailable", "not ")):
            continue
        labels.add(label.strip())
    return labels


def validate_reasoning_chain(llm_steps, facts_text: str, evidence) -> list[ReasoningStep]:
    """Keeps a step only if it rests on at least one real, available fact or
    one really-retrieved evidence chunk; strips unknown fact labels and
    invalid evidence indices from the steps it keeps."""
    allowed = available_fact_labels(facts_text)
    validated: list[ReasoningStep] = []
    for step in llm_steps:
        facts = [f for f in dict.fromkeys(step.based_on_facts) if f in allowed]
        cited = validate_cited_indices(step.evidence_indices, evidence)
        if not facts and not cited:
            continue
        validated.append(
            ReasoningStep(step=step.step, conclusion=step.conclusion, based_on_facts=facts, citations=to_citations(cited))
        )
    return validated


def render_facts(intelligence: DealIntelligence) -> str:
    return (
        f"COMPANY: {intelligence.company.legal_name} (id={intelligence.company_id})\n\n"
        f"FINANCIAL METRICS:\n{_render_financial_facts(intelligence.financial_metrics)}\n\n"
        f"VALUATION:\n{_render_valuation_facts(intelligence.comparable_companies, intelligence.dcf)}\n\n"
        f"TRANSACTION:\n{_render_transaction_facts(intelligence.deal_scenario)}\n\n"
        f"SYNERGIES:\n{_render_synergy_facts(intelligence.synergies)}\n\n"
        f"DOCUMENTS: {intelligence.total_documents} uploaded, {intelligence.processed_documents} processed"
    )


def build_deal_intelligence(
    db: Session,
    *,
    company_id: int,
    peer_filters: PeerFilters | None = None,
    dcf_assumptions: DCFAssumptions | None = None,
    transaction_scenario: DealScenarioInputs | None = None,
    synergy_items: list[SynergyItem] | None = None,
    synergy_projection_years: int = 5,
    dd_question: str | None = None,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    provider: LLMProvider | None = None,
) -> DealIntelligence:
    company_orm = company_service.get_company(db, company_id)
    company = CompanyRead.model_validate(company_orm)

    from app.services.financial_analysis_service import compute_company_metrics

    financial_metrics = compute_company_metrics(db, company_id)

    methodology_notes = [
        "Every figure in this report is computed by the same deterministic Python services used elsewhere "
        "in DealRoom AI (M1-M6) - the AI layer only writes narrative commentary on top of them, never a new number.",
    ]

    comparable_companies: ComparableCompaniesResult | None = None
    try:
        comparable_companies = build_comparable_companies_analysis(db, company_id, peer_filters)
    except Exception as exc:  # noqa: BLE001 - comps are optional context; a failure here must not fail the whole report
        methodology_notes.append(f"Comparable companies analysis could not be computed: {exc}")

    dcf: DCFResult | None = None
    if dcf_assumptions is not None:
        dcf = run_dcf(db, company_id, dcf_assumptions)
    else:
        methodology_notes.append("DCF was not computed - no DCF assumptions were provided in the request.")

    deal_scenario: DealScenarioResult | None = None
    if transaction_scenario is not None:
        deal_scenario = build_deal_scenario(db, transaction_scenario)
    else:
        methodology_notes.append("No transaction scenario was provided - deal model/pro forma/accretion sections are unavailable.")

    synergies: SynergySimulationResult | None = None
    if synergy_items:
        synergies = simulate_synergies(synergy_items, synergy_projection_years)
    else:
        methodology_notes.append("No synergy items were provided - synergy section is unavailable.")

    _, total_documents = deal_document_service.list_documents(db, company_id=company_id, page=1, page_size=1)
    processed_items, _ = deal_document_service.list_documents(db, company_id=company_id, page=1, page_size=1000)
    processed_documents = sum(1 for d in processed_items if d.status == "processed")

    dd_summary = build_summary(db, company_id=company_id, document_type=document_type, provider=provider)
    risk_extraction = extract_risks(db, company_id=company_id, document_type=document_type, provider=provider)

    dd_answer: DueDiligenceAnswer | None = None
    if dd_question:
        dd_answer = answer_question(
            db, company_id=company_id, question=dd_question, document_type=document_type,
            document_id=document_id, top_k=top_k, provider=provider,
        )

    return DealIntelligence(
        company_id=company_id,
        company=company,
        financial_metrics=financial_metrics,
        comparable_companies=comparable_companies,
        dcf=dcf,
        deal_scenario=deal_scenario,
        synergies=synergies,
        total_documents=total_documents,
        processed_documents=processed_documents,
        dd_summary=dd_summary,
        dd_answer=dd_answer,
        risk_extraction=risk_extraction,
        methodology_notes=methodology_notes,
    )


def generate_deal_analysis(
    db: Session,
    *,
    company_id: int,
    peer_filters: PeerFilters | None = None,
    dcf_assumptions: DCFAssumptions | None = None,
    transaction_scenario: DealScenarioInputs | None = None,
    synergy_items: list[SynergyItem] | None = None,
    synergy_projection_years: int = 5,
    dd_question: str | None = None,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    provider: LLMProvider | None = None,
    intelligence_facts: str | None = None,
) -> DealAnalystResult:
    provider = provider or get_llm_provider()

    intelligence = build_deal_intelligence(
        db, company_id=company_id, peer_filters=peer_filters, dcf_assumptions=dcf_assumptions,
        transaction_scenario=transaction_scenario, synergy_items=synergy_items,
        synergy_projection_years=synergy_projection_years, dd_question=dd_question,
        document_type=document_type, document_id=document_id, top_k=top_k, provider=provider,
    )

    dd_evidence = intelligence.dd_answer.evidence if intelligence.dd_answer else []
    evidence_text = render_evidence(
        [(e.document_title, e.document_type, e.page_start, e.page_end, e.text) for e in dd_evidence]
    )
    facts_text = render_facts(intelligence)
    if intelligence_facts:
        facts_text += "\n\n" + intelligence_facts

    llm_output, error = run_grounded_extraction(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_message=build_user_message(facts_text, evidence_text),
        output_schema=LLMDealAnalystOutput,
    )

    if error is not None:
        return DealAnalystResult(
            company_id=company_id, key_observations="", financial_observations="", valuation_observations="",
            transaction_observations="", synergy_observations="", dd_observations="",
            risks=intelligence.risk_extraction.risks, information_gaps=intelligence.dd_summary.information_gaps,
            follow_up_questions=intelligence.dd_summary.follow_up_questions, citations=[], evidence=dd_evidence,
            intelligence=intelligence, grounding_status="provider_error", model_name=None, error=error,
        )

    validated_evidence = validate_cited_indices(llm_output.cited_evidence_indices, dd_evidence)
    citations = to_citations(validated_evidence)
    dd_grounding_status = downgrade_ungrounded_claims(llm_output.grounding_assessment, citations)

    financial_all_unavailable = financial_metrics_all_unavailable(intelligence.financial_metrics)
    valuation_unavailable = valuation_is_unavailable(intelligence)
    transaction_unavailable = transaction_is_unavailable(intelligence)
    synergy_unavailable = synergy_is_unavailable(intelligence)

    return DealAnalystResult(
        company_id=company_id,
        key_observations=llm_output.key_observations,
        financial_observations=UNAVAILABLE_NO_DATA if financial_all_unavailable else llm_output.financial_observations,
        valuation_observations=UNAVAILABLE_NO_DATA if valuation_unavailable else llm_output.valuation_observations,
        transaction_observations=UNAVAILABLE_NO_DATA if transaction_unavailable else llm_output.transaction_observations,
        synergy_observations=UNAVAILABLE_NO_DATA if synergy_unavailable else llm_output.synergy_observations,
        reasoning_chain=validate_reasoning_chain(llm_output.reasoning_chain, facts_text, dd_evidence),
        dd_observations=llm_output.dd_observations if dd_grounding_status != "insufficient_evidence" else "",
        risks=intelligence.risk_extraction.risks,
        information_gaps=intelligence.dd_summary.information_gaps,
        follow_up_questions=intelligence.dd_summary.follow_up_questions,
        citations=citations,
        evidence=dd_evidence,
        intelligence=intelligence,
        grounding_status=dd_grounding_status,
        model_name=provider.model_name,
    )
