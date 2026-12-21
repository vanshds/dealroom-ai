"""Autonomous DD Investigator.

A bounded, hypothesis-driven loop over the deal's linked documents and the
deterministic financial engines:

    PLAN -> SEARCH -> EXTRACT -> CROSS-CHECK -> QUANTIFY -> CHALLENGE
         -> CLASSIFY -> FOLLOW-UP -> FINALIZE

Guarantees:
- bounded: max_iterations (hard cap), max hypotheses per iteration and an LLM
  call budget; an LLM provider failure trips a circuit breaker for the run;
- evidence-backed: a finding exists only if it has at least one citation that
  was really retrieved (or a deterministic data point); model-cited indices
  are validated against the evidence the model was shown;
- deterministic numbers: exposure is computed from database figures (never
  an LLM estimate, never a probability); evidence strength and final
  severity come from evidence_scoring_service;
- honest state: PROVIDER_ERROR / RETRIEVAL_ERROR / NO_EVIDENCE are reported
  distinctly and never collapsed into "no findings".
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_document import DealDocument
from app.models.deal_intelligence import (
    ClaimContradiction,
    Investigation,
    InvestigationFinding,
    InvestigationStep,
)
from app.models.deal_scenario import DealScenario
from app.prompts import evidence_block
from app.prompts.investigation import (
    EVALUATION_SYSTEM_PROMPT,
    PLAN_SYSTEM_PROMPT,
    build_evaluation_message,
    build_plan_message,
)
from app.schemas.ai_state import resolve_final_state
from app.schemas.document_retrieval import RetrievalResult
from app.schemas.investigation import (
    INVESTIGATION_CATEGORIES,
    FindingRead,
    InvestigationConfig,
    InvestigationDetail,
    LLMHypothesisEvaluation,
    LLMPlanAdditions,
    StepRead,
)
from app.services.claim_extraction_service import METRIC_LABELS, METRIC_UNITS, extract_claims_from_text
from app.services.deal_truth_service import get_deal_truth, run_deal_truth
from app.services.document_retrieval_service import search_by_text
from app.services.due_diligence_service import run_grounded_extraction
from app.services.evidence_scoring_service import classify_severity, score_evidence
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_data_access import latest_annual_values
from app.services.number_format import format_amount
from app.services.investigation_catalog import CATALOG, DRILL_DOWNS, Hypothesis
from app.services.llm_provider import LLMProvider, get_llm_provider

_QUOTE_LIMIT = 320
_CONTRADICTION_CATEGORY = {
    "revenue_growth": "valuation", "synergies": "synergy", "net_debt": "financial", "total_debt": "financial",
    "customer_concentration": "customer", "retention": "customer", "churn": "customer",
}


# ---------------------------------------------------------------------------
# Working types
# ---------------------------------------------------------------------------


@dataclass
class _Candidate:
    """A finding before challenge/classification/persistence."""

    category: str
    title: str
    description: str
    suggested_severity: str | None
    affected_metric: str | None
    supporting: list[dict]
    contradictory: list[dict]
    missing_information: list[str]
    follow_ups: list[str]
    origin: str
    hypothesis_key: str | None = None
    exposure: dict | None = None
    corroborated_by_data: bool = False
    exposure_ratio: Decimal | None = None
    explicit_figure: bool = False


@dataclass
class _RunState:
    provider: LLMProvider
    config: InvestigationConfig
    deal: Deal
    document_ids: list[int]
    deal_facts: str
    latest_revenue: Decimal | None
    llm_calls_left: int
    llm_tripped: bool = False
    had_provider_error: bool = False
    had_retrieval_error: bool = False
    had_evidence: bool = False
    provider_error_message: str | None = None
    dropped_without_citation: int = 0
    seen_titles: set[tuple[str, str]] = field(default_factory=set)

    def can_use_llm(self) -> bool:
        return self.config.use_llm and not self.llm_tripped and self.llm_calls_left > 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _citation_from_result(result: RetrievalResult) -> dict:
    text = " ".join(result.text.split())
    return {
        "document_id": result.document_id,
        "chunk_id": result.chunk_id,
        "document_title": result.document_title,
        "document_type": result.document_type,
        "page_start": result.page_start,
        "page_end": result.page_end,
        "quote": text[:_QUOTE_LIMIT],
        "similarity_score": round(result.similarity_score, 4),
    }


def _record_step(
    db: Session, investigation: Investigation, iteration: int, phase: str, description: str, *,
    category: str | None = None, state: str = "COMPLETED", detail: dict | None = None,
) -> None:
    db.add(
        InvestigationStep(
            investigation_id=investigation.id, iteration=iteration, phase=phase, category=category,
            description=description, state=state, detail=detail or {},
        )
    )
    db.flush()


def _deal_facts(db: Session, deal: Deal) -> tuple[str, Decimal | None]:
    target = deal.target_company
    metrics = compute_company_metrics(db, deal.target_company_id)
    _period, values = latest_annual_values(db, deal.target_company_id)

    def fmt(result) -> str:
        if result is None or result.value is None:
            return "unavailable"
        return str(result.value)

    lines = [
        f"Target: {target.legal_name} (sector: {target.sector or 'unknown'}, industry: {target.industry or 'unknown'})",
        f"Deal type: {deal.deal_type}",
        f"revenue_growth: {fmt(metrics.revenue_growth)}",
        f"operating_margin: {fmt(metrics.operating_margin)}",
        f"net_debt: {fmt(metrics.net_debt)}",
        f"free_cash_flow: {fmt(metrics.free_cash_flow)}",
    ]
    return "\n".join(lines), values.get("revenue")


def _linked_document_ids(db: Session, deal_id: int) -> list[int]:
    return list(
        db.scalars(
            select(DealDocument.id).where(DealDocument.deal_id == deal_id, DealDocument.status == "processed")
        ).all()
    )


def _select_hypotheses(config: InvestigationConfig) -> list[Hypothesis]:
    wanted = set(config.categories) if config.categories else set(INVESTIGATION_CATEGORIES)
    return [h for h in CATALOG if h.category in wanted]


def _search(state: _RunState, db: Session, query: str, top_k: int) -> list[RetrievalResult]:
    if not state.document_ids:
        return []
    return search_by_text(
        db, company_id=state.deal.target_company_id, query_text=query, top_k=top_k, document_ids=state.document_ids
    )


# ---------------------------------------------------------------------------
# Deterministic data-driven candidates (financial engines, scenarios)
# ---------------------------------------------------------------------------


def _data_candidates(db: Session, deal: Deal) -> list[_Candidate]:
    candidates: list[_Candidate] = []
    metrics = compute_company_metrics(db, deal.target_company_id)
    period = metrics.latest_period
    as_of = f"FY{period.fiscal_year}" if period else None

    def data_citation(metric: str, value) -> dict:
        return {"source": "database", "metric": metric, "value": str(value), "period": as_of,
                "company_id": deal.target_company_id}

    growth = metrics.revenue_growth.value
    if growth is not None and Decimal(growth) < 0:
        candidates.append(_Candidate(
            category="financial", title=f"Revenue declined {abs(Decimal(growth) * 100):.1f}% year over year",
            description="Reported annual revenue fell versus the prior year according to SEC filings.",
            suggested_severity="high", affected_metric="revenue_growth",
            supporting=[data_citation("revenue_growth", growth)], contradictory=[],
            missing_information=["Drivers of the revenue decline (volume, price, divestitures, FX)"],
            follow_ups=["Provide a revenue bridge explaining the year-over-year decline by driver."],
            origin="financial_data", corroborated_by_data=True,
            exposure={"type": "revenue_growth", "value": str(growth), "display": format_amount(growth, "ratio"), "basis": "deterministic financial engine"},
        ))
    fcf = metrics.free_cash_flow.value
    if fcf is not None and Decimal(fcf) < 0:
        candidates.append(_Candidate(
            category="financial", title="Free cash flow is negative",
            description="Operating cash flow after capital expenditures was negative in the latest annual period.",
            suggested_severity="high", affected_metric="free_cash_flow",
            supporting=[data_citation("free_cash_flow", fcf)], contradictory=[],
            missing_information=["Capex split between maintenance and growth", "Working-capital movements"],
            follow_ups=["Provide a free cash flow bridge and the maintenance vs growth capex split."],
            origin="financial_data", corroborated_by_data=True,
            exposure={"type": "free_cash_flow", "amount": str(fcf), "display": format_amount(fcf), "basis": "deterministic financial engine"},
        ))
    leverage = metrics.debt_to_equity.value
    if leverage is not None and Decimal(leverage) > 2:
        net_debt = metrics.net_debt.value if metrics.net_debt else None
        candidates.append(_Candidate(
            category="financial", title=f"High leverage: debt-to-equity of {Decimal(leverage):.2f}x",
            description="Total debt is more than twice stockholders' equity in the latest annual period.",
            suggested_severity="medium", affected_metric="debt_to_equity",
            supporting=[data_citation("debt_to_equity", leverage)], contradictory=[],
            missing_information=["Debt maturity schedule and covenants"],
            follow_ups=["Provide the debt maturity profile, covenants and any change-of-control repayment triggers."],
            origin="financial_data", corroborated_by_data=True,
            exposure={"type": "net_debt", "amount": str(net_debt), "display": format_amount(net_debt),
                      "basis": "deterministic financial engine"} if net_debt is not None else None,
        ))

    scenarios = db.scalars(select(DealScenario).where(DealScenario.deal_id == deal.id).order_by(DealScenario.id)).all()
    for scenario in scenarios:
        results = scenario.results or {}
        eps = (results.get("eps_accretion_dilution_percent") or {}).get("value")
        if eps is not None and Decimal(str(eps)) < 0:
            candidates.append(_Candidate(
                category="transaction_structure",
                title=f"Scenario '{scenario.name}' is EPS-dilutive ({Decimal(str(eps)) * 100:.1f}%)",
                description="The deterministic deal model shows pro forma EPS below standalone EPS under this scenario's inputs.",
                suggested_severity="high", affected_metric="eps_accretion_dilution_percent",
                supporting=[{"source": "scenario", "scenario_id": scenario.id, "metric": "eps_accretion_dilution_percent",
                             "value": str(eps)}],
                contradictory=[],
                missing_information=["Synergy and financing assumptions needed to reach break-even"],
                follow_ups=["Confirm the financing and synergy assumptions that would make the deal accretive."],
                origin="financial_data", corroborated_by_data=True,
                exposure={"type": "eps_dilution_percent", "value": str(eps), "display": format_amount(eps, "ratio"), "basis": f"deal scenario '{scenario.name}'"},
            ))
        realized = results.get("realized_synergies_after_tax")
        pro_forma = (results.get("pro_forma_net_income") or {}).get("value")
        if realized and pro_forma and Decimal(str(pro_forma)) > 0:
            share = Decimal(str(realized)) / Decimal(str(pro_forma))
            if share > Decimal("0.25"):
                candidates.append(_Candidate(
                    category="synergy",
                    title=f"Pro forma earnings depend on synergies ({share * 100:.0f}% of pro forma net income)",
                    description="After-tax realized synergies make up a large share of pro forma net income in this scenario.",
                    suggested_severity="medium", affected_metric="synergies",
                    supporting=[{"source": "scenario", "scenario_id": scenario.id, "metric": "synergy_share_of_net_income",
                                 "value": str(share)}],
                    contradictory=[],
                    missing_information=["Evidence supporting the synergy realization schedule"],
                    follow_ups=["Provide the bottom-up synergy build and realization timing."],
                    origin="financial_data", corroborated_by_data=True, exposure_ratio=share,
                    exposure={"type": "synergy_share_of_pro_forma_net_income", "value": str(share), "display": format_amount(share, "ratio"),
                              "basis": f"deal scenario '{scenario.name}'"},
                ))
    return candidates


def _contradiction_candidates(db: Session, deal_id: int) -> list[_Candidate]:
    candidates: list[_Candidate] = []
    rows = db.scalars(
        select(ClaimContradiction).where(
            ClaimContradiction.deal_id == deal_id, ClaimContradiction.severity.in_(("high", "medium"))
        )
    ).all()
    for row in rows:
        label = METRIC_LABELS.get(row.metric, row.metric)
        citations = [c["citation"] for c in row.comparison if c.get("citation")]
        values = [Decimal(c["value"]) for c in row.comparison if c.get("value") not in (None, "None")]
        spread = max(values) - min(values) if len(values) >= 2 else None
        sides = "; ".join(f"{c['source']} → {c['display']}" for c in row.comparison)
        candidates.append(_Candidate(
            category=_CONTRADICTION_CATEGORY.get(row.metric, "financial"),
            title=f"Sources disagree on {label.lower()}" + (f" ({row.period})" if row.period else ""),
            description=f"Cross-source check found differing figures: {sides}. DealRoom does not decide which is correct.",
            suggested_severity="high" if row.severity == "high" else "medium", affected_metric=row.metric,
            supporting=citations, contradictory=[],
            missing_information=[row.implication] if row.implication else [],
            follow_ups=[row.follow_up_question] if row.follow_up_question else [],
            origin="deal_truth", corroborated_by_data=any(c["source_type"] == "database" for c in row.comparison),
            exposure={"type": "claim_spread", "amount": str(spread), "display": format_amount(spread, METRIC_UNITS.get(row.metric, "usd")), "metric": row.metric,
                      "basis": "difference between the highest and lowest claimed figure"} if spread is not None else None,
        ))
    return candidates


# ---------------------------------------------------------------------------
# EXTRACT: deterministic extractor + LLM evaluation
# ---------------------------------------------------------------------------


def _extract_customer_concentration(
    state: _RunState, hypothesis: Hypothesis, supporting: list[RetrievalResult], contra: list[RetrievalResult]
) -> _Candidate | None:
    found: list[tuple[Decimal, RetrievalResult, str]] = []
    for result in supporting:
        for claim in extract_claims_from_text(result.text):
            if claim.metric == "customer_concentration":
                found.append((claim.value, result, claim.quote))
    if not found:
        return None
    top_value, top_result, top_quote = max(found, key=lambda item: item[0])
    supporting_citations = []
    seen_chunks: set[int] = set()
    for value, result, quote in found:
        if result.chunk_id in seen_chunks:
            continue
        seen_chunks.add(result.chunk_id)
        citation = _citation_from_result(result)
        citation["quote"] = quote[:_QUOTE_LIMIT]
        citation["extracted_value"] = str(value)
        supporting_citations.append(citation)

    contradictory = []
    for result in contra:
        for claim in extract_claims_from_text(result.text):
            if claim.metric == "customer_concentration" and top_value - claim.value > Decimal("0.10"):
                citation = _citation_from_result(result)
                citation["quote"] = claim.quote[:_QUOTE_LIMIT]
                citation["extracted_value"] = str(claim.value)
                contradictory.append(citation)
    exposure = None
    if state.latest_revenue:
        exposure = {
            "type": "revenue_exposed_to_customer_concentration",
            "amount": str((top_value * state.latest_revenue).quantize(Decimal("1"))),
            "display": format_amount(top_value * state.latest_revenue),
            "calculation": f"{format_amount(top_value, 'ratio')} (stated concentration) x {format_amount(state.latest_revenue)} (latest annual revenue, SEC)",
            "basis": "deterministic; the share is the document's figure, the revenue is from SEC filings. Not a loss estimate.",
        }
    return _Candidate(
        category=hypothesis.category,
        title=f"Customer concentration: top customers represent {top_value * 100:.0f}% of revenue",
        description=f"The documents state: \"{top_quote[:_QUOTE_LIMIT]}\"",
        suggested_severity="medium", affected_metric="customer_concentration",
        supporting=supporting_citations, contradictory=contradictory,
        missing_information=list(hypothesis.required_info),
        follow_ups=[hypothesis.follow_up] if hypothesis.follow_up else [],
        origin="documents", hypothesis_key=hypothesis.key, exposure=exposure,
        exposure_ratio=top_value if state.latest_revenue else None, explicit_figure=True,
    )


_EXTRACTORS = {"customer_concentration": _extract_customer_concentration}


def _evaluate_with_llm(
    state: _RunState, hypothesis: Hypothesis, supporting: list[RetrievalResult], contra: list[RetrievalResult]
) -> tuple[_Candidate | None, str | None]:
    """Returns (candidate, error). A provider error trips the circuit breaker."""
    state.llm_calls_left -= 1
    combined = supporting + contra
    support_block = "\n\n".join(
        evidence_block(i, r.document_title, r.document_type, r.page_start, r.page_end, r.text)
        for i, r in enumerate(supporting)
    )
    contra_block = "\n\n".join(
        evidence_block(len(supporting) + i, r.document_title, r.document_type, r.page_start, r.page_end, r.text)
        for i, r in enumerate(contra)
    )
    evaluation, error = run_grounded_extraction(
        state.provider,
        system_prompt=EVALUATION_SYSTEM_PROMPT,
        user_message=build_evaluation_message(
            deal_facts=state.deal_facts, hypothesis_title=hypothesis.title, category=hypothesis.category,
            supporting_block=support_block, contradictory_block=contra_block,
        ),
        output_schema=LLMHypothesisEvaluation,
    )
    if error is not None:
        state.llm_tripped = True
        state.had_provider_error = True
        state.provider_error_message = state.provider_error_message or error
        return None, error
    assert evaluation is not None
    if evaluation.assessment not in ("supported", "partially_supported"):
        return None, None

    def valid(indices: list[int]) -> list[dict]:
        out, seen = [], set()
        for index in indices:
            if 0 <= index < len(combined) and index not in seen:
                seen.add(index)
                out.append(_citation_from_result(combined[index]))
        return out

    supporting_citations = valid(evaluation.supporting_evidence_indices)
    if not supporting_citations:
        state.dropped_without_citation += 1  # a claimed finding with no valid citation is never persisted
        return None, None
    contradictory = [
        c for c in valid(evaluation.contradicting_evidence_indices)
        if c["chunk_id"] not in {s["chunk_id"] for s in supporting_citations}
    ]
    follow_ups = [q for q in evaluation.follow_up_questions if q.strip()]
    if hypothesis.follow_up and hypothesis.follow_up not in follow_ups:
        follow_ups.append(hypothesis.follow_up)
    return _Candidate(
        category=hypothesis.category,
        title=(evaluation.title or hypothesis.title)[:300],
        description=evaluation.description or hypothesis.title,
        suggested_severity=evaluation.suggested_severity, affected_metric=evaluation.affected_metric,
        supporting=supporting_citations, contradictory=contradictory,
        missing_information=[m for m in evaluation.missing_information if m.strip()] or list(hypothesis.required_info),
        follow_ups=follow_ups, origin="documents", hypothesis_key=hypothesis.key,
    ), None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def _plan_additions(state: _RunState, db: Session, investigation: Investigation, base: list[Hypothesis]) -> list[Hypothesis]:
    if not state.can_use_llm():
        return []
    state.llm_calls_left -= 1
    titles = list(db.scalars(select(DealDocument.title).where(DealDocument.id.in_(state.document_ids))).all()) if state.document_ids else []
    additions, error = run_grounded_extraction(
        state.provider,
        system_prompt=PLAN_SYSTEM_PROMPT,
        user_message=build_plan_message(
            deal_facts=state.deal_facts, document_titles=titles, categories=list(INVESTIGATION_CATEGORIES),
            existing_titles=[h.title for h in base],
        ),
        output_schema=LLMPlanAdditions,
    )
    if error is not None:
        state.llm_tripped = True
        state.had_provider_error = True
        state.provider_error_message = state.provider_error_message or error
        _record_step(db, investigation, 1, "PLAN", "AI hypothesis suggestions failed", state="PROVIDER_ERROR",
                     detail={"error": error[:300]})
        return []
    extra: list[Hypothesis] = []
    existing = {h.title.lower() for h in base}
    for i, item in enumerate((additions.hypotheses if additions else [])[:5]):
        if item.category not in INVESTIGATION_CATEGORIES or not item.query.strip() or item.title.lower() in existing:
            continue
        extra.append(Hypothesis(
            key=f"ai_{i}", category=item.category, title=item.title[:200], query=item.query,
            contra_query=f"no evidence of {item.title}",
        ))
    return extra


def _process_hypothesis(
    state: _RunState, db: Session, investigation: Investigation, iteration: int, hypothesis: Hypothesis
) -> _Candidate | None:
    supporting: list[RetrievalResult] = []
    contra: list[RetrievalResult] = []
    try:
        supporting = _search(state, db, hypothesis.query, state.config.top_k)
        contra = _search(state, db, hypothesis.contra_query, 3) if supporting else []
        supporting_ids = {r.chunk_id for r in supporting}
        contra = [r for r in contra if r.chunk_id not in supporting_ids]
        if supporting:
            state.had_evidence = True
        _record_step(db, investigation, iteration, "SEARCH", f"Searched documents: {hypothesis.title}",
                     category=hypothesis.category,
                     detail={"hypothesis": hypothesis.key, "supporting_hits": len(supporting), "contradictory_hits": len(contra),
                             "document_scope": len(state.document_ids)})
    except Exception as exc:  # noqa: BLE001 - one failed search must not abort the investigation
        state.had_retrieval_error = True
        _record_step(db, investigation, iteration, "SEARCH", f"Search failed: {hypothesis.title}",
                     category=hypothesis.category, state="RETRIEVAL_ERROR",
                     detail={"hypothesis": hypothesis.key, "error": type(exc).__name__})
        return None

    if not supporting:
        _record_step(db, investigation, iteration, "EXTRACT", f"No evidence found: {hypothesis.title}",
                     category=hypothesis.category, state="NO_EVIDENCE", detail={"hypothesis": hypothesis.key})
        return None

    candidate: _Candidate | None = None
    method = None
    extractor = _EXTRACTORS.get(hypothesis.extractor or "")
    if extractor is not None:
        candidate = extractor(state, hypothesis, supporting, contra)
        method = "deterministic_extractor" if candidate else None

    if candidate is None:
        if state.can_use_llm():
            candidate, error = _evaluate_with_llm(state, hypothesis, supporting, contra)
            method = "llm_evaluation"
            if error is not None:
                _record_step(db, investigation, iteration, "EXTRACT", f"AI evaluation failed: {hypothesis.title}",
                             category=hypothesis.category, state="PROVIDER_ERROR",
                             detail={"hypothesis": hypothesis.key, "error": error[:300]})
                return None
        else:
            _record_step(db, investigation, iteration, "EXTRACT",
                         f"Not evaluated (no AI available for free-text assessment): {hypothesis.title}",
                         category=hypothesis.category,
                         state="PROVIDER_ERROR" if state.had_provider_error else "COMPLETED",
                         detail={"hypothesis": hypothesis.key, "evidence_retrieved": len(supporting),
                                 "reason": "provider unavailable or budget exhausted" if state.config.use_llm else "AI disabled"})
            return None

    _record_step(db, investigation, iteration, "EXTRACT",
                 f"{'Hypothesis supported' if candidate else 'Hypothesis not supported by the evidence'}: {hypothesis.title}",
                 category=hypothesis.category, detail={"hypothesis": hypothesis.key, "method": method,
                                                       "supported": candidate is not None})
    return candidate


def _finalize_candidate(candidate: _Candidate) -> tuple[str, str]:
    strength = score_evidence(
        candidate.supporting, candidate.contradictory, corroborated_by_data=candidate.corroborated_by_data,
        explicit_figure=candidate.explicit_figure,
    )
    severity = classify_severity(
        suggested=candidate.suggested_severity, category=candidate.category, evidence_strength=strength,
        exposure_ratio=candidate.exposure_ratio,
    )
    return strength, severity


def run_investigation(
    db: Session,
    deal_id: int,
    config: InvestigationConfig | None = None,
    *,
    provider: LLMProvider | None = None,
) -> InvestigationDetail:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    config = config or InvestigationConfig()
    provider = provider or get_llm_provider()

    investigation = Investigation(
        deal_id=deal_id, state="RUNNING", max_iterations=config.max_iterations, config=config.model_dump(),
        started_at=datetime.datetime.now(datetime.timezone.utc), model_name=getattr(provider, "model_name", None),
    )
    db.add(investigation)
    db.commit()  # visible as RUNNING immediately

    try:
        _run(db, deal, investigation, config, provider)
    except Exception as exc:  # noqa: BLE001 - an unexpected bug must leave a FAILED run, not a stuck RUNNING one
        db.rollback()
        investigation = db.get(Investigation, investigation.id)
        investigation.state = "FAILED"
        investigation.error = f"{type(exc).__name__}: {exc}"[:500]
        investigation.completed_at = datetime.datetime.now(datetime.timezone.utc)
        db.commit()
    return get_investigation(db, deal_id, investigation.id)


def _run(db: Session, deal: Deal, investigation: Investigation, config: InvestigationConfig, provider: LLMProvider) -> None:
    deal_facts, latest_revenue = _deal_facts(db, deal)
    state = _RunState(
        provider=provider, config=config, deal=deal, document_ids=_linked_document_ids(db, deal.id),
        deal_facts=deal_facts, latest_revenue=latest_revenue, llm_calls_left=config.max_llm_calls,
    )

    # CROSS-CHECK source: make sure Deal Truth has been evaluated for this deal.
    truth = get_deal_truth(db, deal.id)
    if truth.total_claims == 0:
        run_deal_truth(db, deal.id)

    candidates: list[_Candidate] = []
    hypotheses = _select_hypotheses(config)
    executed_keys: set[str] = set()
    iteration = 0

    while iteration < config.max_iterations:
        iteration += 1
        if iteration == 1:
            extra = _plan_additions(state, db, investigation, hypotheses)
            batch = (hypotheses + extra)[: config.max_hypotheses_per_iteration]
            _record_step(db, investigation, 1, "PLAN",
                         f"Planned {len(batch)} hypotheses across {len({h.category for h in batch})} categories",
                         detail={"hypotheses": [h.key for h in batch], "ai_suggested": [h.key for h in extra if h in batch],
                                 "documents_in_scope": len(state.document_ids)})
        else:
            batch = [h for h in _drill_downs(candidates, 100) if h.key not in executed_keys][: config.max_hypotheses_per_iteration]
            if not batch:
                _record_step(db, investigation, iteration, "PLAN", "No further hypotheses to drill into; stopping early",
                             detail={"stopped_early": True})
                iteration -= 1
                break
            _record_step(db, investigation, iteration, "PLAN", f"Drilling into {len(batch)} follow-up hypotheses",
                         detail={"hypotheses": [h.key for h in batch]})

        executed_keys.update(h.key for h in batch)
        new_candidates: list[_Candidate] = []
        if iteration == 1:
            data_found = _data_candidates(db, deal)
            new_candidates.extend(data_found)
            _record_step(db, investigation, 1, "EXTRACT", f"Deterministic data checks produced {len(data_found)} candidate findings",
                         detail={"origin": "financial_engines_and_scenarios"})

        for hypothesis in batch:
            candidate = _process_hypothesis(state, db, investigation, iteration, hypothesis)
            if candidate is not None:
                new_candidates.append(candidate)

        if iteration == 1:
            contradiction_found = _contradiction_candidates(db, deal.id)
            new_candidates.extend(contradiction_found)
            _record_step(db, investigation, 1, "CROSS-CHECK",
                         f"Deal Truth cross-check produced {len(contradiction_found)} inconsistency findings",
                         detail={"contradictions_considered": len(contradiction_found)})
        else:
            _record_step(db, investigation, iteration, "CROSS-CHECK", "Re-checked drill-down evidence against first-pass findings")

        quantified = sum(1 for c in new_candidates if c.exposure)
        _record_step(db, investigation, iteration, "QUANTIFY",
                     f"Computed deterministic exposure for {quantified} of {len(new_candidates)} findings",
                     detail={"method": "database_figures_only", "no_probability_or_loss_estimates": True})
        before = len(new_candidates)
        new_candidates = [c for c in new_candidates if c.supporting]
        _record_step(db, investigation, iteration, "CHALLENGE",
                     f"Challenged {before} candidates; dropped {before - len(new_candidates)} without valid citations",
                     detail={"dropped_without_citation": state.dropped_without_citation})
        candidates.extend(new_candidates)
        _record_step(db, investigation, iteration, "CLASSIFY", f"Classified severity and evidence strength for {len(new_candidates)} findings")
        _record_step(db, investigation, iteration, "FOLLOW-UP",
                     f"Collected {sum(len(c.follow_ups) for c in new_candidates)} follow-up questions")
        investigation.iterations_run = iteration

    persisted = 0
    for candidate in candidates:
        key = (candidate.category, candidate.title)
        if key in state.seen_titles:
            continue
        state.seen_titles.add(key)
        strength, severity = _finalize_candidate(candidate)
        db.add(
            InvestigationFinding(
                investigation_id=investigation.id, deal_id=deal.id, category=candidate.category,
                title=candidate.title, description=candidate.description, severity=severity,
                evidence_strength=strength, financial_exposure=candidate.exposure,
                affected_metric=candidate.affected_metric, supporting_citations=candidate.supporting,
                contradictory_citations=candidate.contradictory,
                missing_information=list(dict.fromkeys(candidate.missing_information)),
                follow_up_questions=list(dict.fromkeys(candidate.follow_ups)),
                status="open", origin=candidate.origin,
            )
        )
        persisted += 1
    db.flush()

    final_state = resolve_final_state(
        produced_results=persisted > 0, had_provider_error=state.had_provider_error,
        had_retrieval_error=state.had_retrieval_error, had_evidence=state.had_evidence,
    )
    findings = db.scalars(select(InvestigationFinding).where(InvestigationFinding.investigation_id == investigation.id)).all()
    by_severity: dict[str, int] = {}
    for finding in findings:
        by_severity[finding.severity] = by_severity.get(finding.severity, 0) + 1
    investigation.summary = {
        "findings": len(findings),
        "by_severity": by_severity,
        "high_priority": by_severity.get("critical", 0) + by_severity.get("high", 0),
        "evidence_backed": sum(1 for f in findings if f.evidence_strength in ("strong", "moderate")),
        "contradictions": sum(1 for f in findings if f.origin == "deal_truth"),
        "missing_information_items": sum(len(f.missing_information) for f in findings),
        "open_questions": sum(len(f.follow_up_questions) for f in findings),
        "dropped_without_citation": state.dropped_without_citation,
        "documents_in_scope": len(state.document_ids),
        "llm_calls_used": config.max_llm_calls - state.llm_calls_left,
        "iterations_run": investigation.iterations_run,
    }
    _record_step(db, investigation, max(investigation.iterations_run, 1), "FINALIZE",
                 f"Investigation finished with {len(findings)} findings ({final_state})", state=final_state,
                 detail=investigation.summary)
    investigation.state = final_state
    investigation.error = state.provider_error_message[:500] if state.provider_error_message else None
    investigation.completed_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()


def _drill_downs(candidates: list[_Candidate], limit: int) -> list[Hypothesis]:
    batch: list[Hypothesis] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.origin != "documents" or not candidate.hypothesis_key:
            continue
        for follow_up in DRILL_DOWNS.get(candidate.hypothesis_key, ()):
            if follow_up.key not in seen:
                seen.add(follow_up.key)
                batch.append(follow_up)
    return batch[:limit]


# ---------------------------------------------------------------------------
# Read API
# ---------------------------------------------------------------------------


def get_investigation(db: Session, deal_id: int, investigation_id: int) -> InvestigationDetail:
    investigation = db.get(Investigation, investigation_id)
    if investigation is None or investigation.deal_id != deal_id:
        raise NotFoundError(f"Investigation {investigation_id} not found for deal {deal_id}.")
    steps = db.scalars(
        select(InvestigationStep).where(InvestigationStep.investigation_id == investigation_id).order_by(InvestigationStep.id)
    ).all()
    findings = db.scalars(
        select(InvestigationFinding).where(InvestigationFinding.investigation_id == investigation_id)
        .order_by(InvestigationFinding.id)
    ).all()
    detail = InvestigationDetail.model_validate(investigation)
    detail.steps = [StepRead.model_validate(s) for s in steps]
    detail.findings = [FindingRead.model_validate(f) for f in findings]
    return detail


def list_investigations(db: Session, deal_id: int) -> list[Investigation]:
    return list(
        db.scalars(select(Investigation).where(Investigation.deal_id == deal_id).order_by(Investigation.id.desc())).all()
    )


def latest_findings(db: Session, deal_id: int) -> list[InvestigationFinding]:
    """The deal's current findings: those of the most recent finished REAL
    investigation, plus items sent to DD from management meetings. The hidden
    container that holds meeting-sent items (config kind=meeting_import) is
    never mistaken for an investigation run."""
    runs = db.scalars(
        select(Investigation).where(Investigation.deal_id == deal_id, Investigation.state != "RUNNING").order_by(Investigation.id.desc())
    ).all()
    latest = next((r for r in runs if (r.config or {}).get("kind") != "meeting_import"), None)
    container_ids = [r.id for r in runs if (r.config or {}).get("kind") == "meeting_import"]
    run_ids = ([latest.id] if latest is not None else []) + container_ids
    if not run_ids:
        return []
    return list(
        db.scalars(
            select(InvestigationFinding).where(InvestigationFinding.investigation_id.in_(run_ids)).order_by(InvestigationFinding.id)
        ).all()
    )
