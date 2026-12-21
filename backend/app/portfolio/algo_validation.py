"""Validation suite: walk-forward, parameter robustness, Monte Carlo and regime analysis."""

from __future__ import annotations

import datetime as dt
import itertools
import math

import numpy as np
import pandas as pd

from app.portfolio import risk
from app.portfolio.algo_backtest import compute_metrics, run_backtest
from app.portfolio.algo_factors import FactorContext
from app.portfolio.algo_spec import StrategyError, StrategySpec, resolve_params

MC_LABEL = "STATISTICAL SIMULATION — NOT A FORECAST"


def _m(res: dict) -> dict:
    m = res["metrics"]
    return {"cagr": m["cagr"]["value"], "total_return": m["total_return"], "sharpe": m["sharpe"]["value"], "volatility": m["volatility"]["value"], "max_drawdown": m["max_drawdown"]["value"], "calmar": m["calmar"]["value"]}


def grid_points(spec: StrategySpec) -> list[dict[str, float]]:
    if not spec.param_grid:
        return [{}]
    names = list(spec.param_grid)
    return [dict(zip(names, combo)) for combo in itertools.product(*[spec.param_grid[n] for n in names])]


def _safe(prices, spec, start, end, ctx, bench, sectors, overrides, capital):
    try:
        return run_backtest(prices, spec, start=start, end=end, capital=capital, ctx=ctx, benchmark=bench, sectors=sectors, overrides=overrides, detail=False)
    except StrategyError:
        return None


def walk_forward(prices: pd.DataFrame, spec: StrategySpec, *, train_years: int = 3, test_years: int = 1, step_years: int = 1, capital: float = 100_000.0, benchmark: pd.Series | None = None,
                 sectors: dict | None = None, select_by: str = "sharpe") -> dict:
    """Train on a window (choosing parameters from param_grid by in-sample Sharpe, if any), then evaluate on the NEXT unseen window."""
    ctx = FactorContext(prices, benchmark)
    first, last = prices.index[0].date(), prices.index[-1].date()
    windows = []
    t0 = first
    while True:
        tr_end = dt.date(t0.year + train_years, t0.month, min(t0.day, 28))
        te_end = dt.date(tr_end.year + test_years, tr_end.month, min(tr_end.day, 28))
        if te_end > last + dt.timedelta(days=5):
            break
        windows.append((t0, tr_end, te_end))
        t0 = dt.date(t0.year + step_years, t0.month, min(t0.day, 28))
    if not windows:
        raise StrategyError(f"Not enough history for walk-forward: need at least {train_years + test_years} years of prices (have {(last - first).days / 365.25:.1f}).")
    rows = []
    for tr0, tr1, te1 in windows:
        best, best_val, tried = None, -1e9, []
        for ov in grid_points(spec):
            res = _safe(prices, spec, tr0, tr1, ctx, benchmark, sectors, ov, capital)
            if res is None:
                continue
            met = _m(res)
            tried.append({"params": ov, **met})
            val = met.get(select_by)
            if val is not None and val > best_val:
                best, best_val = (ov, res), val
        if best is None:
            rows.append({"train": [tr0.isoformat(), tr1.isoformat()], "test": [tr1.isoformat(), te1.isoformat()], "skipped": "the strategy selected nothing in the training window"})
            continue
        ov, in_res = best
        out_res = _safe(prices, spec, tr1, te1, ctx, benchmark, sectors, ov, capital)
        rows.append({"train": [tr0.isoformat(), tr1.isoformat()], "test": [tr1.isoformat(), te1.isoformat()], "chosen_params": ov, "in_sample": _m(in_res),
                     "out_of_sample": _m(out_res) if out_res else None, "candidates_tested": len(tried), "skipped": None if out_res else "the strategy selected nothing in the test window"})
    done = [r for r in rows if r.get("out_of_sample")]
    summary: dict = {"windows": len(rows), "windows_evaluated": len(done)}
    for k in ("cagr", "sharpe", "volatility", "max_drawdown"):
        a = [r["in_sample"][k] for r in done if r["in_sample"][k] is not None]
        b = [r["out_of_sample"][k] for r in done if r["out_of_sample"][k] is not None]
        summary[k] = {"in_sample": float(np.mean(a)) if a else None, "out_of_sample": float(np.mean(b)) if b else None,
                      "degradation": (float(np.mean(b)) - float(np.mean(a))) if a and b else None}
    isr, osr = summary["sharpe"]["in_sample"], summary["sharpe"]["out_of_sample"]
    summary["sharpe_retention"] = (osr / isr) if isr and osr is not None and isr > 0 else None
    flag = None
    if summary["sharpe_retention"] is not None and summary["sharpe_retention"] < 0.5:
        flag = "Out-of-sample Sharpe is less than half of in-sample: material degradation, a classic sign of overfitting."
    elif done and summary["cagr"]["out_of_sample"] is not None and summary["cagr"]["in_sample"] is not None and summary["cagr"]["out_of_sample"] < 0 <= summary["cagr"]["in_sample"]:
        flag = "The strategy earned a positive return in-sample but a negative one out-of-sample."
    summary["flag"] = flag
    return {"train_years": train_years, "test_years": test_years, "rows": rows, "summary": summary, "selection": f"Parameters (if any) were chosen by in-sample {select_by}; test windows were never used for selection."}


def robustness(prices: pd.DataFrame, spec: StrategySpec, *, x_param: str, y_param: str | None = None, capital: float = 100_000.0, benchmark: pd.Series | None = None,
               sectors: dict | None = None, start=None, end=None, metric: str = "sharpe") -> dict:
    """Sensitivity grid. Identifies stable plateaus versus fragile peaks; never simply recommends the highest-return cell."""
    if x_param not in spec.param_grid or (y_param and y_param not in spec.param_grid):
        raise StrategyError("Robustness needs param_grid values for the chosen parameters.")
    xs = list(spec.param_grid[x_param])
    ys = list(spec.param_grid[y_param]) if y_param else [None]
    ctx = FactorContext(prices, benchmark)
    grid = [[None for _ in xs] for _ in ys]
    for yi, y in enumerate(ys):
        for xi, x in enumerate(xs):
            ov = {x_param: x, **({y_param: y} if y_param else {})}
            res = _safe(prices, spec, start, end, ctx, benchmark, sectors, ov, capital)
            grid[yi][xi] = None if res is None else _m(res).get(metric)
    arr = np.array([[np.nan if v is None else v for v in row] for row in grid], dtype=float)
    nb = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        for j in range(arr.shape[1]):
            patch = arr[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
            if np.isfinite(patch).sum() >= 2:
                nb[i, j] = np.nanpercentile(patch, 25)  # a region is only as good as its weaker neighbours: one lucky cell cannot lift it
    finite = arr[np.isfinite(arr)]
    out: dict = {"metric": metric, "x_param": x_param, "y_param": y_param, "x_values": xs, "y_values": ys if y_param else [], "grid": grid, "neighbourhood_mean": [[None if np.isnan(v) else float(v) for v in row] for row in nb]}
    if finite.size < 4:
        out.update(available=False, reason="Too few parameter combinations produced a result to judge robustness.")
        return out
    bi = np.unravel_index(np.nanargmax(np.where(np.isfinite(arr), arr, -np.inf)), arr.shape)
    ci = np.unravel_index(np.nanargmax(np.where(np.isfinite(nb), nb, -np.inf)), nb.shape)
    peak, peak_nb = float(arr[bi]), float(nb[bi]) if np.isfinite(nb[bi]) else None
    median, std = float(np.median(finite)), float(np.std(finite))
    plateau_cut = float(np.nanmax(nb)) * 0.9 if np.nanmax(nb) > 0 else float(np.nanmax(nb)) * 1.1
    stable = [[bool(np.isfinite(nb[i, j]) and nb[i, j] >= plateau_cut) for j in range(arr.shape[1])] for i in range(arr.shape[0])]
    fragile_peak = bool(peak_nb is not None and peak > 0 and peak_nb < 0.7 * peak)
    flags = []
    if fragile_peak:
        flags.append("The best cell is a fragile peak: its neighbouring parameter values perform much worse.")
    if std > 0 and (peak - median) / std > 2.0:
        flags.append("The best result is more than two standard deviations above the median combination - a likely sign of overfitting.")
    if float((finite <= 0).mean()) > 0.4:
        flags.append("More than 40% of parameter combinations lose money or have a non-positive Sharpe: performance depends on lucky parameter choices.")
    out.update({"available": True, "best_cell": {"x": xs[bi[1]], "y": ys[bi[0]] if y_param else None, "value": peak, "neighbourhood_mean": peak_nb}, "recommended_cell": {"x": xs[ci[1]], "y": ys[ci[0]] if y_param else None, "neighbourhood_mean": float(nb[ci]),
                "value": float(arr[ci]) if np.isfinite(arr[ci]) else None, "why": "Centre of the most stable region (best lower-quartile across neighbouring parameter values) - not the single highest result."},
                "stable_region": stable, "fragile_peak": fragile_peak, "median": median, "std": std, "positive_share": float((finite > 0).mean()), "overfitting_flags": flags, "overfitting_suspected": bool(flags)})
    return out


def monte_carlo(returns: pd.Series, *, horizon_days: int = 252, paths: int = 2000, capital: float = 100_000.0, block: int = 10, seed: int = 11) -> dict:
    r = returns.dropna().to_numpy()
    if len(r) < 120:
        raise StrategyError(f"Monte Carlo needs at least 120 daily returns (found {len(r)}).")
    rng = np.random.default_rng(seed)
    n_blocks = math.ceil(horizon_days / block)
    starts = rng.integers(0, len(r) - block + 1, size=(paths, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(paths, -1)[:, :horizon_days]
    sim = r[idx]
    growth = np.cumprod(1 + sim, axis=1)
    final = capital * growth[:, -1]
    years = horizon_days / 252
    cagr = growth[:, -1] ** (1 / years) - 1
    peak = np.maximum.accumulate(growth, axis=1)
    mdd = (growth / peak - 1).min(axis=1)
    pc = lambda a, ps: {f"p{p}": float(np.percentile(a, p)) for p in ps}  # noqa: E731
    ps = (5, 25, 50, 75, 95)
    hist, edges = np.histogram(final, bins=24)
    return {"label": MC_LABEL, "method": f"Block bootstrap (blocks of {block} days) of the strategy's own historical net daily returns; {paths:,} paths of {horizon_days} trading days; seed {seed}.",
            "paths": paths, "horizon_days": horizon_days, "starting_capital": capital, "final_value": pc(final, ps), "cagr": pc(cagr, ps), "max_drawdown": pc(mdd, ps), "probability_of_loss": float((final < capital).mean()),
            "probability_drawdown_over_20": float((mdd < -0.20).mean()), "histogram": {"counts": hist.tolist(), "edges": [float(e) for e in edges]},
            "caveat": "The simulation resamples the past, so it assumes the future resembles the sample period. It carries no information about regimes absent from the history."}


def regimes(returns: pd.Series, benchmark: pd.Series, rates: pd.Series | None = None) -> dict:
    """Strategy versus benchmark in market regimes. Definitions are rule-based and stated; 'recession-like' is an equity-drawdown proxy, not an economic dating."""
    full = benchmark.dropna()
    fr = full.pct_change()
    ix = returns.index
    b = full.reindex(ix, method="ffill")
    br = fr.reindex(ix)
    sma200 = full.rolling(200, min_periods=200).mean().reindex(ix, method="ffill")
    vol63 = (fr.rolling(63, min_periods=63).std() * math.sqrt(252)).reindex(ix, method="ffill")
    dd = (full / full.rolling(252, min_periods=60).max() - 1).reindex(ix, method="ffill")
    masks = {"Bull market (benchmark above its 200-day average)": (b > sma200) & sma200.notna(), "Bear market (benchmark below its 200-day average)": (b < sma200) & sma200.notna(),
             "High volatility (63-day vol above its median)": (vol63 > vol63.median()) & vol63.notna(), "Low volatility (63-day vol at/below its median)": (vol63 <= vol63.median()) & vol63.notna(),
             "Recession-like (benchmark >=20% below its 1-year high; equity-drawdown proxy)": (dd <= -0.20)}
    notes = []
    if rates is not None and len(rates.dropna()) > 200:
        chg = rates.dropna().diff(126).reindex(returns.index, method="ffill")
        masks["Rising rates (10Y yield up >= 0.5pp over 6 months)"] = chg >= 0.5
        masks["Falling rates (10Y yield down >= 0.5pp over 6 months)"] = chg <= -0.5
    else:
        notes.append("Rising/falling-rate regimes are unavailable: no 10-year yield history could be loaded.")
    rows = []
    for name, m in masks.items():
        m = m.reindex(returns.index).fillna(False)
        n = int(m.sum())
        if n < 20:
            rows.append({"regime": name, "days": n, "available": False, "reason": f"only {n} days in this regime"})
            continue
        s, bb = returns[m], br.reindex(returns.index)[m].dropna()
        def ann(x):
            return float((1 + x).prod() ** (252 / len(x)) - 1)
        rows.append({"regime": name, "days": n, "share_of_period": n / len(returns), "available": True,
                     "strategy": {"annualized_return": ann(s), "volatility": float(s.std(ddof=1) * math.sqrt(252)), "sharpe": float(s.mean() / s.std(ddof=1) * math.sqrt(252)) if s.std(ddof=1) > 0 else None, "hit_rate": float((s > 0).mean())},
                     "benchmark": {"annualized_return": ann(bb), "volatility": float(bb.std(ddof=1) * math.sqrt(252))}, "relative_annualized": ann(s) - ann(bb)})
    ok = [r for r in rows if r.get("available")]
    worst = min(ok, key=lambda r: r["relative_annualized"]) if ok else None
    return {"rows": rows, "notes": notes, "weakest_regime_vs_benchmark": worst["regime"] if worst else None,
            "definitions": "Regimes are mechanical rules on the benchmark (and 10Y yield); they overlap and are descriptive, not forecasts."}
