"""Portfolio calculation engine (deterministic; no LLM anywhere).

Model: each holding is bought at the CLOSE of the first trading day on/after its purchase date (that date is
reported - never silently moved). Two value bases are computed side by side:

- price basis:        value_t = amount * close_t / close_exec           (split-adjusted price only)
- total-return basis: value_t = amount * adj_close_t / adj_close_exec    (dividends reinvested)

The total-return basis is the headline. Prices in a foreign currency are converted to the portfolio's base currency
with the daily FX series, so FX moves are part of the result (and reported as such). Rebalances re-weight the
portfolio to target weights at the close of their execution day with no fees or taxes.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
import pandas as pd


@dataclass
class PreparedHolding:
    """A holding whose prices are already in the portfolio base currency."""

    symbol: str
    name: str
    sector: str | None
    industry: str | None
    market: str
    currency: str  # the security's own currency
    amount: float  # base-currency amount invested at execution
    execution_date: pd.Timestamp
    close_b: pd.Series  # split-adjusted close in base currency, indexed by date
    adj_b: pd.Series  # split+dividend adjusted close in base currency
    close_local_exec: float  # split-adjusted close at execution, local currency
    close_local_last: float  # latest split-adjusted close, local currency
    fx_exec: float  # base-currency units per 1 local-currency unit on the execution date (1.0 when no conversion)
    splits_after: list[tuple[dt.date, float]] = field(default_factory=list)  # (date, new shares per old) after execution
    dividends_after: list[tuple[dt.date, float]] = field(default_factory=list)  # (date, amount per split-adj share, local)
    volume: pd.Series | None = None
    stale: bool = False


@dataclass
class Rebalance:
    date: dt.date
    weights: dict[str, float]  # symbol -> target weight (sums to ~1)


@dataclass
class HoldingResult:
    symbol: str
    name: str
    sector: str | None
    industry: str | None
    market: str
    currency: str
    execution_date: dt.date
    initial_amount: float
    net_invested: float
    current_value: float
    gain: float
    return_pct: float
    price_return_pct: float
    contribution_pct: float  # gain / total invested (sums to total return)
    weight_initial: float
    weight_current: float
    purchase_price_split_adjusted: float  # local currency
    purchase_price_as_traded: float  # local currency, the price at that time (before later splits)
    shares_split_adjusted: float
    shares_as_traded: float
    current_price: float  # local currency, split-adjusted
    splits_since: list[dict]
    dividends_since_total_local: float
    stale: bool


@dataclass
class PortfolioFrames:
    holdings: list[HoldingResult]
    values: pd.DataFrame  # columns: portfolio, portfolio_price, + one column per holding symbol (total-return basis)
    returns: pd.Series  # daily time-weighted total-return returns (flows removed)
    holding_returns: pd.DataFrame  # daily returns per holding (own price series, total-return basis)
    flows: pd.Series
    invested: float
    start: pd.Timestamp
    end: pd.Timestamp


def _split_factor_after(splits: list[tuple[dt.date, float]]) -> float:
    factor = 1.0
    for _d, ratio in splits:
        factor *= ratio
    return factor


def build_frames(prepared: list[PreparedHolding], rebalances: list[Rebalance] | None = None) -> PortfolioFrames:
    if not prepared:
        raise ValueError("a portfolio needs at least one holding")
    rebalances = sorted(rebalances or [], key=lambda r: r.date)

    first_exec = min(h.execution_date for h in prepared)
    last = max(h.adj_b.index.max() for h in prepared)
    index = sorted(set().union(*[set(h.adj_b.index) for h in prepared]))
    index = pd.DatetimeIndex([d for d in index if first_exec <= d <= last])

    adj = {h.symbol: h.adj_b.reindex(index).ffill() for h in prepared}
    close = {h.symbol: h.close_b.reindex(index).ffill() for h in prepared}
    exec_pos = {h.symbol: index.get_loc(h.execution_date) for h in prepared}

    # Units per holding on both bases; piecewise-constant between rebalances.
    units_tr = {h.symbol: h.amount / adj[h.symbol].loc[h.execution_date] for h in prepared}
    units_px = {h.symbol: h.amount / close[h.symbol].loc[h.execution_date] for h in prepared}
    inv_amounts = {h.symbol: [(h.execution_date, h.amount)] for h in prepared}  # (date, +invested) per holding

    boundaries: list[tuple[pd.Timestamp, Rebalance]] = []
    for rb in rebalances:
        pos = index.searchsorted(pd.Timestamp(rb.date))
        if pos < len(index):
            boundaries.append((index[pos], rb))

    n = len(index)
    values_tr = {h.symbol: np.zeros(n) for h in prepared}
    values_px = {h.symbol: np.zeros(n) for h in prepared}
    cut_points = [0] + [index.get_loc(b[0]) for b in boundaries] + [n]
    for seg, (lo, hi) in enumerate(zip(cut_points[:-1], cut_points[1:])):
        if seg > 0:  # rebalance at index[lo]
            rb = boundaries[seg - 1][1]
            owned = [h for h in prepared if exec_pos[h.symbol] <= lo]
            weights = {s: w for s, w in rb.weights.items() if any(h.symbol == s for h in owned)}
            total_w = sum(weights.values())
            if total_w > 0:
                v_tr = sum(units_tr[h.symbol] * adj[h.symbol].iloc[lo] for h in owned)
                v_px = sum(units_px[h.symbol] * close[h.symbol].iloc[lo] for h in owned)
                for h in owned:
                    w = weights.get(h.symbol, 0.0) / total_w
                    new_tr = w * v_tr / adj[h.symbol].iloc[lo]
                    old_value = units_tr[h.symbol] * adj[h.symbol].iloc[lo]
                    inv_amounts[h.symbol].append((index[lo], w * v_tr - old_value))  # net buy (+) / sell (-)
                    units_tr[h.symbol] = new_tr
                    units_px[h.symbol] = w * v_px / close[h.symbol].iloc[lo]
        for h in prepared:
            s = h.symbol
            start_pos = max(lo, exec_pos[s])
            if start_pos < hi:
                values_tr[s][start_pos:hi] = units_tr[s] * adj[s].iloc[start_pos:hi].to_numpy()
                values_px[s][start_pos:hi] = units_px[s] * close[s].iloc[start_pos:hi].to_numpy()

    holding_values = pd.DataFrame(values_tr, index=index)
    total = holding_values.sum(axis=1)
    total_px = pd.DataFrame(values_px, index=index).sum(axis=1)

    flows = pd.Series(0.0, index=index)
    for h in prepared:
        flows.loc[h.execution_date] += h.amount
    invested = float(flows.sum())

    previous = total.shift(1)
    returns = ((total - flows) / previous - 1).iloc[1:].replace([np.inf, -np.inf], np.nan).dropna()
    holding_returns = pd.DataFrame({h.symbol: adj[h.symbol].pct_change() for h in prepared}, index=index).iloc[1:]

    values = holding_values.copy()
    values.insert(0, "portfolio_price", total_px)
    values.insert(0, "portfolio", total)

    results: list[HoldingResult] = []
    current_total = float(total.iloc[-1])
    for h in prepared:
        s = h.symbol
        net_invested = float(sum(a for _d, a in inv_amounts[s]))
        current_value = float(holding_values[s].iloc[-1])
        gain = current_value - net_invested
        price_ret = float(values_px[s][-1] / h.amount - 1) if h.amount else float("nan")
        split_factor = _split_factor_after(h.splits_after)
        amount_local = h.amount / h.fx_exec
        shares_adj = amount_local / h.close_local_exec  # shares in today's (split-adjusted) terms
        results.append(
            HoldingResult(
                symbol=s, name=h.name, sector=h.sector, industry=h.industry, market=h.market, currency=h.currency,
                execution_date=h.execution_date.date(), initial_amount=h.amount, net_invested=net_invested,
                current_value=current_value, gain=gain, return_pct=gain / h.amount if h.amount else float("nan"),
                price_return_pct=price_ret, contribution_pct=gain / invested if invested else float("nan"),
                weight_initial=h.amount / invested if invested else float("nan"),
                weight_current=current_value / current_total if current_total else float("nan"),
                purchase_price_split_adjusted=h.close_local_exec, purchase_price_as_traded=h.close_local_exec * split_factor,
                shares_split_adjusted=shares_adj, shares_as_traded=shares_adj / split_factor,
                current_price=h.close_local_last,
                splits_since=[{"date": d.isoformat(), "ratio": r} for d, r in h.splits_after],
                dividends_since_total_local=float(sum(a for _d, a in h.dividends_after)) * shares_adj,
                stale=h.stale,
            )
        )
    return PortfolioFrames(results, values, returns, holding_returns, flows, invested, index[0], index[-1])


def to_decimal(value: float, places: int = 4) -> Decimal:
    return Decimal(str(round(value, places)))
