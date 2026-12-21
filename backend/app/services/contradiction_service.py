"""Cross-source contradiction detection over normalized claims.

Pure functions over `ClaimView` - no database, no LLM. The engine reports
WHAT does not add up and which sources disagree; it never decides which
number is right (the database/SEC claims are labelled as reference points,
not as truth, except where a deterministic engine produced them).

False-contradiction guards:
- different fiscal periods are never compared with each other;
- historical vs forecast claims are never compared (except for growth, where
  the disagreement between assumptions *is* the finding);
- claims with different qualifiers (adjusted vs reported, pro forma, ...)
  that differ are reported as a DEFINITION mismatch, not a numeric conflict;
- values inside tolerance (ratio: 1pp, amounts: 5%) are agreement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.services.claim_extraction_service import METRIC_LABELS, METRIC_UNITS, RATIO, values_equivalent

IMPLICATIONS: dict[str, str] = {
    "revenue_growth": "DCF / valuation growth assumption and the credibility of the forecast.",
    "revenue": "Valuation multiples (EV/Revenue), DCF base year and any revenue-based synergy case.",
    "ebitda": "EV/EBITDA valuation, leverage capacity and quality-of-earnings conclusions.",
    "ebitda_margin": "DCF margin assumption and EV/EBITDA-based valuation.",
    "operating_margin": "DCF EBIT margin assumption.",
    "gross_margin": "Unit economics and margin-expansion thesis.",
    "net_margin": "Earnings quality and EPS accretion/dilution.",
    "net_income": "EPS accretion/dilution and P/E-based valuation.",
    "net_debt": "Enterprise-to-equity value bridge and financing structure.",
    "total_debt": "Enterprise-to-equity value bridge and leverage/covenant analysis.",
    "synergies": "Synergy case, accretion/dilution and the justification for the premium paid.",
    "customer_concentration": "Revenue durability, customer-dependency risk and valuation discount.",
    "retention": "Revenue durability and the forecast revenue ramp.",
    "churn": "Revenue durability and the forecast revenue ramp.",
    "free_cash_flow": "DCF cash-flow base and debt-service capacity.",
    "capex": "DCF free cash flow and maintenance-vs-growth investment assumptions.",
}

FOLLOW_UPS: dict[str, str] = {
    "revenue_growth": "Reconcile the differing growth assumptions and provide the operating drivers supporting the selected forecast.",
    "synergies": "Reconcile the differing synergy figures and provide the bottom-up build (by category, with timing and one-off costs).",
    "net_debt": "Reconcile the differing net debt figures and provide the debt schedule and cash balance as of a common date.",
}

_GROWTH_METRICS = {"revenue_growth"}


@dataclass
class ClaimView:
    id: int
    source_type: str
    source_id: int | None
    source_label: str
    metric: str
    value: Decimal | None
    unit: str
    period: str | None
    claim_kind: str
    qualifier: str | None
    quote: str
    citation: dict | None = None
    period_year: int | None = None

    @property
    def source_key(self) -> tuple[str, int | None, str]:
        return (self.source_type, self.source_id, self.source_label)


@dataclass
class DetectedContradiction:
    metric: str
    period: str | None
    kind: str  # numeric | forecast | definition | date
    severity: str
    claim_ids: list[int]
    comparison: list[dict] = field(default_factory=list)
    implication: str | None = None
    follow_up_question: str | None = None


def _format_value(metric: str, value: Decimal) -> str:
    if METRIC_UNITS.get(metric) == RATIO:
        return f"{(value * 100).quantize(Decimal('0.1'))}%"
    absolute = abs(value)
    for threshold, suffix in ((Decimal(10) ** 12, "T"), (Decimal(10) ** 9, "B"), (Decimal(10) ** 6, "M"), (Decimal(10) ** 3, "K")):
        if absolute >= threshold:
            return f"${(value / threshold).quantize(Decimal('0.01'))}{suffix}"
    return f"${value.quantize(Decimal('0.01'))}"


def _severity(metric: str, values: list[Decimal]) -> str:
    low, high = min(values), max(values)
    if METRIC_UNITS.get(metric) == RATIO:
        spread = high - low
        return "high" if spread > Decimal("0.05") else "medium" if spread > Decimal("0.02") else "low"
    base = max(abs(low), abs(high)) or Decimal(1)
    spread = (high - low) / base
    return "high" if spread > Decimal("0.25") else "medium" if spread > Decimal("0.10") else "low"


def _spread_exceeds_tolerance(metric: str, values: list[Decimal]) -> bool:
    return not values_equivalent(metric, min(values), max(values))


def _row(claim: ClaimView) -> dict:
    return {
        "claim_id": claim.id,
        "source_type": claim.source_type,
        "source": claim.source_label,
        "value": str(claim.value),
        "display": _format_value(claim.metric, claim.value) if claim.value is not None else "n/a",
        "period": claim.period,
        "claim_kind": claim.claim_kind,
        "qualifier": claim.qualifier,
        "quote": claim.quote,
        "citation": claim.citation,
    }


def _build(metric: str, period: str | None, kind: str, group: list[ClaimView], severity: str) -> DetectedContradiction:
    label = METRIC_LABELS.get(metric, metric)
    return DetectedContradiction(
        metric=metric,
        period=period,
        kind=kind,
        severity=severity,
        claim_ids=[c.id for c in group],
        comparison=[_row(c) for c in group],
        implication=IMPLICATIONS.get(metric),
        follow_up_question=FOLLOW_UPS.get(
            metric,
            f"Reconcile the differing {label.lower()} figures and provide the underlying schedule supporting each.",
        ),
    )


def _distinct_sources(group: list[ClaimView]) -> bool:
    return len({c.source_key for c in group}) >= 2


def detect_contradictions(claims: list[ClaimView]) -> list[DetectedContradiction]:
    usable = [c for c in claims if c.value is not None]
    by_metric: dict[str, list[ClaimView]] = {}
    for claim in usable:
        by_metric.setdefault(claim.metric, []).append(claim)

    found: list[DetectedContradiction] = []
    for metric, group in by_metric.items():
        found.extend(_detect_for_metric(metric, group))
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(found, key=lambda d: (order[d.severity], d.metric, d.period or ""))


def _detect_for_metric(metric: str, group: list[ClaimView]) -> list[DetectedContradiction]:
    results: list[DetectedContradiction] = []

    if metric in _GROWTH_METRICS:
        # Growth assumptions are compared across periods/kinds on purpose:
        # CIM vs management vs model vs historical growth disagreeing IS the finding.
        ratio_group = group
        if _distinct_sources(ratio_group) and _spread_exceeds_tolerance(metric, [c.value for c in ratio_group]):
            results.append(
                _build(metric, None, "forecast", _one_per_source(ratio_group), _severity(metric, [c.value for c in ratio_group]))
            )
        return results

    # Bucket by comparable period + kind.
    buckets: dict[tuple[str | None, str], list[ClaimView]] = {}
    for claim in group:
        kind_bucket = "forecast" if claim.claim_kind in ("forecast", "target") else "historical"
        buckets.setdefault((claim.period, kind_bucket), []).append(claim)

    for (period, kind_bucket), bucket in buckets.items():
        if len(bucket) < 2:
            continue
        by_qualifier: dict[str | None, list[ClaimView]] = {}
        for claim in bucket:
            by_qualifier.setdefault(claim.qualifier, []).append(claim)

        # Same definition: numeric conflict inside each qualifier.
        for qualifier, same_def in by_qualifier.items():
            if _distinct_sources(same_def) and _spread_exceeds_tolerance(metric, [c.value for c in same_def]):
                kind = "forecast" if kind_bucket == "forecast" else "numeric"
                results.append(_build(metric, period, kind, _one_per_source(same_def), _severity(metric, [c.value for c in same_def])))

        # Different definitions with different values: definition mismatch, not a numeric conflict.
        if len(by_qualifier) > 1:
            reps = [items[0] for items in by_qualifier.values()]
            already_numeric = any(r.metric == metric and r.period == period and r.kind in ("numeric", "forecast") for r in results)
            if (
                not already_numeric
                and _distinct_sources(reps)
                and _spread_exceeds_tolerance(metric, [c.value for c in reps])
            ):
                results.append(_build(metric, period, "definition", reps, "low"))

    # Same figure attributed to different periods by different sources.
    historical = [c for c in group if c.claim_kind == "historical" and c.period and c.period != "LTM"]
    periods = {c.period for c in historical}
    if len(periods) > 1:
        seen: set[tuple[str, str]] = set()
        for i, first in enumerate(historical):
            for second in historical[i + 1:]:
                if first.period == second.period or first.source_key == second.source_key:
                    continue
                if first.qualifier != second.qualifier:
                    continue
                pair_key = tuple(sorted((first.period or "", second.period or "")))
                if pair_key in seen:
                    continue
                if values_equivalent(metric, first.value, second.value) and not _same_period_values_differ(historical, first.period, second.period, metric):
                    seen.add(pair_key)
                    results.append(_build(metric, None, "date", [first, second], "low"))
    return results


def _same_period_values_differ(group: list[ClaimView], p1: str | None, p2: str | None, metric: str) -> bool:
    """Guard for the date-conflict rule: if each period already has its own
    distinct, plausible value (e.g. a genuine multi-year series that merely
    happens to repeat a number), it is not a date conflict."""
    by_period: dict[str | None, list[Decimal]] = {}
    for c in group:
        by_period.setdefault(c.period, []).append(c.value)
    return any(len(vals) > 1 and not values_equivalent(metric, min(vals), max(vals)) for vals in (by_period.get(p1, []), by_period.get(p2, [])))


def _one_per_source(group: list[ClaimView]) -> list[ClaimView]:
    """Keeps every claim but orders them by source so the comparison table
    reads source-by-source; includes within-source duplicates only if they
    disagree (a document contradicting itself is itself a finding)."""
    return sorted(group, key=lambda c: (c.source_type != "database", c.source_label, c.id))


def classify_claims(
    claims: list[ClaimView],
    contradictions: list[DetectedContradiction],
    *,
    latest_reference_year: int | None,
) -> dict[int, str]:
    """Status per claim id:
    conflicting  - appears in a contradiction
    verified     - database claim, or corroborated by another source within tolerance
    stale        - historical claim about a period 2+ years older than the latest reference data
    unsupported  - document/meeting claim nothing else corroborates
    """
    conflicting = {cid for d in contradictions if d.kind != "definition" for cid in d.claim_ids}
    statuses: dict[int, str] = {}
    for claim in claims:
        if claim.id in conflicting:
            statuses[claim.id] = "conflicting"
            continue
        if claim.source_type == "database":
            statuses[claim.id] = "verified"
            continue
        corroborated = any(
            other.id != claim.id
            and other.metric == claim.metric
            and other.source_key != claim.source_key
            and other.value is not None
            and claim.value is not None
            and other.period == claim.period
            and other.qualifier == claim.qualifier
            and values_equivalent(claim.metric, claim.value, other.value)
            for other in claims
        )
        if corroborated:
            statuses[claim.id] = "verified"
            continue
        if (
            latest_reference_year is not None
            and claim.claim_kind == "historical"
            and claim.period_year is not None
            and claim.period_year <= latest_reference_year - 2
        ):
            statuses[claim.id] = "stale"
            continue
        statuses[claim.id] = "unsupported"
    return statuses
