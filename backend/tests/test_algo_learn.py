"""Algorithm Lab learning layer: strategy library, plain-language explanations, validation gate and running a rule on a portfolio's holdings."""

import pandas as pd
import pytest

from app.portfolio import algo_learn, algo_library, algo_portfolio, algo_service as svc
from app.portfolio.algo_spec import FACTORS, StrategyError, StrategySpec
from tests.test_algo_core import SYMS, make_prices
from tests.test_algo_service import START, END, clean_algo, market, momentum_spec, run  # noqa: F401  (fixtures)


def test_every_library_strategy_is_a_valid_documented_spec():
    cat = algo_library.catalogue()
    assert len(cat) == 8 and len({c["key"] for c in cat}) == 8
    for c in cat:
        for field in ("summary", "explain", "exploits", "fails"):
            assert len(c[field]) > 40, (c["key"], field)
        assert c["look_for"] and c["rules"]
        for universe in ("sp500", "nifty50", "custom"):
            spec = algo_library.instantiate(c["key"], universe, ["AAA", "BBB", "CCC"], 30)
            StrategySpec(**spec).validate_rules()
            assert all(f["left"].get("factor") in set(FACTORS) | {None} for f in spec.get("filters", []))
    custom = algo_library.instantiate("momentum", "custom", ["AAA", "BBB", "CCC"])
    assert custom["top_n"] == 2 and custom["benchmark"] is None  # cannot hold more names than the universe offers
    with pytest.raises(StrategyError):
        algo_library.instantiate("nonsense")
    with pytest.raises(StrategyError, match="two symbols"):
        algo_library.instantiate("momentum", "custom", ["AAA"])


def test_validation_gate_walks_from_incomplete_to_validated(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    v = svc.get_version(db_session, st.id)
    assert algo_learn.validation_status(db_session, v)["status"] == "incomplete"
    run(db_session, st, "backtest")
    mid = algo_learn.validation_status(db_session, v)
    assert mid["status"] == "incomplete" and not mid["validated"] and {c["key"]: c["state"] for c in mid["checks"]}["walkforward"] == "missing"
    with pytest.raises(StrategyError, match="validated"):
        svc.create_paper(db_session, st.id, 1000)
    run(db_session, st, "walkforward", train_years=1, test_years=1, step_years=1)
    done = algo_learn.validation_status(db_session, v)
    assert done["validated"] and done["status"] == "validated" and "not proof" in done["headline"]
    assert svc.list_strategies(db_session)[0]["validation"]["validated"] is True
    assert svc.strategy_view(db_session, svc.get_strategy(db_session, st.id))["versions"][0]["validation"]["status"] == "validated"


def test_overfitting_flag_blocks_validation(db_session, market, monkeypatch):
    st = svc.create_strategy(db_session, momentum_spec())
    run(db_session, st, "backtest")
    wf = run(db_session, st, "walkforward", train_years=1, test_years=1, step_years=1)
    flagged = dict(wf.result)
    flagged["summary"] = {**wf.result["summary"], "flag": "Out-of-sample Sharpe is less than half of in-sample: material degradation, a classic sign of overfitting."}
    wf.result = flagged
    db_session.commit()
    s = algo_learn.validation_status(db_session, svc.get_version(db_session, st.id))
    assert s["status"] == "needs_work" and not s["validated"]
    with pytest.raises(StrategyError, match="red flag"):
        svc.create_paper(db_session, st.id, 1000)
    items = algo_learn.explain_run(wf)["items"]
    assert any(i["title"] == "Why the score dropped" and i["tone"] == "warn" for i in items)


def test_every_run_kind_gets_plain_language_explanations(db_session, market):
    sma = {"name": "SMA", "universe": {"kind": "custom", "symbols": SYMS}, "filters": [{"left": {"factor": "sma", "params": {"window": {"$param": "fast"}}}, "op": ">", "right": {"factor": "sma", "params": {"window": {"$param": "slow"}}}}],
           "parameters": {"fast": 20, "slow": 100}, "param_grid": {"fast": [10, 20, 40], "slow": [80, 120, 200]}, "rebalance": "weekly", "benchmark": "^GSPC", "costs": {"commission_bps": 2, "spread_bps": 2, "slippage_bps": 2}}
    st = svc.create_strategy(db_session, sma)
    for kind, extra in (("backtest", {}), ("walkforward", {"train_years": 1, "test_years": 1}), ("robustness", {}), ("montecarlo", {"paths": 200}), ("regime", {})):
        r = run(db_session, st, kind, **extra)
        assert r.status == "completed", (kind, r.error)
        out = algo_learn.explain_run(r)
        assert out["items"], kind
        text = " ".join(i["text"] for i in out["items"])
        assert not any(w in text.lower() for w in ("you should buy", "you should sell", "we recommend", "will outperform"))  # explanations teach; they never advise or predict
        assert all(i["tone"] in ("good", "warn", "info") for i in out["items"])
    bt = [r for r in db_session.query(svc.AlgoRun).filter_by(strategy_id=st.id, kind="backtest")][0]
    titles = [i["title"] for i in algo_learn.explain_run(bt)["items"]]
    assert "What happened" in titles and "Worst fall" in titles and "Biased upward" in titles  # a list chosen today is still survivorship-biased
    pending = svc.create_run(db_session, st.id, "backtest", {})
    assert algo_learn.explain_run(pending)["items"] == []


def test_rule_versus_holding_the_portfolio(market):
    P = make_prices()
    spec = StrategySpec(**momentum_spec(top_n=2))
    weights = {s: 1 / len(SYMS) for s in SYMS}
    res = algo_portfolio.compare_on_holdings(P, spec, weights, capital=100_000, start=pd.Timestamp(START).date(), benchmark=(P["UP"] * 3))
    rule, hold = res["table"]
    assert rule["label"].startswith("Rule") and hold["label"].startswith("Portfolio held")
    assert res["verdict"]["beat_hold"] == (rule["total_return"] > hold["total_return"])
    assert res["verdict"]["cost_drag"] > 0 and "after costs" in res["verdict"]["headline"]
    s = res["series"]
    assert s["rule"][0] == pytest.approx(100, abs=2) and s["hold"][0] == pytest.approx(100, abs=0.2) and len(s["dates"]) == len(s["rule"]) == len(s["hold"])
    today = res["today"]
    assert abs(sum(r["rule_weight"] for r in today["rows"]) + today["rule_cash"] - 1) < 1e-6
    assert {r["action"] for r in today["rows"]} <= {"hold", "increase", "reduce", "exit", "add"} and "not an instruction" in today["disclaimer"]
    assert any(r["action"] in ("exit", "reduce") for r in today["rows"])  # a top-2 rule over six equal holdings must trim something
    explained = algo_learn.explain_portfolio_test(res)
    assert explained[1]["title"] == "Answer"


def test_top_n_is_capped_to_the_portfolio_size():
    spec = StrategySpec(**momentum_spec(top_n=5))
    out, notes = algo_portfolio.holdings_spec(spec, ["AAA", "BBB", "CCC"], "^GSPC")
    assert out.top_n == 2 and notes and out.universe.kind == "custom" and out.universe.symbols == ["AAA", "BBB", "CCC"]


def test_library_and_learn_api(api_client, db_session, market):
    lib = api_client.get("/api/v1/portfolio/algo/library").json()
    assert len(lib["strategies"]) == 8 and lib["universes"]
    r = api_client.post("/api/v1/portfolio/algo/library/trend/create", json={"universe": "custom", "symbols": SYMS, "auto_validate": False})
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["id"]
    assert body["versions"][0]["validation"]["status"] == "incomplete" and body["name"].startswith("Trend")
    assert api_client.post("/api/v1/portfolio/algo/library/trend/create", json={"universe": "mars"}).status_code == 422
    assert api_client.post("/api/v1/portfolio/algo/library/nope/create", json={}).status_code == 422
    done = api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/runs", json={"kind": "backtest", "sync": True, "params": {"start": START, "end": END.isoformat()}}).json()
    learn = api_client.get(f"/api/v1/portfolio/algo/runs/{done['id']}/learn").json()
    assert learn["items"] and learn["kind"] == "backtest"
    val = api_client.get(f"/api/v1/portfolio/algo/strategies/{sid}/validation").json()
    assert val["status"] == "incomplete" and val["checks"][0]["state"] == "pass"
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/paper", json={"capital": 1000}).status_code == 422
    assert api_client.post(f"/api/v1/portfolio/algo/strategies/{sid}/runs", json={"kind": "portfolio_test", "sync": True, "params": {}}).json()["status"] == "failed"  # no portfolio chosen: stored failure, not a crash


def test_portfolio_test_run_end_to_end(db_session, market):
    import datetime as dt

    from app.portfolio import service
    from app.portfolio.schemas import PortfolioCreate

    holdings = [{"symbol": s, "mode": "percent", "value": w} for s, w in zip(SYMS, (20, 20, 20, 20, 10, 10))]
    pf, _ = service.create_portfolio(db_session, PortfolioCreate(name="Algo P", market="US", base_currency="USD", start_date=dt.date(2021, 6, 1), initial_value=1_000_000, mode="mock", holdings=holdings))
    st = svc.create_strategy(db_session, momentum_spec(top_n=3))
    assert sorted(svc.portfolio_symbols(db_session, pf.id)) == sorted(SYMS)
    r = run(db_session, st, "portfolio_test", portfolio_id=pf.id, start=START)
    assert r.status == "completed", r.error
    res = r.result
    assert res["portfolio"]["name"] == "Algo P" and res["portfolio"]["holdings"] == len(SYMS)
    assert len(res["table"]) == 2 and res["verdict"]["headline"] and res["today"]["rows"]
    assert abs(sum(res["portfolio"]["weights"].values()) - 1) < 0.02 or abs(sum(res["portfolio"]["weights"].values()) - 100) < 2  # stored as the portfolio reports them
    assert any(i["title"] == "Answer" for i in algo_learn.explain_run(r)["items"])
    bad = run(db_session, st, "portfolio_test", portfolio_id=999999)
    assert bad.status == "failed" and "not found" in bad.error


def test_losing_on_unseen_data_fails_validation(db_session, market):
    st = svc.create_strategy(db_session, momentum_spec())
    run(db_session, st, "backtest")
    wf = run(db_session, st, "walkforward", train_years=1, test_years=1, step_years=1)
    losing = dict(wf.result)
    losing["summary"] = {**wf.result["summary"], "flag": None, "cagr": {"in_sample": -0.05, "out_of_sample": -0.08}, "sharpe": {"in_sample": -0.3, "out_of_sample": -0.6}}
    wf.result = losing
    db_session.commit()
    s = algo_learn.validation_status(db_session, svc.get_version(db_session, st.id))
    assert s["status"] == "needs_work" and "did not make money" in " ".join(c["detail"] for c in s["checks"])
    assert any(i["title"] == "Lost money on unseen data" for i in algo_learn.explain_run(wf)["items"])


def test_held_portfolio_uses_share_counts_not_todays_weights():
    idx = pd.date_range("2022-01-03", periods=3, freq="B")
    panel = pd.DataFrame({"UP": [10.0, 20.0, 40.0], "FLAT": [10.0, 10.0, 10.0]}, index=idx)
    # one share of each today is worth 40 and 10; on the first day they were worth 10 and 10
    w = algo_portfolio.start_weights(panel, {"UP": 0.8, "FLAT": 0.2}, idx[0], idx[-1])
    assert w["UP"] == pytest.approx(w["FLAT"])


def test_interrupted_runs_are_failed(db_session, market):
    import datetime as dt

    st = svc.create_strategy(db_session, momentum_spec())
    fresh = svc.create_run(db_session, st.id, "backtest")
    assert svc.get_run(db_session, fresh.id).status == "queued"  # a recent run is left alone while serving
    old = svc.create_run(db_session, st.id, "backtest")
    old.created_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)
    db_session.commit()
    assert svc.get_run(db_session, old.id).status == "failed" and "Interrupted" in old.error
    assert svc.fail_unfinished(db_session, older_than=None, strategy_id=st.id) == 1 and fresh.status == "failed"
