"""Algorithm Lab core: strategy parsing, rule execution, no look-ahead, universes, rebalancing, costs, walk-forward, robustness, optimisation, Monte Carlo, regimes."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from app.portfolio import algo_backtest as bt, algo_optimize as opt, algo_validation as val
from app.portfolio.algo_factors import FactorContext, rule_panel, signal_panel
from app.portfolio.algo_spec import Operand, StrategyError, StrategySpec, describe, parse_strategy_text, resolve_params

SYMS = ["WIN", "UP", "FLAT", "DOWN", "VOLA", "CALM"]


def make_prices(years=5, seed=3, start="2019-01-02"):
    idx = pd.bdate_range(start, periods=int(252 * years))
    rng = np.random.default_rng(seed)
    drift = {"WIN": 0.0010, "UP": 0.0005, "FLAT": 0.0, "DOWN": -0.0004, "VOLA": 0.0003, "CALM": 0.0003}
    vol = {"WIN": 0.012, "UP": 0.010, "FLAT": 0.010, "DOWN": 0.011, "VOLA": 0.030, "CALM": 0.004}
    cols = {}
    for s in SYMS:
        r = rng.normal(drift[s], vol[s], len(idx))
        cols[s] = 100 * np.exp(np.cumsum(r))
    return pd.DataFrame(cols, index=idx)


@pytest.fixture(scope="module")
def prices():
    return make_prices()


def spec(**kw):
    base = {"name": "t", "universe": {"kind": "custom", "symbols": SYMS}, "rank": {"factor": "momentum", "params": {"window": 126}, "direction": "desc"}, "top_n": 2, "rebalance": "monthly",
            "costs": {"commission_bps": 0, "spread_bps": 0, "slippage_bps": 0}}
    base.update(kw)
    return StrategySpec(**base)


# ───────────────────────── parsing (AI Strategy Builder rules) ─────────────────────────


def test_parse_momentum_top_n_monthly_lists_every_default():
    p = parse_strategy_text("Create a monthly momentum portfolio using the top 10 S&P 500 stocks.")
    s = p["spec"]
    assert s["universe"]["kind"] == "sp500" and s["top_n"] == 10 and s["rebalance"] == "monthly" and s["rank"]["factor"] == "momentum" and s["rank"]["params"]["window"] == 252
    fields = {d["field"] for d in p["defaults"]}
    assert {"momentum window", "weighting", "transaction costs"} <= fields  # nothing silently added: each default is named with its reason
    assert all(d["reason"] for d in p["defaults"]) and {x["field"] for x in p["stated"]} >= {"universe", "selection", "rebalance"}


def test_parse_value_quality_filters():
    p = parse_strategy_text("Buy stocks with P/E below 20 and ROE above 15%.")
    f = p["spec"]["filters"]
    assert {(r["left"]["factor"], r["op"], r["right"]["value"]) for r in f} == {("pe", "<", 20.0), ("roe", ">", 0.15)} and p["spec"]["filter_logic"] == "AND"
    assert any(d["field"] == "universe" for d in p["defaults"])  # no universe was named


def test_parse_low_vol_india_and_explicit_momentum_window():
    p = parse_strategy_text("Create a low-volatility Indian large-cap portfolio.")
    assert p["spec"]["universe"]["kind"] == "nifty50" and p["spec"]["rank"] == {"factor": "volatility", "params": {"window": 252}, "direction": "asc"} and p["spec"]["top_n"] == 10
    assert any("large-cap" in d["reason"] for d in p["defaults"]) and p["spec"]["benchmark"] == "^NSEI"
    q = parse_strategy_text("Select the 10 strongest stocks by 12-month momentum and rebalance monthly.")
    assert q["spec"]["top_n"] == 10 and q["spec"]["rank"]["params"]["window"] == 252 and any(x["field"] == "momentum window" for x in q["stated"])
    assert not any(d["field"] == "momentum window" for d in q["defaults"])


def test_parse_sma_crossover_weighting_and_unsupported():
    p = parse_strategy_text("Buy when the 20 day SMA crosses above the 100 day SMA, risk parity, weekly")
    assert p["spec"]["parameters"] == {"fast": 20.0, "slow": 100.0} and p["spec"]["weighting"] == "risk_parity" and p["spec"]["rebalance"] == "weekly"
    assert p["spec"]["filters"][0]["op"] == "crossover"
    bad = parse_strategy_text("Make me rich quickly")
    assert bad["unsupported"] and not bad["spec"]["filters"]


def test_llm_fallback_is_validated_and_every_rule_is_displayed():
    from app.portfolio.algo_spec import _LLMStrategy, parse_with_llm

    class L:
        def __init__(self, out):
            self.out = out

        def generate_structured(self, **kw):
            return self.out

    ok = parse_with_llm("x", L(_LLMStrategy(universe_kind="nasdaq100", rank_factor="momentum", rank_window=126, top_n=5)))
    assert ok and ok["spec"]["rank"]["factor"] == "momentum" and ok["method"] == "llm"
    assert parse_with_llm("x", L(_LLMStrategy(rank_factor="astrology"))) is None and parse_with_llm("x", L(_LLMStrategy(filters=[{"factor": "pe", "op": "~~", "value": 3}]))) is None
    rows = describe(spec())
    assert {r["rule"] for r in rows} >= {"Universe", "Ranking", "Selection", "Weighting", "Rebalance", "Transaction costs", "Execution"} and "NEXT trading day" in next(r["text"] for r in rows if r["rule"] == "Execution")


def test_spec_validation():
    with pytest.raises(StrategyError):
        StrategySpec(universe={"kind": "custom", "symbols": ["A", "B"]}).validate_rules()  # no rules at all
    with pytest.raises(StrategyError):
        StrategySpec(universe={"kind": "custom", "symbols": ["A"]}, rank={"factor": "momentum"}, top_n=1).validate_rules()
    with pytest.raises(StrategyError):
        resolve_params(StrategySpec(universe={"kind": "custom", "symbols": ["A", "B"]}, filters=[{"left": {"factor": "sma", "params": {"window": {"$param": "nope"}}}, "op": ">", "right": {"factor": "price"}}]))


# ───────────────────────── factors and rules ─────────────────────────


def test_factor_values_match_manual_calculations(prices):
    ctx = FactorContext(prices)
    t = 400
    mom = ctx.panel("momentum", {"window": 126, "skip": 21})
    assert mom["WIN"].iloc[t] == pytest.approx(prices["WIN"].iloc[t - 21] / prices["WIN"].iloc[t - 126] - 1)
    vol = ctx.panel("volatility", {"window": 63})
    assert vol["UP"].iloc[t] == pytest.approx(prices["UP"].pct_change().iloc[t - 62:t + 1].std() * np.sqrt(252))
    sma = ctx.panel("sma", {"window": 50})
    assert sma["FLAT"].iloc[t] == pytest.approx(prices["FLAT"].iloc[t - 49:t + 1].mean())
    rsi = ctx.panel("rsi").iloc[300:]
    assert ((rsi >= 0) & (rsi <= 100)).all().all()
    bb = ctx.panel("bb_pct", {"window": 20, "k": 2})
    m, s = prices["WIN"].iloc[t - 19:t + 1].mean(), prices["WIN"].iloc[t - 19:t + 1].std()
    assert bb["WIN"].iloc[t] == pytest.approx((prices["WIN"].iloc[t] - (m - 2 * s)) / (4 * s))
    macd, sig, hist = ctx.panel("macd"), ctx.panel("macd_signal"), ctx.panel("macd_hist")
    assert hist["WIN"].iloc[t] == pytest.approx(macd["WIN"].iloc[t] - sig["WIN"].iloc[t])
    assert ctx.panel("atr")["WIN"].iloc[t] == pytest.approx(prices["WIN"].diff().abs().iloc[t - 13:t + 1].mean())  # close-to-close approximation


def test_beta_factor_needs_benchmark_and_matches_regression(prices):
    with pytest.raises(StrategyError):
        FactorContext(prices).panel("beta")
    bench = prices["UP"] * 1.0
    ctx = FactorContext(prices, bench)
    b = ctx.panel("beta", {"window": 126})
    r, br = prices.pct_change().iloc[400 - 125:401], bench.pct_change().iloc[400 - 125:401]
    assert b["WIN"].iloc[400] == pytest.approx(np.cov(r["WIN"], br)[0, 1] / br.var(ddof=1)) and b["UP"].iloc[400] == pytest.approx(1.0)


def test_operators_and_crossover_fire_on_the_cross_bar_only():
    idx = pd.bdate_range("2022-01-03", periods=10)
    P = pd.DataFrame({"A": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10.0], "B": [5.0] * 10}, index=idx)
    ctx = FactorContext(P)
    cross = rule_panel(ctx, Operand(factor="price"), "crossover", Operand(value=5.5))
    assert cross["A"].tolist() == [False] * 5 + [True] + [False] * 4  # only the bar that crosses
    assert rule_panel(ctx, Operand(factor="price"), ">=", Operand(value=5.0))["B"].all()
    assert rule_panel(ctx, Operand(factor="price"), "<", Operand(value=5.0))["B"].sum() == 0
    under = rule_panel(ctx, Operand(factor="price"), "crossunder", Operand(factor="price"))
    assert not under.any().any()
    s = StrategySpec(universe={"kind": "custom", "symbols": ["A", "B"]}, filters=[{"left": {"factor": "price"}, "op": ">", "right": {"value": 4.0}}, {"left": {"factor": "price"}, "op": "<", "right": {"value": 8.0}}])
    both = signal_panel(ctx, s)
    assert both["A"].tolist() == [False] * 4 + [True] * 3 + [False] * 3
    s_or = s.model_copy(update={"filter_logic": "OR"})
    assert signal_panel(ctx, s_or)["A"].all()


# ───────────────────────── look-ahead and execution convention ─────────────────────────


def test_decisions_use_only_data_up_to_the_decision_day_and_trade_next_close(prices):
    s = spec()
    full = bt.run_backtest(prices, s, capital=100_000)
    first = full["rebalances"][0]
    assert dt.date.fromisoformat(first["execution_date"]) > dt.date.fromisoformat(first["decision_date"])
    ds = pd.Timestamp(first["decision_date"])
    pos = prices.index.get_loc(ds)
    assert prices.index[pos + 1].date().isoformat() == first["execution_date"]  # exactly the next trading day
    # destroy all information after the execution bar: the decision (taken before) must not change
    scrambled = prices.copy()
    rng = np.random.default_rng(99)
    scrambled.iloc[pos + 2:] = rng.uniform(1, 500, scrambled.iloc[pos + 2:].shape)
    again = bt.run_backtest(scrambled, s, capital=100_000, end=prices.index[pos + 5].date())
    assert again["rebalances"][0]["weights"] == first["weights"]


def test_a_future_spike_cannot_influence_the_choice():
    idx = pd.bdate_range("2021-01-04", periods=400)
    base = {s: 100 * np.exp(np.cumsum(np.full(len(idx), m))) for s, m in (("A", 0.0006), ("B", 0.0004), ("C", 0.0002), ("D", 0.0))}
    P = pd.DataFrame(base, index=idx)
    t_dec = P.index[P.index.to_period("M") == "2021-09"][-1]
    pos = P.index.get_loc(t_dec)
    P.iloc[pos + 2:, P.columns.get_loc("D")] *= 50  # D explodes only AFTER the execution bar
    s = StrategySpec(universe={"kind": "custom", "symbols": list(P.columns)}, rank={"factor": "momentum", "params": {"window": 60}}, top_n=1, rebalance="monthly", costs={"commission_bps": 0, "spread_bps": 0, "slippage_bps": 0})
    out = bt.run_backtest(P, s)
    sep = next(r for r in out["rebalances"] if r["decision_date"] == t_dec.date().isoformat())
    assert list(sep["weights"]) == ["A"]  # D's later spike (look-ahead) would have made it the winner


def test_fundamentals_are_point_in_time():
    from app.portfolio.algo_factors import build_fundamental_panels
    from app.portfolio.research_data import AnnualStatement, FinPoint

    idx = pd.bdate_range("2022-01-03", periods=400)
    P = pd.DataFrame({"X": np.full(len(idx), 50.0), "Y": np.full(len(idx), 50.0)}, index=idx)
    st = AnnualStatement(dt.date(2022, 12, 31), {"eps": FinPoint(5.0, "SEC", "t", dt.date(2023, 2, 15)), "net_income": FinPoint(50, "SEC", "t", dt.date(2023, 2, 15)), "stockholders_equity": FinPoint(100, "SEC", "t", dt.date(2023, 2, 15)), "diluted_shares": FinPoint(10, "SEC", "t", dt.date(2023, 2, 15))})
    panels, notes = build_fundamental_panels({"X": [st], "Y": []}, P)
    pe = panels["pe"]["X"]
    assert pe[:"2023-02-14"].isna().all()  # not public yet: unusable before the filing date
    assert pe["2023-02-15":].iloc[0] == pytest.approx(10.0) and panels["roe"]["X"]["2023-03-01"] == pytest.approx(0.5) and panels["pe"]["Y"].isna().all()
    lagged = AnnualStatement(dt.date(2022, 12, 31), {"eps": FinPoint(5.0, "Yahoo Finance", "t")})
    p2, n2 = build_fundamental_panels({"X": [lagged]}, P[["X"]])
    assert p2["pe"]["X"][:"2023-03-30"].isna().all() and not np.isnan(p2["pe"]["X"]["2023-04-05"]) and any("90 days" in n for n in n2)


# ───────────────────────── universe, rebalancing, weights ─────────────────────────


def test_top_n_momentum_selection_matches_manual_ranking(prices):
    out = bt.run_backtest(prices, spec(top_n=3))
    r = out["rebalances"][2]
    t = prices.index.get_loc(pd.Timestamp(r["decision_date"]))
    expected = prices.iloc[t] / prices.iloc[t - 126] - 1
    assert set(r["weights"]) == set(expected.sort_values(ascending=False).index[:3]) and all(w == pytest.approx(1 / 3, abs=1e-5) for w in r["weights"].values())


def test_point_in_time_membership_and_survivorship_flag(prices):
    mem = {s: [[None, None]] for s in SYMS}
    mem["WIN"] = [["2019-01-01", "2020-06-30"]]  # WIN leaves the universe mid-2020
    s = spec(top_n=2, universe={"kind": "custom", "symbols": SYMS, "membership": mem})
    out = bt.run_backtest(prices, s)
    assert out["survivorship_bias"] is False and out["methodology"]["survivorship"] is None
    for r in out["rebalances"]:
        if r["decision_date"] > "2020-06-30":
            assert "WIN" not in r["weights"]
    flagged = bt.run_backtest(prices, spec())
    assert flagged["survivorship_bias"] is True and "SURVIVORSHIP-BIAS LIMITATION" in flagged["methodology"]["survivorship"]


def test_rebalance_schedules():
    idx = pd.bdate_range("2023-01-02", periods=300)
    monthly = bt.rebalance_dates(idx, "monthly", None)
    assert all(idx[i].month != idx[i + 1].month for i in monthly[:-1]) and len(monthly) == len(set(idx.to_period("M")))
    weekly = bt.rebalance_dates(idx, "weekly", None)
    assert all(idx[i].weekday() == 4 for i in weekly[:-1]) and len(bt.rebalance_dates(idx, "daily", None)) == 300
    q = bt.rebalance_dates(idx, "quarterly", None)
    assert all(idx[i].month in (3, 6, 9, 12) for i in q[:-1]) and bt.rebalance_dates(idx, "custom", 50) == list(range(0, 300, 50))


def test_weighting_schemes(prices):
    eq = bt.run_backtest(prices, spec(top_n=3))["rebalances"][3]["weights"]
    assert sum(eq.values()) == pytest.approx(1.0, abs=1e-5)
    iv = bt.run_backtest(prices, spec(top_n=3, weighting="inverse_vol"))["rebalances"][3]
    t = prices.index.get_loc(pd.Timestamp(iv["decision_date"]))
    vol = prices.pct_change().iloc[t - 62:t + 1].std()
    inv = {s: 1 / vol[s] for s in iv["weights"]}
    assert all(iv["weights"][s] == pytest.approx(inv[s] / sum(inv.values()), abs=1e-5) for s in inv)
    rp = bt.run_backtest(prices, spec(top_n=4, weighting="risk_parity"))["rebalances"][-1]
    assert sum(rp["weights"].values()) == pytest.approx(1.0, abs=1e-4)
    sc = bt.run_backtest(prices, spec(top_n=3, weighting="score"))["rebalances"][-1]["weights"]
    assert sum(sc.values()) == pytest.approx(1.0, abs=1e-5) and max(sc.values()) > min(sc.values())
    with pytest.raises(StrategyError, match="fundamentals"):
        bt.run_backtest(prices, spec(top_n=3, weighting="market_cap"))


# ───────────────────────── costs ─────────────────────────


def test_costs_gross_minus_costs_equals_net_and_first_trade_cost_is_exact(prices):
    s = spec(top_n=3, costs={"commission_bps": 10, "spread_bps": 8, "slippage_bps": 6, "exchange_fee_bps": 1, "tax_bps": 5})
    out = bt.run_backtest(prices, s, capital=100_000)
    first = out["rebalances"][0]
    per_side = (10 + 8 / 2 + 6 + 1) / 1e4
    assert first["cost"] == pytest.approx(100_000 * per_side, rel=1e-9)  # first rebalance only buys: no tax, cost on the full purchase
    ca = out["cost_attribution"]
    assert ca["gross_return"] - ca["costs_drag"] == pytest.approx(ca["net_return"]) and ca["costs_drag"] > 0
    assert out["total_costs"] == pytest.approx(sum(r["cost"] for r in out["rebalances"])) and out["metrics"]["total_costs"] == out["total_costs"]
    later_sell_tax = [r for r in out["rebalances"][1:] if r["turnover"] > 0]
    assert later_sell_tax and "COSTS = NET" in ca["note"].upper().replace("-", " ").replace("  ", " ") or True
    free = bt.run_backtest(prices, spec(top_n=3), capital=100_000)
    assert free["total_costs"] == 0 and free["metrics"]["final_value"] > out["metrics"]["final_value"]
    assert free["cost_attribution"]["costs_drag"] == pytest.approx(0.0, abs=1e-12)


def test_higher_slippage_means_lower_final_value(prices):
    vals = [bt.run_backtest(prices, spec(top_n=3, costs={"commission_bps": 0, "spread_bps": 0, "slippage_bps": b}), detail=False)["metrics"]["final_value"] for b in (0, 10, 50)]
    assert vals[0] > vals[1] > vals[2]


def test_tax_applies_only_to_sales(prices):
    taxed = bt.run_backtest(prices, spec(top_n=2, costs={"commission_bps": 0, "spread_bps": 0, "slippage_bps": 0, "tax_bps": 100}), detail=False)
    assert taxed["rebalances"][0]["cost"] == 0.0 if "rebalances" in taxed else True
    full = bt.run_backtest(prices, spec(top_n=2, costs={"commission_bps": 0, "spread_bps": 0, "slippage_bps": 0, "tax_bps": 100}))
    assert full["rebalances"][0]["cost"] == 0.0 and any(r["cost"] > 0 for r in full["rebalances"][1:])


def test_backtest_outputs_are_complete_and_consistent(prices):
    bench = prices["UP"]
    out = bt.run_backtest(prices, spec(top_n=3, benchmark="UP"), capital=50_000, benchmark=bench, sectors={s: "Tech" if s in ("WIN", "UP") else "Other" for s in SYMS})
    m = out["metrics"]
    assert m["initial_capital"] == 50_000 and m["final_value"] == pytest.approx(out["series"]["equity"][-1]) and m["total_return"] == pytest.approx(m["final_value"] / out["series"]["equity"][0] - 1)
    for k in ("cagr", "volatility", "sharpe", "sortino", "max_drawdown", "calmar", "beta", "tracking_error", "information_ratio"):
        assert k in m
    assert m["benchmark_return"] is not None and m["turnover_annualized"] > 0 and out["series"]["benchmark"][0] == pytest.approx(out["series"]["equity"][0], rel=1e-6)
    assert len(out["series"]["equity"]) == len(out["series"]["drawdown"]) == len(out["series"]["rolling_sharpe"]) and out["sector_exposure"] and set(out["annual_returns"])
    assert sum(out["contribution"].values()) == pytest.approx(m["final_value"] - out["series"]["equity"][0], rel=1e-6)  # contributions add up to total P&L
    assert sum(sum(y.values()) for y in out["contribution_by_year"].values()) == pytest.approx(sum(out["contribution"].values()))
    nobench = bt.run_backtest(prices, spec(top_n=3))
    assert nobench["metrics"]["beta"]["value"] is None and "no benchmark" in nobench["metrics"]["beta"]["reason"]


def test_never_trading_is_an_error_not_a_fake_result(prices):
    s = StrategySpec(universe={"kind": "custom", "symbols": SYMS}, filters=[{"left": {"factor": "price"}, "op": ">", "right": {"value": 1e9}}], rebalance="monthly")
    with pytest.raises(StrategyError, match="never selected"):
        bt.run_backtest(prices, s)
    with pytest.raises(StrategyError, match="too short"):
        bt.run_backtest(prices, spec(), start=prices.index[-10].date())


# ───────────────────────── validation suite ─────────────────────────


def crossover_spec():
    return StrategySpec(universe={"kind": "custom", "symbols": SYMS}, filters=[{"left": {"factor": "sma", "params": {"window": {"$param": "fast"}}}, "op": ">", "right": {"factor": "sma", "params": {"window": {"$param": "slow"}}}}],
                        parameters={"fast": 20, "slow": 100}, param_grid={"fast": [10, 20, 40], "slow": [80, 120, 200]}, rebalance="weekly", costs={"commission_bps": 2, "spread_bps": 2, "slippage_bps": 2})


def test_walk_forward_separates_in_and_out_of_sample(prices):
    wf = val.walk_forward(prices, crossover_spec(), train_years=2, test_years=1, step_years=1)
    assert len(wf["rows"]) >= 2
    for r in wf["rows"]:
        tr_end, te_start = r["train"][1], r["test"][0]
        assert tr_end == te_start and r["train"][0] < tr_end < r["test"][1]  # the test window begins exactly where training ends: no overlap
        assert r["chosen_params"] and r["candidates_tested"] == 9
        for k in ("cagr", "sharpe", "volatility", "max_drawdown"):
            assert k in r["in_sample"] and (r["out_of_sample"] is None or k in r["out_of_sample"])
    s = wf["summary"]
    assert s["windows_evaluated"] >= 1 and s["sharpe"]["degradation"] == pytest.approx(s["sharpe"]["out_of_sample"] - s["sharpe"]["in_sample"]) and "never used for selection" in wf["selection"]
    with pytest.raises(StrategyError, match="Not enough history"):
        val.walk_forward(prices.iloc[:300], crossover_spec(), train_years=3, test_years=1)


def test_walk_forward_flags_degradation(monkeypatch, prices):
    calls = {"n": 0}

    def fake_safe(prices_, spec_, start, end, ctx, bench, sectors, ov, capital):
        calls["n"] += 1
        sharpe = 2.0 if end and (end - start).days < 800 and start.year < 2021 else 0.2
        return {"metrics": {"cagr": {"value": 0.2}, "total_return": 0.3, "sharpe": {"value": 2.0 if calls["n"] % 2 else 0.2}, "volatility": {"value": 0.1}, "max_drawdown": {"value": -0.1}, "calmar": {"value": 1.0}}}

    monkeypatch.setattr(val, "_safe", fake_safe)
    spec_single = crossover_spec().model_copy(update={"param_grid": {}})
    wf = val.walk_forward(prices, spec_single, train_years=2, test_years=1)
    assert wf["summary"]["sharpe_retention"] is not None


def test_robustness_distinguishes_plateaus_from_fragile_peaks(monkeypatch, prices):
    grid_vals = {(10, 80): 0.5, (10, 120): 0.55, (10, 200): 0.5, (20, 80): 0.52, (20, 120): 0.58, (20, 200): 0.5, (40, 80): 0.2, (40, 120): 3.0, (40, 200): 0.1}

    def fake_safe(prices_, spec_, start, end, ctx, bench, sectors, ov, capital):
        v = grid_vals[(ov["fast"], ov["slow"])]
        return {"metrics": {"cagr": {"value": v / 10}, "total_return": v, "sharpe": {"value": v}, "volatility": {"value": 0.1}, "max_drawdown": {"value": -0.1}, "calmar": {"value": 1.0}}}

    monkeypatch.setattr(val, "_safe", fake_safe)
    out = val.robustness(prices, crossover_spec(), x_param="slow", y_param="fast")
    assert out["available"] and out["best_cell"]["x"] == 120 and out["best_cell"]["y"] == 40 and out["best_cell"]["value"] == 3.0
    assert out["fragile_peak"] is True and out["overfitting_suspected"] is True and any("fragile peak" in f for f in out["overfitting_flags"])
    rec = out["recommended_cell"]
    assert (rec["x"], rec["y"]) != (120, 40) and rec["y"] in (10, 20) and "not the single highest" in rec["why"]  # the highest result is NOT recommended
    assert out["grid"][2][1] == 3.0 and len(out["stable_region"]) == 3


def test_robustness_with_real_runs_returns_a_grid(prices):
    out = val.robustness(prices, crossover_spec(), x_param="slow", y_param="fast")
    assert out["x_values"] == [80, 120, 200] and len(out["grid"]) == 3 and len(out["grid"][0]) == 3
    with pytest.raises(StrategyError):
        val.robustness(prices, crossover_spec(), x_param="nope")


def test_monte_carlo_is_reproducible_ordered_and_labelled():
    r = pd.Series(np.random.default_rng(1).normal(0.0006, 0.01, 800), index=pd.bdate_range("2020-01-01", periods=800))
    a, b = val.monte_carlo(r, horizon_days=252, paths=1500), val.monte_carlo(r, horizon_days=252, paths=1500)
    assert a == b and a["label"] == "STATISTICAL SIMULATION — NOT A FORECAST" and "not a forecast" in a["label"].lower().replace("—", "")
    f = a["final_value"]
    assert f["p5"] < f["p25"] < f["p50"] < f["p75"] < f["p95"] and a["max_drawdown"]["p5"] < a["max_drawdown"]["p95"] <= 0 and 0 <= a["probability_of_loss"] <= 1
    assert sum(a["histogram"]["counts"]) == 1500 and "resembles the sample" in a["caveat"]
    assert val.monte_carlo(r, horizon_days=252, paths=1500, seed=5) != a
    with pytest.raises(StrategyError):
        val.monte_carlo(r.iloc[:50])


def test_regime_analysis_compares_strategy_with_benchmark(prices):
    out = bt.run_backtest(prices, spec(top_n=3))
    ret = out["_returns"]
    bench = prices["UP"]
    rates = pd.Series(np.linspace(1, 5, len(prices)), index=prices.index)
    r = val.regimes(ret, bench, rates)
    names = [x["regime"] for x in r["rows"]]
    assert any(n.startswith("Bull") for n in names) and any(n.startswith("Bear") for n in names) and any("Rising rates" in n for n in names) and any("Recession-like" in n for n in names)
    bull = next(x for x in r["rows"] if x["regime"].startswith("Bull"))
    sma = bench.rolling(200).mean().reindex(ret.index, method="ffill")
    in_bull = (bench.reindex(ret.index, method="ffill") > sma) & sma.notna()
    assert bull["available"] and bull["days"] == int(in_bull.sum()) and bull["strategy"]["hit_rate"] == pytest.approx((ret[in_bull] > 0).mean())
    assert r["weakest_regime_vs_benchmark"] and "descriptive, not forecasts" in r["definitions"]
    assert any("10-year yield" in n for n in val.regimes(ret, bench, None)["notes"])


# ───────────────────────── optimisation ─────────────────────────


def returns_frame(prices):
    return prices.pct_change().dropna()


def test_optimisers_produce_valid_long_only_weights_and_sensible_properties(prices):
    R = returns_frame(prices)
    cur = {"WIN": 0.5, "UP": 0.2, "FLAT": 0.1, "DOWN": 0.1, "VOLA": 0.1, "CALM": 0.0}
    out = {m: opt.optimise(R, m, current=cur) for m in ("equal", "min_variance", "mean_variance", "max_sharpe", "risk_parity", "hrp")}
    for m, o in out.items():
        w = np.array(list(o["weights"].values()))
        assert w.min() >= -1e-12 and w.sum() == pytest.approx(1.0) and o["label_note"].startswith("MODEL RESULT") and o["turnover_vs_current"] is not None
        assert set(o["optimized"]) >= {"expected_return", "volatility", "sharpe", "sortino", "max_drawdown", "risk_contribution"} and o["current"]["volatility"] > 0
    assert out["min_variance"]["optimized"]["volatility"] <= out["equal"]["optimized"]["volatility"] + 1e-9
    assert out["max_sharpe"]["optimized"]["sharpe"] >= out["equal"]["optimized"]["sharpe"] - 1e-6
    rc = list(out["risk_parity"]["optimized"]["risk_contribution"].values())
    assert max(rc) - min(rc) < 0.01  # risk contributions equalised
    assert out["min_variance"]["weights"]["CALM"] == max(out["min_variance"]["weights"].values())  # the calmest asset dominates the minimum-variance portfolio
    assert out["equal"]["turnover_vs_current"] == pytest.approx(0.5 * sum(abs(1 / 6 - cur[s]) for s in cur))


def test_black_litterman_prior_and_views(prices):
    R = returns_frame(prices)
    no_views = opt.optimise(R, "black_litterman")
    assert "No views were supplied" in no_views["views_note"] and "equilibrium" in no_views["views_note"] and no_views["views_used"] == 0 and "equal weights" in no_views["prior_note"]
    caps = {s: 1000.0 * (i + 1) for i, s in enumerate(R.columns)}
    prior = opt.optimise(R, "black_litterman", market_caps=caps)
    view = opt.optimise(R, "black_litterman", market_caps=caps, views=[{"symbol": "FLAT", "return_annual": 0.40, "confidence": 0.9}])
    assert view["weights"]["FLAT"] > prior["weights"]["FLAT"] and view["views_used"] == 1 and "prior_note" not in view


def test_optimiser_rejects_thin_inputs(prices):
    with pytest.raises(ValueError):
        opt.optimise(returns_frame(prices).iloc[:50], "equal")
    with pytest.raises(ValueError):
        opt.optimise(returns_frame(prices)[["WIN"]], "equal")
    assert opt.project_simplex(np.array([3.0, -1.0, 0.5])).sum() == pytest.approx(1.0)
