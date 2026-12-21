"""Backtest engine. No look-ahead by construction:

  * decision at close of day t uses only factor values at t (trailing data);
  * the resulting trades execute at the close of the NEXT trading day (t+1) - never on the signal bar;
  * point-in-time universe membership is respected when provided (otherwise the survivorship-bias limitation is flagged);
  * fundamentals are usable only from their filing date.
Costs (commission, half-spread, slippage, exchange fees; tax on sales) are charged on traded value at each rebalance."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd

from app.portfolio import risk
from app.portfolio.algo_factors import FactorContext, signal_panel
from app.portfolio.algo_spec import StrategyError, StrategySpec, resolve_params
from app.portfolio.numeric import LOCK
from app.portfolio.risk import TRADING_DAYS

SURVIVORSHIP_TEXT = ("SURVIVORSHIP-BIAS LIMITATION: this universe is today's list of securities (or the list you supplied), not the membership that existed on each historical date, so "
                     "companies that were delisted, acquired or removed are absent and results are biased upward. Point-in-time membership was not available.")
EXECUTION_TEXT = "Signals use closed prices on the decision day; orders execute at the next trading day's close. Prices are total-return adjusted (dividends reinvested)."


def rebalance_dates(index: pd.DatetimeIndex, freq: str, custom_days: int | None) -> list[int]:
    """Positions (in `index`) of decision days."""
    n = len(index)
    if freq == "daily":
        return list(range(n))
    if freq == "custom":
        return list(range(0, n, int(custom_days or 21)))
    key = {"weekly": index.to_period("W"), "monthly": index.to_period("M"), "quarterly": index.to_period("Q")}[freq]
    s = pd.Series(np.arange(n), index=index)
    return sorted(s.groupby(key).last().tolist())


def members_at(spec: StrategySpec, symbols: list[str], day: pd.Timestamp) -> list[str]:
    mem = spec.universe.membership
    if not mem:
        return symbols
    out = []
    d = day.date()
    for s in symbols:
        for start, end in mem.get(s, []):
            if (start is None or dt.date.fromisoformat(start) <= d) and (end is None or d <= dt.date.fromisoformat(end)):
                out.append(s)
                break
    return out


def _weights(spec: StrategySpec, ctx: FactorContext, t: int, chosen: list[str], scores: pd.Series | None) -> tuple[dict[str, float], list[str]]:
    notes: list[str] = []
    if not chosen:
        return {}, notes
    if spec.weighting == "equal":
        return {s: 1.0 / len(chosen) for s in chosen}, notes
    if spec.weighting == "market_cap":
        cap = ctx.panel("market_cap").iloc[t][chosen]
        ok = cap.dropna()
        ok = ok[ok > 0]
        dropped = [s for s in chosen if s not in ok.index]
        if dropped:
            notes.append(f"Market-cap weighting excluded {', '.join(dropped)} (no point-in-time share count).")
        return ({s: float(c / ok.sum()) for s, c in ok.items()} if len(ok) else {}), notes
    if spec.weighting == "inverse_vol":
        vol = ctx.panel("volatility", {"window": 63}).iloc[t][chosen].dropna()
        vol = vol[vol > 0]
        inv = 1.0 / vol
        return ({s: float(v / inv.sum()) for s, v in inv.items()} if len(inv) else {s: 1.0 / len(chosen) for s in chosen}), notes
    if spec.weighting == "risk_parity":
        from app.portfolio.algo_optimize import risk_parity_weights
        rets = ctx.prices[chosen].pct_change(fill_method=None).iloc[max(0, t - 126):t + 1].dropna(how="any")
        if len(rets) < 60:
            return {s: 1.0 / len(chosen) for s in chosen}, ["Risk parity fell back to equal weights (fewer than 60 days of history)."]
        with LOCK:
            w = risk_parity_weights(rets.cov().to_numpy() * TRADING_DAYS)
        return {s: float(x) for s, x in zip(chosen, w)}, notes
    if spec.weighting == "score":
        sc = scores[chosen].astype(float)
        shifted = sc - sc.min() + 1e-9
        return {s: float(v / shifted.sum()) for s, v in shifted.items()}, notes
    raise StrategyError(f"weighting {spec.weighting} not supported")


def select(spec: StrategySpec, ctx: FactorContext, signal: pd.DataFrame, rank_panel: pd.DataFrame | None, t: int, symbols: list[str]) -> tuple[dict[str, float], list[str]]:
    day = ctx.prices.index[t]
    cand = [s for s in members_at(spec, symbols, day) if bool(signal.iloc[t].get(s, False))]
    scores = None
    if spec.rank is not None and rank_panel is not None:
        scores = rank_panel.iloc[t][cand].dropna()
        cand = list(scores.index)
        order = scores.sort_values(ascending=(spec.rank.direction == "asc"), kind="mergesort")
        cand = list(order.index)
    if spec.top_n:
        cand = cand[: spec.top_n]
    return _weights(spec, ctx, t, cand, scores)


def run_backtest(prices: pd.DataFrame, spec: StrategySpec, *, start: dt.date | None = None, end: dt.date | None = None, capital: float = 100_000.0, ctx: FactorContext | None = None,
                 benchmark: pd.Series | None = None, sectors: dict[str, str | None] | None = None, overrides: dict[str, float] | None = None, zero_costs: bool = False,
                 detail: bool = True) -> dict:
    spec = resolve_params(spec, overrides)
    spec.validate_rules()
    symbols = list(prices.columns)
    ctx = ctx or FactorContext(prices, benchmark)
    # factor panels depend on the resolved parameters: use a context whose cache is parameter-keyed (it is), so sharing is safe
    signal = signal_panel(ctx, spec)
    rank_panel = ctx.rank_panel(spec.rank) if spec.rank else None
    idx = prices.index
    lo = 0 if start is None else int(idx.searchsorted(pd.Timestamp(start)))
    hi = len(idx) if end is None else int(idx.searchsorted(pd.Timestamp(end), side="right"))
    if hi - lo < 30:
        raise StrategyError(f"Only {max(hi - lo, 0)} trading days in the backtest window - too short.")
    decisions = [i + lo for i in rebalance_dates(idx[lo:hi], spec.rebalance, spec.custom_days)]
    P = prices.to_numpy(dtype=float)
    per_side = 0.0 if zero_costs else spec.costs.per_side_bps() / 1e4
    tax = 0.0 if zero_costs else spec.costs.tax_bps / 1e4

    cash = float(capital)
    shares = np.zeros(len(symbols))
    sym_pos = {s: j for j, s in enumerate(symbols)}
    equity = np.full(hi - lo, np.nan)
    pnl_by_year: dict[int, np.ndarray] = {}
    rebalances: list[dict] = []
    total_cost = 0.0
    total_traded = 0.0
    pending: tuple[int, dict, list[str]] | None = None  # (execution index, target weights, notes)
    first_exec: int | None = None
    prev_val = None
    event_at: dict[int, tuple[dict, list[str], int]] = {}
    for t in decisions:
        if t + 1 < hi:
            w, notes = select(spec, ctx, signal, rank_panel, t, symbols)
            event_at[t + 1] = (w, notes, t)

    held_value = lambda i: cash + float(np.nansum(shares * P[i]))  # noqa: E731
    for i in range(lo, hi):
        if i > lo and prev_val is not None:
            d = np.where(np.isnan(P[i]) | np.isnan(P[i - 1]), 0.0, (P[i] - P[i - 1])) * shares
            pnl_by_year.setdefault(idx[i].year, np.zeros(len(symbols)))
            pnl_by_year[idx[i].year] += d
        if i in event_at and not event_at[i][0] and first_exec is None:
            pass  # nothing selected yet (e.g. factor warm-up): stay in cash, no trade, no rebalance recorded
        elif i in event_at:
            w, notes, t = event_at[i]
            px = P[i]
            val = held_value(i)
            cur = np.where(np.isnan(px), 0.0, shares * px)
            tgt_w = np.zeros(len(symbols))
            for s, x in w.items():
                if not math.isnan(px[sym_pos[s]]):
                    tgt_w[sym_pos[s]] = x
            tgt_val = tgt_w * val
            traded = np.abs(tgt_val - cur)
            sells = np.clip(cur - tgt_val, 0, None)
            cost = float(traded.sum() * per_side + sells.sum() * tax)
            budget = val - cost
            new_val = tgt_w * budget
            shares = np.where(tgt_w > 0, new_val / np.where(np.isnan(px) | (px == 0), 1.0, px), 0.0)
            cash = budget - float(new_val.sum())
            total_cost += cost
            total_traded += float(traded.sum())
            if first_exec is None:
                first_exec = i
            rebalances.append({"decision_date": idx[t].date().isoformat(), "execution_date": idx[i].date().isoformat(), "weights": {s: round(x, 6) for s, x in w.items()}, "holdings": len(w),
                               "turnover": float(traded.sum() / (2 * val)) if val else 0.0, "cost": cost, "value_before": val, "notes": notes})
        equity[i - lo] = held_value(i)
        prev_val = equity[i - lo]
    if first_exec is None:
        raise StrategyError("The strategy never selected any security in this window (rules too strict, or not enough history for the factors). Nothing was traded.")
    eq = pd.Series(equity, index=idx[lo:hi])
    eq = eq.loc[idx[first_exec]:]
    result = {"spec": spec.model_dump(), "capital": capital, "effective_start": eq.index[0].date().isoformat(), "end": eq.index[-1].date().isoformat(), "zero_costs": zero_costs,
              "metrics": compute_metrics(eq, benchmark, capital, total_cost, total_traded, rebalances), "total_costs": total_cost}
    if not detail:
        result["_equity"] = eq
        return result
    ret = eq.pct_change().dropna()
    bench_eq = None
    if benchmark is not None:
        b = benchmark.reindex(eq.index).ffill()
        if b.notna().all() and len(b) > 1:
            bench_eq = b / b.iloc[0] * capital
    dd = risk.drawdown_series(eq)
    step = max(1, math.ceil(len(eq) / 1200))
    sel = eq.iloc[::step]
    if sel.index[-1] != eq.index[-1]:
        sel = pd.concat([sel, eq.iloc[[-1]]])
    roll_sh = ret.rolling(126).apply(lambda x: x.mean() / x.std(ddof=1) * math.sqrt(252) if x.std(ddof=1) > 0 else np.nan, raw=True)
    roll_vol = ret.rolling(63).std(ddof=1) * math.sqrt(252)
    sector_series = []
    for r in rebalances:
        exp: dict[str, float] = {}
        for s, x in r["weights"].items():
            sec = (sectors or {}).get(s) or "Unclassified"
            exp[sec] = exp.get(sec, 0.0) + x
        sector_series.append({"date": r["execution_date"], "exposure": exp})
    years = sorted(pnl_by_year)
    contrib_year = {str(y): {symbols[j]: float(pnl_by_year[y][j]) for j in range(len(symbols)) if abs(pnl_by_year[y][j]) > 0} for y in years}
    contrib_total: dict[str, float] = {}
    for y in years:
        for s, v in contrib_year[str(y)].items():
            contrib_total[s] = contrib_total.get(s, 0.0) + v
    annual = eq.resample("YE").last()
    first_val = float(eq.iloc[0])
    ann = {}
    prev = first_val
    for ts, v in annual.items():
        ann[str(ts.year)] = float(v / prev - 1)
        prev = float(v)
    gross = None
    if not zero_costs:
        gross = run_backtest(prices, spec, start=start, end=end, capital=capital, ctx=ctx, benchmark=benchmark, sectors=sectors, zero_costs=True, detail=False)
        gross_eq = gross.pop("_equity")
        gross_total = float(gross_eq.iloc[-1] / capital - 1)
        net_total = float(eq.iloc[-1] / capital - 1)
        result["cost_attribution"] = {"gross_return": gross_total, "costs_drag": gross_total - net_total, "net_return": net_total, "total_costs": total_cost, "traded_value": total_traded,
                                      "gross_final_value": float(gross_eq.iloc[-1]), "net_final_value": float(eq.iloc[-1]), "note": "GROSS RETURN - COSTS = NET RETURN (costs reduce the compounding base, so the drag is measured as the return difference)."}
    result.update({
        "series": {"dates": [d.date().isoformat() for d in sel.index], "equity": [float(v) for v in sel], "drawdown": [float(v) for v in dd.reindex(sel.index)],
                   "benchmark": [float(v) for v in bench_eq.reindex(sel.index)] if bench_eq is not None else None,
                   "rolling_sharpe": [None if pd.isna(v) else float(v) for v in roll_sh.reindex(sel.index)], "rolling_volatility": [None if pd.isna(v) else float(v) for v in roll_vol.reindex(sel.index)]},
        "rebalances": rebalances, "sector_exposure": sector_series, "annual_returns": ann, "contribution": dict(sorted(contrib_total.items(), key=lambda kv: kv[1])), "contribution_by_year": contrib_year,
        "drawdown_episodes": risk.drawdown_episodes(eq), "methodology": {"execution": EXECUTION_TEXT, "survivorship": None if spec.universe.membership else SURVIVORSHIP_TEXT,
                                                                      "costs": "Costs are charged on traded value at every rebalance: commission + half the spread + slippage + exchange fees per side, plus tax on the value of sales."},
        "survivorship_bias": not bool(spec.universe.membership),
    })
    result["_equity"] = eq
    result["_returns"] = ret
    return result


def compute_metrics(eq: pd.Series, benchmark: pd.Series | None, capital: float, total_cost: float, traded: float, rebalances: list[dict]) -> dict:
    ret = eq.pct_change().dropna()
    days = (eq.index[-1] - eq.index[0]).days
    total = float(eq.iloc[-1] / eq.iloc[0] - 1)
    cagr = risk.annualized_return(float(eq.iloc[0]), float(eq.iloc[-1]), eq.index[0].date(), eq.index[-1].date())
    vol, sh, so = risk.volatility(ret), risk.sharpe(ret), risk.sortino(ret)
    mdd = risk.max_drawdown(eq)
    out = {"initial_capital": capital, "final_value": float(eq.iloc[-1]), "total_return": total, "cagr": cagr.as_dict(), "volatility": vol.as_dict(), "sharpe": sh.as_dict(), "sortino": so.as_dict(),
           "max_drawdown": mdd, "calmar": {"value": (cagr.value / abs(mdd["value"])) if cagr.value is not None and mdd.get("value") else None, "reason": "needs CAGR and a non-zero drawdown"},
           "turnover_annualized": (sum(r["turnover"] for r in rebalances) / (days / 365.25)) if days > 0 else None, "rebalances": len(rebalances), "total_costs": total_cost, "costs_pct_of_capital": total_cost / capital,
           "avg_holdings": float(np.mean([r["holdings"] for r in rebalances])) if rebalances else None, "days": len(eq)}
    if benchmark is not None:
        b = benchmark.reindex(eq.index).ffill()
        if b.notna().all() and len(b) > 1:
            br = b.pct_change().dropna()
            out["benchmark_return"] = float(b.iloc[-1] / b.iloc[0] - 1)
            with LOCK:
                ba = risk.beta_alpha(ret, br)
            out["beta"] = ba["beta"]
            out["tracking_error"] = ba["tracking_error"]
            joined = pd.concat([ret.rename("s"), br.rename("b")], axis=1).dropna()
            if len(joined) >= 60:
                active = joined["s"] - joined["b"]
                te = float(active.std(ddof=1) * math.sqrt(252))
                out["information_ratio"] = {"value": float(active.mean() * 252 / te) if te > 0 else None, "reason": "no tracking error"}
            else:
                out["information_ratio"] = {"value": None, "reason": "fewer than 60 overlapping days with the benchmark"}
        else:
            out["benchmark_return"] = None
            out["beta"] = out["tracking_error"] = out["information_ratio"] = {"value": None, "reason": "benchmark data does not cover the full window"}
    else:
        out["benchmark_return"] = None
        out["beta"] = out["tracking_error"] = out["information_ratio"] = {"value": None, "reason": "no benchmark selected"}
    return out


def public_result(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}
