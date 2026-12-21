"""Pure-logic tests for claim extraction/normalization and contradiction
detection (controlled synthetic contradictions - no database, no LLM)."""

from __future__ import annotations

from decimal import Decimal

from app.services.claim_extraction_service import (
    extract_claims_from_sentence,
    extract_claims_from_text,
    parse_amount,
    parse_percent,
    validate_llm_claim_suggestions,
)
from app.services.contradiction_service import ClaimView, classify_claims, detect_contradictions

_next_id = [0]


def _claim(metric, value, *, source="CIM", source_type="document", period=None, kind="historical", qualifier=None, unit=None):
    _next_id[0] += 1
    return ClaimView(
        id=_next_id[0], source_type=source_type, source_id=1 if source_type == "document" else None,
        source_label=source, metric=metric, value=Decimal(str(value)),
        unit=unit or ("ratio" if metric.endswith(("growth", "margin")) else "usd"),
        period=period, claim_kind=kind, qualifier=qualifier, quote=f"{source} says {metric}={value}",
        period_year=int(period[2:]) if period and period.startswith("FY") else None,
    )


# --- normalization --------------------------------------------------------


def test_equivalent_phrasings_normalize_to_the_same_value() -> None:
    values = {
        extract_claims_from_sentence(s)[0].value
        for s in ["Revenue of $10 billion in FY25.", "FY25 sales = $10bn", "We generated 10B revenue", "revenue was 10,000 million in 2025"]
    }
    assert values == {Decimal(10) ** 10}


def test_percent_variants_and_bare_numbers() -> None:
    assert parse_percent("growth of 18%") == Decimal("0.18")
    assert parse_percent("grew 18 percent") == Decimal("0.18")
    assert parse_amount("we have 3 customers in 2025") is None  # bare numbers are never money
    assert parse_amount("raised $2.5 million") == Decimal("2500000.0")


def test_period_kind_and_qualifier_detection() -> None:
    claim = extract_claims_from_sentence("Management expects adjusted EBITDA margin of 21% in FY2026.")[0]
    assert (claim.metric, claim.value, claim.period, claim.claim_kind, claim.qualifier) == (
        "ebitda_margin", Decimal("0.21"), "FY2026", "forecast", "adjusted"
    )


def test_specific_metric_claims_keyword_before_generic_one() -> None:
    claims = extract_claims_from_sentence("Revenue growth of 12% on revenue of $4 billion.")
    assert {(c.metric, c.value) for c in claims} == {("revenue_growth", Decimal("0.12")), ("revenue", Decimal(4) * 10**9)}


def test_text_without_figures_yields_no_claims() -> None:
    assert extract_claims_from_text("The company is well managed. Culture is strong.") == []


def test_llm_suggestions_must_be_verbatim_and_never_introduce_numbers() -> None:
    source = "Our revenue was $10 billion last year. The team is great."
    ok = validate_llm_claim_suggestions(source, ["Our revenue was $10 billion last year."])
    assert [c.value for c in ok] == [Decimal(10) ** 10]
    assert validate_llm_claim_suggestions(source, ["Our revenue was $12 billion last year."]) == []  # not in the source
    assert validate_llm_claim_suggestions(source, ["The team is great."]) == []  # no figure to parse


# --- contradictions -------------------------------------------------------


def test_growth_conflict_across_cim_management_model_and_history() -> None:
    claims = [
        _claim("revenue_growth", "0.18", source="CIM", kind="forecast"),
        _claim("revenue_growth", "0.15", source="Management Presentation", kind="forecast"),
        _claim("revenue_growth", "0.11", source="Financial Model", kind="forecast"),
        _claim("revenue_growth", "0.057", source="SEC data", source_type="database", period="FY2025"),
    ]
    found = detect_contradictions(claims)
    assert len(found) == 1 and found[0].metric == "revenue_growth" and found[0].severity == "high"
    assert {row["source"] for row in found[0].comparison} == {"CIM", "Management Presentation", "Financial Model", "SEC data"}
    assert "DCF" in found[0].implication
    assert "Reconcile" in found[0].follow_up_question


def test_agreeing_claims_within_tolerance_are_not_contradictions() -> None:
    claims = [_claim("revenue", 10_000_000_000, period="FY2025"), _claim("revenue", 10_300_000_000, source="Model", period="FY2025")]
    assert detect_contradictions(claims) == []  # 3% apart: tolerance is 5%
    ratio = [_claim("ebitda_margin", "0.21", period="FY2025"), _claim("ebitda_margin", "0.215", source="Model", period="FY2025")]
    assert detect_contradictions(ratio) == []


def test_true_numeric_contradiction_same_period() -> None:
    claims = [_claim("revenue", 10_000_000_000, period="FY2025"), _claim("revenue", 8_000_000_000, source="Model", period="FY2025")]
    found = detect_contradictions(claims)
    assert len(found) == 1 and found[0].kind == "numeric" and found[0].severity == "medium"


def test_different_periods_are_never_compared() -> None:
    claims = [_claim("revenue", 10_000_000_000, period="FY2024"), _claim("revenue", 14_000_000_000, source="Model", period="FY2025")]
    assert detect_contradictions(claims) == []


def test_historical_and_forecast_are_not_compared() -> None:
    claims = [_claim("ebitda_margin", "0.20", period="FY2025"), _claim("ebitda_margin", "0.30", source="Model", period="FY2025", kind="forecast")]
    assert detect_contradictions(claims) == []


def test_same_source_value_repeated_is_not_a_contradiction() -> None:
    claims = [_claim("revenue", 10_000_000_000, period="FY2025"), _claim("revenue", 10_000_000_000, period="FY2025")]
    assert detect_contradictions(claims) == []


def test_definition_mismatch_is_reported_as_such_not_as_numeric_conflict() -> None:
    claims = [
        _claim("ebitda", 2_000_000_000, source="CIM", period="FY2025", qualifier="adjusted"),
        _claim("ebitda", 1_500_000_000, source="10-K", period="FY2025", qualifier=None),
    ]
    found = detect_contradictions(claims)
    assert [d.kind for d in found] == ["definition"] and found[0].severity == "low"


def test_same_figure_attributed_to_different_periods_is_a_date_conflict() -> None:
    claims = [_claim("revenue", 10_000_000_000, source="CIM", period="FY2024"), _claim("revenue", 10_100_000_000, source="Deck", period="FY2025")]
    found = detect_contradictions(claims)
    assert [d.kind for d in found] == ["date"]


def test_synergy_disagreement_between_document_and_scenario() -> None:
    claims = [
        _claim("synergies", 500_000_000, source="CIM", kind="target"),
        _claim("synergies", 300_000_000, source="Deal scenario", source_type="scenario", kind="target"),
    ]
    found = detect_contradictions(claims)
    assert found and found[0].metric == "synergies" and "accretion" in found[0].implication


# --- classification -------------------------------------------------------


def test_claim_statuses_verified_conflicting_stale_unsupported() -> None:
    db_rev = _claim("revenue", 10_000_000_000, source="SEC data", source_type="database", period="FY2025")
    verified = _claim("revenue", 10_100_000_000, source="CIM", period="FY2025")
    conflicting_a = _claim("net_debt", 2_000_000_000, source="CIM", period="FY2025")
    conflicting_b = _claim("net_debt", 3_500_000_000, source="Model", period="FY2025")
    stale = _claim("revenue", 7_000_000_000, source="Old deck", period="FY2022")
    unsupported = _claim("synergies", 100_000_000, source="CIM", kind="target")
    claims = [db_rev, verified, conflicting_a, conflicting_b, stale, unsupported]
    statuses = classify_claims(claims, detect_contradictions(claims), latest_reference_year=2025)
    assert statuses[db_rev.id] == "verified"
    assert statuses[verified.id] == "verified"
    assert statuses[conflicting_a.id] == statuses[conflicting_b.id] == "conflicting"
    assert statuses[stale.id] == "stale"
    assert statuses[unsupported.id] == "unsupported"
