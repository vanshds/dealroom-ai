"""Live ranking, portfolio monitor, alerts (materiality + format), planner alternatives, chat intents and API."""

import datetime as dt
import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import update

from app.portfolio import chat, portfolio_alerts, portfolio_monitor as pm, portfolio_planner, portfolio_ranking, scenario_parser, service
from app.portfolio.market_data import ProviderUnavailableError, SecurityInfo
from app.portfolio.models import PfNews, PfPriceCoverage, Portfolio
from app.portfolio.price_store import get_or_create_security
from app.portfolio.risk_advanced import risk_contributions
from app.portfolio.schemas import ChatRequest, PortfolioCreate
from tests._pf_market import END, build_market, px

D = dt.date


def bday_before(d: dt.date, n: int) -> dt.date:
    out = d
    while n > 0:
        out -= dt.timedelta(days=1)
        if out.weekday() < 5:
            n -= 1
    return out


@pytest.fixture
def market(isolated_market_data):
    build_market(isolated_market_data)
    return isolated_market_data


@pytest.fixture(autouse=True)
def clean_portfolios(db_session):
    """The dev database may hold real portfolios; inside each test's rolled-back transaction start from an empty slate."""
    for existing in db_session.query(Portfolio).all():
        db_session.delete(existing)
    db_session.flush()


def make_portfolio(db, holdings, name, created: dt.date | None = None, start=D(2022, 3, 1)):
    payload = {"name": name, "market": "US", "base_currency": "USD", "start_date": start, "initial_value": 1_000_000, "mode": "mock",
               "holdings": [{"symbol": s, "mode": "percent", "value": w} for s, w in holdings]}
    p, _ = service.create_portfolio(db, PortfolioCreate(**payload))
    if created:
        p.created_at = dt.datetime(created.year, created.month, created.day, 12, tzinfo=dt.timezone.utc)
        db.flush()
    return p


# ───────────────────────── live ranking ─────────────────────────


def test_ranking_uses_each_portfolios_own_creation_date(db_session, market):
    ca, cb = bday_before(END, 10), bday_before(END, 40)
    a = make_portfolio(db_session, [("AAA", 100)], "A (recent)", ca)
    b = make_portfolio(db_session, [("BBB", 100)], "B (older)", cb)
    out = portfolio_ranking.rank(db_session, refresh=False)
    rows = {r["name"]: r for r in out["rows"]}
    for name, sym, created in (("A (recent)", "AAA", ca), ("B (older)", "BBB", cb)):
        r = rows[name]
        assert r["baseline_date"] == created.isoformat()  # created on a trading day: that close is the baseline
        assert r["since_creation"] == pytest.approx(px(market, sym, END) / px(market, sym, created) - 1, abs=1e-9)
        assert r["trading_days"] == len([d for d in pd.bdate_range(created, END)]) - 1
        assert r["today"] == pytest.approx(px(market, sym, END) / px(market, sym, bday_before(END, 1)) - 1, abs=1e-9)
        # the historical-simulation return is reported separately and is a different quantity
        assert r["historical_simulation_return"] == pytest.approx(px(market, sym, END) / px(market, sym, D(2022, 3, 1)) - 1, abs=1e-9)
        assert r["historical_simulation_return"] != pytest.approx(r["since_creation"])
    order = [r["name"] for r in out["rows"] if r["rank"]]
    assert order == sorted(order, key=lambda n: -rows[n]["since_creation"]) and out["sort"] == "since_creation"
    assert "never used for ranking" in out["definitions"]["historical_simulation_return"]


def test_created_on_weekend_uses_last_close_before(db_session, market):
    sat = bday_before(END, 6) + dt.timedelta(days=1)
    while sat.weekday() != 5:
        sat += dt.timedelta(days=1)
    p = make_portfolio(db_session, [("AAA", 100)], "Weekend", sat)
    r = portfolio_ranking.rank(db_session, refresh=False)["rows"][0]
    friday = sat - dt.timedelta(days=1)
    assert r["baseline_date"] == friday.isoformat() and r["since_creation"] == pytest.approx(px(market, "AAA", END) / px(market, "AAA", friday) - 1, abs=1e-9)


def test_created_today_has_zero_live_return_and_explicit_gaps(db_session, market):
    make_portfolio(db_session, [("AAA", 100)], "Fresh", END + dt.timedelta(days=3))
    r = portfolio_ranking.rank(db_session, refresh=False)["rows"][0]
    assert r["since_creation"] == 0.0 and r["trading_days"] == 0 and r["volatility"] is None and "no trading session" in r["gaps"]["volatility"]
    assert r["today"] is not None  # the last session's move still exists and is a different number


def test_annualized_and_ratios_need_enough_history(db_session, market):
    short = make_portfolio(db_session, [("AAA", 100)], "Short", bday_before(END, 12))
    long = make_portfolio(db_session, [("BBB", 100)], "Long", bday_before(END, 80))
    rows = {r["name"]: r for r in portfolio_ranking.rank(db_session, refresh=False)["rows"]}
    assert rows["Short"]["annualized"] is None and "calendar days" in rows["Short"]["gaps"]["annualized"] and rows["Short"]["volatility"] is None and rows["Short"]["max_drawdown"] is not None
    lr = rows["Long"]
    days = lr["calendar_days"]
    assert lr["annualized"] == pytest.approx((1 + lr["since_creation"]) ** (365.25 / days) - 1, abs=1e-9)
    assert lr["volatility"] is not None and lr["sharpe"] is not None and lr["max_drawdown"] <= 0


def test_sorting_directions(db_session, market):
    make_portfolio(db_session, [("AAA", 100)], "Hi vol", bday_before(END, 80))
    make_portfolio(db_session, [("BBB", 100)], "Lo vol", bday_before(END, 80))
    make_portfolio(db_session, [("AAA", 50), ("BBB", 50)], "Mixed", bday_before(END, 80))
    vol = [r for r in portfolio_ranking.rank(db_session, "volatility", refresh=False)["rows"] if r["rank"]]
    assert [r["volatility"] for r in vol] == sorted(r["volatility"] for r in vol)  # lower volatility ranks first
    daily = [r for r in portfolio_ranking.rank(db_session, "daily", refresh=False)["rows"] if r["rank"]]
    assert [r["today"] for r in daily] == sorted((r["today"] for r in daily), reverse=True)
    mdd = [r for r in portfolio_ranking.rank(db_session, "max_drawdown", refresh=False)["rows"] if r["rank"]]
    assert [r["max_drawdown"] for r in mdd] == sorted((r["max_drawdown"] for r in mdd), reverse=True)  # shallower drawdown first


def test_refresh_failures_are_reported_but_ranking_still_works(db_session, market):
    p = make_portfolio(db_session, [("AAA", 100)], "R", bday_before(END, 20))
    db_session.execute(update(PfPriceCoverage).values(fetched_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)))
    db_session.flush()
    market.fail_with = ProviderUnavailableError("offline")
    out = portfolio_ranking.rank(db_session, refresh=True)
    assert out["refresh_problems"] and out["rows"][0]["status"] == "ok"


def test_ranking_api(api_client, market):
    api_client.post("/api/v1/portfolio/portfolios", json={"name": "X", "market": "US", "base_currency": "USD", "start_date": "2022-03-01", "initial_value": 100000, "mode": "mock",
                                                          "holdings": [{"symbol": "AAA", "mode": "percent", "value": 100}]})
    r = api_client.get("/api/v1/portfolio/ranking", params={"refresh": "false"}).json()
    assert r["rows"] and r["definitions"]["today"] and r["rows"][0]["rank"] == 1
    assert api_client.get("/api/v1/portfolio/ranking", params={"sort": "bogus"}).status_code == 422


# ───────────────────────── monitor + alerts ─────────────────────────


def fake(holdings, hr=None, values=None, returns=None, price_returns=None, bench=None, sector_weights=None):
    idx = pd.bdate_range("2024-01-02", periods=400)
    returns = returns if returns is not None else pd.Series(np.random.default_rng(1).normal(0.0003, 0.008, 400), index=idx)
    values = values if values is not None else (1 + returns).cumprod() * 100
    return {"portfolio": {"id": 1, "name": "Fake"}, "metrics": {"benchmark": {"label": "S&P 500"}},
            "holdings": [{"symbol": s, "weight_current": w, "sector": sec} for s, w, sec in holdings],
            "construction": {"sector_exposure": sector_weights if sector_weights is not None else [{"name": n, "weight": v} for n, v in _sectors(holdings).items()]},
            "_internal": {"holding_returns": hr if hr is not None else pd.DataFrame({h[0]: np.random.default_rng(i).normal(0, 0.01, 400) for i, h in enumerate(holdings)}, index=idx),
                          "values": values, "returns": returns, "price_returns": price_returns if price_returns is not None else returns, "bench_returns": bench}}


def _sectors(holdings):
    out: dict = {}
    for _s, w, sec in holdings:
        out[sec] = out.get(sec, 0) + w
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def cond(conds, key):
    return next(c for c in conds if c["key"] == key)


def test_concentration_alert_fires_only_when_material():
    conc = fake([("A", 0.6, "Tech"), ("B", 0.3, "Health"), ("C", 0.1, "Energy")])
    c = cond(pm.concentration_conditions(conc), "concentration")
    assert c["triggered"] and c["metrics"]["top_holding"] == "A" and c["metrics"]["top3_weight"] == pytest.approx(1.0)
    balanced = fake([(s, 0.2, sec) for s, sec in zip("ABCDE", ["Tech", "Health", "Energy", "Financial Services", "Utilities"])])
    assert not any(c["triggered"] for c in pm.concentration_conditions(balanced))


def test_sector_alert_and_alert_text():
    a = fake([("A", 0.3, "Technology"), ("B", 0.25, "Technology"), ("C", 0.2, "Technology"), ("D", 0.25, "Healthcare")])
    conds = pm.concentration_conditions(a)
    assert cond(conds, "sector")["triggered"] and cond(conds, "sector")["metrics"]["weight"] == pytest.approx(0.75)
    alerts = portfolio_alerts.build_alerts(a, conds)
    sector = next(x for x in alerts if x["key"] == "sector")
    assert sector["severity"] == "elevated" and any("75%" in line for line in sector["what_changed"])
    assert any(act["kind"] == "stress" and act["query"] == "What if technology stocks fall 5%?" for act in sector["explore"])


def test_correlation_alert_needs_a_real_increase():
    idx = pd.bdate_range("2024-01-02", periods=400)
    rng = np.random.default_rng(5)
    early = pd.DataFrame(rng.normal(0, 0.01, (337, 3)), columns=list("ABC"))
    common = rng.normal(0, 0.01, 63)
    late = pd.DataFrame({c: common + rng.normal(0, 0.001, 63) for c in "ABC"})
    hr = pd.concat([early, late], ignore_index=True).set_axis(idx)
    h = [("A", 0.4, "T"), ("B", 0.3, "H"), ("C", 0.3, "E")]
    c = pm.correlation_condition(fake(h, hr=hr))
    assert c["triggered"] and c["metrics"]["recent_avg_correlation"] > 0.9 and c["metrics"]["change"] > 0.5
    flat = pd.DataFrame(rng.normal(0, 0.01, (400, 3)), columns=list("ABC")).set_axis(idx)
    assert not pm.correlation_condition(fake(h, hr=flat))["triggered"]
    short = pm.correlation_condition(fake(h, hr=flat.iloc[:100]))
    assert short["evaluated"] is False and "common trading days" in short["reason"]


def test_drawdown_alert_requires_floor_and_median():
    idx = pd.bdate_range("2024-01-02", periods=400)
    r = pd.Series(0.0005, index=idx)
    r.iloc[-30:] = -0.006  # ~16% slide
    c = pm.drawdown_condition(fake([("A", 1.0, "T")], values=(1 + r).cumprod() * 100, returns=r))
    assert c["triggered"] and c["metrics"]["current_drawdown"] < -0.15
    mild = pd.Series(0.0005, index=idx)
    mild.iloc[-10:] = -0.003  # ~3% dip: below the floor, never an alert
    assert not pm.drawdown_condition(fake([("A", 1.0, "T")], values=(1 + mild).cumprod() * 100, returns=mild))["triggered"]


def test_benchmark_and_streak_alerts_and_noise_filter():
    idx = pd.bdate_range("2024-01-02", periods=400)
    bench = pd.Series(0.0005, index=idx)
    lag = pd.Series(0.0005, index=idx)
    lag.iloc[-63:] = -0.0015  # ~12% behind over 63 days
    lag.iloc[-5:] = -0.005
    conds = pm.benchmark_condition(fake([("A", 1.0, "T")], price_returns=lag, bench=bench))
    assert cond(conds, "benchmark")["triggered"] and cond(conds, "underperformance_streak")["triggered"]
    noise = pd.Series(0.0005, index=idx)
    noise.iloc[-5:] = 0.0005 - 0.001  # five sessions behind, but only ~0.5% in total
    conds2 = pm.benchmark_condition(fake([("A", 1.0, "T")], price_returns=noise, bench=bench))
    assert not cond(conds2, "underperformance_streak")["triggered"] and not cond(conds2, "benchmark")["triggered"]
    assert not any(c["evaluated"] for c in pm.benchmark_condition(fake([("A", 1.0, "T")], bench=None)))


def test_volatility_alert():
    idx = pd.bdate_range("2024-01-02", periods=400)
    rng = np.random.default_rng(9)
    r = pd.Series(rng.normal(0, 0.005, 400), index=idx)
    r.iloc[-21:] = rng.normal(0, 0.025, 21)
    c = pm.volatility_condition(fake([("A", 1.0, "T")], returns=r))
    assert c["triggered"] and c["metrics"]["ratio"] > 1.5
    calm = pd.Series(rng.normal(0, 0.005, 400), index=idx)
    assert not pm.volatility_condition(fake([("A", 1.0, "T")], returns=calm))["triggered"]


def test_news_alert_requires_cluster_on_a_large_holding(db_session):
    sec = get_or_create_security(db_session, SecurityInfo("NWS", "News Co", "NMS", "USD", "US", "Technology"))
    now = dt.datetime.now(dt.timezone.utc)

    def add(n, score=-0.7):
        for i in range(n):
            db_session.add(PfNews(security_id=sec.id, headline=f"bad {i} {n}", source="Wire", url=f"https://x/{n}/{i}", published_at=now, provider="google_news",
                                  sentiment="negative", sentiment_score=score, sentiment_method="lexicon"))
        db_session.flush()

    a_big = fake([("NWS", 0.5, "Technology"), ("B", 0.5, "Health")])
    add(2)
    assert not pm.news_condition(db_session, a_big)["triggered"]  # two articles are noise
    add(3)
    c = pm.news_condition(db_session, a_big)
    assert c["triggered"] and c["metrics"]["findings"][0]["symbol"] == "NWS" and c["metrics"]["findings"][0]["headlines"][0]["url"]
    assert not pm.news_condition(db_session, fake([("NWS", 0.1, "Technology"), ("B", 0.9, "Health")]))["triggered"]  # too small a position


def test_alerts_are_well_formed_and_never_say_buy_or_sell():
    a = fake([("A", 0.62, "Technology"), ("B", 0.2, "Technology"), ("C", 0.18, "Healthcare")])
    alerts = portfolio_alerts.build_alerts(a, pm.concentration_conditions(a))
    assert alerts
    holdings = [{"symbol": s, "name": s, "sector": sec} for s, _w, sec in [("A", 0, "Technology"), ("B", 0, "Technology"), ("C", 0, "Healthcare")]]
    for al in alerts:
        assert al["what_changed"] and al["why_it_matters"] and al["explore"] and al["basis"] == "CALCULATED" and al["rule"]
        text = " ".join(al["what_changed"] + [al["why_it_matters"]] + [x["label"] for x in al["explore"]])
        assert not re.search(r"\b(sell|buy|should buy|should sell)\b", text, re.I)
        for act in al["explore"]:
            if act["kind"] == "stress":  # every suggested stress test must be runnable by the parser
                parsed = scenario_parser.parse_scenario(act["query"], holdings)
                assert parsed.kind != scenario_parser.UNSUPPORTED and parsed.shocks
    assert portfolio_alerts.build_alerts(fake([(s, 0.2, sec) for s, sec in zip("ABCDE", ["T", "H", "E", "F", "U"])]), [c for c in pm.concentration_conditions(fake([(s, 0.2, sec) for s, sec in zip("ABCDE", ["T", "H", "E", "F", "U"])]))]) == []


# ───────────────────────── planner / alternatives ─────────────────────────


def test_watch_lists_checks_and_alerts(db_session, market):
    make_portfolio(db_session, [("AAA", 80), ("BBB", 20)], "Concentrated")
    w = portfolio_planner.watch(db_session)
    p = w["portfolios"][0]
    assert p["status"] == "ok" and p["checks"] and any(c["key"] == "concentration" and c["triggered"] for c in p["checks"])
    assert any(a["key"] == "concentration" and a["severity"] in ("watch", "elevated") for a in w["alerts"])
    assert "never creates one" in w["materiality_note"] and w["thresholds"]["top_holding"] == 0.35


def test_alternatives_are_lower_concentration_and_valid(db_session, market):
    p = make_portfolio(db_session, [("AAA", 80), ("BBB", 15), ("ZZZ", 5)], "Alt")
    alt = portfolio_planner.alternatives(db_session, p)
    assert alt["available"] and len(alt["options"]) == 3
    lower = next(o for o in alt["options"] if o["name"] == alt["lower_concentration"])
    assert lower["top_weight"] < alt["current"]["top_weight"]
    for o in alt["options"]:
        assert sum(o["weights_percent"].values()) == pytest.approx(100.0, abs=1e-6) and sum(o["weights"].values()) == pytest.approx(1.0)
        assert o["create_payload"]["mode"] == "mock" and "recommend" not in o["description"].lower()
    rp = next(o for o in alt["options"] if o["name"] == "Risk parity")
    hr = service.get_analysis(db_session, p.id, touch=False)  # noqa: F841 - ensures analysis path works with the portfolio
    from app.portfolio.analysis import analyze
    a = analyze(db_session, p, include_series=False)
    rc = risk_contributions(a["_internal"]["holding_returns"][["AAA", "BBB", "ZZZ"]], rp["weights"])
    assert max(h["pct_of_risk"] for h in rc["holdings"]) - min(h["pct_of_risk"] for h in rc["holdings"]) < 0.02  # risk parity equalises risk contributions
    assert "not recommendations" in alt["disclaimer"] and "past" in alt["method_note"]


def test_alternative_payload_creates_a_portfolio(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json={"name": "Base", "market": "US", "base_currency": "USD", "start_date": "2022-03-01", "initial_value": 100000, "mode": "real",
                                                                "holdings": [{"symbol": "AAA", "mode": "percent", "value": 70}, {"symbol": "BBB", "mode": "percent", "value": 30}]}).json()["id"]
    alt = api_client.get(f"/api/v1/portfolio/portfolios/{pid}/alternatives").json()
    r = api_client.post("/api/v1/portfolio/portfolios", json=alt["options"][0]["create_payload"])
    assert r.status_code == 201 and r.json()["mode"] == "mock" and r.json()["label"].startswith("MOCK")


def test_alternatives_need_two_holdings_and_history(db_session, market):
    single = make_portfolio(db_session, [("AAA", 100)], "Single")
    assert portfolio_planner.alternatives(db_session, single)["available"] is False
    short = make_portfolio(db_session, [("AAA", 50), ("BBB", 50)], "Short", start=bday_before(END, 30))
    out = portfolio_planner.alternatives(db_session, short)
    assert out["available"] is False and "need 120" in out["reason"]


# ───────────────────────── chat intents ─────────────────────────


def ask(api_client, pid, question):
    return api_client.post("/api/v1/portfolio/chat", json={"question": question, "portfolio_ids": [pid], "use_llm": False}).json()


@pytest.fixture
def api_pid(api_client, market):
    return api_client.post("/api/v1/portfolio/portfolios", json={"name": "Chat", "market": "US", "base_currency": "USD", "start_date": "2022-03-01", "initial_value": 100000, "mode": "mock",
                                                                 "holdings": [{"symbol": "AAA", "mode": "percent", "value": 55}, {"symbol": "BBB", "mode": "percent", "value": 25}, {"symbol": "ZZZ", "mode": "percent", "value": 20}]}).json()["id"]


def test_chat_stress_question_runs_the_engine(api_client, api_pid):
    r = ask(api_client, api_pid, "What happens if technology falls 10%?")
    assert r["state"] in ("COMPLETED", "PARTIAL") and r["stress"]["scenario"]["kind"] == "market_shock" and r["method"] == "engine"
    labels = [k["label"] for k in r["sections"]["key_numbers"]]
    assert "Current value" in labels and "Scenario value" in labels and "Estimated change" in labels
    assert r["sections"]["limitations"] and "forecast" in r["answer"]


def test_chat_covid_question_and_unsupported_question(api_client, api_pid):
    r = ask(api_client, api_pid, "What if another COVID-like pandemic happens?")
    assert r["stress"]["analogues"][0]["name"].startswith("COVID") and "Historical analogue" in r["answer"]
    bad = ask(api_client, api_pid, "What if purple monkeys dance?")
    assert bad["state"] == "NO_EVIDENCE" and "stress" in bad and bad["stress"]["supported"] is False


def test_chat_planner_questions(api_client, api_pid):
    r = ask(api_client, api_pid, "Is anything concerning in my portfolio?")
    assert r["state"] == "COMPLETED" and "alerts" in r and "not instructions" in r["answer"] or "Nothing material" in r["answer"]
    r = ask(api_client, api_pid, "Which holding contributes most to my risk?")
    assert r["state"] == "COMPLETED" and "contributes the most to portfolio risk" in r["answer"] and r["sections"]["key_numbers"]
    r = ask(api_client, api_pid, "Show me a lower-concentration alternative.")
    assert r["state"] == "COMPLETED" and r["alternatives"]["available"] and "not a recommendation" in r["answer"]
    r = ask(api_client, api_pid, "Has my portfolio become riskier?")
    assert r["state"] == "COMPLETED" and "volatility" in r["answer"]


def test_chat_since_created_keeps_the_two_returns_apart(api_client, api_pid):
    r = ask(api_client, api_pid, "What's changed since I created this portfolio?")
    labels = {k["label"]: k["value"] for k in r["sections"]["key_numbers"]}
    assert "Return since creation (live)" in labels and "Historical simulation return (separate)" in labels and labels["Return since creation (live)"] != labels["Historical simulation return (separate)"]
    assert "separate from the historical simulation" in r["answer"]


def test_chat_compare_with_previous_portfolio(api_client, api_pid):
    api_client.post("/api/v1/portfolio/portfolios", json={"name": "Newer", "market": "US", "base_currency": "USD", "start_date": "2022-03-01", "initial_value": 100000, "mode": "mock",
                                                          "holdings": [{"symbol": "BBB", "mode": "percent", "value": 100}]})
    newer = api_client.get("/api/v1/portfolio/portfolios").json()["portfolios"][0]["id"]
    r = ask(api_client, newer, "Compare my current portfolio with my previous portfolio")
    assert r["state"] == "COMPLETED" and "(previous)" in r["sections"]["key_numbers"][0]["value"]
    first = ask(api_client, api_pid, "Compare my current portfolio with my previous portfolio")
    assert first["state"] == "NO_EVIDENCE"


def test_chat_stress_with_provider_error_is_flagged(db_session, market):
    class Boom:
        def generate(self, **kw):
            raise RuntimeError("down")

    p = make_portfolio(db_session, [("AAA", 60), ("BBB", 40)], "Boom")
    r = chat.answer(db_session, ChatRequest(question="What if another COVID-like pandemic happens?", portfolio_ids=[p.id]), Boom())
    assert r["state"] == "PROVIDER_ERROR" and r["stress"]["portfolio_impact"]["change_pct"] is not None and r["note"]


# ───────────────────────── stress / planner API ─────────────────────────


def test_stress_api(api_client, api_pid):
    assert api_client.post(f"/api/v1/portfolio/portfolios/{api_pid}/stress", json={"scenario": ""}).status_code == 422
    r = api_client.post(f"/api/v1/portfolio/portfolios/{api_pid}/stress", json={"scenario": "What if the S&P 500 falls 20%?", "use_llm": False})
    assert r.status_code == 200 and r.json()["scenario"]["kind"] == "market_shock" and r.json()["disclaimer"]
    c = api_client.post(f"/api/v1/portfolio/portfolios/{api_pid}/stress", json={"custom_shocks": [{"target": "AAA", "pct": -25}, {"target": "Technology", "pct": -5}], "use_llm": False}).json()
    assert c["scenario"]["kind"] == "custom" and {h["symbol"]: h["impact_pct"] for h in c["holding_impacts"]}["AAA"] == -0.25
    assert api_client.post("/api/v1/portfolio/portfolios/999999/stress", json={"scenario": "COVID"}).status_code == 404
    assert api_client.post(f"/api/v1/portfolio/portfolios/{api_pid}/stress", json={"custom_shocks": [{"target": "AAA", "pct": -500}]}).status_code == 422
    assert len(api_client.get("/api/v1/portfolio/stress/examples").json()["examples"]) >= 8


def test_planner_and_alert_endpoints(api_client, api_pid):
    p = api_client.get("/api/v1/portfolio/planner").json()
    assert p["portfolios"][0]["checks"] and "materiality_note" in p
    a = api_client.get("/api/v1/portfolio/alerts").json()
    assert "alerts" in a and a["thresholds"]
    one = api_client.get(f"/api/v1/portfolio/portfolios/{api_pid}/planner").json()
    assert len(one["portfolios"]) == 1 and api_client.get("/api/v1/portfolio/portfolios/999999/planner").status_code == 404
