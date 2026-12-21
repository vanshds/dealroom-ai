"""Deal Memory / institutional intelligence.

Persists what was assumed, found and claimed on a deal, plus later actual
outcomes, and retrieves SIMILAR deals using structured filtering and
similarity over a numeric/categorical deal profile (plus semantic similarity
when real embeddings are configured).

Rules:
- nothing is fabricated: history exists only if deals were captured, and
  patterns are reported only with a sample size and a descriptive-only caveat;
- isolation: a deal's entries are visible to other deals only if it was
  captured with share_across_deals=True; a deal never sees its own entries
  as "similar deals"; a deal can always read its own entries;
- historical patterns are descriptive evidence, never proof that the current
  assumption is right.
"""

from __future__ import annotations

import math
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_intelligence import (
    Claim,
    ClaimContradiction,
    DealKnowledge,
    DealOutcome,
    InvestigationFinding,
    OpenRequest,
)
from app.models.deal_scenario import DealScenario
from app.schemas.deal_memory import (
    HistoricalPattern,
    MemoryCaptureRequest,
    MemoryCaptureResult,
    OutcomeCreate,
    OutcomeRead,
    SimilarDeal,
    SimilarDealsResponse,
    UserAssumption,
)
from app.services.ai_investigator_service import latest_findings
from app.services.embedding_service import get_embedding_provider
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_data_access import latest_annual_values
from app.services.number_format import format_amount

MIN_PATTERN_SAMPLE = 2
_CAVEAT = (
    "Descriptive historical evidence from the internal deal set only - it does not show that the current "
    "assumption is correct or achievable."
)

# --- profile --------------------------------------------------------------------

_CATEGORICAL = (("sector", Decimal("0.20")), ("industry", Decimal("0.15")), ("deal_type", Decimal("0.10")),
                ("geography", Decimal("0.05")), ("regulatory_profile", Decimal("0.05")))
_NUMERIC_LOG = (("deal_size", Decimal("0.12")), ("revenue", Decimal("0.10")), ("ebitda", Decimal("0.05")))
_NUMERIC_RATIO = (("valuation_multiple", Decimal("0.06")), ("leverage", Decimal("0.05")),
                  ("synergy_to_revenue", Decimal("0.05")), ("customer_concentration", Decimal("0.07")))


def _num(value) -> float | None:
    return None if value is None else float(value)


def build_deal_profile(db: Session, deal: Deal) -> dict:
    """Profile of a deal computed from live data (SEC figures via the
    deterministic engines, the latest saved scenario, claims and findings)."""
    target = deal.target_company
    metrics = compute_company_metrics(db, deal.target_company_id)
    _period, values = latest_annual_values(db, deal.target_company_id)
    revenue = values.get("revenue")
    scenario = db.scalars(select(DealScenario).where(DealScenario.deal_id == deal.id).order_by(DealScenario.id.desc())).first()

    deal_size = synergy_ratio = None
    if scenario is not None:
        results = scenario.results or {}
        deal_size = results.get("transaction_value")
        synergy = (scenario.inputs or {}).get("synergy_amount")
        if synergy is not None and revenue:
            synergy_ratio = Decimal(str(synergy)) / Decimal(revenue)

    ebitda = metrics.ebitda.value if metrics.ebitda is not None else None
    net_debt = metrics.net_debt.value if metrics.net_debt is not None else None
    leverage = (Decimal(net_debt) / Decimal(ebitda)) if (net_debt is not None and ebitda) else None

    concentration = db.scalars(
        select(Claim.value).where(Claim.deal_id == deal.id, Claim.metric == "customer_concentration", Claim.value.isnot(None))
    ).all()
    findings = latest_findings(db, deal.id)
    regulatory = sum(1 for f in findings if f.category in ("regulatory", "legal"))
    multiple = metrics.ev_to_ebitda.value if metrics.ev_to_ebitda is not None else None

    profile = {
        "sector": target.sector, "industry": target.industry, "deal_type": deal.deal_type, "geography": target.country,
        "deal_size": _num(deal_size), "revenue": _num(revenue), "ebitda": _num(ebitda),
        "valuation_multiple": _num(multiple), "leverage": _num(leverage), "synergy_to_revenue": _num(synergy_ratio),
        "customer_concentration": _num(max(concentration)) if concentration else None,
        "regulatory_profile": ("elevated" if regulatory >= 2 else "some" if regulatory == 1 else "none_identified") if findings else None,
    }
    return profile


def profile_similarity(a: dict, b: dict) -> tuple[float, list[str]]:
    """Structured similarity over the attributes BOTH profiles know, weights
    renormalised to those attributes. Returns (0..1, matched attribute names)."""
    total = Decimal(0)
    weight_sum = Decimal(0)
    matched: list[str] = []
    for key, weight in _CATEGORICAL:
        if a.get(key) is None or b.get(key) is None:
            continue
        weight_sum += weight
        if str(a[key]).lower() == str(b[key]).lower():
            total += weight
            matched.append(key)
    for key, weight in _NUMERIC_LOG:
        x, y = a.get(key), b.get(key)
        if not x or not y or x <= 0 or y <= 0:
            continue
        weight_sum += weight
        closeness = max(0.0, 1.0 - abs(math.log(x / y)) / math.log(5))
        total += weight * Decimal(str(closeness))
        if closeness >= 0.6:
            matched.append(key)
    for key, weight in _NUMERIC_RATIO:
        x, y = a.get(key), b.get(key)
        if x is None or y is None:
            continue
        weight_sum += weight
        scale = max(abs(x), abs(y), 1e-9)
        closeness = max(0.0, 1.0 - abs(x - y) / scale)
        total += weight * Decimal(str(closeness))
        if closeness >= 0.6:
            matched.append(key)
    if weight_sum == 0:
        return 0.0, []
    return float(total / weight_sum), matched


def _passes_structured_filter(current: dict, candidate: dict) -> bool:
    """Hard filter: when both deals' sector (or industry) are known they must
    match on at least one - similarity never crosses unrelated sectors."""
    sector_known = current.get("sector") and candidate.get("sector")
    industry_known = current.get("industry") and candidate.get("industry")
    if not sector_known and not industry_known:
        return True
    same_sector = bool(sector_known) and current["sector"].lower() == candidate["sector"].lower()
    same_industry = bool(industry_known) and current["industry"].lower() == candidate["industry"].lower()
    return same_sector or same_industry


def _profile_text(profile: dict) -> str:
    parts = [f"{k}: {v}" for k, v in profile.items() if v is not None]
    return "Deal profile - " + "; ".join(parts)


def _embeds_semantically(provider) -> bool:
    return not str(getattr(provider, "model", "")).startswith("dev-")


_fmt_amount = format_amount


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


# --- capture -----------------------------------------------------------------------


def _get_deal(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def capture_deal(db: Session, deal_id: int, request: MemoryCaptureRequest | None = None) -> MemoryCaptureResult:
    """Snapshots the deal into memory (replacing any previous snapshot of THIS
    deal). Entries are written only from persisted, real records."""
    request = request or MemoryCaptureRequest()
    deal = _get_deal(db, deal_id)
    db.execute(delete(DealKnowledge).where(DealKnowledge.deal_id == deal_id))

    profile = build_deal_profile(db, deal)
    entries: list[DealKnowledge] = []

    def add(kind: str, category: str | None, title: str, text: str, attributes: dict) -> None:
        entries.append(
            DealKnowledge(deal_id=deal_id, kind=kind, category=category, title=title[:300], text=text,
                          attributes=attributes, shareable=request.share_across_deals)
        )

    add("profile", "deal_profile", f"Profile of {deal.name}", _profile_text(profile), profile)

    for scenario in db.scalars(select(DealScenario).where(DealScenario.deal_id == deal_id).order_by(DealScenario.id)).all():
        inputs = scenario.inputs or {}
        add("assumption", "scenario_inputs", f"Scenario '{scenario.name}' assumptions",
            "; ".join(f"{k}={v}" for k, v in inputs.items() if k not in ("buyer_company_id", "target_company_id")),
            {"scenario": scenario.name, **{k: v for k, v in inputs.items()}})
        cash = inputs.get("cash_consideration_percent")
        if cash is not None:
            add("structure", "consideration_mix", f"Consideration mix in '{scenario.name}'",
                f"cash {cash}, stock {inputs.get('stock_consideration_percent')}, financing {inputs.get('financing_amount')}",
                {"cash_percent": cash, "stock_percent": inputs.get("stock_consideration_percent"),
                 "financing_amount": inputs.get("financing_amount"), "interest_rate": inputs.get("interest_rate")})

    for item in request.assumptions:
        add("assumption", item.category, f"Assumption: {item.category}",
            f"{item.category} = {item.value} {item.unit}" + (f" of {item.basis}" if item.basis else ""),
            {"category": item.category, "value": str(item.value), "unit": item.unit, "basis": item.basis, "source": "user_entered"})

    for finding in latest_findings(db, deal_id):
        add("risk", finding.category, finding.title, finding.description,
            {"severity": finding.severity, "evidence_strength": finding.evidence_strength, "affected_metric": finding.affected_metric})
    for contradiction in db.scalars(select(ClaimContradiction).where(ClaimContradiction.deal_id == deal_id)).all():
        add("contradiction", contradiction.metric, f"Inconsistent {contradiction.metric}",
            "; ".join(f"{c['source']} {c['display']}" for c in contradiction.comparison),
            {"kind": contradiction.kind, "severity": contradiction.severity})
    for claim in db.scalars(select(Claim).where(Claim.deal_id == deal_id, Claim.source_type == "meeting")).all():
        add("claim", claim.metric, f"Management claim: {claim.metric}", claim.text,
            {"value": str(claim.value), "status": claim.status, "period": claim.period})
    for request_row in db.scalars(select(OpenRequest).where(OpenRequest.deal_id == deal_id)).all():
        add("question", request_row.category, request_row.question[:200], request_row.question, {"status": request_row.status})
    for outcome in db.scalars(select(DealOutcome).where(DealOutcome.deal_id == deal_id)).all():
        add("lesson", outcome.category, f"{outcome.metric}: projected vs actual",
            f"projected {outcome.projected}, actual {outcome.actual}, variance {outcome.variance}"
            + (f"; cause: {outcome.cause}" if outcome.cause else ""),
            {"metric": outcome.metric, "projected": str(outcome.projected), "actual": str(outcome.actual)})

    provider = get_embedding_provider()
    batch = provider.embed_batch([f"{e.title}\n{e.text}" for e in entries])
    for entry, embedded in zip(entries, batch.results):
        entry.embedding = embedded.vector
        entry.embedding_model = provider.model
    db.add_all(entries)
    db.commit()

    by_kind: dict[str, int] = {}
    for entry in entries:
        by_kind[entry.kind] = by_kind.get(entry.kind, 0) + 1
    return MemoryCaptureResult(
        deal_id=deal_id, entries_written=len(entries), by_kind=by_kind, shareable=request.share_across_deals, profile=profile,
        semantic_indexing="semantic embeddings" if _embeds_semantically(provider) else "stored with deterministic dev embeddings (no semantic signal)",
    )


def list_own_entries(db: Session, deal_id: int) -> list[DealKnowledge]:
    """A deal's OWN memory only."""
    _get_deal(db, deal_id)
    return list(db.scalars(select(DealKnowledge).where(DealKnowledge.deal_id == deal_id).order_by(DealKnowledge.id)).all())


# --- outcomes ------------------------------------------------------------------------


def record_outcome(db: Session, deal_id: int, payload: OutcomeCreate) -> DealOutcome:
    _get_deal(db, deal_id)
    variance = payload.actual - payload.projected
    percent = (variance / abs(payload.projected)) if payload.projected != 0 else None
    outcome = DealOutcome(
        deal_id=deal_id, category=payload.category, metric=payload.metric, projected=payload.projected, actual=payload.actual,
        variance=variance, variance_percent=percent, unit=payload.unit, cause=payload.cause, shareable=payload.shareable,
    )
    db.add(outcome)
    db.commit()
    db.refresh(outcome)
    return outcome


def list_outcomes(db: Session, deal_id: int) -> list[DealOutcome]:
    _get_deal(db, deal_id)
    return list(db.scalars(select(DealOutcome).where(DealOutcome.deal_id == deal_id).order_by(DealOutcome.id)).all())


# --- similar-deal retrieval --------------------------------------------------------------


def _shared_profiles(db: Session, exclude_deal_id: int) -> list[tuple[DealKnowledge, Deal]]:
    rows = db.execute(
        select(DealKnowledge, Deal)
        .join(Deal, Deal.id == DealKnowledge.deal_id)
        .where(DealKnowledge.kind == "profile", DealKnowledge.shareable.is_(True), DealKnowledge.deal_id != exclude_deal_id)
    ).all()
    return [(k, d) for k, d in rows]


def _shared_assumptions(db: Session, deal_ids: list[int]) -> list[DealKnowledge]:
    if not deal_ids:
        return []
    return list(db.scalars(
        select(DealKnowledge).where(
            DealKnowledge.kind == "assumption", DealKnowledge.shareable.is_(True), DealKnowledge.deal_id.in_(deal_ids),
            DealKnowledge.attributes["source"].astext == "user_entered",
        )
    ).all())


def find_similar_deals(db: Session, deal_id: int, *, top_n: int = 5) -> SimilarDealsResponse:
    deal = _get_deal(db, deal_id)
    current = build_deal_profile(db, deal)
    provider = get_embedding_provider()
    semantic = _embeds_semantically(provider)
    candidates = _shared_profiles(db, deal_id)
    base = dict(current_profile=current, deals_in_memory=len(candidates),
                semantic_retrieval="enabled" if semantic else "disabled (deterministic dev embeddings carry no semantic signal)")

    if not candidates:
        return SimilarDealsResponse(
            state="NO_EVIDENCE",
            message="No other deals have been shared into Deal Memory yet, so there is no historical evidence to compare against.", **base,
        )

    query_vector = provider.embed_batch([_profile_text(current)]).results[0].vector if semantic else None
    scored: list[SimilarDeal] = []
    for knowledge, other in candidates:
        if not _passes_structured_filter(current, knowledge.attributes):
            continue
        structured, matched = profile_similarity(current, knowledge.attributes)
        semantic_score = None
        if semantic and knowledge.embedding is not None and query_vector is not None:
            semantic_score = (_cosine(query_vector, list(knowledge.embedding)) + 1) / 2
        combined = 0.75 * structured + 0.25 * semantic_score if semantic_score is not None else structured
        outcomes = db.scalars(
            select(DealOutcome).where(DealOutcome.deal_id == other.id, DealOutcome.shareable.is_(True)).order_by(DealOutcome.id)
        ).all()
        scored.append(SimilarDeal(
            deal_id=other.id, deal_name=other.name, similarity=round(combined, 4), structured_score=round(structured, 4),
            semantic_score=None if semantic_score is None else round(semantic_score, 4), matched_on=matched,
            profile=knowledge.attributes, outcomes=[OutcomeRead.model_validate(o) for o in outcomes],
        ))
    scored.sort(key=lambda s: (-s.similarity, s.deal_id))
    top = scored[:top_n]
    if not top:
        return SimilarDealsResponse(
            state="NO_EVIDENCE", message="Shared deals exist, but none match this deal's sector/industry.", **base,
        )

    patterns = _patterns(db, deal_id, [s.deal_id for s in top])
    lessons = []
    for similar in top:
        for outcome in similar.outcomes:
            percent = f" ({outcome.variance_percent * 100:+.0f}%)" if outcome.variance_percent is not None else ""
            lessons.append(
                f"{similar.deal_name}: {outcome.metric} projected {_fmt_amount(outcome.projected, outcome.unit)} vs actual {_fmt_amount(outcome.actual, outcome.unit)}{percent}"
                + (f" - cause: {outcome.cause}" if outcome.cause else "")
            )
    return SimilarDealsResponse(state="COMPLETED", similar_deals=top, patterns=patterns, lessons=lessons, **base)


def _patterns(db: Session, deal_id: int, similar_ids: list[int]) -> list[HistoricalPattern]:
    own = {
        e.attributes.get("category"): e for e in db.scalars(
            select(DealKnowledge).where(DealKnowledge.deal_id == deal_id, DealKnowledge.kind == "assumption",
                                        DealKnowledge.attributes["source"].astext == "user_entered")
        ).all()
    }
    by_category: dict[str, list[Decimal]] = {}
    for entry in _shared_assumptions(db, similar_ids):
        category = entry.attributes.get("category")
        value = entry.attributes.get("value")
        if category and value is not None:
            by_category.setdefault(category, []).append(Decimal(str(value)))

    patterns = []
    for category, values in sorted(by_category.items()):
        current = own.get(category)
        current_value = current.attributes.get("value") if current else None
        unit = (current.attributes.get("unit") if current else None) or "ratio"
        n = len(values)
        if n < MIN_PATTERN_SAMPLE:
            patterns.append(HistoricalPattern(
                category=category, unit=unit, current_value=current_value, historical_min=None, historical_max=None, sample_size=n,
                statement=f"Only {n} similar deal recorded a {category.replace('_', ' ')} assumption - not enough history to describe a range.",
                caveat=_CAVEAT))
            continue
        low, high = min(values), max(values)
        fmt = (lambda v: f"{v * 100:.0f}%") if unit == "ratio" else (lambda v: f"{v:,.0f}")
        patterns.append(HistoricalPattern(
            category=category, unit=unit, current_value=current_value, historical_min=str(low), historical_max=str(high), sample_size=n,
            statement=(f"Similar historical deals in the internal deal set used {category.replace('_', ' ')} assumptions between "
                       f"{fmt(low)} and {fmt(high)} (n={n})."),
            caveat=_CAVEAT))
    return patterns


def memory_summary_for_deal(db: Session, deal_id: int) -> dict:
    """Compact view for the Deal Overview/Analyst: whether this deal has been
    captured, and the similar-deal headline (never other deals' private data)."""
    own = db.scalars(select(DealKnowledge).where(DealKnowledge.deal_id == deal_id)).all()
    similar = find_similar_deals(db, deal_id, top_n=3)
    return {
        "captured": bool(own), "entries": len(own), "shared": any(e.shareable for e in own),
        "state": similar.state, "message": similar.message,
        "similar_deals": [{"deal_id": s.deal_id, "deal_name": s.deal_name, "similarity": s.similarity, "matched_on": s.matched_on}
                          for s in similar.similar_deals],
        "patterns": [p.statement for p in similar.patterns], "lessons": similar.lessons,
    }
