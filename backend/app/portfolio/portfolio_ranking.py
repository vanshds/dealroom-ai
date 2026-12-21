"""Live portfolio ranking.

Three DIFFERENT quantities are kept strictly apart:
  * today                        - the last trading session's return;
  * since creation (LIVE)        - actual market performance from the date the portfolio was CREATED in the app;
  * historical simulation return - what the portfolio would have done from its chosen historical start date.
Ranking uses the first two only; the simulation return is shown for reference and is never used to rank."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio import risk
from app.portfolio.analysis import analyze, f
from app.portfolio.market_data import DataGapError, MarketDataProvider, get_market_provider
from app.portfolio.models import Portfolio
from app.portfolio.numeric import LOCK
from app.portfolio.price_store import ensure_history

REFRESH_AFTER = dt.timedelta(minutes=15)
MIN_DAYS_ANNUALIZE = 30
MIN_OBS_RATIOS = 30
MIN_OBS_DRAWDOWN = 5

SORTS = {
    # key: (field, higher_is_better)
    "since_creation": ("since_creation", True), "daily": ("today", True), "annualized": ("annualized", True),
    "volatility": ("volatility", False), "sharpe": ("sharpe", True), "max_drawdown": ("max_drawdown", True),
}


def refresh_prices(db: Session, portfolio: Portfolio, provider: MarketDataProvider | None = None) -> list[str]:
    """Re-pull holdings whose cached prices are older than REFRESH_AFTER so rankings track the market. Failures are reported, not hidden."""
    provider = provider or get_market_provider()
    problems = []
    for h in portfolio.holdings:
        try:
            ensure_history(db, h.security, h.purchase_date or portfolio.start_date, provider, stale_after=REFRESH_AFTER)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{h.security.symbol}: {type(exc).__name__}: {str(exc)[:100]}")
    return problems


def _created_date(portfolio: Portfolio) -> dt.date:
    return portfolio.created_at.date() if portfolio.created_at else dt.date.today()


def live_metrics(portfolio: Portfolio, analysis: dict) -> dict:
    """Live performance of one portfolio from ITS OWN creation date, from an analysis result (with _internal)."""
    created = _created_date(portfolio)
    values: pd.Series = analysis["_internal"]["values"]
    returns: pd.Series = analysis["_internal"]["returns"]
    last = values.index[-1]
    prior = values.loc[values.index <= pd.Timestamp(created)]
    if prior.empty:
        baseline_ts = values.index[0]
    else:
        baseline_ts = prior.index[-1]
    if baseline_ts >= last:
        window = returns.iloc[0:0]
        baseline_ts = last
    else:
        window = returns[returns.index > baseline_ts]
    n = len(window)
    days = (last - baseline_ts).days
    since = float((1 + window).prod() - 1) if n else 0.0
    out: dict = {
        "created": created.isoformat(), "baseline_date": baseline_ts.date().isoformat(), "as_of": last.date().isoformat(), "trading_days": n, "calendar_days": days,
        "value_at_creation": f(values.loc[baseline_ts]), "current_value": f(values.iloc[-1]),
        "since_creation": since if n else 0.0,
        "today": f(returns.iloc[-1]) if len(returns) else None, "today_date": returns.index[-1].date().isoformat() if len(returns) else None,
        "historical_simulation_return": analysis["summary"]["total_return"]["value"],
        "gaps": {},
    }
    if n == 0:
        out["gaps"] = {k: f"no trading session has completed since creation on {created.isoformat()}" for k in ("annualized", "volatility", "sharpe", "max_drawdown")}
        out.update(annualized=None, volatility=None, sharpe=None, max_drawdown=None)
        return out
    if days >= MIN_DAYS_ANNUALIZE:
        out["annualized"] = f((1 + since) ** (365.25 / days) - 1)
    else:
        out["annualized"] = None
        out["gaps"]["annualized"] = f"only {days} calendar days since creation (annualizing needs at least {MIN_DAYS_ANNUALIZE}; a short period would give a misleading figure)"
    if n >= MIN_OBS_RATIOS:
        with LOCK:
            vol = risk.volatility(window)
            sh = risk.sharpe(window)
        out["volatility"], out["sharpe"] = vol.value, sh.value
        for k, m in (("volatility", vol), ("sharpe", sh)):
            if m.value is None:
                out["gaps"][k] = m.reason
    else:
        out["volatility"] = out["sharpe"] = None
        out["gaps"]["volatility"] = out["gaps"]["sharpe"] = f"only {n} trading days since creation (need at least {MIN_OBS_RATIOS})"
    if n >= MIN_OBS_DRAWDOWN:
        curve = pd.concat([pd.Series([1.0], index=[baseline_ts]), (1 + window).cumprod()])
        peak = curve.cummax()
        out["max_drawdown"] = f((curve / peak - 1).min())
    else:
        out["max_drawdown"] = None
        out["gaps"]["max_drawdown"] = f"only {n} trading days since creation (need at least {MIN_OBS_DRAWDOWN})"
    return out


def rank(db: Session, sort: str = "since_creation", refresh: bool = True, provider: MarketDataProvider | None = None) -> dict:
    provider = provider or get_market_provider()
    field, higher_better = SORTS.get(sort, SORTS["since_creation"])
    rows, problems = [], []
    for portfolio in db.scalars(select(Portfolio).order_by(Portfolio.created_at)):
        base = {"id": portfolio.id, "name": portfolio.name, "mode": portfolio.mode, "market": portfolio.market, "base_currency": portfolio.base_currency,
                "created": _created_date(portfolio).isoformat(), "historical_start": portfolio.start_date.isoformat()}
        if refresh:
            problems += refresh_prices(db, portfolio, provider)
        try:
            analysis = analyze(db, portfolio, provider=provider, include_series=False)
            rows.append({**base, "status": "ok", **live_metrics(portfolio, analysis)})
        except DataGapError as exc:
            rows.append({**base, "status": "unavailable", "reason": str(exc)})
    ok = [r for r in rows if r["status"] == "ok"]
    ranked = sorted([r for r in ok if r.get(field) is not None], key=lambda r: r[field], reverse=higher_better)
    for i, r in enumerate(ranked, start=1):
        r["rank"] = i
    for r in rows:
        r.setdefault("rank", None)
    unranked = [r for r in rows if r["rank"] is None]
    return {
        "sort": sort if sort in SORTS else "since_creation", "sort_field": field, "higher_is_better": higher_better,
        "as_of": max((r["as_of"] for r in ok), default=None), "rows": ranked + unranked, "refresh_problems": problems,
        "definitions": {
            "today": "Return of the last completed trading session.",
            "since_creation": "Actual return from the close on/before the day the portfolio was created in the app to the latest close (time-weighted, dividends included). It starts at 0% on creation.",
            "historical_simulation_return": "What the portfolio would have returned from its chosen historical start date. Shown for reference; never used for ranking.",
            "volatility_sharpe_drawdown": "Computed only on the post-creation period and only once enough trading days exist; otherwise shown as unavailable with the reason.",
        },
    }
