"""Algorithm Lab data access: universes, price panels, benchmark, sectors, fundamentals.

Index universes are CURRENT constituents (Wikipedia / NSE lists) - they are flagged with the survivorship-bias limitation. Point-in-time
membership is honoured only when the strategy supplies it (spec.universe.membership)."""

from __future__ import annotations

import datetime as dt
import re
from html.parser import HTMLParser

import httpx
import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio.algo_factors import build_fundamental_panels
from app.portfolio.algo_spec import StrategyError, StrategySpec
from app.portfolio.factor_data import try_asset
from app.portfolio.market_data import MarketDataProvider, get_market_provider
from app.portfolio.price_store import load_actions
from app.portfolio.research_data import get_research_source


class UniverseUnavailable(StrategyError):
    pass


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._t = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._t = []
        elif tag == "tr" and self._t is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._t is not None:
            self._t.append(self._row)
            self._row = None
        elif tag == "table" and self._t is not None:
            self.tables.append(self._t)
            self._t = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _wiki_table(url: str, column: str) -> list[list[str]]:
    r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0 PortfolioAI"}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    p = _Tables()
    p.feed(r.text)
    for t in p.tables:
        if t and column in t[0] and len(t) > 20:
            return t
    raise UniverseUnavailable(f"Could not find the constituents table ({column}) on the source page.")


def index_constituents(kind: str) -> list[str]:
    try:
        if kind == "sp500":
            t = _wiki_table("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", "Symbol")
            col = t[0].index("Symbol")
            return [row[col].replace(".", "-") for row in t[1:] if len(row) > col and row[col]]
        if kind == "nasdaq100":
            t = _wiki_table("https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies", "Ticker")
            col = t[0].index("Ticker")
            return [row[col] for row in t[1:] if len(row) > col and re.fullmatch(r"[A-Z.\-]{1,6}", row[col])]
        if kind == "nifty50":
            t = _wiki_table("https://en.wikipedia.org/wiki/NIFTY_50", "Symbol")
            col = t[0].index("Symbol")
            return [f"{row[col]}.NS" for row in t[1:] if len(row) > col and row[col]]
        if kind == "nifty500":
            for url in ("https://archives.nseindia.com/content/indices/ind_nifty500list.csv", "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"):
                try:
                    r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30, follow_redirects=True)
                    if r.status_code == 200 and "Symbol" in r.text.splitlines()[0]:
                        lines = r.text.splitlines()
                        col = [c.strip() for c in lines[0].split(",")].index("Symbol")
                        return [f"{ln.split(',')[col].strip()}.NS" for ln in lines[1:] if ln.strip()]
                except httpx.HTTPError:
                    continue
            raise UniverseUnavailable("The NIFTY 500 constituent list could not be downloaded from NSE. Supply a custom universe instead.")
    except UniverseUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UniverseUnavailable(f"The {kind} constituent list could not be retrieved ({type(exc).__name__}). Supply a custom universe instead.") from exc
    raise UniverseUnavailable(f"Unknown universe {kind}.")


def universe_symbols(spec: StrategySpec, fetcher=index_constituents) -> list[str]:
    u = spec.universe
    syms = list(dict.fromkeys(u.symbols)) if u.kind == "custom" else fetcher(u.kind)
    if u.membership:
        syms = list(dict.fromkeys(syms + list(u.membership)))
    if not syms:
        raise UniverseUnavailable("The universe is empty.")
    return syms[: u.limit] if u.limit else syms


def load_panel(db: Session, symbols: list[str], start: dt.date, provider: MarketDataProvider | None = None, base_ccy: str | None = None) -> tuple[pd.DataFrame, dict[str, str], dict[str, str | None], dict[str, str]]:
    """(adjusted-close panel, {skipped symbol: reason}, {symbol: sector}, {symbol: currency}). Symbols with no data are skipped and reported, never fabricated."""
    cols: dict[str, pd.Series] = {}
    skipped: dict[str, str] = {}
    sectors: dict[str, str | None] = {}
    ccys: dict[str, str] = {}
    for s in symbols:
        sec, frame, reason = try_asset(db, s, start - dt.timedelta(days=500), provider, base_ccy)
        if frame is None:
            skipped[s] = reason or "no data"
            continue
        cols[s] = frame["adj_close"].rename(s)
        sectors[s] = sec.sector
        ccys[s] = sec.currency
    if len(cols) < 2:
        raise StrategyError(f"Fewer than two securities have price data (skipped: {skipped}).")
    panel = pd.concat(cols.values(), axis=1).sort_index()
    return panel, skipped, sectors, ccys


def load_benchmark(db: Session, symbol: str | None, start: dt.date, provider: MarketDataProvider | None = None) -> tuple[pd.Series | None, str | None]:
    if not symbol:
        return None, None
    _s, frame, reason = try_asset(db, symbol, start - dt.timedelta(days=500), provider, None)
    return (frame["close"].rename(symbol), None) if frame is not None else (None, reason)


def load_fundamentals(db: Session, panel: pd.DataFrame, provider: MarketDataProvider | None = None) -> tuple[dict[str, pd.DataFrame], list[str]]:
    src = get_research_source()
    stmts: dict[str, list] = {}
    notes: list[str] = []
    divs: dict[str, list] = {}
    for s in panel.columns:
        try:
            st, _n = src.statements(s)
        except Exception as exc:  # noqa: BLE001
            st = []
            notes.append(f"{s}: fundamentals unavailable ({type(exc).__name__}).")
        stmts[s] = st
        sec, _f, _r = try_asset(db, s, panel.index[0].date(), provider, None)
        if sec is not None:
            divs[s] = [(d, float(v)) for d, kind, v in load_actions(db, sec) if kind == "dividend"]
    panels, more = build_fundamental_panels(stmts, panel, divs)
    missing = [s for s in panel.columns if not stmts.get(s)]
    if missing:
        notes.append(f"No fundamentals for {len(missing)} securities ({', '.join(missing[:8])}{'…' if len(missing) > 8 else ''}); they cannot pass fundamental filters.")
    return panels, notes + more
