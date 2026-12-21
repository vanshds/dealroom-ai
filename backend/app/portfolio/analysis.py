"""Portfolio analysis orchestration: resolves holdings to real cached prices, runs the deterministic engines and
assembles one JSON-safe analysis payload (including explicit data gaps and the methodology used)."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio import risk, risk_advanced, scorecard
from app.portfolio.calc import PortfolioFrames, PreparedHolding, Rebalance, build_frames
from app.portfolio.market_data import BENCHMARKS, DEFAULT_BENCHMARK_BY_CURRENCY, DataGapError, MarketDataProvider, get_market_provider
from app.portfolio.models import Portfolio, PortfolioEvent
from app.portfolio.price_store import (
    START_TOLERANCE_DAYS,
    ensure_history,
    first_trading_day_on_or_after,
    fx_series,
    load_actions,
    load_series,
    resolve_security,
)

MAX_CHART_POINTS = 1500
PRICE_DEVIATION_WARNING = 0.15

METHODOLOGY = [
    "Purchases execute at the close of the first trading day on or after the start date (the executed date is shown per holding).",
    "Headline values use total return: dividends are assumed reinvested (adjusted close). The price-only return is shown alongside.",
    "Share counts are shown in today's split-adjusted terms and as traded at the time of purchase.",
    "Returns are time-weighted; volatility is annualized with 252 trading days; risk-free rate is an explicit assumption (default 0%).",
    "Foreign-currency holdings are converted to the base currency with daily FX rates, so currency moves are part of the result.",
    "The benchmark is a price index (excludes dividends), compared in its own currency.",
    "All figures are computed deterministically from cached provider prices. No price is estimated or filled in.",
]


def f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def default_benchmark(portfolio: Portfolio) -> str:
    return portfolio.benchmark_symbol or DEFAULT_BENCHMARK_BY_CURRENCY.get(portfolio.base_currency, "^GSPC")


def _original_weights(db: Session, portfolio: Portfolio, provider: MarketDataProvider | None) -> dict[int, float]:
    resolved, _ = resolve_holdings(db, portfolio, portfolio.start_date, provider=provider)
    total = sum(h.amount for h in resolved)
    return {i: h.amount / total for i, h in enumerate(resolved)} if total else {}


def resolve_holdings(
    db: Session, portfolio: Portfolio, start: dt.date, *, provider: MarketDataProvider | None = None, weights: dict[int, float] | None = None,
    initial_value: float | None = None,
) -> tuple[list[PreparedHolding], list[dict]]:
    """Turn stored holdings into price-backed PreparedHolding objects. Raises DataGapError (exact reason) if any
    holding has no real price on/near its purchase date. Returns (prepared, warnings)."""
    provider = provider or get_market_provider()
    warnings: list[dict] = []
    prepared: list[PreparedHolding] = []
    base = portfolio.base_currency
    total_value = initial_value if initial_value is not None else float(portfolio.initial_value)

    for position, holding in enumerate(portfolio.holdings):
        security = holding.security
        buy_date = start if (weights is not None or holding.purchase_date is None) else holding.purchase_date
        ensure_history(db, security, buy_date, provider)
        series = load_series(db, security)
        if series.empty:
            raise DataGapError(f"No price history is available for {security.symbol}.")
        execution = first_trading_day_on_or_after(series, buy_date, security.symbol)

        fx_exec = 1.0
        close_b, adj_b = series["close"], series["adj_close"]
        if security.currency != base:
            fx = fx_series(db, security.currency, base, buy_date, provider).reindex(series.index.union(series.index)).ffill()
            fx = fx.reindex(series.index).ffill()
            if fx.isna().any():
                raise DataGapError(f"No {security.currency}/{base} exchange rate is available for every date of {security.symbol}'s history.")
            close_b, adj_b = series["close"] * fx, series["adj_close"] * fx
            fx_exec = float(fx.loc[execution])

        actions = load_actions(db, security)
        splits_after = [(d, float(v)) for d, kind, v in actions if kind == "split" and d > execution.date()]
        dividends_after = [(d, float(v)) for d, kind, v in actions if kind == "dividend" and d > execution.date()]
        split_factor = float(np.prod([r for _d, r in splits_after])) if splits_after else 1.0
        close_exec_local = float(series["close"].loc[execution])

        if weights is not None:
            amount = weights[position] * total_value
        elif holding.input_mode == "amount":
            amount = float(holding.input_value)
        elif holding.input_mode == "percent":
            amount = float(holding.input_value) / 100.0 * total_value
        else:  # quantity, in shares as traded at the time
            market_price_as_traded = close_exec_local * split_factor
            price_local = float(holding.purchase_price) if holding.purchase_price else market_price_as_traded
            if holding.purchase_price and abs(price_local / market_price_as_traded - 1) > PRICE_DEVIATION_WARNING:
                warnings.append({"symbol": security.symbol, "message": f"The purchase price you entered ({price_local:,.2f}) differs from the market close on {execution.date()} ({market_price_as_traded:,.2f}) by more than {PRICE_DEVIATION_WARNING:.0%}. Your entered price is used as given."})
            amount = float(holding.input_value) * price_local * fx_exec

        prepared.append(
            PreparedHolding(
                symbol=security.symbol, name=security.name, sector=security.sector, industry=security.industry, market=security.market,
                currency=security.currency, amount=amount, execution_date=execution, close_b=close_b, adj_b=adj_b,
                close_local_exec=close_exec_local, close_local_last=float(series["close"].iloc[-1]), fx_exec=fx_exec,
                splits_after=splits_after, dividends_after=dividends_after, volume=series["volume"].astype(float) if series["volume"].notna().any() else None,
            )
        )

    latest = max(h.adj_b.index.max() for h in prepared)
    for h in prepared:
        if (latest - h.adj_b.index.max()).days > 7:
            h.stale = True
            warnings.append({"symbol": h.symbol, "message": f"Latest price for {h.symbol} is {h.adj_b.index.max().date()}, more than a week before the portfolio's latest data - the holding may be delisted or the data stale."})
    return prepared, warnings


def _normalized_benchmark(db: Session, symbol: str, start: pd.Timestamp, invested: float, provider: MarketDataProvider | None) -> tuple[pd.Series | None, str | None]:
    try:
        security = resolve_security(db, symbol, provider)
        ensure_history(db, security, start.date(), provider)
        frame = load_series(db, security)
        if frame.empty:
            return None, f"No history available for benchmark {symbol}."
        window = frame.loc[frame.index >= start]
        if window.empty:
            return None, f"Benchmark {symbol} has no data on or after {start.date()}."
        return window["close"] / window["close"].iloc[0] * invested, None
    except DataGapError as exc:
        return None, str(exc)


def _downsample(frame: pd.DataFrame, limit: int = MAX_CHART_POINTS) -> tuple[pd.DataFrame, str]:
    if len(frame) <= limit:
        return frame, "daily"
    stride = math.ceil(len(frame) / limit)
    sampled = frame.iloc[::stride]
    if sampled.index[-1] != frame.index[-1]:
        sampled = pd.concat([sampled, frame.iloc[[-1]]])
    return sampled, f"every {stride} trading days"


def analyze(
    db: Session, portfolio: Portfolio, *, risk_free: float = 0.0, start_override: dt.date | None = None,
    provider: MarketDataProvider | None = None, include_series: bool = True,
) -> dict:
    provider = provider or get_market_provider()
    gaps: list[dict] = []
    start = start_override or portfolio.start_date
    weights = _original_weights(db, portfolio, provider) if start_override and start_override != portfolio.start_date else None

    prepared, warnings = resolve_holdings(db, portfolio, start, provider=provider, weights=weights)
    rebalances: list[Rebalance] = []
    if weights is None:
        for event in db.query(PortfolioEvent).filter(PortfolioEvent.portfolio_id == portfolio.id, PortfolioEvent.kind == "rebalance").order_by(PortfolioEvent.event_date):
            w = {k: v / 100.0 for k, v in (event.detail.get("weights") or {}).items()}
            if w:
                rebalances.append(Rebalance(event.event_date, w))
    frames: PortfolioFrames = build_frames(prepared, rebalances)

    values = frames.values["portfolio"]
    current, invested = float(values.iloc[-1]), frames.invested
    start_date, end_date = frames.start.date(), frames.end.date()
    returns = frames.returns
    days_held = (end_date - start_date).days

    # --- benchmark -------------------------------------------------------------------------------------------
    bench_symbol = default_benchmark(portfolio)
    bench_series, bench_gap = _normalized_benchmark(db, bench_symbol, frames.start, invested, provider)
    benchmark: dict = {"symbol": bench_symbol, "label": BENCHMARKS.get(bench_symbol, (bench_symbol, ""))[0], "available": bench_series is not None}
    bench_returns = None
    if bench_series is not None:
        aligned = bench_series.reindex(values.index).ffill()
        bench_returns = aligned.pct_change().dropna()
        bench_total = float(aligned.iloc[-1] / aligned.iloc[0] - 1) if not aligned.empty else None
        bench_cagr = risk.annualized_return(invested, float(aligned.iloc[-1]), start_date, end_date)
        port_cagr = risk.annualized_return(invested, current, start_date, end_date)
        port_total = current / invested - 1
        excess = (port_cagr.value - bench_cagr.value) if (port_cagr.value is not None and bench_cagr.value is not None) else None
        benchmark.update({
            "price_return": f(bench_total), "total_return": f(bench_total), "annualized_return": bench_cagr.as_dict(), "excess_total_return": f(port_total - bench_total) if bench_total is not None else None,
            # Like-for-like: the benchmark series is a PRICE index, so it is compared with the portfolio's PRICE return (no dividends).
            "price_label": f"{BENCHMARKS.get(bench_symbol, (bench_symbol, ''))[0]} Price Return",
            "portfolio_price_return": f(float(frames.values["portfolio_price"].iloc[-1]) / invested - 1),
            "excess_price_return": f((float(frames.values["portfolio_price"].iloc[-1]) / invested - 1) - bench_total) if bench_total is not None else None,
            "excess_annualized": f(excess), "excess_basis": "annualized" if excess is not None else "total",
            "currency_note": "The benchmark is a price index in its own currency: it excludes dividends and any FX effect.",
            **risk.beta_alpha(returns, bench_returns, risk_free),
        })
    else:
        gaps.append({"area": "benchmark", "reason": bench_gap or "benchmark unavailable"})
        benchmark["reason"] = bench_gap

    # --- risk / return metrics -----------------------------------------------------------------------------
    total_ret = risk.total_return(invested, current)
    cagr = risk.annualized_return(invested, current, start_date, end_date)
    price_value = float(frames.values["portfolio_price"].iloc[-1])
    vol = risk.volatility(returns)
    mdd = risk.max_drawdown(values)
    sharpe = risk.sharpe(returns, risk_free)
    sortino = risk.sortino(returns, risk_free)
    dd_dev = risk.downside_deviation(returns, risk_free)
    var = risk.var_cvar(returns, current)
    monthly = risk.monthly_returns(values, frames.flows)
    daily = risk.daily_stats(returns)
    for name, metric in (("volatility", vol), ("annualized_return", cagr), ("sharpe", sharpe), ("sortino", sortino), ("downside_deviation", dd_dev)):
        if metric.value is None:
            gaps.append({"area": name, "reason": metric.reason})
    if var["var_pct"]["value"] is None:
        gaps.append({"area": "var", "reason": var["var_pct"]["reason"]})

    # --- construction / exposure ------------------------------------------------------------------------------
    weights_now = {h.symbol: h.weight_current for h in frames.holdings}
    labels_sector = {h.symbol: h.sector for h in frames.holdings}
    conc = risk.concentration(weights_now)
    sector = risk.group_exposure(weights_now, labels_sector)
    geo = risk.group_exposure(weights_now, {h.symbol: {"US": "United States", "IN": "India"}.get(h.market, "Other") for h in frames.holdings})
    ccy = risk.group_exposure(weights_now, {h.symbol: h.currency for h in frames.holdings})
    classified = sum(e["weight"] for e in sector if e["name"] != "Unclassified")
    if classified < 0.999:
        gaps.append({"area": "sector_exposure", "reason": f"{(1 - classified):.0%} of the portfolio has no sector classification from the data provider."})
    corr = risk.correlation_matrix(frames.holding_returns[[h.symbol for h in frames.holdings]])
    avg_corr = risk.average_pairwise_correlation(corr)
    if avg_corr.value is None:
        gaps.append({"area": "correlation", "reason": avg_corr.reason})
    liq = risk.liquidity({h.symbol: h.current_value for h in frames.holdings}, {p.symbol: p.volume for p in prepared}, {p.symbol: p.close_b for p in prepared})
    if liq["missing"]:
        gaps.append({"area": "liquidity", "reason": f"No trading-volume data for: {', '.join(liq['missing'])}."})
    worst_days = max((r["days_to_liquidate"] for r in liq["positions"]), default=None) if not liq["missing"] else None
    sector_hhi = risk.herfindahl([e for e in sector if e["name"] != "Unclassified"]) if classified > 0 else float("nan")
    bench_excess = benchmark.get("excess_annualized") if benchmark.get("excess_annualized") is not None else benchmark.get("excess_total_return")

    card = scorecard.build_scorecard({
        "effective_holdings": conc["effective_holdings"]["value"], "top_holding_pct": conc["top_holding_pct"]["value"], "hhi": conc["hhi"]["value"],
        "avg_correlation": avg_corr.value, "sector_effective": (1 / sector_hhi) if math.isfinite(sector_hhi) and sector_hhi > 0 else None,
        "sector_known_weight": classified, "volatility": vol.value, "max_drawdown": mdd["value"], "sortino": sortino.value,
        "benchmark_excess": bench_excess, "max_days_to_liquidate": worst_days,
    })

    # --- institutional risk analytics (CFA-style) ----------------------------------------------------------------------
    px = frames.values["portfolio_price"]
    price_returns = ((px - frames.flows.reindex(px.index).fillna(0.0)) / px.shift(1) - 1).iloc[1:].replace([np.inf, -np.inf], np.nan).dropna()
    advanced = risk_advanced.advanced_risk(frames.holding_returns[[h.symbol for h in frames.holdings]], weights_now, returns, bench_returns, price_returns)

    # --- series for charts ------------------------------------------------------------------------------------
    series_payload = None
    if include_series:
        # Money not yet invested (later purchase dates) is held as cash, so the lines start at the full amount and do not jump on each buy.
        cash = invested - frames.flows.reindex(values.index).fillna(0.0).cumsum()
        chart = pd.DataFrame({"portfolio": values + cash, "price": frames.values["portfolio_price"] + cash})
        if bench_series is not None:
            chart["benchmark"] = bench_series.reindex(values.index).ffill()
        chart["drawdown"] = risk.drawdown_series(values)
        for h in frames.holdings:
            chart[h.symbol] = frames.values[h.symbol]
        sampled, resolution = _downsample(chart)
        series_payload = {
            "dates": [d.date().isoformat() for d in sampled.index], "resolution": resolution,
            "portfolio": [f(v) for v in sampled["portfolio"]], "price_basis": [f(v) for v in sampled["price"]],
            "benchmark": [f(v) for v in sampled["benchmark"]] if "benchmark" in sampled else None,
            "drawdown": [f(v) for v in sampled["drawdown"]], "holdings": {h.symbol: [f(v) for v in sampled[h.symbol]] for h in frames.holdings},
        }
        roll = risk.rolling_volatility(returns, 63)
        series_payload["rolling_volatility"] = {"dates": [d.date().isoformat() for d in roll.index[::max(1, len(roll) // MAX_CHART_POINTS)]],
                                                "values": [f(v) for v in roll.iloc[::max(1, len(roll) // MAX_CHART_POINTS)]]}

    last_two = values.iloc[-2:] if len(values) >= 2 else values
    daily_change = None
    if len(last_two) == 2 and frames.flows.iloc[-1] == 0:
        daily_change = {"amount": f(last_two.iloc[-1] - last_two.iloc[-2]), "pct": f(last_two.iloc[-1] / last_two.iloc[-2] - 1), "date": end_date.isoformat()}

    result = {
        "portfolio": {"id": portfolio.id, "name": portfolio.name, "market": portfolio.market, "base_currency": portfolio.base_currency, "mode": portfolio.mode,
                      "start_date": portfolio.start_date.isoformat(), "initial_value": f(portfolio.initial_value), "benchmark_symbol": bench_symbol,
                      "created_at": portfolio.created_at.isoformat() if portfolio.created_at else None, "label": "MOCK PORTFOLIO — no real money" if portfolio.mode == "mock" else None},
        "as_of": end_date.isoformat(), "execution_start": start_date.isoformat(), "start_override": start_override.isoformat() if start_override else None,
        "summary": {
            "invested": f(invested), "current_value": f(current), "absolute_gain": f(current - invested), "total_return": total_ret.as_dict(),
            "price_only_return": f(price_value / invested - 1) if invested else None, "annualized_return": cagr.as_dict(), "days_held": days_held,
            "daily_change": daily_change, "risk_free_rate": risk_free,
        },
        "holdings": [
            {**{k: (v.isoformat() if isinstance(v, dt.date) else f(v) if isinstance(v, float) else v) for k, v in vars(h).items()}} for h in frames.holdings
        ],
        "metrics": {
            "returns": {"total": total_ret.as_dict(), "annualized": cagr.as_dict(), "daily": daily, "monthly": monthly.to_dict("records"),
                        "monthly_stats": {"best": f(monthly["return"].max()) if not monthly.empty else None, "worst": f(monthly["return"].min()) if not monthly.empty else None}},
            "risk": {"volatility": vol.as_dict(), "sharpe": sharpe.as_dict(), "sortino": sortino.as_dict(), "downside_deviation": dd_dev.as_dict(),
                     "max_drawdown": mdd, "var": var, "beta": benchmark.get("beta"), "alpha_annual": benchmark.get("alpha_annual")},
            "benchmark": benchmark,
        },
        "construction": {
            "holdings_count": len(frames.holdings), "concentration": conc, "sector_exposure": sector, "geographic_exposure": geo, "currency_exposure": ccy,
            "correlation": None if corr is None else {"symbols": list(corr.columns), "matrix": [[f(v) for v in row] for row in corr.to_numpy()]},
            "average_correlation": avg_corr.as_dict(), "liquidity": liq,
            "sector_hhi": f(sector_hhi),
        },
        "scorecard": card, "drawdown_episodes": risk.drawdown_episodes(values), "series": series_payload,
        "advanced": advanced, "data_gaps": gaps, "warnings": warnings, "methodology": METHODOLOGY,
    }
    result["_internal"] = {"returns": returns, "values": values, "holding_returns": frames.holding_returns, "weights": weights_now, "flows": frames.flows, "price_returns": price_returns, "bench_returns": bench_returns}
    return result


def strip_internal(analysis: dict) -> dict:
    return {k: v for k, v in analysis.items() if k != "_internal"}
