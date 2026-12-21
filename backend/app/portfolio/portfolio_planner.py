"""Portfolio planner: the watch loop (live portfolio -> exposure engine -> condition detection -> materiality filter ->
suggested analysis -> user decides) and analytical alternatives.

The planner never says what to buy or sell. Alternatives are *analytical options*: other weightings of the SAME
holdings, measured on the same history, offered for comparison and for the user to save as a mock portfolio."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio import portfolio_alerts, portfolio_monitor
from app.portfolio.analysis import analyze, f
from app.portfolio.market_data import DataGapError, MarketDataProvider
from app.portfolio.models import Portfolio
from app.portfolio.numeric import LOCK
from app.portfolio.risk import TRADING_DAYS

DISCLAIMER = "Analytical options for you to explore - not recommendations to buy or sell. Alternatives are measured on past data with constant weights and do not predict future results."


def watch(db: Session, provider: MarketDataProvider | None = None, portfolio_id: int | None = None) -> dict:
    stmt = select(Portfolio).order_by(Portfolio.created_at.desc())
    if portfolio_id is not None:
        stmt = stmt.where(Portfolio.id == portfolio_id)
    portfolios, alerts = [], []
    for p in db.scalars(stmt):
        try:
            a = analyze(db, p, provider=provider, include_series=False)
        except DataGapError as exc:
            portfolios.append({"id": p.id, "name": p.name, "mode": p.mode, "status": "unavailable", "reason": str(exc), "alerts": 0, "checks": []})
            continue
        conds = portfolio_monitor.evaluate(db, a)
        mine = portfolio_alerts.build_alerts(a, conds)
        alerts += mine
        portfolios.append({"id": p.id, "name": p.name, "mode": p.mode, "status": "ok", "alerts": len(mine), "checks": portfolio_alerts.checks_summary(conds),
                           "headline": mine[0]["title"] if mine else "Nothing material to flag"})
    alerts.sort(key=lambda al: (portfolio_alerts.SEVERITY_ORDER[al["severity"]], al["portfolio_name"], al["category"]))
    return {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "alerts": alerts, "portfolios": portfolios, "thresholds": portfolio_monitor.THRESHOLDS,
            "materiality_note": "An alert appears only when a measured condition clears the stated threshold; ordinary daily movement never creates one.", "disclaimer": DISCLAIMER}


# ───────────────────────────── alternatives ─────────────────────────────


def _weights_equal(n: int) -> np.ndarray:
    return np.full(n, 1.0 / n)


def _weights_inverse_vol(cov: np.ndarray) -> np.ndarray:
    inv = 1.0 / np.sqrt(np.clip(np.diag(cov), 1e-18, None))
    return inv / inv.sum()


def _weights_risk_parity(cov: np.ndarray, iters: int = 200) -> np.ndarray:
    w = _weights_inverse_vol(cov)
    for _ in range(iters):
        sigma_w = (cov * w[None, :]).sum(axis=1)
        rc = w * sigma_w
        w_new = w * (rc.mean() / np.clip(rc, 1e-18, None)) ** 0.5
        w_new = w_new / w_new.sum()
        if np.abs(w_new - w).max() < 1e-9:
            w = w_new
            break
        w = w_new
    return w


def _metrics(df: pd.DataFrame, w: np.ndarray) -> dict:
    r = (df.to_numpy() * w[None, :]).sum(axis=1)
    cum = np.cumprod(1 + r)
    peak = np.maximum.accumulate(cum)
    vol = float(r.std(ddof=1) * TRADING_DAYS ** 0.5)
    ann = float(r.mean() * TRADING_DAYS)
    return {"annual_return": ann, "volatility": vol, "sharpe": (ann / vol) if vol > 0 else None, "max_drawdown": float((cum / peak - 1).min()),
            "top_weight": float(w.max()), "effective_holdings": float(1.0 / (w ** 2).sum())}


def _as_percents(symbols: list[str], w: np.ndarray) -> dict[str, float]:
    pct = np.round(w * 100, 2)
    pct[int(np.argmax(pct))] += round(100 - pct.sum(), 2)
    return {s: float(p) for s, p in zip(symbols, pct)}


def alternatives(db: Session, portfolio: Portfolio, provider: MarketDataProvider | None = None) -> dict:
    a = analyze(db, portfolio, provider=provider, include_series=False)
    symbols = [h["symbol"] for h in a["holdings"]]
    out: dict = {"portfolio_id": portfolio.id, "name": portfolio.name, "disclaimer": DISCLAIMER, "available": False}
    if len(symbols) < 2:
        out["reason"] = "A single-holding portfolio has no other weighting of the same holdings to compare."
        return out
    hr: pd.DataFrame = a["_internal"]["holding_returns"][symbols].dropna()
    if len(hr) < 120:
        out["reason"] = f"Only {len(hr)} trading days of common history across all holdings (need 120) - too short for a reliable comparison."
        return out
    with LOCK:
        cov = hr.cov().to_numpy() * TRADING_DAYS
    current_w = np.array([next(h["weight_current"] for h in a["holdings"] if h["symbol"] == s) for s in symbols])
    current_w = current_w / current_w.sum()
    specs = [("Equal weight", "Every holding gets the same weight.", _weights_equal(len(symbols))),
             ("Inverse volatility", "Weights proportional to 1 / each holding's volatility, so calmer holdings carry more.", _weights_inverse_vol(cov)),
             ("Risk parity", "Weights chosen so each holding contributes the same amount of portfolio risk.", _weights_risk_parity(cov))]
    current = {"name": "Current weights", **_metrics(hr, current_w), "weights": {s: float(w) for s, w in zip(symbols, current_w)}}
    options = []
    for name, desc, w in specs:
        m = _metrics(hr, w)
        options.append({"name": name, "description": desc, **m, "weights": {s: float(x) for s, x in zip(symbols, w)},
                        "weights_percent": _as_percents(symbols, w),
                        "vs_current": {"volatility_change": m["volatility"] - current["volatility"], "max_drawdown_change": m["max_drawdown"] - current["max_drawdown"],
                                       "top_weight_change": m["top_weight"] - current["top_weight"], "return_change": m["annual_return"] - current["annual_return"]},
                        "create_payload": {"name": f"{portfolio.name} — {name} (mock)", "market": portfolio.market, "base_currency": portfolio.base_currency, "start_date": portfolio.start_date.isoformat(),
                                           "initial_value": float(portfolio.initial_value), "mode": "mock",
                                           "holdings": [{"symbol": s, "mode": "percent", "value": p} for s, p in _as_percents(symbols, w).items()]}})
    lower = min(options, key=lambda o: o["top_weight"])
    out.update(available=True, current=current, options=options, lower_concentration=lower["name"], window={"start": hr.index[0].date().isoformat(), "end": hr.index[-1].date().isoformat(), "days": len(hr)},
               method_note=("All rows use the same common history and constant (daily-rebalanced) weights so they are comparable. Returns are the annualized mean of daily total returns. "
                            "This is a descriptive comparison of past behaviour, not a prediction."))
    return out
