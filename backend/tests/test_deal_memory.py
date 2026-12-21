"""Deal Memory tests: persistence, structured+semantic retrieval, patterns,
outcomes, isolation, empty history, no fabricated patterns."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal_intelligence import DealKnowledge
from app.schemas.deal_memory import MemoryCaptureRequest, OutcomeCreate, UserAssumption
from app.services.deal_memory_service import (
    build_deal_profile,
    capture_deal,
    find_similar_deals,
    list_own_entries,
    list_outcomes,
    memory_summary_for_deal,
    profile_similarity,
    record_outcome,
)
from app.services.deal_scenario_record_service import create_scenario
from tests.intel_helpers import add_annual_period, new_deal_with_companies, scenario_inputs


@pytest.fixture(autouse=True)
def _isolate_from_existing_shared_memory(db_session: Session) -> None:
    """The dev database may already hold real shared Deal Memory (e.g. from live
    validation). Inside this test's rolled-back transaction, treat all of it as
    private so every test starts from a known-empty shared history."""
    db_session.query(DealKnowledge).update({DealKnowledge.shareable: False})
    db_session.flush()


def _deal(db: Session, *, sector="Industrials", industry="Machinery", price="50", shares="1000", revenue="400000", synergy="8000"):
    deal, buyer, target = new_deal_with_companies(db, sector=sector, industry=industry)
    add_annual_period(db, buyer.id, 2025, {"revenue": Decimal("900000"), "net_income": Decimal("100000"),
                                           "total_assets": Decimal("2000000"), "stockholders_equity": Decimal("800000")})
    add_annual_period(db, target.id, 2025, {"revenue": Decimal(revenue), "net_income": Decimal("4000"), "operating_income": Decimal("30000"),
                                            "total_assets": Decimal("200000"), "stockholders_equity": Decimal("80000"),
                                            "total_debt": Decimal("20000"), "cash_and_equivalents": Decimal("5000")})
    create_scenario(db, deal.id, name="Base Case", inputs=scenario_inputs(
        buyer.id, target.id, offer_price_per_share=Decimal(price), target_shares_outstanding=Decimal(shares),
        buyer_shares_outstanding=Decimal("5000"), acquirer_share_price=Decimal("100"), cash_consideration_percent=Decimal("0.5"),
        stock_consideration_percent=Decimal("0.5"), financing_amount=Decimal("40000"), interest_rate=Decimal("0.10"),
        tax_rate=Decimal("0.25"), synergy_amount=Decimal(synergy)))
    return deal


def test_empty_history_is_no_evidence_and_never_fabricates(db_session: Session) -> None:
    current = _deal(db_session)
    response = find_similar_deals(db_session, current.id)
    assert response.state == "NO_EVIDENCE" and response.similar_deals == [] and response.patterns == [] and response.lessons == []
    assert "No other deals" in response.message


def test_capture_persists_real_profile_assumptions_and_structure(db_session: Session) -> None:
    deal = _deal(db_session)
    result = capture_deal(db_session, deal.id, MemoryCaptureRequest(
        assumptions=[UserAssumption(category="procurement_synergy", value=Decimal("0.15"), unit="ratio", basis="addressable spend")]))
    assert result.by_kind["profile"] == 1 and result.by_kind["assumption"] == 2 and result.by_kind["structure"] == 1
    profile = result.profile
    assert profile["sector"] == "Industrials" and profile["deal_type"] == "buy_side" and profile["revenue"] == 400000.0
    assert profile["deal_size"] is not None and profile["synergy_to_revenue"] == pytest.approx(8000 / 400000)
    stored = list_own_entries(db_session, deal.id)
    user = next(e for e in stored if e.attributes.get("source") == "user_entered")
    assert user.attributes["value"] == "0.15" and user.attributes["basis"] == "addressable spend"
    assert all(e.shareable is False and e.embedding is not None for e in stored)


def test_recapture_replaces_instead_of_duplicating(db_session: Session) -> None:
    deal = _deal(db_session)
    first = capture_deal(db_session, deal.id)
    second = capture_deal(db_session, deal.id)
    assert first.entries_written == second.entries_written == len(list_own_entries(db_session, deal.id))


def test_similar_deals_use_structured_filter_ranking_and_isolation(db_session: Session) -> None:
    current = _deal(db_session)
    near = _deal(db_session, price="55", shares="1000", revenue="420000")           # same sector, similar size
    far = _deal(db_session, price="500", shares="20000", revenue="9000000")          # same sector, very different size
    other_sector = _deal(db_session, sector="Health Care", industry="Biotech")       # filtered out
    private = _deal(db_session)                                                      # same sector but NOT shared
    for d in (near, far, other_sector):
        capture_deal(db_session, d.id, MemoryCaptureRequest(share_across_deals=True))
    capture_deal(db_session, private.id, MemoryCaptureRequest(share_across_deals=False))

    response = find_similar_deals(db_session, current.id)

    ids = [s.deal_id for s in response.similar_deals]
    assert ids == [near.id, far.id]  # ranked by similarity; sector mismatch and unshared deal never appear
    assert other_sector.id not in ids and private.id not in ids and current.id not in ids
    assert response.similar_deals[0].similarity > response.similar_deals[1].similarity
    assert "sector" in response.similar_deals[0].matched_on and "deal_size" in response.similar_deals[0].matched_on
    assert response.deals_in_memory == 3
    assert response.semantic_retrieval.startswith("disabled") and response.similar_deals[0].semantic_score is None


def test_a_deal_only_reads_its_own_memory_entries(db_session: Session) -> None:
    a, b = _deal(db_session), _deal(db_session)
    capture_deal(db_session, a.id, MemoryCaptureRequest(share_across_deals=True))
    capture_deal(db_session, b.id, MemoryCaptureRequest(share_across_deals=True))
    assert {e.deal_id for e in list_own_entries(db_session, a.id)} == {a.id}
    assert {e.deal_id for e in list_own_entries(db_session, b.id)} == {b.id}
    with pytest.raises(NotFoundError):
        list_own_entries(db_session, 99999999)


def test_historical_pattern_is_descriptive_with_sample_size_and_caveat(db_session: Session) -> None:
    current = _deal(db_session)
    capture_deal(db_session, current.id, MemoryCaptureRequest(assumptions=[UserAssumption(category="procurement_synergy", value=Decimal("0.15"))]))
    for value in ("0.12", "0.10", "0.13"):
        past = _deal(db_session, price="52")
        capture_deal(db_session, past.id, MemoryCaptureRequest(
            share_across_deals=True, assumptions=[UserAssumption(category="procurement_synergy", value=Decimal(value))]))

    response = find_similar_deals(db_session, current.id)

    pattern = next(p for p in response.patterns if p.category == "procurement_synergy")
    assert pattern.sample_size == 3 and pattern.historical_min == "0.10" and pattern.historical_max == "0.13"
    assert pattern.current_value == "0.15"
    assert pattern.statement == ("Similar historical deals in the internal deal set used procurement synergy assumptions "
                                 "between 10% and 13% (n=3).")
    assert "does not show that the current assumption is correct" in pattern.caveat


def test_single_historical_deal_does_not_become_a_pattern(db_session: Session) -> None:
    current = _deal(db_session)
    past = _deal(db_session)
    capture_deal(db_session, past.id, MemoryCaptureRequest(
        share_across_deals=True, assumptions=[UserAssumption(category="procurement_synergy", value=Decimal("0.12"))]))
    response = find_similar_deals(db_session, current.id)
    pattern = next(p for p in response.patterns if p.category == "procurement_synergy")
    assert pattern.historical_min is None and "not enough history" in pattern.statement


def test_no_assumptions_recorded_means_no_patterns_invented(db_session: Session) -> None:
    current = _deal(db_session)
    for _ in range(3):
        capture_deal(db_session, _deal(db_session).id, MemoryCaptureRequest(share_across_deals=True))
    assert find_similar_deals(db_session, current.id).patterns == []


def test_outcome_variance_and_lessons_only_from_shared_outcomes(db_session: Session) -> None:
    current = _deal(db_session)
    past = _deal(db_session)
    shared = record_outcome(db_session, past.id, OutcomeCreate(
        category="synergy", metric="Realized run-rate synergy", projected=Decimal("500000000"), actual=Decimal("380000000"),
        cause="Integration delayed by system migration", shareable=True))
    record_outcome(db_session, past.id, OutcomeCreate(
        category="synergy", metric="Private outcome", projected=Decimal("10"), actual=Decimal("5"), shareable=False))
    assert shared.variance == Decimal("-120000000") and shared.variance_percent == Decimal("-0.24")
    capture_deal(db_session, past.id, MemoryCaptureRequest(share_across_deals=True))

    response = find_similar_deals(db_session, current.id)

    assert len(response.lessons) == 1 and "$380.00M" in response.lessons[0] and "$500.00M" in response.lessons[0] and "-24%" in response.lessons[0]
    assert "system migration" in response.lessons[0] and "Private outcome" not in " ".join(response.lessons)
    assert len(list_outcomes(db_session, past.id)) == 2


def test_zero_projection_has_no_percent_variance(db_session: Session) -> None:
    deal = _deal(db_session)
    outcome = record_outcome(db_session, deal.id, OutcomeCreate(category="x", metric="m", projected=Decimal(0), actual=Decimal(5)))
    assert outcome.variance == 5 and outcome.variance_percent is None


def test_summary_for_overview_never_leaks_other_deals_private_data(db_session: Session) -> None:
    current = _deal(db_session)
    private = _deal(db_session)
    capture_deal(db_session, private.id, MemoryCaptureRequest(share_across_deals=False))
    summary = memory_summary_for_deal(db_session, current.id)
    assert summary["captured"] is False and summary["similar_deals"] == [] and summary["state"] == "NO_EVIDENCE"


def test_profile_similarity_math() -> None:
    a = {"sector": "Industrials", "industry": "Machinery", "deal_type": "buy_side", "deal_size": 100.0, "revenue": 50.0}
    same = dict(a)
    different = {"sector": "Industrials", "industry": "Aerospace", "deal_type": "sell_side", "deal_size": 1000.0, "revenue": 5000.0}
    s_same, matched = profile_similarity(a, same)
    s_diff, _ = profile_similarity(a, different)
    assert s_same == pytest.approx(1.0) and {"sector", "industry", "deal_type", "deal_size"} <= set(matched)
    assert 0 < s_diff < s_same
    assert profile_similarity({"sector": None}, {"sector": None}) == (0.0, [])  # nothing known in common => no score invented
