"""HTTP-level tests for the deal intelligence endpoints and the cross-feature
integration (Overview, Deal Analyst, IC Materials consuming the findings)."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services import llm_provider
from app.services.deal_scenario_record_service import create_scenario
from tests.intel_helpers import add_annual_period, add_processed_document, new_deal_with_companies, scenario_inputs

CUSTOMER_CHUNK = "Our top 3 customers account for 47% of revenue."


def _seed(db: Session):
    deal, buyer, target = new_deal_with_companies(db)
    add_annual_period(db, buyer.id, 2025, {"revenue": Decimal("900000"), "net_income": Decimal("100000"),
                                           "total_assets": Decimal("2000000"), "stockholders_equity": Decimal("800000")})
    add_annual_period(db, target.id, 2025, {"revenue": Decimal("400000"), "net_income": Decimal("4000"), "operating_income": Decimal("30000"),
                                            "total_assets": Decimal("200000"), "stockholders_equity": Decimal("80000"),
                                            "total_debt": Decimal("20000"), "cash_and_equivalents": Decimal("5000")})
    scenario = create_scenario(db, deal.id, name="Base Case", inputs=scenario_inputs(
        buyer.id, target.id, acquirer_share_price=Decimal("100"), cash_consideration_percent=Decimal("0.5"),
        stock_consideration_percent=Decimal("0.5"), financing_amount=Decimal("40000"), interest_rate=Decimal("0.10"),
        tax_rate=Decimal("0.25"), synergy_amount=Decimal("8000")))
    add_processed_document(db, company_id=target.id, deal_id=deal.id, title="CIM",
                           chunks=[CUSTOMER_CHUNK, "Revenue of $14 billion in FY2025."])
    return deal, buyer, target, scenario


def test_every_route_returns_404_for_an_unknown_deal(api_client: TestClient) -> None:
    gets = ["investigations", "findings", "truth", "truth/claims", "meetings", "open-requests", "stress", "memory/entries",
            "memory/similar", "memory/outcomes", "knowledge"]
    for path in gets:
        assert api_client.get(f"/api/v1/deals/99999999/{path}").status_code == 404, path
    assert api_client.post("/api/v1/deals/99999999/investigations").status_code == 404
    assert api_client.post("/api/v1/deals/99999999/truth/run").status_code == 404
    assert api_client.post("/api/v1/deals/99999999/memory/capture").status_code == 404


def test_investigation_endpoints_and_cross_deal_isolation(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    other, _b2, _t2 = new_deal_with_companies(db_session)

    response = api_client.post(f"/api/v1/deals/{deal.id}/investigations", json={"categories": ["customer"], "use_llm": False, "max_iterations": 1})
    assert response.status_code == 201
    body = response.json()
    assert body["state"] in ("COMPLETED", "PARTIAL") and body["iterations_run"] == 1
    assert any(f["affected_metric"] == "customer_concentration" and f["supporting_citations"] for f in body["findings"])

    assert api_client.get(f"/api/v1/deals/{deal.id}/investigations/{body['id']}").status_code == 200
    assert api_client.get(f"/api/v1/deals/{other.id}/investigations/{body['id']}").status_code == 404  # another deal's run
    assert [i["id"] for i in api_client.get(f"/api/v1/deals/{deal.id}/investigations").json()] == [body["id"]]
    assert api_client.get(f"/api/v1/deals/{other.id}/investigations").json() == []

    finding = body["findings"][0]
    patched = api_client.patch(f"/api/v1/deals/{deal.id}/findings/{finding['id']}", json={"status": "confirmed"})
    assert patched.status_code == 200 and patched.json()["status"] == "confirmed"
    assert api_client.patch(f"/api/v1/deals/{other.id}/findings/{finding['id']}", json={"status": "dismissed"}).status_code == 404
    assert api_client.patch(f"/api/v1/deals/{deal.id}/findings/{finding['id']}", json={"status": "bogus"}).status_code == 422


def test_deal_truth_endpoints(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    assert api_client.get(f"/api/v1/deals/{deal.id}/truth").json()["state"] == "NO_EVIDENCE"
    run = api_client.post(f"/api/v1/deals/{deal.id}/truth/run", json={}).json()
    assert run["state"] == "COMPLETED" and run["total_claims"] > 0
    assert api_client.get(f"/api/v1/deals/{deal.id}/truth").json()["total_claims"] == run["total_claims"]
    document_claims = api_client.get(f"/api/v1/deals/{deal.id}/truth/claims?metric=customer_concentration").json()
    assert document_claims and document_claims[0]["citation"]["page_start"] == 1


def test_meeting_endpoints_transcript_audio_actions_and_errors(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    other, _b2, _t2 = new_deal_with_companies(db_session)

    created = api_client.post(f"/api/v1/deals/{deal.id}/meetings/transcript", json={
        "title": "Mgmt call", "use_llm": False,
        "transcript_text": "Buyer [00:10]: What is the churn rate by cohort?\nCFO [00:20]: I don't have that number. We'll get back to you.\nCFO [00:40]: Revenue was $14 billion in FY2025."})
    assert created.status_code == 201
    detail = created.json()
    meeting_id = detail["meeting"]["id"]
    assert detail["meeting"]["state"] == "COMPLETED" and len(detail["segments"]) == 3
    assert api_client.get(f"/api/v1/deals/{other.id}/meetings/{meeting_id}").status_code == 404

    request = detail["open_requests"][0]
    assert request["question"] == "What is the churn rate by cohort?" and request["owner"] == "CFO"
    updated = api_client.patch(f"/api/v1/deals/{deal.id}/open-requests/{request['id']}", json={"status": "PARTIALLY_ANSWERED"})
    assert updated.json()["status"] == "PARTIALLY_ANSWERED"
    assert api_client.patch(f"/api/v1/deals/{other.id}/open-requests/{request['id']}", json={"status": "ANSWERED"}).status_code == 404

    action = api_client.post(f"/api/v1/deals/{deal.id}/meetings/{meeting_id}/actions", json={"action": "send_to_dd", "target_id": request["id"]})
    assert action.status_code == 200 and action.json()["persisted"] == "investigation_findings"
    renamed = api_client.patch(f"/api/v1/deals/{deal.id}/meetings/{meeting_id}/speakers", json={"speaker_map": {"CFO": "Jane Doe (CFO)"}})
    assert renamed.json()["segments"][1]["display_speaker"] == "Jane Doe (CFO)"

    # Audio with the default (mock) speech provider: persisted as PROVIDER_ERROR, never a made-up transcript.
    audio = api_client.post(f"/api/v1/deals/{deal.id}/meetings/audio", data={"title": "Recording", "use_llm": "false"},
                            files={"file": ("call.mp3", b"not-really-audio", "audio/mpeg")})
    assert audio.status_code == 201
    assert audio.json()["meeting"]["state"] == "PROVIDER_ERROR" and audio.json()["segments"] == []
    bad_type = api_client.post(f"/api/v1/deals/{deal.id}/meetings/audio", data={"title": "x"}, files={"file": ("notes.pdf", b"abc", "application/pdf")})
    assert bad_type.status_code == 422


def test_stress_endpoints_never_touch_the_base_scenario(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, scenario = _seed(db_session)
    other, _b2, _t2 = new_deal_with_companies(db_session)
    run = api_client.post(f"/api/v1/deals/{deal.id}/stress/run", json={"scenario_id": scenario.id, "use_llm": False, "max_runs": 120})
    assert run.status_code == 201 and run.json()["state"] in ("COMPLETED", "PARTIAL")
    run_id = run.json()["id"]
    assert api_client.get(f"/api/v1/deals/{deal.id}/stress/{run_id}").status_code == 200
    assert api_client.get(f"/api/v1/deals/{other.id}/stress/{run_id}").status_code == 404
    assert api_client.post(f"/api/v1/deals/{other.id}/stress/run", json={"scenario_id": scenario.id, "use_llm": False}).status_code == 404

    what_if = api_client.post(f"/api/v1/deals/{deal.id}/stress/what-if", json={"scenario_id": scenario.id, "overrides": {"tax_rate": "0.2"}})
    assert what_if.status_code == 200 and what_if.json()["saved"] is False
    applied = api_client.post(f"/api/v1/deals/{deal.id}/stress/apply", json={"scenario_id": scenario.id, "overrides": {"tax_rate": "0.2"}, "name": "Stress: low tax"})
    assert applied.status_code == 201 and applied.json()["saved"] is True and applied.json()["scenario_id"] != scenario.id
    scenarios = api_client.get(f"/api/v1/deals/{deal.id}/scenarios").json()["items"]
    assert sorted(s["name"] for s in scenarios) == ["Base Case", "Stress: low tax"]
    assert api_client.post(f"/api/v1/deals/{deal.id}/stress/what-if", json={"scenario_id": scenario.id, "overrides": {"revenue": "1"}}).status_code == 422


def test_memory_endpoints(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    assert api_client.get(f"/api/v1/deals/{deal.id}/memory/similar").json()["state"] == "NO_EVIDENCE"
    capture = api_client.post(f"/api/v1/deals/{deal.id}/memory/capture", json={
        "share_across_deals": True, "assumptions": [{"category": "procurement_synergy", "value": "0.12", "unit": "ratio", "basis": "addressable spend"}]})
    assert capture.status_code == 200 and capture.json()["by_kind"]["profile"] == 1
    assert len(api_client.get(f"/api/v1/deals/{deal.id}/memory/entries").json()) == capture.json()["entries_written"]
    outcome = api_client.post(f"/api/v1/deals/{deal.id}/memory/outcomes", json={
        "category": "synergy", "metric": "Realized synergy", "projected": "500", "actual": "380", "cause": "delay", "shareable": True})
    assert outcome.status_code == 201 and Decimal(outcome.json()["variance"]) == Decimal("-120")
    assert len(api_client.get(f"/api/v1/deals/{deal.id}/memory/outcomes").json()) == 1


def test_overview_and_knowledge_surface_all_five_systems(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, scenario = _seed(db_session)
    empty = api_client.get(f"/api/v1/deals/{deal.id}/overview").json()["intelligence"]
    assert empty["investigation"] is None and empty["deal_truth"] is None and empty["management"] is None and empty["stress"] is None

    api_client.post(f"/api/v1/deals/{deal.id}/investigations", json={"categories": ["customer", "financial"], "use_llm": False, "max_iterations": 1})
    api_client.post(f"/api/v1/deals/{deal.id}/meetings/transcript", json={
        "title": "Call", "use_llm": False, "transcript_text": "CFO: We'll send the schedule.\nCFO: Revenue was $14 billion in FY2025."})
    api_client.post(f"/api/v1/deals/{deal.id}/stress/run", json={"scenario_id": scenario.id, "use_llm": False, "max_runs": 80})

    knowledge = api_client.get(f"/api/v1/deals/{deal.id}/overview").json()["intelligence"]
    assert knowledge["investigation"]["findings"] >= 1
    assert knowledge["deal_truth"]["conflicting_claims"] >= 2
    assert knowledge["management"]["open_requests"] >= 1
    assert knowledge["stress"]["top_sensitive"]
    assert knowledge["memory"]["captured"] is False
    assert api_client.get(f"/api/v1/deals/{deal.id}/knowledge").json()["deal_truth"]["total_claims"] == knowledge["deal_truth"]["total_claims"]


def test_deal_analyst_and_ic_materials_consume_the_new_intelligence(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    api_client.post(f"/api/v1/deals/{deal.id}/investigations", json={"categories": ["customer"], "use_llm": False, "max_iterations": 1})
    mock = llm_provider.get_llm_provider()  # the shared mock the autouse fixture installs for every module
    mock.call_log.clear()

    assert api_client.post(f"/api/v1/deals/{deal.id}/deal-analyst", json={}).status_code == 200
    analyst_message = next(c for c in mock.call_log if "STRUCTURED FACTS" in c["messages"][0]["content"])["messages"][0]["content"]
    assert "PRIOR AI ANALYSIS FOR THIS DEAL" in analyst_message
    assert "customer concentration" in analyst_message.lower() or "47%" in analyst_message
    assert "DEAL TRUTH" in analyst_message

    mock.call_log.clear()
    assert api_client.post(f"/api/v1/deals/{deal.id}/ic-materials", json={}).status_code == 200
    assert any("PRIOR AI ANALYSIS FOR THIS DEAL" in c["messages"][0]["content"] for c in mock.call_log)

    mock.call_log.clear()
    assert api_client.post(f"/api/v1/deals/{deal.id}/memo", json={}).status_code == 200
    assert any("PRIOR AI ANALYSIS FOR THIS DEAL" in c["messages"][0]["content"] for c in mock.call_log)


def test_analyst_prompt_has_no_intelligence_block_when_nothing_was_run(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t = new_deal_with_companies(db_session)
    mock = llm_provider.get_llm_provider()
    mock.call_log.clear()
    assert api_client.post(f"/api/v1/deals/{deal.id}/deal-analyst", json={}).status_code == 200
    assert not any("PRIOR AI ANALYSIS" in c["messages"][0]["content"] for c in mock.call_log)


def test_deliverables_carry_the_investigator_findings_with_citations(api_client: TestClient, db_session: Session) -> None:
    deal, _b, _t, _s = _seed(db_session)
    for path in ("deal-analyst", "ic-materials", "memo"):
        assert api_client.post(f"/api/v1/deals/{deal.id}/{path}", json={}).json()["intelligence_findings"] == []  # nothing run yet
    api_client.post(f"/api/v1/deals/{deal.id}/investigations", json={"categories": ["customer"], "use_llm": False, "max_iterations": 1})
    for path in ("deal-analyst", "ic-materials", "memo"):
        body = api_client.post(f"/api/v1/deals/{deal.id}/{path}", json={}).json()
        findings = body["intelligence_findings"]
        assert findings and findings[0]["severity"] in ("critical", "high", "medium")
        concentration = next(f for f in findings if "Customer concentration" in f["title"])
        assert concentration["citations"][0]["document_title"] == "CIM" and concentration["follow_up_questions"]
    saved = api_client.get(f"/api/v1/deals/{deal.id}/ic-materials").json()["content"]
    assert saved["intelligence_findings"]  # persisted with the artifact, not only returned once


def test_one_trigger_phrase_pair_creates_a_single_open_request() -> None:
    from app.services.management_intelligence_service import detect_requests
    from app.services.speech_provider import TranscriptSegment

    requests = detect_requests([
        TranscriptSegment("Speaker 1", "What is the churn rate by cohort?"),
        TranscriptSegment("Speaker 2", "I don't have that number in front of me. We'll get back to you with the schedule."),
    ])
    assert [r["question"] for r in requests] == ["What is the churn rate by cohort?"]
