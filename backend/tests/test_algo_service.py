"""Algorithm Lab: persistence, versioning, run kinds, comparison, paper trading, AI analyst, strategy report and API."""

import datetime as dt
import io
import re
from decimal import Decimal
from types import SimpleNamespace

import pypdf
import pytest
from sqlalchemy import delete

from app.portfolio import algo_ai, algo_report, algo_service as svc
from app.portfolio.algo_models import AlgoStrategy
from app.portfolio.algo_spec import StrategyError
from app.portfolio.market_data import Bar, SecurityInfo
from tests.test_algo_core import SYMS, make_prices

END = dt.date(2023, 12, 20)
START = "2021-01-04"


@pytest.fixture(autouse=True)
def clean_algo(db_session):
    db_session.execute(delete(AlgoStrategy))  # the dev database may hold real strategies; start each test from an empty slate (rolled back after)
    db_session.flush()


@pytest.fixture
def market(isolated_market_data):
    P = make_prices()
    sectors = {"WIN": "Technology", "UP": "Technology", "FLAT": "Healthcare", "DOWN": "Energy", "VOLA": "Financial Services", "CALM": "Consumer Defensive"}
    for s in SYMS:
        bars = [Bar(d.date(), Decimal(str(round(v, 4))), Decimal(str(round(v, 4))), 1_000_000) for d, v in P[s].items()]
        isolated_market_data.add(SecurityInfo(s, f"{s} Corp", "NMS", "USD", "US", sectors[s]), bars)
    bench = [Bar(d.date(), Decimal(str(round(v, 4))), Decimal(str(round(v, 4))), 0) for d, v in (P["UP"] * 3).items()]
    isolated_market_data.add(SecurityInfo("^GSPC", "S&P 500", None, "USD", "US", None, quote_type="INDEX"), bench)
    return isolated_market_data


def momentum_spec(**kw):
    s = {"name": "Mom 3", "thesis": "Hold the three strongest 6-month momentum names.", "universe": {"kind": "custom", "symbols": SYMS}, "rank": {"factor": "momentum", "params": {"window": 126}, "direction": "desc"}, "top_n": 3,
         "rebalance": "monthly", "benchmark": "^GSPC", "costs": {"commission_bps": 5, "spread_bps": 4, "slippage_bps": 3}}
    s.update(kw)
    return s


def sma_spec():
    return {"name": "SMA cross", "thesis": "Trend following.", "universe": {"kind": "custom", "symbols": SYMS}, "filters": [{"left": {"factor": "sma", "params": {"window": {"$param": "fast"}}}, "op": ">", "right": {"factor": "sma", "params": {"window": {"$param": "slow"}}}}],
            "parameters": {"fast": 20, "slow": 100}, "param_grid": {"fast": [10, 20, 40], "slow": [80, 120, 200]}, "rebalance": "weekly", "benchmark": "^GSPC", "costs": {"commission_bps": 2, "spread_bps": 2, "slippage_bps": 2}}


def run(db, st, kind, version=None, **params):
    base = {"start": START, "end": END.isoformat()} if kind in ("backtest", "montecarlo", "regime") else {}
    r = svc.create_run(db, st.id, kind, {**base, **params}, version)
    return svc.execute_run(db, r.id)


# ───────────────────────── strategies and versioning ─────────────────────────


def test_strategy_versions_are_immutable(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    bt1 = run(db_session, st, "backtest")
    assert bt1.status == "completed" and svc.get_version(db_session, st.id).version == 1
    v1_spec = dict(svc.get_version(db_session, st.id, 1).spec)
    changed = momentum_spec(top_n=2)
    v2 = svc.new_version(db_session, st.id, changed, "Hold two names")
    assert v2.version == 2 and svc.get_version(db_session, st.id, 1).spec == v1_spec  # version 1 is untouched
    with pytest.raises(StrategyError, match="identical"):
        svc.new_version(db_session, st.id, changed)
    bt2 = run(db_session, st, "backtest")
    assert bt2.version_id == v2.id and bt1.version_id != bt2.version_id and bt1.result["spec"]["top_n"] == 3 and bt2.result["spec"]["top_n"] == 2  # each result stays attached to the version that produced it
    view = svc.strategy_view(db_session, svc.get_strategy(db_session, st.id))
    assert [v["version"] for v in view["versions"]] == [1, 2] and view["versions"][0]["runs"][0]["headline"]["total_return"] == bt1.result["metrics"]["total_return"]
    assert {r["rule"] for r in view["versions"][1]["rules"]} >= {"Universe", "Ranking", "Selection", "Rebalance", "Transaction costs"}
    assert svc.list_strategies(db_session)[0]["versions"] == 2 and svc.list_strategies(db_session)[0]["backtest"]["sharpe"] is not None
    with pytest.raises(svc.AlgoNotFound):
        svc.get_version(db_session, st.id, 9)


def test_invalid_specs_are_rejected_before_saving(db_session):
    with pytest.raises(StrategyError):
        svc.create_strategy(db_session, {"name": "x", "universe": {"kind": "custom", "symbols": ["A", "B"]}})
    with pytest.raises(Exception):
        svc.create_strategy(db_session, {"name": "x", "universe": {"kind": "custom", "symbols": ["A", "B"]}, "rank": {"factor": "astrology"}, "top_n": 1})


# ───────────────────────── run kinds ─────────────────────────


def test_every_run_kind_completes_and_stores_results(db_session, market):
    st = svc.create_strategy(db_session, sma_spec())
    bt = run(db_session, st, "backtest")
    assert bt.status == "completed" and bt.result["metrics"]["final_value"] > 0 and bt.result["data"]["symbols_used"] == 6 and bt.result["survivorship_bias"] is True
    assert bt.result["methodology"]["survivorship"].startswith("SURVIVORSHIP-BIAS LIMITATION")
    wf = run(db_session, st, "walkforward", train_years=2, test_years=1)
    assert wf.status == "completed" and wf.result["summary"]["windows_evaluated"] >= 1 and wf.result["rows"][0]["candidates_tested"] == 9
    rb = run(db_session, st, "robustness", x_param="slow", y_param="fast")
    assert rb.status == "completed" and rb.result["available"] and len(rb.result["grid"]) == 3
    mc = run(db_session, st, "montecarlo", horizon_days=252, paths=800)
    assert mc.status == "completed" and mc.result["label"] == "STATISTICAL SIMULATION — NOT A FORECAST"
    rg = run(db_session, st, "regime")
    assert rg.status == "completed" and any(x["regime"].startswith("Bull") for x in rg.result["rows"]) and any("10-year yield" in n for n in rg.result["notes"])  # no yield history in the mock: stated, not invented
    opt = run(db_session, st, "optimization", methods=["equal", "min_variance", "hrp"])
    assert opt.status == "completed" and len(opt.result["results"]) == 3 and opt.result["label_note"].startswith("MODEL RESULT")
    assert svc.get_run(db_session, bt.id).result["capital"] == 100_000.0 and svc.run_view(bt)["result"]["metrics"]["rebalances"] > 10


def test_failed_runs_store_the_reason_and_unavailable_universe_members_are_reported(db_session, market):
    cap = svc.create_strategy(db_session, momentum_spec(weighting="market_cap"))
    failed = run(db_session, cap, "backtest")
    assert failed.status == "failed" and ("fundamentals" in failed.error or "never selected" in failed.error) and failed.result is None
    ghost = svc.create_strategy(db_session, momentum_spec(universe={"kind": "custom", "symbols": SYMS + ["GHOST"]}))
    ok = run(db_session, ghost, "backtest")
    assert ok.status == "completed" and "GHOST" in ok.result["data"]["symbols_skipped"] and any("GHOST" in n for n in ok.result["data_notes"])
    never = svc.create_strategy(db_session, {"name": "never", "universe": {"kind": "custom", "symbols": SYMS}, "filters": [{"left": {"factor": "price"}, "op": ">", "right": {"value": 1e9}}]})
    r = run(db_session, never, "backtest")
    assert r.status == "failed" and "never selected" in r.error
    nogrid = svc.create_strategy(db_session, momentum_spec(name="no grid"))
    assert "param_grid" in run(db_session, nogrid, "robustness").error
    with pytest.raises(StrategyError, match="Unknown run kind"):
        svc.create_run(db_session, nogrid.id, "astrology")


# ───────────────────────── comparison ─────────────────────────


def test_strategy_comparison_aligns_windows_and_adds_buy_and_hold(db_session, market):
    a = svc.create_strategy(db_session, momentum_spec(name="Strategy A"))
    b = svc.create_strategy(db_session, sma_spec())
    ra, rb = run(db_session, a, "backtest"), run(db_session, b, "backtest")
    cmp = svc.compare(db_session, [ra.id, rb.id])
    labels = list(cmp["equity"])
    assert "Strategy A v1" in labels and "SMA cross v1" in labels and "Buy & hold (equal-weight universe)" in labels and any(l.startswith("Benchmark") for l in labels)
    assert all(abs(v[0] - 100) < 1e-9 for v in cmp["equity"].values()) and cmp["window"][0] >= max(ra.result["effective_start"], rb.result["effective_start"])
    assert {r["label"] for r in cmp["table"]} >= set(labels) and set(cmp["drawdown"]) == set(labels) and set(cmp["annual_returns"]) == {"Strategy A v1", "SMA cross v1"}
    assert all(d <= 1e-12 for dd in cmp["drawdown"].values() for d in dd) and "net of costs" in cmp["note"]
    wf = run(db_session, b, "walkforward", train_years=2, test_years=1)
    with pytest.raises(StrategyError, match="not completed backtests"):
        svc.compare(db_session, [ra.id, wf.id])


def test_compare_rejects_non_overlapping_windows(db_session, market):
    a = svc.create_strategy(db_session, momentum_spec(name="Early"))
    b = svc.create_strategy(db_session, momentum_spec(name="Late"))
    r1 = svc.execute_run(db_session, svc.create_run(db_session, a.id, "backtest", {"start": "2019-06-03", "end": "2020-06-30"}).id)
    r2 = svc.execute_run(db_session, svc.create_run(db_session, b.id, "backtest", {"start": "2022-06-01", "end": "2023-06-30"}).id)
    assert r1.status == "completed" and r2.status == "completed"
    with pytest.raises(StrategyError, match="do not overlap"):
        svc.compare(db_session, [r1.id, r2.id])


# ───────────────────────── paper trading ─────────────────────────


def test_paper_trading_is_gated_labelled_and_virtual(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    with pytest.raises(StrategyError, match="completed backtest"):
        svc.create_paper(db_session, st.id, 100_000)
    run(db_session, st, "backtest")
    with pytest.raises(StrategyError, match="walk-forward"):  # a backtest alone is not enough: paper trading needs the unseen-data test as well
        svc.create_paper(db_session, st.id, 100_000)
    wf = run(db_session, st, "walkforward", train_years=1, test_years=1, step_years=1)
    assert wf.status == "completed", wf.error
    with pytest.raises(StrategyError, match="positive"):
        svc.create_paper(db_session, st.id, 0)
    p = svc.create_paper(db_session, st.id, 100_000, start=dt.date(2023, 3, 1))
    state = svc.paper_state(db_session, p.id)
    assert state["label"] == "PAPER TRADING — NOT REAL MONEY" and state["state"] == "ACTIVE" and "No orders are ever sent to a broker" in state["disclaimer"]
    assert state["capital"] == 100_000 and state["current_value"] > 0 and state["total_pnl"] == pytest.approx(state["current_value"] - 100_000) and state["positions"] and state["rebalances"]
    assert sum(pos["target_weight"] for pos in state["positions"]) == pytest.approx(1.0, abs=1e-4) and state["max_drawdown"] <= 0 and state["daily_pnl"] is not None
    assert state["validation"]["walk_forward_done"] is True and state["validation"]["validated"] is True and state["signals"]["last_decision"] < state["signals"]["executed"]
    assert abs(sum(pos["market_value"] for pos in state["positions"]) - state["current_value"]) < 0.06 * state["current_value"]  # positions + cash approximate the account value
    pending = svc.paper_state(db_session, svc.create_paper(db_session, st.id, 50_000, start=dt.date(2023, 12, 20)).id)
    assert pending["state"] == "PENDING" and pending["current_value"] == 50_000 and "next session" in pending["pending_note"] and pending["positions"] == []
    assert svc.list_paper(db_session)[0]["label"] == "PAPER TRADING — NOT REAL MONEY"


def test_no_real_money_execution_exists_anywhere():
    from app.main import app

    paths = " ".join(r.path.lower() for r in app.routes if hasattr(r, "path"))
    assert not re.search(r"broker|place[-_]?order|live[-_]?trad|execute[-_]?trade", paths)


# ───────────────────────── AI strategy analyst ─────────────────────────


def stub(text):
    return SimpleNamespace(generate=lambda **kw: SimpleNamespace(text=text, model="stub"))


def test_analyst_answers_from_stored_results_only(db_session, market):
    st = svc.create_strategy(db_session, sma_spec())
    none = algo_ai.answer(db_session, st.id, "Why is drawdown high?")
    assert none["state"] == "NO_EVIDENCE" and "no completed backtest" in none["answer"]
    bt = run(db_session, st, "backtest")
    run(db_session, st, "walkforward", train_years=2, test_years=1)
    run(db_session, st, "robustness", x_param="slow", y_param="fast")
    run(db_session, st, "regime")
    y = algo_ai.answer(db_session, st.id, "Why did this strategy fail in 2022?")
    ann = bt.result["annual_returns"]["2022"]
    assert y["state"] == "COMPLETED" and f"{ann * 100:.1f}%" in y["answer"] and any(k["label"] == "Strategy return 2022" for k in y["sections"]["key_numbers"]) and "backtest.contribution_by_year" in y["sections"]["sources"]
    assert algo_ai.answer(db_session, st.id, "Why did it fail in 2010?")["state"] == "NO_EVIDENCE"
    oos = algo_ai.answer(db_session, st.id, "Why is out-of-sample performance weaker?")
    assert oos["state"] == "COMPLETED" and any("in-sample" in k["label"] for k in oos["sections"]["key_numbers"]) and oos["sections"]["why"]
    frag = algo_ai.answer(db_session, st.id, "Which parameters are fragile?")
    assert frag["state"] == "COMPLETED" and "best" in frag["answer"].lower() and frag["sections"]["why"]
    cost = algo_ai.answer(db_session, st.id, "Does transaction cost matter?")
    ca = bt.result["cost_attribution"]
    assert f"{ca['costs_drag'] * 100:.1f}%" in cost["answer"] and cost["sections"]["sources"] == ["backtest.cost_attribution"]
    assert algo_ai.answer(db_session, st.id, "Where does this strategy historically struggle?")["state"] == "COMPLETED"
    dd = algo_ai.answer(db_session, st.id, "Why is drawdown high?")
    assert f"{bt.result['metrics']['max_drawdown']['value'] * 100:.1f}%" in dd["answer"] and dd["examples"]
    other = svc.create_strategy(db_session, momentum_spec(name="Momentum B"))
    run(db_session, other, "backtest")
    c = algo_ai.answer(db_session, other.id, "Compare Strategy A and B.")
    assert c["state"] == "COMPLETED" and len(c["sections"]["key_numbers"]) == 2 and "Sharpe" in c["sections"]["key_numbers"][0]["value"]


def test_analyst_grounding_rejects_invented_numbers(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    run(db_session, st, "backtest")
    base = algo_ai.answer(db_session, st.id, "Does transaction cost matter?")
    bad = algo_ai.answer(db_session, st.id, "Does transaction cost matter?", stub("Costs will eat 73.9% of returns next year."))
    assert bad["ai"]["state"] == "PARTIAL" and bad["ai"]["text"] is None and bad["answer"] == base["answer"] and "discarded" in bad["note"]
    first_pct = re.search(r"\d+\.\d%", base["answer"]).group(0)
    ok = algo_ai.answer(db_session, st.id, "Does transaction cost matter?", stub(f"Gross and net differ; the drag was {first_pct} in the backtest."))
    assert ok["ai"]["state"] == "COMPLETED"

    def boom(**kw):
        raise RuntimeError("down")

    err = algo_ai.answer(db_session, st.id, "Does transaction cost matter?", SimpleNamespace(generate=boom))
    assert err["ai"]["state"] == "PROVIDER_ERROR" and err["answer"] == base["answer"]


# ───────────────────────── strategy report ─────────────────────────


def test_strategy_report_pdf_structure(db_session, market):
    st = svc.create_strategy(db_session, sma_spec())
    for kind, kw in (("backtest", {}), ("walkforward", {"train_years": 2, "test_years": 1}), ("robustness", {"x_param": "slow", "y_param": "fast"}), ("montecarlo", {"paths": 500}), ("regime", {})):
        assert run(db_session, st, kind, **kw).status == "completed"
    ctx = algo_ai.latest_runs(db_session, st.id)
    data = algo_report.build_strategy_pdf({"id": st.id, "name": st.name, "thesis": st.thesis}, {"version": 1, "spec": ctx["version"].spec, "created_at": "2026-10-03"}, {**ctx["runs"], "_generated": "2026-10-03T10:00"}, "Explained from the computed results.")
    assert data[:5] == b"%PDF-" and data.rstrip().endswith(b"%%EOF")
    r = pypdf.PdfReader(io.BytesIO(data))
    text = re.sub(r"\s+", " ", "\n".join(p.extract_text() for p in r.pages))
    for token in ("STRATEGY REPORT", "1. Strategy Thesis", "2. Rules, Universe and Parameters", "3. Backtest Methodology", "4. Performance", "5. Risk and Drawdown", "6. Transaction Costs", "7. Walk-Forward Validation", "8. Parameter Robustness",
                  "9. Monte Carlo", "STATISTICAL SIMULATION", "10. Regime Analysis", "11. Rebalance History", "12. Limitations", "13. AI Analysis", "SURVIVORSHIP-BIAS LIMITATION", "= Net return", "NEXT trading day", "Page 1 of", "not forecasts"):
        assert token in text, token
    assert len(r.pages) >= 6 and "None" not in text and "nan" not in re.findall(r"\b\w+\b", text.lower())
    bare = algo_report.build_strategy_pdf({"id": 1, "name": "Bare", "thesis": ""}, {"version": 1, "spec": ctx["version"].spec}, {"_generated": ""}, None)
    t2 = re.sub(r"\s+", " ", "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(bare)).pages))
    assert "No backtest has been run" in t2 and "has not been run for this version" in t2


# ───────────────────────── API ─────────────────────────


def test_algo_api_end_to_end(api_client, market):
    f = api_client.get("/api/v1/portfolio/algo/factors").json()
    assert "momentum" in f["factors"] and "crossover" in f["operators"] and "next trading day" in f["execution"]
    parsed = api_client.post("/api/v1/portfolio/algo/parse", json={"text": "Select the 10 strongest stocks by 12-month momentum and rebalance monthly.", "use_llm": False}).json()
    assert parsed["rules"] and parsed["defaults"] and parsed["spec"]["top_n"] == 10 and parsed["unsupported"] == []
    assert api_client.post("/api/v1/portfolio/algo/parse", json={"text": "make me rich", "use_llm": False}).json()["unsupported"]
    created = api_client.post("/api/v1/portfolio/algo/strategies", json={"spec": momentum_spec(), "name": "API strategy"})
    assert created.status_code == 201 and created.json()["versions"][0]["rules"]
    sid = created.json()["id"]
    bad = api_client.post("/api/v1/portfolio/algo/strategies", json={"spec": {"name": "x", "universe": {"kind": "custom", "symbols": ["A", "B"]}}})
    assert bad.status_code == 422
    r = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/runs", json={"kind": "backtest", "sync": True, "params": {"start": START, "end": END.isoformat()}})
    assert r.status_code == 202 and r.json()["status"] == "completed" and r.json()["result"]["metrics"]["final_value"] > 0
    got = api_client.get(f"/api/v1/portfolio/algo/runs/{r.json()['id']}").json()
    assert got["headline"]["sharpe"] is not None
    assert api_client.get("/api/v1/portfolio/algo/runs/999999").status_code == 404 and api_client.get("/api/v1/portfolio/algo/strategies/999999").status_code == 404
    v2 = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/versions", json={"spec": momentum_spec(top_n=2), "note": "two"})
    assert v2.status_code == 201 and v2.json()["latest_version"] == 2
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/versions", json={"spec": momentum_spec(top_n=2)}).status_code == 422
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/runs", json={"kind": "astrology", "sync": True}).status_code == 422
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/paper", json={"capital": 100000, "version": 1}).status_code == 422  # not validated yet
    wf = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/runs", json={"kind": "walkforward", "sync": True, "version": 1, "params": {"train_years": 1, "test_years": 1}})
    assert wf.json()["status"] == "completed", wf.json()["error"]
    paper = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/paper", json={"capital": 100000, "version": 1})
    assert paper.status_code == 201 and paper.json()["label"] == "PAPER TRADING — NOT REAL MONEY"
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/paper", json={"capital": 100000, "version": 2}).status_code == 422  # version 2 has no backtest yet
    assert api_client.get("/api/v1/portfolio/algo/paper").json()["accounts"]
    chat = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/chat", json={"question": "Does transaction cost matter?", "version": 1, "use_llm": False}).json()
    assert chat["state"] == "COMPLETED" and chat["sections"]["key_numbers"]
    pdf = api_client.get(f"/api/v1/portfolio/algo/strategies/{sid}/report.pdf", params={"version": 1})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content[:5] == b"%PDF-" and "attachment" in pdf.headers["content-disposition"]
    other = api_client.post("/api/v1/portfolio/algo/strategies", json={"spec": sma_spec()}).json()["id"]
    r2 = api_client.post(f"/api/v1/portfolio/algo/strategies/{other}/runs", json={"kind": "backtest", "sync": True, "params": {"start": START, "end": END.isoformat()}}).json()
    cmp = api_client.post("/api/v1/portfolio/algo/compare", json={"run_ids": [r.json()["id"], r2["id"]]})
    assert cmp.status_code == 200 and len(cmp.json()["table"]) >= 3
    assert api_client.get("/api/v1/portfolio/algo/strategies").json()["strategies"][0]["versions"] >= 1


def test_portfolio_optimize_endpoint(api_client, market):
    pid = api_client.post("/api/v1/portfolio/portfolios", json={"name": "Opt", "market": "US", "base_currency": "USD", "start_date": "2019-03-01", "initial_value": 100000, "mode": "mock",
                                                                "holdings": [{"symbol": "WIN", "mode": "percent", "value": 60}, {"symbol": "CALM", "mode": "percent", "value": 25}, {"symbol": "DOWN", "mode": "percent", "value": 15}]}).json()["id"]
    r = api_client.post(f"/api/v1/portfolio/portfolios/{pid}/optimize", json={"methods": ["equal", "min_variance", "risk_parity"]})
    assert r.status_code == 200
    body = r.json()
    assert body["label_note"].startswith("MODEL RESULT") and len(body["results"]) == 3
    mv = next(x for x in body["results"] if x["method"] == "min_variance")
    assert mv["optimized"]["volatility"] <= mv["current"]["volatility"] + 1e-9 and sum(mv["weights"].values()) == pytest.approx(1.0) and mv["turnover_vs_current"] > 0
    assert api_client.post(f"/api/v1/portfolio/portfolios/{pid}/optimize", json={"methods": ["astrology"]}).status_code == 422
    assert api_client.post("/api/v1/portfolio/portfolios/999999/optimize", json={}).status_code == 404


# ───────────────────────── fundamentals (point-in-time) and universe providers ─────────────────────────


def test_fundamental_filter_uses_only_filed_statements(db_session, market):
    from app.portfolio.research_data import AnnualStatement, FinPoint, get_research_source

    src = get_research_source()
    eps = {"WIN": 2.0, "UP": 8.0, "FLAT": 1.0, "DOWN": 20.0, "VOLA": 4.0, "CALM": 6.0}
    for s, e in eps.items():
        src.stmts[s] = [AnnualStatement(dt.date(2019, 12, 31), {"eps": FinPoint(e, "SEC", "t", dt.date(2020, 2, 14)), "net_income": FinPoint(e * 10, "SEC", "t", dt.date(2020, 2, 14)), "diluted_shares": FinPoint(10, "SEC", "t", dt.date(2020, 2, 14))})]
    spec = {"name": "Cheap", "universe": {"kind": "custom", "symbols": SYMS}, "filters": [{"left": {"factor": "pe"}, "op": "<", "right": {"value": 30.0}}], "rebalance": "monthly", "benchmark": "^GSPC",
            "costs": {"commission_bps": 0, "spread_bps": 0, "slippage_bps": 0}}
    st = svc.create_strategy(db_session, spec)
    r = svc.execute_run(db_session, svc.create_run(db_session, st.id, "backtest", {"start": "2019-06-03", "end": END.isoformat()}).id)
    assert r.status == "completed", r.error
    first = r.result["rebalances"][0]
    assert first["decision_date"] >= "2020-02-14"  # nothing could be selected before the filing became public
    P = make_prices()
    t = P.index.get_loc(pd_ts(first["decision_date"]))
    expected = {s for s in SYMS if P[s].iloc[t] / eps[s] < 30}
    assert set(first["weights"]) == expected and expected  # selection equals P/E computed from price at t and the filed EPS


def pd_ts(s):
    import pandas as pd
    return pd.Timestamp(s)


def test_index_universe_providers_and_limitations(db_session, market):
    from app.portfolio import algo_data as ad
    from app.portfolio.algo_spec import StrategySpec

    p = ad._Tables()
    p.feed("<table><tr><th>Symbol</th><th>Security</th></tr>" + "".join(f"<tr><td>T{i}</td><td>Co {i}</td></tr>" for i in range(25)) + "</table>")
    assert p.tables[0][0] == ["Symbol", "Security"] and p.tables[0][1] == ["T0", "Co 0"] and len(p.tables[0]) == 26
    spec = StrategySpec(universe={"kind": "sp500", "limit": 3}, rank={"factor": "momentum"}, top_n=2)
    assert ad.universe_symbols(spec, fetcher=lambda k: ["A", "B", "C", "D", "E"]) == ["A", "B", "C"]

    def broken(kind):
        raise ad.UniverseUnavailable("The nifty500 constituent list could not be downloaded from NSE. Supply a custom universe instead.")

    with pytest.raises(StrategyError, match="custom universe"):
        ad.universe_symbols(StrategySpec(universe={"kind": "nifty500"}, rank={"factor": "momentum"}, top_n=2), fetcher=broken)
    st = svc.create_strategy(db_session, {"name": "idx", "universe": {"kind": "sp500", "limit": 6}, "rank": {"factor": "momentum", "params": {"window": 126}}, "top_n": 2, "benchmark": "^GSPC"})
    r = svc.execute_run(db_session, svc.create_run(db_session, st.id, "backtest", {"start": START, "end": END.isoformat()}).id, fetcher=lambda k: SYMS)
    assert r.status == "completed" and r.result["survivorship_bias"] is True and r.result["methodology"]["survivorship"]


def test_panel_is_limited_to_the_requested_window_plus_warmup(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    spec = svc.spec_of(svc.get_version(db_session, st.id))
    prep = svc.prepare(db_session, spec, dt.date(2022, 1, 3), None)
    assert prep["panel"].index[0].date() >= dt.date(2022, 1, 3) - dt.timedelta(days=505) and prep["panel"].index[0].date() < dt.date(2022, 1, 3)  # not the whole cached history
    assert prep["benchmark"].index[0] >= prep["panel"].index[0] - dt.timedelta(days=5)
