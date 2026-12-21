"""Company-event study: how has this stock actually reacted around earnings announcements?

Event dates are real SEC Form 8-K "Item 2.02 - Results of Operations" filings (with acceptance timestamps, so the first
tradable reaction day is known); price reactions come from cached market data. EPS surprise percentages (Finnhub) are
attached where available - free sources only provide the most recent quarters, so conditional statistics ("when revenue
beat by 15%") are produced only when the sample is statistically defensible, otherwise the unconditional distribution is
shown and the limitation is stated. No future stock-price response is ever invented."""

from __future__ import annotations

import datetime as dt
import time as _time
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import httpx

from app.portfolio.market_data import _ssl_context
import numpy as np
import pandas as pd

from app.core.config import get_settings

ET = ZoneInfo("America/New_York")
MIN_CONDITIONAL_N = 8
MIN_DISTRIBUTION_N = 6
_TTL = 6 * 3600


@dataclass
class EarningsEvent:
    date: dt.date
    accepted_utc: dt.datetime | None = None


class EarningsSource:
    def events(self, symbol: str) -> list[EarningsEvent]:
        raise NotImplementedError

    def surprises(self, symbol: str) -> list[dict]:
        """[{period: 'YYYY-MM-DD', surprise_pct: float, actual, estimate}] - may be short."""
        raise NotImplementedError


class MockEarningsSource(EarningsSource):
    def __init__(self):
        self.event_map: dict[str, list[EarningsEvent]] = {}
        self.surprise_map: dict[str, list[dict]] = {}

    def events(self, symbol):
        return list(self.event_map.get(symbol, []))

    def surprises(self, symbol):
        return list(self.surprise_map.get(symbol, []))


class SecEarningsSource(EarningsSource):
    SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, object]] = {}

    def _headers(self) -> dict:
        ua = get_settings().sec_user_agent
        return {"User-Agent": ua or "PortfolioAI research (set SEC_USER_AGENT with a contact email)", "Accept-Encoding": "gzip, deflate"}

    def _get(self, url: str, **kw):
        hit = self._cache.get(url)
        if hit and _time.time() - hit[0] < _TTL and not kw:
            return hit[1]
        resp = httpx.get(url, headers=self._headers(), timeout=30, follow_redirects=True, verify=_ssl_context(), **kw)
        resp.raise_for_status()
        data = resp.json()
        if not kw:
            self._cache[url] = (_time.time(), data)
        return data

    def events(self, symbol: str) -> list[EarningsEvent]:
        sym = symbol.upper()
        if sym.endswith((".NS", ".BO")):
            # Time of day is not reliable for these, so timing stays unknown (a two-day reaction window).
            return sorted({r["announced"]: EarningsEvent(dt.date.fromisoformat(r["announced"])) for r in self._yahoo_earnings(sym)}.values(), key=lambda e: e.date)
        tickers = self._get(self.SEC_TICKERS)
        candidates = {sym, sym.replace("-", "."), sym.replace(".", "-")}
        cik = next((v["cik_str"] for v in tickers.values() if v["ticker"].upper() in candidates), None)
        if cik is None:
            return []
        sub = self._get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
        blocks = [sub["filings"]["recent"]]
        for extra in sub["filings"].get("files", [])[:4]:
            try:
                blocks.append(self._get(f"https://data.sec.gov/submissions/{extra['name']}"))
            except Exception:  # noqa: BLE001 - older history is a bonus; the recent block is enough to proceed
                continue
        out: list[EarningsEvent] = []
        for block in blocks:
            for i, form in enumerate(block.get("form", [])):
                if form == "8-K" and "2.02" in (block["items"][i] or ""):
                    accepted = block.get("acceptanceDateTime", [None] * (i + 1))[i]
                    acc = dt.datetime.fromisoformat(accepted.replace("Z", "+00:00")) if accepted else None
                    out.append(EarningsEvent(dt.date.fromisoformat(block["filingDate"][i]), acc))
        return sorted({e.date: e for e in out}.values(), key=lambda e: e.date)

    def _yahoo_earnings(self, symbol: str) -> list[dict]:
        """Past results dates and EPS surprises for Indian listings, from Yahoo via yfinance."""
        hit = self._cache.get(f"yf:{symbol}")
        if hit and _time.time() - hit[0] < _TTL:
            return hit[1]
        import yfinance as yf

        table = yf.Ticker(symbol).get_earnings_dates(limit=24)
        rows = []
        if table is not None:
            for when, row in table.iterrows():
                if pd.isna(row.get("Reported EPS")):
                    continue  # not released yet
                day = when.tz_convert("Asia/Kolkata").date().isoformat()
                surprise = row.get("Surprise(%)")
                rows.append({"announced": day, "period": day, "surprise_pct": None if pd.isna(surprise) else float(surprise)})
        self._cache[f"yf:{symbol}"] = (_time.time(), rows)
        return rows

    def surprises(self, symbol: str) -> list[dict]:
        if symbol.upper().endswith((".NS", ".BO")):
            return self._yahoo_earnings(symbol.upper())
        s = get_settings()
        if not s.finnhub_api_key or "." in symbol:
            return []
        resp = httpx.get(f"{s.finnhub_base_url}/stock/earnings", params={"symbol": symbol, "token": s.finnhub_api_key}, timeout=20, verify=_ssl_context())
        resp.raise_for_status()
        return [{"period": r["period"], "surprise_pct": r.get("surprisePercent"), "actual": r.get("actual"), "estimate": r.get("estimate")} for r in resp.json() or [] if r.get("period")]


_source: EarningsSource | None = None


def get_earnings_source() -> EarningsSource:
    global _source
    if _source is None:
        _source = SecEarningsSource()
    return _source


def set_earnings_source(source: EarningsSource | None) -> None:
    global _source
    _source = source


# ───────────────────────────── event study ─────────────────────────────


def classify_timing(accepted_utc: dt.datetime | None, filing_date: dt.date) -> tuple[str, dt.date]:
    """('before_open' | 'intraday' | 'after_close' | 'unknown', announcement date in US Eastern time)."""
    if accepted_utc is None:
        return "unknown", filing_date
    et = accepted_utc.astimezone(ET)
    t = et.time()
    if t < dt.time(9, 30):
        return "before_open", et.date()
    if t >= dt.time(16, 0):
        return "after_close", et.date()
    return "intraday", et.date()


def reaction(frame: pd.DataFrame, announced: dt.date, timing: str) -> dict | None:
    """First-tradable-day price reaction: close(day0)/close(previous close) - 1. After-close and unknown timing use the NEXT
    session as day 0 only when after_close is known; unknown timing uses a 2-day window (previous close -> close of next session)."""
    idx = frame.index
    ts = pd.Timestamp(announced)
    on_or_after = idx[idx >= ts]
    if on_or_after.empty:
        return None
    if timing == "after_close":
        later = idx[idx > ts]
        if later.empty:
            return None
        day0 = later[0]
    else:
        day0 = on_or_after[0]
    pos = idx.get_loc(day0)
    if pos == 0 or (day0 - idx[pos - 1]).days > 6:
        return None
    prev = idx[pos - 1]
    end = idx[min(pos + 1, len(idx) - 1)] if timing == "unknown" else day0
    value = float(frame["close"].loc[end] / frame["close"].loc[prev] - 1)
    return {"reaction": value, "reaction_date": day0.date().isoformat(), "prev_close_date": prev.date().isoformat(), "end_date": end.date().isoformat()}


def distribution(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    a = np.array(values, dtype=float)
    q = lambda p: float(np.percentile(a, p))  # noqa: E731
    return {"n": int(a.size), "median": float(np.median(a)), "mean": float(a.mean()), "p10": q(10), "p25": q(25), "p75": q(75), "p90": q(90),
            "positive_share": float((a > 0).mean()), "worst": float(a.min()), "best": float(a.max())}


def study(symbol: str, frame: pd.DataFrame, market_frame: pd.DataFrame | None, source: EarningsSource, direction: str = "unspecified") -> dict:
    """Earnings-reaction history for one stock. Returns the evidence plus an explicit statement of what it can and cannot support."""
    base = {"symbol": symbol, "events": [], "distribution": {"n": 0}, "market_adjusted_distribution": {"n": 0}, "conditioning": {"available": False}, "notes": [], "available": False}
    try:
        events = source.events(symbol)
    except Exception as exc:  # noqa: BLE001
        base["reason"] = f"Earnings-event data could not be retrieved ({type(exc).__name__})."
        return base
    if not events:
        base["reason"] = f"No earnings-release dates were found for {symbol}."
        return base
    try:
        surprises = source.surprises(symbol)
    except Exception:  # noqa: BLE001
        surprises = []

    rows = []
    for ev in events:
        timing, announced = classify_timing(ev.accepted_utc, ev.date)
        r = reaction(frame, announced, timing)
        if r is None:
            continue
        adj = None
        if market_frame is not None:
            m = reaction(market_frame, announced, timing)
            adj = r["reaction"] - m["reaction"] if m else None
        match = None
        for sp in surprises:  # earnings are released 2-12 weeks after quarter end
            gap = (announced - dt.date.fromisoformat(sp["period"])).days
            if (sp.get("announced") == announced.isoformat() or ("announced" not in sp and 14 <= gap <= 100)) and sp.get("surprise_pct") is not None and (match is None or gap < match[0]):
                match = (gap, sp)
        rows.append({"announced": announced.isoformat(), "timing": timing, **r, "market_adjusted": adj, "eps_surprise_pct": match[1]["surprise_pct"] if match else None})
    if not rows:
        base["reason"] = "Earnings dates were found, but price history did not cover them."
        return base
    values = [r["reaction"] for r in rows]
    adjusted = [r["market_adjusted"] for r in rows if r["market_adjusted"] is not None]
    base.update(available=True, events=rows[-12:], distribution=distribution(values), market_adjusted_distribution=distribution(adjusted), first_event=rows[0]["announced"], last_event=rows[-1]["announced"])
    with_surprise = [r for r in rows if r["eps_surprise_pct"] is not None]
    subset = [r["reaction"] for r in with_surprise if (direction == "beat" and r["eps_surprise_pct"] > 0) or (direction == "miss" and r["eps_surprise_pct"] < 0)]
    if direction in ("beat", "miss") and len(subset) >= MIN_CONDITIONAL_N:
        base["conditioning"] = {"available": True, "direction": direction, "distribution": distribution(subset), "basis": "EPS surprise sign"}
    else:
        base["conditioning"] = {"available": False, "reason": (
            f"Only {len(with_surprise)} earnings events have an EPS-surprise figure from free sources (need at least {MIN_CONDITIONAL_N} per group to condition on a beat or miss), "
            "and revenue-surprise history is not available. The distribution below is therefore unconditional: all earnings reactions, whatever the surprise.")}
    if base["distribution"]["n"] < MIN_DISTRIBUTION_N:
        base["notes"].append(f"Only {base['distribution']['n']} earnings events are available; the distribution is indicative at best.")
    return base
