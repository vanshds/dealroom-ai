"""Historical scenario matcher: finds comparable historical periods and measures what ACTUALLY happened.

Two sources of analogues:
  * a small catalogue of well-known market events defined only by public-record peak/trough dates - the numbers for
    every event are always recomputed from cached market data, and each anchor is sanity-checked against the index;
  * data-derived analogues: drawdown episodes of the shocked index/sector, or the largest historical moves in the
    10-year yield / crude oil.

For each analogue the portfolio's holdings are measured over the window (observed prices where the holding existed,
a labelled sector-ETF proxy or beta-scaled estimate otherwise, or an explicit gap)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio import risk
from app.portfolio.factor_data import HISTORY_START, INDEX_LABEL, OIL_SYMBOL, RATE_SYMBOL, SECTOR_ETF, try_asset
from app.portfolio.market_data import MarketDataProvider
from app.portfolio.numeric import LOCK, ols, window_return

REFERENCE_INDEX = "^GSPC"
HISTORICAL_LABEL = "Historical analogue — not a forecast."


@dataclass(frozen=True)
class EventDef:
    key: str
    name: str
    start: dt.date   # reference-index peak
    end: dt.date     # reference-index trough
    description: str
    tags: tuple[str, ...]


CATALOG: dict[str, EventDef] = {e.key: e for e in [
    EventDef("covid", "COVID-19 market shock", dt.date(2020, 2, 19), dt.date(2020, 3, 23), "S&P 500 peak to pandemic trough", ("pandemic", "recession", "crash")),
    EventDef("gfc_2008", "2008 global financial crisis", dt.date(2007, 10, 9), dt.date(2009, 3, 9), "S&P 500 peak to financial-crisis trough", ("financial_crisis", "recession", "crash")),
    EventDef("dotcom", "Dot-com bust", dt.date(2000, 3, 24), dt.date(2002, 10, 9), "S&P 500 peak to dot-com trough", ("tech_bubble", "recession", "crash")),
    EventDef("rate_shock_2022", "2022 inflation and rate shock", dt.date(2022, 1, 3), dt.date(2022, 10, 12), "S&P 500 peak to 2022 trough during rapid rate hikes", ("rates", "inflation", "crash")),
    EventDef("selloff_2018", "Q4 2018 sell-off", dt.date(2018, 9, 20), dt.date(2018, 12, 24), "S&P 500 peak to Christmas Eve 2018 trough", ("rates", "crash")),
    EventDef("euro_2011", "2011 euro-debt / US downgrade sell-off", dt.date(2011, 4, 29), dt.date(2011, 10, 3), "S&P 500 peak to October 2011 trough", ("crash",)),
    EventDef("china_2015", "August 2015 China devaluation sell-off", dt.date(2015, 7, 17), dt.date(2015, 8, 25), "S&P 500 peak to August 2015 trough", ("crash",)),
]}
GENERIC_CRASH_KEYS = ["gfc_2008", "dotcom", "covid", "rate_shock_2022"]
ANCHOR_MIN_DECLINE = -0.08  # an event window must show at least this decline in the reference index, or it is flagged


class FrameCache:
    """Per-run cache of price frames so each symbol is read once."""

    def __init__(self, db: Session, provider: MarketDataProvider | None, base_ccy: str):
        self.db, self.provider, self.base_ccy = db, provider, base_ccy
        self._frames: dict[tuple[str, bool], tuple[pd.DataFrame | None, str | None]] = {}
        self.fx_notes: set[str] = set()

    def get(self, symbol: str, in_base: bool = False) -> tuple[pd.DataFrame | None, str | None]:
        key = (symbol, in_base)
        if key not in self._frames:
            _sec, frame, reason = try_asset(self.db, symbol, HISTORY_START, self.provider, self.base_ccy if in_base else None)
            if frame is None and in_base:  # FX history may not reach back that far: fall back to local currency, say so
                _sec, frame, reason2 = try_asset(self.db, symbol, HISTORY_START, self.provider, None)
                if frame is not None:
                    self.fx_notes.add(f"{symbol}: {self.base_ccy} exchange-rate history is unavailable for part of the period, so returns are in the security's own currency.")
                reason = reason if frame is None else None
            self._frames[key] = (frame, reason)
        return self._frames[key]

    def returns(self, symbol: str, in_base: bool = False, last: int | None = None) -> pd.Series | None:
        frame, _ = self.get(symbol, in_base)
        if frame is None:
            return None
        r = frame["adj_close"].pct_change().dropna()
        return r.iloc[-last:] if last else r


def reference_for(state_market: str) -> str:
    return "^NSEI" if state_market == "IN" else REFERENCE_INDEX


# ───────────────────────────── data-derived analogues ─────────────────────────────


def drawdown_analogues(series: pd.Series, depth: float, label: str, limit: int = 4) -> list[dict]:
    """Historical peak-to-trough declines of `series` closest in size to `depth` (>=0.5x the shock)."""
    with LOCK:
        episodes = risk.drawdown_episodes(series.dropna(), min_depth=max(0.03, 0.5 * abs(depth)), limit=40)
    episodes.sort(key=lambda e: abs(abs(e["depth"]) - abs(depth)))
    out = []
    for e in episodes[:limit]:
        out.append({"key": f"{label}_{e['peak_date']}", "name": f"{label} decline of {abs(e['depth']):.0%}", "start": dt.date.fromisoformat(e["peak_date"]), "end": dt.date.fromisoformat(e["trough_date"]),
                    "description": f"{label} peak-to-trough decline of {abs(e['depth']):.1%} (observed)", "source": "data-derived"})
    out.sort(key=lambda e: e["start"])
    return out


def rally_analogues(series: pd.Series, gain: float, label: str, horizon: int = 126, limit: int = 4) -> list[dict]:
    return factor_windows(series, horizon, gain, "up", label, pct=True, limit=limit)


def factor_windows(series: pd.Series, horizon: int, threshold: float, direction: str, label: str, *, pct: bool, limit: int = 4, min_ratio: float = 0.5) -> list[dict]:
    """Non-overlapping `horizon`-day windows with the largest moves in `direction` that reach at least min_ratio x threshold.
    pct=True -> relative change (oil, indices); pct=False -> level change in the series' own units (yield, percentage points)."""
    s = series.dropna()
    if len(s) <= horizon + 5:
        return []
    change = (s / s.shift(horizon) - 1.0) if pct else (s - s.shift(horizon))
    change = change.dropna()
    sign = 1.0 if direction == "up" else -1.0
    need = abs(threshold) * min_ratio
    ranked = change.mul(sign).sort_values(ascending=False)
    chosen: list[tuple[pd.Timestamp, float]] = []
    for end_ts, mv in ranked.items():
        if mv < need:
            break
        if any(abs((end_ts - c).days) < horizon * 1.4 for c, _ in chosen):
            continue
        chosen.append((end_ts, float(mv * sign)))
        if len(chosen) >= limit:
            break
    out = []
    for end_ts, mv in sorted(chosen):
        start_ts = s.index[s.index.get_loc(end_ts) - horizon]
        unit = f"{mv:+.1%}" if pct else f"{mv:+.2f} pp"
        out.append({"key": f"{label}_{end_ts.date()}", "name": f"{label} {unit} over {horizon} trading days", "start": start_ts.date(), "end": end_ts.date(),
                    "description": f"{label} moved {unit} between {start_ts.date()} and {end_ts.date()} (observed)", "source": "data-derived"})
    return out


# ───────────────────────────── per-analogue measurement ─────────────────────────────


def beta_vs(cache: FrameCache, holding_symbol: str, factor_symbol: str, window: int = 1260, in_base: bool = True) -> dict:
    hr = cache.returns(holding_symbol, in_base=in_base, last=window)
    fr = cache.returns(factor_symbol, in_base=False, last=None)
    if hr is None or fr is None:
        return {"beta": None, "r2": None, "n": 0, "reason": "price history unavailable"}
    return ols(hr, fr)


def compute_analogue(cache: FrameCache, state, ev: dict) -> dict:
    """What happened to the indices, sectors and THIS portfolio's holdings between ev['start'] and ev['end']."""
    start, end = ev["start"], ev["end"]
    ref_symbol = REFERENCE_INDEX
    ref_frame, ref_reason = cache.get(ref_symbol)
    ref_ret, ref_why = (window_return(ref_frame["adj_close"], start, end) if ref_frame is not None else (None, ref_reason))

    indices = []
    symbols = [REFERENCE_INDEX, "^IXIC"] + (["^NSEI"] if state.market in ("IN", "MIXED") or any(h.market == "IN" for h in state.holdings) else [])
    for sym in symbols:
        frame, why = cache.get(sym)
        value, reason = window_return(frame["adj_close"], start, end) if frame is not None else (None, why)
        indices.append({"symbol": sym, "label": INDEX_LABEL.get(sym, sym), "return": value, "reason": reason, "basis": "OBSERVED"})

    sectors = []
    for sector, etf in SECTOR_ETF.items():
        frame, why = cache.get(etf)
        value, reason = window_return(frame["adj_close"], start, end) if frame is not None else (None, why)
        sectors.append({"sector": sector, "etf": etf, "return": value, "reason": reason, "basis": "OBSERVED"})
    sector_ret = {s["sector"]: s["return"] for s in sectors}

    rows = []
    for h in state.holdings:
        frame, why = cache.get(h.symbol, in_base=True)
        r, reason = (window_return(frame["adj_close"], start, end) if frame is not None else (None, why))
        row = {"symbol": h.symbol, "name": h.name, "sector": h.sector, "weight": h.weight, "return": None, "basis": "UNAVAILABLE", "note": None}
        if r is not None:
            row.update({"return": r, "basis": "OBSERVED", "note": "actual price return (dividends reinvested) over the window"})
        else:
            proxy = sector_ret.get(h.sector) if h.sector and h.market != "IN" else None
            ref = reference_for(h.market)
            ref_f, _ = cache.get(ref)
            ref_window, _ = window_return(ref_f["adj_close"], start, end) if ref_f is not None else (None, None)
            if proxy is not None:
                row.update({"return": proxy, "basis": "PROXY", "note": f"{h.symbol} had no data for this window ({reason}); the {h.sector} sector ETF ({SECTOR_ETF[h.sector]}) return is shown as a proxy"})
            else:
                b = beta_vs(cache, h.symbol, ref)
                if b["beta"] is not None and ref_window is not None:
                    row.update({"return": b["beta"] * ref_window, "basis": "MODELLED", "beta": b["beta"], "r2": b["r2"],
                                "note": f"{h.symbol} had no data for this window ({reason}); estimated as its recent beta ({b['beta']:.2f}) x the {INDEX_LABEL.get(ref, ref)} return"})
                else:
                    row["note"] = f"{h.symbol}: {reason}. No sector proxy or beta estimate was possible ({b['reason']})."
        rows.append(row)

    by_basis = {k: sum(r["weight"] for r in rows if r["basis"] == k) for k in ("OBSERVED", "PROXY", "MODELLED", "UNAVAILABLE")}
    covered = 1.0 - by_basis["UNAVAILABLE"]
    contrib = [{"symbol": r["symbol"], "contribution": r["weight"] * r["return"], "return": r["return"], "basis": r["basis"]} for r in rows if r["return"] is not None]
    port_sum = sum(c["contribution"] for c in contrib)
    portfolio_return = port_sum / covered if covered > 0 else None
    contrib.sort(key=lambda c: c["contribution"])
    data_derived = ev.get("source") == "data-derived"  # defined by the data itself (a sector/factor move), so the S&P anchor test does not apply
    check_ok = True if data_derived else (ref_ret is not None and ref_ret <= ANCHOR_MIN_DECLINE)
    return {
        "key": ev["key"], "name": ev["name"], "start": start.isoformat(), "end": end.isoformat(), "description": ev.get("description"), "source": ev.get("source", "catalogue"),
        "label": HISTORICAL_LABEL, "reference": {"symbol": ref_symbol, "return": ref_ret, "reason": ref_why},
        "anchor_check": {"ok": bool(check_ok), "message": None if check_ok else f"The reference index moved {ref_ret:+.1%} over this window (expected a decline of at least {abs(ANCHOR_MIN_DECLINE):.0%}); treat this analogue with caution." if ref_ret is not None else f"Reference index data unavailable: {ref_why}"},
        "indices": indices, "sectors": sectors, "holdings": rows,
        "portfolio": {"return": portfolio_return, "covered_weight": covered, "weight_by_basis": by_basis,
                      "return_on_total_portfolio": port_sum if covered > 0 else None},
        "worst_contributors": contrib[:3], "best_contributors": list(reversed(contrib[-3:])),
        "fx_notes": sorted(cache.fx_notes),
    }


def catalogue_events(keys: list[str]) -> list[dict]:
    keys = [k for k in keys if k != "generic_crash"] or []
    out = []
    for key in keys:
        e = CATALOG.get(key)
        if e:
            out.append({"key": e.key, "name": e.name, "start": e.start, "end": e.end, "description": e.description, "source": "catalogue", "expect_decline": True})
    return out


def generic_crash_events() -> list[dict]:
    return catalogue_events(GENERIC_CRASH_KEYS)


def rate_windows(cache: FrameCache, change_pp: float, direction: str) -> tuple[list[dict], str | None]:
    frame, why = cache.get(RATE_SYMBOL)
    if frame is None:
        return [], why
    wins = factor_windows(frame["close"], 252, change_pp, direction, "10Y yield", pct=False)
    for w in wins:
        w["expect_decline"] = False
    return wins, None


def oil_windows(cache: FrameCache, change_pct: float, direction: str) -> tuple[list[dict], str | None]:
    frame, why = cache.get(OIL_SYMBOL)
    if frame is None:
        return [], why
    s = frame["close"][frame["close"] > 0]  # WTI briefly traded negative in April 2020; non-positive prints cannot form a % change
    wins = factor_windows(s, 126, change_pct, direction, "WTI crude", pct=True)
    for w in wins:
        w["expect_decline"] = False
    return wins, None


def index_shock_windows(cache: FrameCache, symbol: str, magnitude: float, label: str) -> tuple[list[dict], str | None]:
    frame, why = cache.get(symbol)
    if frame is None:
        return [], why
    if magnitude < 0:
        wins = drawdown_analogues(frame["close"], magnitude, label)
        for w in wins:
            w["expect_decline"] = True
    else:
        wins = rally_analogues(frame["close"], magnitude, label)
        for w in wins:
            w["expect_decline"] = False
    return wins, None
