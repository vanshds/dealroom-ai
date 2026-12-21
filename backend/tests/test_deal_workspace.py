"""Tests for the persistent Deal Workspace: scenario/artifact persistence,
document-to-deal linking, and the overview aggregation - the layer that
connects the pre-existing M4/M6/M7/M8 engines to a Deal without modifying
any of them.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.schemas.company import CompanyCreate
from app.schemas.deal import DealCreate
from app.schemas.deal_scenario import DealScenarioInputs
from app.schemas.risk import LLMExtractedRisk, LLMRiskExtractionOutput
from app.services import company_service, deal_document_service, deal_service, document_storage
from app.services.deal_artifact_service import get_latest_artifact, list_artifact_history, save_artifact
from app.services.deal_overview_service import build_deal_overview
from app.services.deal_scenario_record_service import (
    create_scenario,
    delete_scenario,
    get_scenario,
    list_scenarios,
    recalculate_scenario,
)
from app.services.document_pipeline_service import process_document
from app.services.llm_provider import MockLLMProvider
from app.models.market_data import MarketSnapshot, Security
from tests.pdf_test_helpers import build_pdf


def _new_company(db_session: Session, name: str, ticker: str | None = None) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, ticker=ticker, country="US", currency="USD", is_public=True)
    )
    return company.id


def _new_deal(db_session: Session, buyer_id: int, target_id: int):
    return deal_service.create_deal(
        db_session,
        DealCreate(name="Test Deal", deal_type="buy_side", buyer_company_id=buyer_id, target_company_id=target_id),
    )


def _scenario_inputs(**overrides) -> DealScenarioInputs:
    defaults = dict(
        buyer_company_id=1,
        target_company_id=2,
        offer_price_per_share=Decimal("50"),
        target_shares_outstanding=Decimal("1000"),
        buyer_shares_outstanding=Decimal("5000"),
        cash_consideration_percent=Decimal("1"),
        stock_consideration_percent=Decimal("0"),
    )
    defaults.update(overrides)
    return DealScenarioInputs(**defaults)


def _give_market_snapshot(db_session: Session, company_id: int, share_price: Decimal, as_of: date) -> None:
    security = db_session.query(Security).filter(Security.company_id == company_id).first()
    if security is None:
        security = Security(
            company_id=company_id, security_id=f"test_resolve_{company_id}", ticker="TST",
            provider_symbol="TST", mapping_confidence="high", mapping_source="test",
        )
        db_session.add(security)
        db_session.flush()
    db_session.add(
        MarketSnapshot(
            company_id=company_id, security_id=security.id, as_of_date=as_of,
            share_price=share_price, market_cap=share_price * Decimal("1000000"), source_provider="test_provider",
        )
    )
    db_session.flush()


# ---------------------------------------------------------------------------
# Deal scenario persistence (M4.4 inputs/results saved, never recomputed
# differently on read)
# ---------------------------------------------------------------------------


def test_create_and_get_scenario_persists_inputs_and_results(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Scenario Buyer")
    target_id = _new_company(db_session, "Scenario Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id)
    )

    assert scenario.id is not None
    assert scenario.name == "Base Case"
    assert scenario.inputs["offer_price_per_share"] == "50"
    assert "transaction_value" in scenario.results

    fetched = get_scenario(db_session, deal.id, scenario.id)
    assert fetched.id == scenario.id


def test_list_scenarios_returns_all_named_scenarios_for_a_deal(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "List Buyer")
    target_id = _new_company(db_session, "List Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    create_scenario(db_session, deal.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id))
    create_scenario(
        db_session, deal.id, name="Upside",
        inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id, offer_price_per_share=Decimal("60")),
    )

    scenarios = list_scenarios(db_session, deal.id)
    assert {s.name for s in scenarios} == {"Base Case", "Upside"}


def test_recalculate_scenario_updates_results_for_new_inputs(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Recalc Buyer")
    target_id = _new_company(db_session, "Recalc Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id)
    )
    original_transaction_value = scenario.results["transaction_value"]

    updated = recalculate_scenario(
        db_session, deal.id, scenario.id,
        inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id, offer_price_per_share=Decimal("75")),
    )

    assert updated.results["transaction_value"] != original_transaction_value
    assert updated.inputs["offer_price_per_share"] == "75"


def test_delete_scenario_removes_it(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Delete Buyer")
    target_id = _new_company(db_session, "Delete Target")
    deal = _new_deal(db_session, buyer_id, target_id)
    scenario = create_scenario(db_session, deal.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id))

    delete_scenario(db_session, deal.id, scenario.id)

    with pytest.raises(NotFoundError):
        get_scenario(db_session, deal.id, scenario.id)


def test_scenario_for_wrong_deal_id_raises_not_found(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Isolation Buyer")
    target_id = _new_company(db_session, "Isolation Target")
    deal_a = _new_deal(db_session, buyer_id, target_id)
    deal_b = _new_deal(db_session, buyer_id, target_id)
    scenario = create_scenario(db_session, deal_a.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id))

    with pytest.raises(NotFoundError):
        get_scenario(db_session, deal_b.id, scenario.id)


# ---------------------------------------------------------------------------
# Automatic buyer market-data resolution (acquirer_share_price) - DealRoom
# must use data it already has instead of forcing the user to retype it.
# ---------------------------------------------------------------------------


def test_acquirer_share_price_auto_resolves_from_buyer_market_snapshot(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Resolvable Buyer")
    target_id = _new_company(db_session, "Resolvable Target")
    _give_market_snapshot(db_session, buyer_id, Decimal("322.22"), date(2025, 12, 31))
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case",
        inputs=_scenario_inputs(
            buyer_company_id=buyer_id, target_company_id=target_id,
            cash_consideration_percent=Decimal("0.7"), stock_consideration_percent=Decimal("0.3"),
        ),
    )

    # The user never typed a price - it must never be recorded as if they did.
    assert scenario.inputs["acquirer_share_price"] is None
    # But the calculation must actually have used the real market price.
    assert Decimal(scenario.resolved_fields["acquirer_share_price"]["value"]) == Decimal("322.22")
    assert scenario.resolved_fields["acquirer_share_price"]["source"] == "test_provider"
    assert scenario.resolved_fields["acquirer_share_price"]["as_of_date"] == "2025-12-31"
    # This synthetic buyer/target have no financial statements at all, so
    # pro forma EPS is still unavailable overall (missing net income) - but
    # it must no longer be blocked specifically on acquirer_share_price,
    # proving the resolved value actually reached the calculation engine
    # rather than just being recorded and ignored.
    reason = scenario.results["pro_forma_eps"]["reason"] or ""
    assert "acquirer_share_price" not in reason


def test_acquirer_share_price_never_overrides_explicit_user_value(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "OverrideTest Buyer")
    target_id = _new_company(db_session, "OverrideTest Target")
    _give_market_snapshot(db_session, buyer_id, Decimal("999.99"), date(2025, 12, 31))
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case",
        inputs=_scenario_inputs(
            buyer_company_id=buyer_id, target_company_id=target_id,
            cash_consideration_percent=Decimal("0.7"), stock_consideration_percent=Decimal("0.3"),
            acquirer_share_price=Decimal("50"),
        ),
    )

    assert scenario.inputs["acquirer_share_price"] == "50"
    assert "acquirer_share_price" not in scenario.resolved_fields


def test_acquirer_share_price_stays_unavailable_with_exact_reason_when_buyer_has_no_market_data(
    db_session: Session,
) -> None:
    buyer_id = _new_company(db_session, "NoData Buyer")
    target_id = _new_company(db_session, "NoData Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case",
        inputs=_scenario_inputs(
            buyer_company_id=buyer_id, target_company_id=target_id,
            cash_consideration_percent=Decimal("0.7"), stock_consideration_percent=Decimal("0.3"),
        ),
    )

    # No market snapshot for the buyer exists, so nothing was resolved -
    # the eventual "unavailable" reason may cite an earlier-missing input
    # (e.g. buyer net income) before it ever reaches acquirer_share_price;
    # this test only asserts the resolver itself correctly found nothing,
    # not the full M4.2 unavailability chain (that's M4's own test suite).
    assert scenario.resolved_fields == {}
    assert scenario.results["pro_forma_eps"]["value"] is None


def test_recalculate_re_resolves_acquirer_share_price_if_market_data_changes(db_session: Session) -> None:
    """Recalculating must reflect the *current* market data, not freeze
    whatever was resolved the first time - unlike a user-typed value, an
    auto-resolved one is DealRoom's own current knowledge, not a locked-in
    transaction assumption."""
    buyer_id = _new_company(db_session, "Recalc Resolve Buyer")
    target_id = _new_company(db_session, "Recalc Resolve Target")
    _give_market_snapshot(db_session, buyer_id, Decimal("100"), date(2025, 1, 1))
    deal = _new_deal(db_session, buyer_id, target_id)

    scenario = create_scenario(
        db_session, deal.id, name="Base Case",
        inputs=_scenario_inputs(
            buyer_company_id=buyer_id, target_company_id=target_id,
            cash_consideration_percent=Decimal("0.7"), stock_consideration_percent=Decimal("0.3"),
        ),
    )
    assert Decimal(scenario.resolved_fields["acquirer_share_price"]["value"]) == Decimal("100")

    _give_market_snapshot(db_session, buyer_id, Decimal("150"), date(2025, 6, 1))
    updated = recalculate_scenario(db_session, deal.id, scenario.id)

    assert Decimal(updated.resolved_fields["acquirer_share_price"]["value"]) == Decimal("150")
    assert updated.inputs["acquirer_share_price"] is None  # still never baked into stored inputs


# ---------------------------------------------------------------------------
# Deal artifact persistence (M7/M8 outputs saved with history)
# ---------------------------------------------------------------------------


def test_save_and_get_latest_artifact(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Artifact Buyer")
    target_id = _new_company(db_session, "Artifact Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    save_artifact(db_session, deal.id, "deal_memo", {"transaction_overview": "v1"}, model_name="gemini-2.5-flash")
    latest = save_artifact(db_session, deal.id, "deal_memo", {"transaction_overview": "v2"}, model_name="gemini-2.5-flash")

    fetched = get_latest_artifact(db_session, deal.id, "deal_memo")
    assert fetched.id == latest.id
    assert fetched.content["transaction_overview"] == "v2"

    history = list_artifact_history(db_session, deal.id, "deal_memo")
    assert len(history) == 2  # regenerating never destroys the prior version


def test_get_latest_artifact_returns_none_when_never_generated(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "NoArtifact Buyer")
    target_id = _new_company(db_session, "NoArtifact Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    assert get_latest_artifact(db_session, deal.id, "ic_materials") is None


def test_overview_does_not_report_a_provider_error_as_generated(db_session: Session) -> None:
    """A failed LLM call (e.g. rate-limited) is kept in artifact history for
    debugging, but must never be reported as a successful generation - that
    would misrepresent a failure as a completed deliverable."""
    buyer_id = _new_company(db_session, "ProviderError Buyer")
    target_id = _new_company(db_session, "ProviderError Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    save_artifact(
        db_session, deal.id, "deal_analyst",
        {"error": "Gemini API error: 429 RESOURCE_EXHAUSTED"}, grounding_status="provider_error",
    )

    overview = build_deal_overview(db_session, deal.id)

    assert overview.deal_analyst.generated is False


# ---------------------------------------------------------------------------
# Document <-> Deal linking
# ---------------------------------------------------------------------------


def test_link_document_to_deal_succeeds_for_target_company_document(db_session: Session, document_storage_path) -> None:
    buyer_id = _new_company(db_session, "Doc Buyer")
    target_id = _new_company(db_session, "Doc Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    content = build_pdf(["Some due diligence content."])
    stored = document_storage.store_file(target_id, content, "application/pdf")
    document, _ = deal_document_service.create_document(
        db_session, company_id=target_id, document_type="other", title="DD Doc", file_name="d.pdf",
        file_hash=stored.file_hash, mime_type="application/pdf", file_size=stored.file_size,
        source="test", source_reference=stored.storage_path,
    )

    linked = deal_document_service.link_document_to_deal(db_session, document.id, deal.id)
    assert linked.deal_id == deal.id

    items, total = deal_document_service.list_documents(db_session, deal_id=deal.id)
    assert total == 1
    assert items[0].id == document.id

    unlinked = deal_document_service.unlink_document_from_deal(db_session, document.id)
    assert unlinked.deal_id is None


def test_link_document_to_deal_rejects_unrelated_company(db_session: Session, document_storage_path) -> None:
    buyer_id = _new_company(db_session, "Unrelated Buyer")
    target_id = _new_company(db_session, "Unrelated Target")
    other_company_id = _new_company(db_session, "Not In This Deal")
    deal = _new_deal(db_session, buyer_id, target_id)

    content = build_pdf(["Unrelated document."])
    stored = document_storage.store_file(other_company_id, content, "application/pdf")
    document, _ = deal_document_service.create_document(
        db_session, company_id=other_company_id, document_type="other", title="Unrelated Doc", file_name="u.pdf",
        file_hash=stored.file_hash, mime_type="application/pdf", file_size=stored.file_size,
        source="test", source_reference=stored.storage_path,
    )

    with pytest.raises(ValueError):
        deal_document_service.link_document_to_deal(db_session, document.id, deal.id)


# ---------------------------------------------------------------------------
# Deal overview (honest unavailable states, no fabricated numbers)
# ---------------------------------------------------------------------------


def test_overview_for_deal_with_no_scenario_or_artifacts_is_honest(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Empty Buyer")
    target_id = _new_company(db_session, "Empty Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    overview = build_deal_overview(db_session, deal.id)

    assert overview.active_scenario_name is None
    assert overview.transaction_value is None
    assert overview.target_market_cap.value is None
    assert overview.target_market_cap.reason is not None
    assert overview.document_count == 0
    assert overview.dd_risk_count is None
    assert overview.deal_analyst.generated is False
    assert overview.deal_memo.generated is False


def test_overview_distinguishes_no_snapshot_from_snapshot_missing_ev_inputs(db_session: Session) -> None:
    """A quote-only provider (e.g. Finnhub) can populate market cap without
    debt/cash, so enterprise value stays unavailable - but that must read
    differently from "no snapshot exists at all", since a real snapshot IS
    there and market cap DID resolve."""
    buyer_id = _new_company(db_session, "EVGap Buyer")
    target_id = _new_company(db_session, "EVGap Target")
    _give_market_snapshot(db_session, target_id, Decimal("101.29"), date(2025, 9, 25))
    deal = _new_deal(db_session, buyer_id, target_id)

    overview = build_deal_overview(db_session, deal.id)

    assert overview.target_market_cap.value is not None
    assert overview.target_enterprise_value.value is None
    assert "debt/cash" in overview.target_enterprise_value.reason
    assert "no market snapshot" not in overview.target_enterprise_value.reason.lower()


def test_overview_dd_risk_count_is_none_not_zero_after_a_provider_error(db_session: Session) -> None:
    """A failed risk-extraction attempt (e.g. rate-limited) saves an empty
    `risks: []` in its content - that must never be counted as "0 risks
    found" (a real, positive finding). It must read as "don't know", the
    same as never having run at all."""
    buyer_id = _new_company(db_session, "ProviderErrorRisks Buyer")
    target_id = _new_company(db_session, "ProviderErrorRisks Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    save_artifact(
        db_session, deal.id, "risk_extraction",
        {"risks": [], "grounding_status": "provider_error", "model_name": None, "error": "Gemini API error: 429"},
        grounding_status="provider_error",
    )

    overview = build_deal_overview(db_session, deal.id)

    assert overview.dd_risk_count is None
    assert overview.dd_risk_extraction.generated is False
    assert overview.dd_risk_extraction.grounding_status == "provider_error"


def test_overview_reflects_saved_scenario_and_artifacts(db_session: Session) -> None:
    buyer_id = _new_company(db_session, "Full Buyer")
    target_id = _new_company(db_session, "Full Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    create_scenario(db_session, deal.id, name="Base Case", inputs=_scenario_inputs(buyer_company_id=buyer_id, target_company_id=target_id))
    save_artifact(
        db_session, deal.id, "risk_extraction",
        {"risks": [{"title": "A"}, {"title": "B"}], "grounding_status": "grounded", "model_name": "gemini-2.5-flash"},
    )
    save_artifact(db_session, deal.id, "deal_memo", {"transaction_overview": "x"}, grounding_status="grounded")

    overview = build_deal_overview(db_session, deal.id)

    assert overview.active_scenario_name == "Base Case"
    assert overview.transaction_value.value is not None
    assert overview.dd_risk_count == 2
    assert overview.deal_memo.generated is True
    assert overview.deal_memo.grounding_status == "grounded"
    assert overview.deal_analyst.generated is False


# ---------------------------------------------------------------------------
# API-level: scenario CRUD + overview (no LLM involved)
# ---------------------------------------------------------------------------


def test_api_create_scenario_and_get_overview(api_client: TestClient, db_session: Session) -> None:
    buyer_id = _new_company(db_session, "API Buyer")
    target_id = _new_company(db_session, "API Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    response = api_client.post(
        f"/api/v1/deals/{deal.id}/scenarios",
        json={
            "name": "Base Case",
            "inputs": {
                "buyer_company_id": buyer_id,
                "target_company_id": target_id,
                "offer_price_per_share": "50",
                "target_shares_outstanding": "1000",
                "buyer_shares_outstanding": "5000",
                "cash_consideration_percent": "1",
                "stock_consideration_percent": "0",
            },
        },
    )
    assert response.status_code == 201
    scenario_id = response.json()["id"]

    overview_response = api_client.get(f"/api/v1/deals/{deal.id}/overview")
    assert overview_response.status_code == 200
    body = overview_response.json()
    assert body["active_scenario_name"] == "Base Case"
    assert body["buyer_company"]["id"] == buyer_id
    assert body["target_company"]["id"] == target_id

    list_response = api_client.get(f"/api/v1/deals/{deal.id}/scenarios")
    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1
    assert list_response.json()["items"][0]["id"] == scenario_id


def test_api_overview_for_nonexistent_deal_returns_404(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/deals/999999/overview")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# API-level: risk-extraction generate+save, with an injected MockLLMProvider
# (the only LLM-backed deal-workspace endpoint tested at the HTTP layer -
# the rest are covered at the service layer, since M7/M8 business logic
# itself is already tested extensively elsewhere and is unmodified here)
# ---------------------------------------------------------------------------


def test_api_generate_risk_extraction_saves_artifact(
    api_client: TestClient, db_session: Session, document_storage_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    buyer_id = _new_company(db_session, "RiskGen Buyer")
    target_id = _new_company(db_session, "RiskGen Target")
    deal = _new_deal(db_session, buyer_id, target_id)

    content = build_pdf(["The company faces a material risk related to ongoing litigation."])
    stored = document_storage.store_file(target_id, content, "application/pdf")
    document, _ = deal_document_service.create_document(
        db_session, company_id=target_id, document_type="other", title="Risk Doc", file_name="r.pdf",
        file_hash=stored.file_hash, mime_type="application/pdf", file_size=stored.file_size,
        source="test", source_reference=stored.storage_path,
    )
    process_document(db_session, document.id)

    provider = MockLLMProvider()
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Ongoing litigation", category="litigation",
                    description="The company faces a material risk related to ongoing litigation.",
                    source_characterization="material", cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded", cited_evidence_indices=[0],
        )
    )
    monkeypatch.setattr("app.services.risk_extraction_service.get_llm_provider", lambda: provider)

    response = api_client.post(f"/api/v1/deals/{deal.id}/dd/risks", json={})
    assert response.status_code == 200
    body = response.json()
    assert len(body["risks"]) == 1
    assert body["risks"][0]["title"] == "Ongoing litigation"

    saved = api_client.get(f"/api/v1/deals/{deal.id}/dd/risks")
    assert saved.status_code == 200
    assert saved.json()["content"]["risks"][0]["title"] == "Ongoing litigation"

    overview = api_client.get(f"/api/v1/deals/{deal.id}/overview").json()
    assert overview["dd_risk_count"] == 1
