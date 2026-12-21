"""Portfolio AI service + API tests against a mock market-data provider (no network)."""

import datetime as dt
from decimal import Decimal

import pytest

from app.portfolio.market_data import Bar, ProviderUnavailableError, SecurityInfo


def _bars(start: dt.date, n: int, daily: float, base: float = 100.0, wobble: float = 0.0):
    out, price, d = [], base, start
    while len(out) < n:
        if d.weekday() < 5:
            price *= 1 + daily + (wobble if len(out) % 2 else -wobble)
            out.append(Bar(date=d, close=Decimal(str(round(price, 4))), adj_close=Decimal(str(round(price, 4))), volume=1_000_000))
        d += dt.timedelta(days=1)
    return out


@pytest.fixture
def market(isolated_market_data):
    m = isolated_market_data
    start = dt.date(2024, 1, 1)
    m.add(SecurityInfo("AAA", "Alpha Corp", "NMS", "USD", "US", "Technology"), _bars(start, 400, 0.001, 100, 0.01))
    m.add(SecurityInfo("BBB", "Beta Inc", "NYQ", "USD", "US", "Health Care"), _bars(start, 400, 0.0004, 50, 0.006))
    m.add(SecurityInfo("^GSPC", "S&P 500", None, "USD", "US", None, quote_type="INDEX"), _bars(start, 400, 0.0005, 4000, 0.004))
    return m


def _payload(**over):
    body = {"name": "T1", "market": "US", "base_currency": "USD", "start_date": "2024-02-01", "initial_value": 100000,
            "holdings": [{"symbol": "AAA", "mode": "percent", "value": 60}, {"symbol": "BBB", "mode": "percent", "value": 40}]}
    body.update(over)
    return body


def test_create_analyze_and_gaps(api_client, market):
    r = api_client.post("/api/v1/portfolio/portfolios", json=_payload(mode="mock"))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert r.json()["label"].startswith("MOCK PORTFOLIO")
    a = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/analysis", json={}).json()
    assert a["summary"]["invested"] == pytest.approx(100000)
    assert a["summary"]["current_value"] > 0
    assert len(a["holdings"]) == 2 and a["metrics"]["risk"]["volatility"]["value"] is not None
    assert a["tracking"]["change_since_creation"] == pytest.approx(a["summary"]["current_value"] - 100000)
    assert a["metrics"]["benchmark"]["label"] == "S&P 500"
    b = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/analysis", json={}).json()
    assert b["tracking"]["since_last_visit"] is not None


def test_validation_errors(api_client, market):
    url = "/api/v1/portfolio/portfolios"
    bad = api_client.post(url, json=_payload(holdings=[{"symbol": "AAA", "mode": "percent", "value": 60}, {"symbol": "BBB", "mode": "percent", "value": 30}]))
    assert bad.status_code == 422 and "100%" in bad.text
    dup = api_client.post(url, json=_payload(holdings=[{"symbol": "AAA", "mode": "percent", "value": 50}, {"symbol": "AAA", "mode": "percent", "value": 50}]))
    assert dup.status_code == 422
    future = api_client.post(url, json=_payload(start_date=(dt.date.today() + dt.timedelta(days=5)).isoformat()))
    assert future.status_code == 422
    unknown = api_client.post(url, json=_payload(holdings=[{"symbol": "ZZZ", "mode": "percent", "value": 100}]))
    assert unknown.status_code == 422 and "ZZZ" in unknown.text
    mism = api_client.post(url, json=_payload(holdings=[{"symbol": "AAA", "mode": "amount", "value": 50000}, {"symbol": "BBB", "mode": "amount", "value": 10000}]))
    assert mism.status_code == 422 and "initial" in mism.text


def test_quantity_mode_derives_initial_value(api_client, market):
    r = api_client.post("/api/v1/portfolio/portfolios", json=_payload(holdings=[{"symbol": "AAA", "mode": "quantity", "value": 100}], initial_value=1))
    assert r.status_code == 201, r.text
    assert r.json()["initial_value"] > 1000


def test_duplicate_rebalance_edit_delete(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=_payload()).json()["id"]
    dup = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/duplicate", json={"name": "Copy", "mode": "mock"})
    assert dup.status_code == 201 and dup.json()["mode"] == "mock" and len(dup.json()["holdings"]) == 2
    rb = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/rebalance", json={"mode": "equal", "date": "2024-06-03"})
    assert rb.status_code == 200 and rb.json()["weights"]["AAA"] == pytest.approx(50)
    assert api_client.post(f"/api/v1/portfolio/portfolios/{pid}/rebalance", json={"mode": "weights", "weights": {"AAA": 70, "BBB": 20}}).status_code == 422
    kinds = [i["kind"] for i in api_client.get(f"/api/v1/portfolio/portfolios/{pid}/timeline").json()["items"]]
    assert "created" in kinds and "allocation" in kinds and "rebalance" in kinds
    up = api_client.put(f"/api/v1/portfolio/portfolios/{pid}", json={"name": "Renamed"})
    assert up.status_code == 200 and up.json()["name"] == "Renamed"
    assert api_client.delete(f"/api/v1/portfolio/portfolios/{pid}").status_code == 204
    assert api_client.get(f"/api/v1/portfolio/portfolios/{pid}").status_code == 404


def test_scenarios_reproducible(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=_payload(start_date="2024-01-02")).json()["id"]
    one = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/scenarios", json={"paths": 500}).json()
    two = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/scenarios", json={"paths": 500}).json()
    assert one == two and "disclaimer" in one


def test_compare_same_start(api_client, market):
    a = api_client.post("/api/v1/portfolio/portfolios", json=_payload(name="A")).json()["id"]
    b = api_client.post("/api/v1/portfolio/portfolios", json=_payload(name="B", start_date="2024-03-01", holdings=[{"symbol": "AAA", "mode": "percent", "value": 100}])).json()["id"]
    r = api_client.post("/api/v1/portfolio/compare", json={"portfolio_ids": [a, b], "same_start_date": "2024-04-01"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["same_start_date"] == "2024-04-01" and len(body["table"]) > 10
    assert body["growth_of_100"]["series"][str(a)][0] == pytest.approx(100)
    assert body["portfolio_correlation"] is not None


def test_provider_outage_is_explicit(api_client, market):
    market.fail_with = ProviderUnavailableError("offline")
    r = api_client.get("/api/v1/portfolio/search", params={"q": "alpha"})
    assert r.status_code == 503 and r.json()["detail"]["error"] == "market_data_unavailable"


def test_chat_deterministic_and_guard(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=_payload()).json()["id"]
    r = api_client.post("/api/v1/portfolio/chat", json={"question": "What are my biggest risks?", "portfolio_ids": [pid], "use_llm": False}).json()
    assert r["state"] == "COMPLETED" and r["method"] == "deterministic" and "volatility" in r["answer"]
    r2 = api_client.post("/api/v1/portfolio/chat", json={"question": "Summarise", "portfolio_ids": [pid]}).json()
    assert r2["state"] in {"PARTIAL", "PROVIDER_ERROR", "COMPLETED"} and r2["answer"]
    missing = api_client.post("/api/v1/portfolio/chat", json={"question": "hi", "portfolio_ids": [999999]}).json()
    assert missing["state"] == "RETRIEVAL_ERROR"


def test_sentiment_lexicon(market):
    from app.portfolio.news import classify

    out = classify(["Company beats estimates, shares surge", "Regulator opens probe, stock plunges", "Company holds annual meeting"], None)
    assert [o[0] for o in out] == ["positive", "negative", "neutral"] and all(o[2] == "lexicon" for o in out)
