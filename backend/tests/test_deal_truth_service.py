"""DB-level Deal Truth tests: claims from linked documents, the database and
saved scenarios are compared; deal and document isolation is enforced."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.deal_intelligence import Claim
from app.schemas.deal_truth import LLMClaimSuggestions
from app.services.deal_scenario_record_service import create_scenario
from app.services.deal_truth_service import get_deal_truth, run_deal_truth
from app.services.llm_provider import MockLLMProvider
from tests.intel_helpers import add_annual_period, add_processed_document, new_deal_with_companies, scenario_inputs


def _financials(db: Session, company_id: int) -> None:
    add_annual_period(db, company_id, 2024, {"revenue": Decimal("9000000000"), "net_income": Decimal("900000000"),
                                             "total_assets": Decimal("20000000000"), "stockholders_equity": Decimal("8000000000")})
    add_annual_period(db, company_id, 2025, {"revenue": Decimal("10000000000"), "net_income": Decimal("1100000000"),
                                             "total_assets": Decimal("21000000000"), "stockholders_equity": Decimal("8500000000")})


def test_no_claims_returns_no_evidence_state_not_empty_success(db_session: Session) -> None:
    deal, _buyer, _target = new_deal_with_companies(db_session)
    assert get_deal_truth(db_session, deal.id).state == "NO_EVIDENCE"


def test_document_claim_contradicting_database_revenue_is_detected_with_both_sides(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(
        db_session, company_id=target.id, deal_id=deal.id, title="CIM", document_type="other",
        chunks=["Revenue of $14 billion in FY2025 reflects strong demand.", "The culture is collaborative."],
    )

    dashboard = run_deal_truth(db_session, deal.id)

    assert dashboard.state == "COMPLETED"
    revenue = [c for c in dashboard.contradictions if c.metric == "revenue" and c.period == "FY2025"]
    assert len(revenue) == 1
    sources = {row["source"] for row in revenue[0].comparison}
    assert any("CIM" in s for s in sources) and any("database" in s for s in sources)
    document_row = next(r for r in revenue[0].comparison if r["source_type"] == "document")
    assert document_row["citation"]["page_start"] == 1  # citation points to the exact chunk/page
    assert dashboard.conflicting_claims >= 2
    assert dashboard.high_impact_inconsistencies >= 0


def test_matching_document_claim_is_verified_not_flagged(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Deck",
                           chunks=["Revenue was $10.1 billion in FY2025."])

    dashboard = run_deal_truth(db_session, deal.id)

    assert dashboard.contradictions == []
    doc_claim = db_session.query(Claim).filter(Claim.deal_id == deal.id, Claim.source_type == "document").one()
    assert doc_claim.status == "verified"


def test_scenario_synergy_vs_document_synergy_conflict(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    create_scenario(db_session, deal.id, name="Base Case",
                    inputs=scenario_inputs(buyer.id, target.id, synergy_amount=Decimal("300000000")))
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="CIM",
                           chunks=["Management targets synergies of $500 million."])

    dashboard = run_deal_truth(db_session, deal.id)

    synergy = [c for c in dashboard.contradictions if c.metric == "synergies"]
    assert synergy and "accretion" in synergy[0].implication


def test_documents_of_other_deals_and_unlinked_documents_are_ignored(db_session: Session) -> None:
    deal_a, buyer_a, target_a = new_deal_with_companies(db_session)
    deal_b, buyer_b, target_b = new_deal_with_companies(db_session)
    _financials(db_session, target_a.id)
    add_processed_document(db_session, company_id=target_b.id, deal_id=deal_b.id, title="Other deal CIM",
                           chunks=["Revenue of $99 billion in FY2025."])
    add_processed_document(db_session, company_id=target_a.id, deal_id=None, title="Unlinked",
                           chunks=["Revenue of $77 billion in FY2025."])

    dashboard = run_deal_truth(db_session, deal_a.id)

    assert dashboard.claims_by_source.get("document", 0) == 0
    assert dashboard.state == "NO_EVIDENCE"  # only database reference claims


def test_rerun_is_idempotent_and_replaces_claims(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="CIM",
                           chunks=["Revenue of $14 billion in FY2025."])
    first = run_deal_truth(db_session, deal.id)
    second = run_deal_truth(db_session, deal.id)
    assert first.total_claims == second.total_claims
    assert len(first.contradictions) == len(second.contradictions)


def test_llm_assisted_extraction_only_accepts_verbatim_quotes_and_degrades_on_provider_error(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    # No regex-parseable figure in the sentence wording the model would need to rescue.
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Memo",
                           chunks=["The business reached a 12 percent EBITDA margin last year.", "Nothing numeric here."])
    provider = MockLLMProvider()
    provider.queue_response(LLMClaimSuggestions(quotes=["Totally invented sentence about revenue of $50 billion."]))
    run_deal_truth(db_session, deal.id, provider=provider, use_llm=True)
    metrics = {c.metric for c in db_session.query(Claim).filter(Claim.deal_id == deal.id, Claim.source_type == "document")}
    assert "revenue" not in metrics  # fabricated quote rejected

    failing = MockLLMProvider()
    failing.queue_response(RuntimeError("quota exhausted"))
    dashboard = run_deal_truth(db_session, deal.id, provider=failing, use_llm=True)
    assert dashboard.state == "PARTIAL"
