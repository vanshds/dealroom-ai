"""Run a library or custom strategy on a saved portfolio's holdings and compare it with simply holding that portfolio unchanged.

Pure computation on a price panel: the service layer loads the holdings and prices. Both sides start with the same capital. The rule
pays its normal trading costs at every rebalance; the held portfolio pays the same per-side cost once, on entry. Nothing is traded,
and the "what the rule says today" table is information, not an order."""

from __future__ import annotations

import math

import pandas as pd

from app.portfolio import algo_backtest as bt
from app.portfolio.algo_factors import FactorContext, signal_panel
from app.portfolio.algo_spec import StrategyError, StrategySpec

ACTION_BAND = 0.01  # weights within one percentage point of each other are called "hold"


def holdings_spec(spec: StrategySpec, symbols: list[str], benchmark: str | None) -> tuple[StrategySpec, list[str]]:
    """The strategy restricted to the portfolio's own securities, with top_n capped to what that universe can supply."""
    out = spec.model_copy(deep=True)
    notes: list[str] = []
    out.universe.kind, out.universe.symbols, out.universe.limit, out.universe.membership = "custom", sorted(symbols), None, None
    if benchmark:
        out.benchmark = benchmark
    if out.top_n is not None and out.top_n >= len(symbols):
        notes.append(f"The rule normally holds the top {out.top_n}, but this portfolio has only {len(symbols)} securities, so it was reduced to {max(1, len(symbols) - 1)}; otherwise every holding would be kept and the rule would do nothing.")
        out.top_n = max(1, len(symbols) - 1)
    return out, notes


def hold_curve(panel: pd.DataFrame, weights: dict[str, float], start: pd.Timestamp, end: pd.Timestamp, capital: float, entry_cost_bps: float) -> pd.Series:
    """Buy once at `start` in the given weights and never trade again (weights then drift with prices)."""
    sub = panel.loc[(panel.index >= start) & (panel.index <= end)]
    first = sub.iloc[0]
    usable = {s: w for s, w in weights.items() if s in sub.columns and not math.isnan(first[s]) and w > 0}
    if not usable:
        raise StrategyError("None of the portfolio's holdings have a price on the start date.")
    total = sum(usable.values())
    budget = capital * (1 - entry_cost_bps / 10_000)
    shares = {s: budget * w / total / float(first[s]) for s, w in usable.items()}
    value = sum(sub[s].ffill() * q for s, q in shares.items())
    return value


def start_weights(panel: pd.DataFrame, weights: dict[str, float], start: pd.Timestamp, end: pd.Timestamp) -> dict[str, float]:
    """Turn today's value weights into the weights the same share counts had on `start`. Using today's weights at a past date
    would hand the held portfolio more of whatever later rose the most, which is hindsight."""
    sub = panel.loc[(panel.index >= start) & (panel.index <= end)].ffill()
    first, last = sub.iloc[0], sub.iloc[-1]
    return {s: w * float(first[s]) / float(last[s]) for s, w in weights.items() if s in sub.columns and not math.isnan(first[s]) and not math.isnan(last[s]) and last[s] > 0}


def _action(cur: float, new: float) -> str:
    if new <= 0 and cur > 0:
        return "exit"
    if cur <= 0 and new > 0:
        return "add"
    if new - cur > ACTION_BAND:
        return "increase"
    if cur - new > ACTION_BAND:
        return "reduce"
    return "hold"


def today_signal(spec: StrategySpec, ctx: FactorContext, panel: pd.DataFrame, current: dict[str, float]) -> dict:
    """What the rule would hold at the latest close, set against what the portfolio holds now. Information only."""
    sig = signal_panel(ctx, spec)
    rank = ctx.rank_panel(spec.rank) if spec.rank else None
    target, notes = bt.select(spec, ctx, sig, rank, len(panel) - 1, list(panel.columns))
    cash = max(0.0, 1.0 - sum(target.values()))
    total = sum(current.values()) or 1.0
    cur = {s: w / total for s, w in current.items()}
    rows = [{"symbol": s, "current_weight": cur.get(s, 0.0), "rule_weight": float(target.get(s, 0.0)), "action": _action(cur.get(s, 0.0), float(target.get(s, 0.0)))} for s in sorted(set(cur) | set(target))]
    rows.sort(key=lambda r: -max(r["current_weight"], r["rule_weight"]))
    return {"as_of": panel.index[-1].date().isoformat(), "rows": rows, "rule_cash": cash, "notes": notes,
            "disclaimer": "What the rule's latest closing prices say it would hold. It is information for study, not an instruction to trade."}


def compare_on_holdings(panel: pd.DataFrame, spec: StrategySpec, weights: dict[str, float], *, capital: float = 100_000.0, start=None, ctx: FactorContext | None = None,
                        benchmark: pd.Series | None = None, sectors: dict | None = None) -> dict:
    ctx = ctx or FactorContext(panel, benchmark)
    net = bt.run_backtest(panel, spec, start=start, capital=capital, ctx=ctx, benchmark=benchmark, sectors=sectors, detail=True)
    gross = bt.run_backtest(panel, spec, start=start, capital=capital, ctx=ctx, benchmark=benchmark, sectors=sectors, zero_costs=True, detail=True)
    eq = net["_equity"]
    t0, t1 = eq.index[0], eq.index[-1]
    hold = hold_curve(panel, start_weights(panel, weights, t0, t1), t0, t1, capital, spec.costs.per_side_bps()).reindex(eq.index).ffill()
    hold_m = bt.compute_metrics(hold, benchmark, capital, capital * spec.costs.per_side_bps() / 10_000, capital, [])
    sm = net["metrics"]
    s_tot, h_tot = sm["total_return"], hold_m["total_return"]
    s_cagr, h_cagr = (sm["cagr"]["value"], hold_m["cagr"]["value"])
    drag = float(gross["_equity"].iloc[-1] - eq.iloc[-1])
    beat = s_tot > h_tot
    s_dd, h_dd = (sm["max_drawdown"]["value"], hold_m["max_drawdown"]["value"])
    lines = [
        f"Held unchanged, the portfolio returned {h_tot * 100:+.1f}% over the window (about {(h_cagr or 0) * 100:+.1f}% a year); the rule returned {s_tot * 100:+.1f}% (about {(s_cagr or 0) * 100:+.1f}% a year), both after costs.",
        f"Costs: the rule paid about {drag:,.0f} on {capital:,.0f} in trading costs over the window, and traded roughly {(sm.get('turnover_annualized') or 0) * 100:.0f}% of the portfolio per year.",
    ]
    if s_dd is not None and h_dd is not None:
        lines.append(f"Worst fall: {abs(s_dd) * 100:.0f}% for the rule against {abs(h_dd) * 100:.0f}% for holding. " + ("The rule protected you better in the worst stretch." if abs(s_dd) < abs(h_dd) else "The rule did not cushion the worst stretch."))
    s_sh, h_sh = sm["sharpe"]["value"], hold_m["sharpe"]["value"]
    if s_sh is not None and h_sh is not None:
        lines.append(f"Return per unit of risk (Sharpe): {s_sh:.2f} for the rule against {h_sh:.2f} for holding.")
    headline = (f"Over this window the rule {'beat' if beat else 'trailed'} holding the portfolio unchanged by {abs(s_tot - h_tot) * 100:.1f} percentage points after costs."
                + (" One window is one history: check the walk-forward test before reading anything into it." if beat else " That is common; a rule has to earn back its trading costs."))
    step = max(1, math.ceil(len(eq) / 700))
    idx = eq.index[::step]
    series = {"dates": [d.date().isoformat() for d in idx], "rule": (eq.reindex(idx) / capital * 100).tolist(), "hold": (hold.reindex(idx) / capital * 100).tolist()}
    if benchmark is not None:
        b = benchmark.reindex(eq.index).ffill()
        if b.notna().all():
            series["benchmark"] = (b.reindex(idx) / b.iloc[0] * 100).tolist()
    current_w = {s: w for s, w in weights.items() if s in panel.columns}
    return {"window": [t0.date().isoformat(), t1.date().isoformat()], "capital": capital, "symbols": list(panel.columns), "series": series,
            "table": [{"label": "Rule (net of costs)", "total_return": s_tot, "cagr": s_cagr, "volatility": sm["volatility"]["value"], "sharpe": s_sh, "max_drawdown": s_dd, "final_value": sm["final_value"]},
                      {"label": "Portfolio held unchanged", "total_return": h_tot, "cagr": h_cagr, "volatility": hold_m["volatility"]["value"], "sharpe": h_sh, "max_drawdown": h_dd, "final_value": hold_m["final_value"]}],
            "verdict": {"beat_hold": beat, "excess_total_return": s_tot - h_tot, "cost_drag": drag, "headline": headline, "lines": lines},
            "metrics": net["metrics"], "survivorship_bias": net.get("survivorship_bias"), "today": today_signal(spec, ctx, panel, current_w),
            "notes": ["\"Held unchanged\" means the number of shares you hold today, held for the whole window. Which stocks you hold was still chosen with hindsight."]}
