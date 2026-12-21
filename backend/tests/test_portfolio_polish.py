"""Product-polish guarantees: date semantics, like-for-like benchmark, structured chat, news drivers."""

import datetime as dt
from decimal import Decimal

import pytest

from app.portfolio.market_data import Bar, SecurityInfo


def _bars(start, n, daily, base=100.0, wobble=0.0):
    out, price, d = [], base, start
    while len(out) < n:
        if d.weekday() < 5:
            price *= 1 + daily + (wobble if len(out) % 2 else -wobble)
            out.append(Bar(date=d, close=Decimal(str(round(price, 4))), adj_close=Decimal(str(round(price * (1 + 0.0003 * len(out)), 4))), volume=1_000_000))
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


BODY = {"name": "Polish", "market": "US", "base_currency": "USD", "start_date": "2024-02-01", "initial_value": 100000, "mode": "mock",
        "holdings": [{"symbol": "AAA", "mode": "percent", "value": 60}, {"symbol": "BBB", "mode": "percent", "value": 40}]}


def test_timeline_separates_created_from_simulation_start(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=BODY).json()["id"]
    tl = api_client.get(f"/api/v1/portfolio/portfolios/{pid}/timeline").json()
    assert tl["dates"]["created"] == dt.date.today().isoformat()
    assert tl["dates"]["simulation_start"].startswith("2024-02")
    assert tl["dates"]["tracking_start"] == tl["dates"]["created"]
    created = [i for i in tl["items"] if i["kind"] == "created"]
    assert created and created[0]["date"] == tl["dates"]["created"] and created[0]["phase"] == "tracking"
    allocation = [i for i in tl["items"] if i["kind"] == "allocation"][0]
    assert allocation["phase"] == "simulation" and allocation["date"].startswith("2024-02")


def test_benchmark_is_compared_like_for_like(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=BODY).json()["id"]
    a = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/analysis", json={}).json()
    b = a["metrics"]["benchmark"]
    assert b["price_label"] == "S&P 500 Price Return"
    assert "price_return" in b and b["price_return"] == pytest.approx(b["total_return"])
    assert b["portfolio_price_return"] == pytest.approx(a["summary"]["price_only_return"])
    assert b["excess_price_return"] == pytest.approx(b["portfolio_price_return"] - b["price_return"])
    # dividends (adj_close above close) make total return exceed price return; the price comparison must not use it
    assert a["summary"]["total_return"]["value"] > a["summary"]["price_only_return"]


def test_chat_has_structured_sections(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json=BODY).json()["id"]
    r = api_client.post("/api/v1/portfolio/chat", json={"question": "How did my portfolio do versus the benchmark?", "portfolio_ids": [pid], "use_llm": False}).json()
    s = r["sections"]
    assert set(s) == {"key_numbers", "why", "limitations", "sources"}
    assert any("Price Return" in k["label"] for k in s["key_numbers"]) and s["sources"] and any("not financial advice" in x for x in s["limitations"])
    assert "Like-for-like" in r["answer"]


def test_compare_includes_price_based_benchmark_rows(api_client, market):
    a = api_client.post("/api/v1/portfolio/portfolios", json=BODY).json()["id"]
    b = api_client.post("/api/v1/portfolio/portfolios", json={**BODY, "name": "B"}).json()["id"]
    table = {r["key"]: r for r in api_client.post("/api/v1/portfolio/compare", json={"portfolio_ids": [a, b]}).json()["table"]}
    assert {"price_return", "benchmark_price_return", "excess_return", "benchmark_label"} <= set(table)
    assert table["benchmark_label"]["values"][0] == "S&P 500 Price Return"


def test_news_driver_contributions_sum_to_portfolio_score(db_session, market):
    import datetime as dtm

    from app.portfolio import news, service
    from app.portfolio.models import PfNews
    from app.portfolio.schemas import PortfolioCreate

    portfolio, _ = service.create_portfolio(db_session, PortfolioCreate(**{**BODY, "start_date": dt.date(2024, 2, 1)}))
    now = dtm.datetime.now(dtm.timezone.utc)
    for h, (label, score) in zip(portfolio.holdings, [("positive", 0.8), ("negative", -0.4)]):
        db_session.add(PfNews(security_id=h.security_id, headline=f"{h.security.symbol} headline", source="Wire", url=f"https://example.com/{h.security.symbol}",
                              published_at=now, provider="google_news", sentiment=label, sentiment_score=score, sentiment_method="lexicon"))
    db_session.flush()
    out = news.portfolio_news(db_session, portfolio, {"AAA": 0.6, "BBB": 0.4})
    assert sum(h["contribution"] for h in out["holdings"]) == pytest.approx(out["portfolio_score"], abs=0.01)
    assert all(i["url"] and i["source"] and i["published_at"] for h in out["holdings"] for i in h["items"])
    assert "not a recommendation" in out["disclaimer"]


def test_purchase_date_cannot_precede_portfolio_start(api_client, market):
    body = {**BODY, "holdings": [{"symbol": "AAA", "mode": "percent", "value": 100, "purchase_date": "2023-01-01"}]}
    r = api_client.post("/api/v1/portfolio/portfolios", json=body)
    assert r.status_code == 422 and "before the portfolio" in r.text


def test_snapshot_write_is_idempotent_per_day(api_client, db_session, market):
    from app.portfolio.models import PortfolioSnapshot

    pid = api_client.post("/api/v1/portfolio/portfolios", json=BODY).json()["id"]
    for _ in range(3):
        assert api_client.post(f"/api/v1/portfolio/portfolios/{pid}/analysis", json={}).status_code == 200
    assert db_session.query(PortfolioSnapshot).filter_by(portfolio_id=pid).count() == 1
