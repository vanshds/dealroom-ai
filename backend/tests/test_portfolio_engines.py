"""Hand-verifiable tests for the Portfolio AI calculation, risk, scenario and scorecard engines (pure functions)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from app.portfolio import risk, scenario, scorecard
from app.portfolio.calc import PreparedHolding, Rebalance, build_frames


def _dates(n: int, start: str = "2023-01-02") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n)


def _holding(symbol: str, close: list[float], adj: list[float] | None = None, amount: float = 1000.0, *, start: str = "2023-01-02", fx: float = 1.0,
             splits=None, dividends=None) -> PreparedHolding:
    idx = _dates(len(close), start)
    close_s = pd.Series(close, index=idx, dtype=float)
    adj_s = pd.Series(adj if adj is not None else close, index=idx, dtype=float)
    return PreparedHolding(
        symbol=symbol, name=symbol, sector="Tech", industry=None, market="US", currency="USD", amount=amount, execution_date=idx[0],
        close_b=close_s * fx, adj_b=adj_s * fx, close_local_exec=close[0], close_local_last=close[-1], fx_exec=fx,
        splits_after=splits or [], dividends_after=dividends or [],
    )


# ----------------------------------------------------------------------------- calculation engine


def test_single_holding_value_return_and_shares_are_exact() -> None:
    frames = build_frames([_holding("AAA", [100, 105, 110], amount=1000)])
    h = frames.holdings[0]
    assert frames.values["portfolio"].iloc[0] == pytest.approx(1000) and frames.values["portfolio"].iloc[-1] == pytest.approx(1100)
    assert h.shares_split_adjusted == pytest.approx(10) and h.current_value == pytest.approx(1100)
    assert h.return_pct == pytest.approx(0.10) and h.contribution_pct == pytest.approx(0.10) and h.gain == pytest.approx(100)
    assert frames.invested == pytest.approx(1000)


def test_dividends_make_total_return_exceed_price_return() -> None:
    frames = build_frames([_holding("DIV", close=[100, 100, 100], adj=[95, 97, 100], amount=1000, dividends=[(dt.date(2023, 1, 4), 1.0)])])
    h = frames.holdings[0]
    assert h.price_return_pct == pytest.approx(0.0)
    assert h.return_pct == pytest.approx(100 / 95 - 1)  # dividends reinvested via the adjusted-close series
    assert h.dividends_since_total_local == pytest.approx(10.0)  # 10 shares x $1


def test_split_after_purchase_adjusts_price_and_shares_as_traded() -> None:
    # Split-adjusted close 17.79 on the purchase date; a later 10:1 split means the price AT THE TIME was 177.90.
    frames = build_frames([_holding("NVDA", [17.79, 20.0, 25.0], amount=1779, splits=[(dt.date(2023, 1, 4), 10.0)])])
    h = frames.holdings[0]
    assert h.shares_split_adjusted == pytest.approx(100.0)  # in today's split-adjusted terms
    assert h.purchase_price_as_traded == pytest.approx(177.9) and h.shares_as_traded == pytest.approx(10.0)
    assert h.purchase_price_split_adjusted == pytest.approx(17.79)
    assert h.splits_since == [{"date": "2023-01-04", "ratio": 10.0}]
    assert h.current_value == pytest.approx(100 * 25.0)  # splits never change the value, only the share count


def test_contributions_sum_to_total_return_and_weights_are_consistent() -> None:
    frames = build_frames([_holding("A", [100, 120], amount=3000), _holding("B", [50, 45], amount=1000)])
    by = {h.symbol: h for h in frames.holdings}
    assert by["A"].contribution_pct == pytest.approx(600 / 4000) and by["B"].contribution_pct == pytest.approx(-100 / 4000)
    total_return = frames.values["portfolio"].iloc[-1] / frames.invested - 1
    assert sum(h.contribution_pct for h in frames.holdings) == pytest.approx(total_return)
    assert sum(h.weight_current for h in frames.holdings) == pytest.approx(1.0) and by["A"].weight_initial == pytest.approx(0.75)


def test_daily_returns_are_time_weighted_values() -> None:
    frames = build_frames([_holding("A", [100, 110, 99], amount=1000)])
    assert list(frames.returns.round(6)) == [0.1, -0.1]


def test_rebalance_preserves_value_and_resets_weights() -> None:
    a = _holding("A", [100, 200, 200, 200], amount=1000)
    b = _holding("B", [100, 100, 100, 100], amount=1000)
    rb = Rebalance(date=_dates(4)[1].date(), weights={"A": 0.5, "B": 0.5})
    frames = build_frames([a, b], [rb])
    values = frames.values
    assert values["portfolio"].iloc[1] == pytest.approx(3000)  # no value created or destroyed by rebalancing
    assert values["A"].iloc[1] == pytest.approx(1500) and values["B"].iloc[1] == pytest.approx(1500)
    # Without the rebalance A would be 2000 of 3000 (66.7%); with it, after the rebalance A stays 1500 while A is flat.
    assert values["A"].iloc[3] == pytest.approx(1500)


def test_holding_added_later_counts_as_a_cash_flow_not_a_return() -> None:
    a = _holding("A", [100, 100, 100, 100], amount=1000, start="2023-01-02")
    b = _holding("B", [50, 50], amount=500, start="2023-01-04")  # bought two days later, flat price
    frames = build_frames([a, b])
    assert frames.invested == pytest.approx(1500)
    assert frames.returns.abs().max() == pytest.approx(0.0)  # buying more is not a gain


def test_foreign_currency_moves_are_part_of_base_currency_value() -> None:
    frames = build_frames([_holding("INR_STOCK", [100, 100], amount=1000, fx=1.0)])
    weaker = _holding("INR_STOCK", [100, 100], amount=1000)
    weaker.close_b = weaker.close_b * pd.Series([1.0, 0.9], index=weaker.close_b.index)  # currency fell 10% vs base
    weaker.adj_b = weaker.adj_b * pd.Series([1.0, 0.9], index=weaker.adj_b.index)
    assert build_frames([weaker]).holdings[0].return_pct == pytest.approx(-0.10)
    assert frames.holdings[0].return_pct == pytest.approx(0.0)


# ----------------------------------------------------------------------------- risk engine


def test_total_and_annualized_return() -> None:
    assert risk.total_return(1000, 1100).value == pytest.approx(0.10)
    cagr = risk.annualized_return(1000, 1210, dt.date(2022, 1, 1), dt.date(2024, 1, 1))
    assert cagr.value == pytest.approx(0.10, abs=0.002)
    short = risk.annualized_return(1000, 1100, dt.date(2024, 1, 1), dt.date(2024, 1, 10))
    assert short.value is None and "too short to annualize" in short.reason


def test_volatility_requires_enough_observations_and_scales_by_sqrt_252() -> None:
    r = pd.Series(np.tile([0.01, -0.01], 50))
    assert risk.volatility(r).value == pytest.approx(r.std(ddof=1) * np.sqrt(252))
    assert risk.volatility(r.head(10)).value is None and "at least 30" in risk.volatility(r.head(10)).reason


def test_max_drawdown_known_path_with_recovery() -> None:
    values = pd.Series([100, 120, 90, 130], index=_dates(4))
    dd = risk.max_drawdown(values)
    assert dd["value"] == pytest.approx(-0.25)
    assert dd["peak_date"] == values.index[1].date().isoformat() and dd["trough_date"] == values.index[2].date().isoformat()
    assert dd["recovery_date"] == values.index[3].date().isoformat()
    assert risk.max_drawdown(pd.Series([100, 120, 90], index=_dates(3)))["recovery_date"] is None


def test_drawdown_episodes_are_distinct_and_ordered_by_depth() -> None:
    values = pd.Series([100, 90, 100, 110, 80, 85, 110, 120], index=_dates(8))
    episodes = risk.drawdown_episodes(values, min_depth=0.05)
    assert [round(e["depth"], 3) for e in episodes] == [-0.273, -0.1]
    assert episodes[0]["recovery_date"] == values.index[6].date().isoformat()


def test_sharpe_sortino_and_risk_free_assumption() -> None:
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.002, 0.01, 400))  # clearly positive mean, so Sortino > Sharpe
    s0, s4 = risk.sharpe(r, 0.0), risk.sharpe(r, 0.04)
    assert s0.value > s4.value and "0.00%" in s0.note and "4.00%" in s4.note
    assert risk.sortino(r).value > risk.sharpe(r).value  # downside-only denominator is smaller than total volatility
    assert risk.sortino(pd.Series(np.abs(r))).value is None  # no downside observations -> not computable, never infinity


def test_beta_of_a_doubled_benchmark_is_two() -> None:
    rng = np.random.default_rng(2)
    bench = pd.Series(rng.normal(0, 0.01, 200), index=_dates(200))
    out = risk.beta_alpha(bench * 2, bench)
    assert out["beta"]["value"] == pytest.approx(2.0) and out["correlation"]["value"] == pytest.approx(1.0)
    short = risk.beta_alpha(bench.head(20) * 2, bench.head(20))
    assert short["beta"]["value"] is None and "at least 60" in short["beta"]["reason"]


def test_var_needs_a_year_of_data_and_is_a_positive_loss_figure() -> None:
    rng = np.random.default_rng(3)
    r = pd.Series(rng.normal(0, 0.01, 500))
    var = risk.var_cvar(r, 1_000_000, 0.95)
    assert 0.012 < var["var_pct"]["value"] < 0.022 and var["cvar_pct"]["value"] > var["var_pct"]["value"]
    assert var["var_amount"]["value"] == pytest.approx(var["var_pct"]["value"] * 1_000_000)
    assert risk.var_cvar(r.head(100), 1_000_000)["var_pct"]["value"] is None


def test_concentration_exposure_and_correlation() -> None:
    c = risk.concentration({"A": 0.5, "B": 0.25, "C": 0.25})
    assert c["top_holding"] == "A" and c["hhi"]["value"] == pytest.approx(0.375) and c["effective_holdings"]["value"] == pytest.approx(1 / 0.375)
    exposure = risk.group_exposure({"A": 0.5, "B": 0.3, "C": 0.2}, {"A": "Tech", "B": "Tech", "C": None})
    assert exposure[0] == {"name": "Tech", "weight": pytest.approx(0.8)} and exposure[1]["name"] == "Unclassified"
    rng = np.random.default_rng(4)
    base = rng.normal(0, 0.01, 100)
    df = pd.DataFrame({"X": base, "Y": base * 1.5, "Z": -base})
    matrix = risk.correlation_matrix(df)
    assert matrix.loc["X", "Y"] == pytest.approx(1.0) and matrix.loc["X", "Z"] == pytest.approx(-1.0)
    assert risk.average_pairwise_correlation(None).value is None


def test_monthly_returns_compound_daily_returns() -> None:
    idx = pd.bdate_range("2023-01-30", periods=6)
    values = pd.Series([100, 101, 103.02, 103.02, 104.0, 105.0], index=idx)
    months = risk.monthly_returns(values)
    assert list(months["month"]) == ["2023-01", "2023-02"]  # Jan 31 + Feb days


# ----------------------------------------------------------------------------- scenario engine


def _returns(n: int, mean: float = 0.0006, sd: float = 0.01, seed: int = 5) -> pd.Series:
    return pd.Series(np.random.default_rng(seed).normal(mean, sd, n), index=pd.bdate_range("2020-01-01", periods=n))


def test_scenarios_are_ranges_ordered_and_reproducible() -> None:
    r = _returns(600)
    kwargs = dict(holding_returns=pd.DataFrame({"A": r, "B": r * 0.8 + _returns(600, seed=6) * 0.2}), weights={"A": 0.5, "B": 0.5}, seed=123, paths=1500)
    a = scenario.run_scenarios(r, 1_000_000, **kwargs)
    b = scenario.run_scenarios(r, 1_000_000, **kwargs)
    assert a["available"] and a == b  # same inputs, same seed -> identical numbers
    one_year = a["horizons"]["1Y"]["methods"]
    for method in ("bootstrap", "monte_carlo", "rolling_windows"):
        bands = one_year[method]["bands"]
        assert bands["bear"]["low"] < bands["bear"]["high"] <= bands["base"]["low"] < bands["base"]["high"] <= bands["bull"]["low"] < bands["bull"]["high"]
        assert 0 <= one_year[method]["probability_of_loss"] <= 1
    assert "not forecasts" in a["disclaimer"]


def test_longer_horizons_widen_the_range() -> None:
    r = _returns(800)
    out = scenario.run_scenarios(r, 100.0, None, {"A": 1.0}, seed=7, paths=2000)
    width = lambda label: (lambda b: b["base"]["high"] - b["base"]["low"])(out["horizons"][label]["methods"]["bootstrap"]["bands"])  # noqa: E731
    assert width("3M") < width("1Y") < width("3Y")


def test_zero_drift_variant_centres_near_the_starting_value() -> None:
    r = _returns(800, mean=0.002)
    hist = scenario.run_scenarios(r, 100.0, None, {"A": 1.0}, seed=8, paths=3000, drift="historical")["horizons"]["1Y"]["methods"]["bootstrap"]
    zero = scenario.run_scenarios(r, 100.0, None, {"A": 1.0}, seed=8, paths=3000, drift="zero")["horizons"]["1Y"]["methods"]["bootstrap"]
    assert zero["median_return"] < hist["median_return"] and abs(zero["median_return"]) < 0.08


def test_insufficient_history_is_reported_not_modelled() -> None:
    out = scenario.run_scenarios(_returns(60), 100.0, None, {"A": 1.0}, seed=1)
    assert out["available"] is False and "at least 120" in out["reason"] and out["horizons"] == {}


def test_horizon_longer_than_history_is_flagged_and_rolling_windows_gap_is_explicit() -> None:
    out = scenario.run_scenarios(_returns(300), 100.0, None, {"A": 1.0}, seed=2, paths=500)
    three_year = out["horizons"]["3Y"]
    assert any("longer than the" in n for n in three_year["notes"])
    assert three_year["methods"]["rolling_windows"]["available"] is False and "windows exist" in three_year["methods"]["rolling_windows"]["reason"]


# ----------------------------------------------------------------------------- scorecard


def _inputs(**overrides) -> dict:
    base = dict(effective_holdings=5.0, top_holding_pct=0.25, hhi=0.2, avg_correlation=0.5, sector_effective=3.0, sector_known_weight=1.0,
                volatility=0.20, max_drawdown=-0.30, sortino=1.0, benchmark_excess=0.0, max_days_to_liquidate=2.0)
    base.update(overrides)
    return base


def test_scorecard_formulas_at_their_anchor_points() -> None:
    perfect = scorecard.build_scorecard(_inputs(volatility=0.10, top_holding_pct=0.10, hhi=0.10, avg_correlation=0.2, max_days_to_liquidate=1.0, benchmark_excess=0.20))
    d = perfect["dimensions"]
    assert d["volatility"]["score"] == 100 and d["correlation"]["score"] == 100 and d["concentration"]["score"] == 100
    assert d["liquidity"]["score"] == 100 and d["benchmark_relative"]["score"] == 100
    worst = scorecard.build_scorecard(_inputs(volatility=0.50, top_holding_pct=0.60, hhi=0.50, avg_correlation=0.9, max_days_to_liquidate=20, benchmark_excess=-0.20))
    assert worst["dimensions"]["volatility"]["score"] == 0 and worst["dimensions"]["concentration"]["score"] == 0
    assert worst["dimensions"]["benchmark_relative"]["score"] == 0 and worst["dimensions"]["liquidity"]["score"] == 0
    assert scorecard.build_scorecard(_inputs(benchmark_excess=0.0))["dimensions"]["benchmark_relative"]["score"] == 50


def test_missing_data_dimensions_are_excluded_with_reasons_and_weights_renormalised() -> None:
    card = scorecard.build_scorecard(_inputs(volatility=None, max_drawdown=None, sortino=None, benchmark_excess=None, max_days_to_liquidate=None))
    assert card["dimensions"]["volatility"]["score"] is None and "insufficient history" in card["excluded"]["volatility"]
    assert "downside_risk" in card["excluded"] and "benchmark_relative" in card["excluded"] and "liquidity" in card["excluded"]
    available = {k: v for k, v in card["dimensions"].items() if v["score"] is not None}
    expected = round(sum(v["score"] * v["weight"] for v in available.values()) / sum(v["weight"] for v in available.values()))
    assert card["overall_score"] == expected and card["stars"] == round(expected / 20 * 2) / 2


def test_sector_dimension_needs_classified_weight() -> None:
    card = scorecard.build_scorecard(_inputs(sector_known_weight=0.3))
    assert card["dimensions"]["sector_exposure"]["score"] is None and "half or more" in card["excluded"]["sector_exposure"]


def test_profile_label_combines_diversification_and_risk_and_carries_a_disclaimer() -> None:
    card = scorecard.build_scorecard(_inputs(effective_holdings=9, avg_correlation=0.3, sector_effective=5, volatility=0.18))
    assert card["profile"] == "Highly diversified / balanced"
    risky = scorecard.build_scorecard(_inputs(effective_holdings=1.2, top_holding_pct=0.8, hhi=0.7, volatility=0.40))
    assert "concentrated" in risky["profile"] and risky["profile"].endswith("aggressive")
    assert "not financial advice" in card["disclaimer"]
