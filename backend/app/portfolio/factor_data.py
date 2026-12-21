"""Reference series used by the stress lab: indices, sector ETFs and macro factors (10Y yield, crude oil).

Everything is loaded through the same price cache as portfolio holdings; a series that is unavailable raises DataGapError
(with the reason) and callers report the gap - nothing is substituted."""

from __future__ import annotations

import datetime as dt

import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio.market_data import DataGapError, MarketDataProvider
from app.portfolio.models import PfSecurity
from app.portfolio.price_store import ensure_history, fx_series, load_series, resolve_security

# Yahoo's sector labels -> SPDR sector ETFs (the sector's market proxy)
SECTOR_ETF = {
    "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF", "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
    "Energy": "XLE", "Industrials": "XLI", "Utilities": "XLU", "Basic Materials": "XLB", "Real Estate": "XLRE", "Communication Services": "XLC",
}
SECTOR_SYNONYMS = {
    "technology": "Technology", "tech": "Technology", "semiconductors": "Technology", "semis": "Technology", "software": "Technology",
    "healthcare": "Healthcare", "health care": "Healthcare", "pharma": "Healthcare", "pharmaceuticals": "Healthcare", "biotech": "Healthcare",
    "financials": "Financial Services", "financial": "Financial Services", "banks": "Financial Services", "banking": "Financial Services",
    "consumer discretionary": "Consumer Cyclical", "consumer cyclical": "Consumer Cyclical", "retail": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive", "consumer defensive": "Consumer Defensive", "staples": "Consumer Defensive", "defensive": "Consumer Defensive",
    "energy": "Energy", "industrials": "Industrials", "utilities": "Utilities", "materials": "Basic Materials", "real estate": "Real Estate", "reits": "Real Estate",
    "communication": "Communication Services", "communications": "Communication Services", "communication services": "Communication Services", "telecom": "Communication Services",
}
INDEX_ALIASES = {
    "s&p 500": "^GSPC", "s&p500": "^GSPC", "sp500": "^GSPC", "s&p": "^GSPC", "spx": "^GSPC", "the market": "^GSPC", "us market": "^GSPC", "us stocks": "^GSPC", "wall street": "^GSPC",
    "nasdaq": "^IXIC", "dow": "^DJI", "dow jones": "^DJI", "russell 2000": "^RUT", "nifty 50": "^NSEI", "nifty50": "^NSEI", "nifty": "^NSEI", "sensex": "^BSESN",
    "indian market": "^NSEI", "india market": "^NSEI", "vix": "^VIX",
}
INDEX_LABEL = {"^GSPC": "S&P 500", "^IXIC": "NASDAQ Composite", "^DJI": "Dow Jones", "^RUT": "Russell 2000", "^NSEI": "NIFTY 50", "^BSESN": "SENSEX", "^VIX": "VIX"}
RATE_SYMBOL = "^TNX"   # 10-year US Treasury yield, quoted in percent
OIL_SYMBOL = "CL=F"    # WTI crude futures
HISTORY_START = dt.date(1990, 1, 1)  # long enough for 1990s-2020s analogues; every series below is cached after first use


def load_asset(db: Session, symbol: str, start: dt.date, provider: MarketDataProvider | None = None, base_ccy: str | None = None) -> tuple[PfSecurity, pd.DataFrame]:
    """(security, DataFrame[close, adj_close]) from `start`. With base_ccy, prices are converted into it (FX applied daily)."""
    security = resolve_security(db, symbol, provider)
    ensure_history(db, security, start, provider)
    frame = load_series(db, security)
    if frame.empty:
        raise DataGapError(f"No price history is available for {symbol}.")
    if base_ccy and security.currency != base_ccy:
        fx = fx_series(db, security.currency, base_ccy, max(start, frame.index[0].date()), provider).reindex(frame.index).ffill()
        if fx.isna().any():
            raise DataGapError(f"No {security.currency}/{base_ccy} exchange rate covers every date of {symbol}'s history.")
        frame = frame[["close", "adj_close"]].mul(fx, axis=0)
    return security, frame[["close", "adj_close"]]


def try_asset(db: Session, symbol: str, start: dt.date, provider: MarketDataProvider | None = None, base_ccy: str | None = None):
    """load_asset, but returns (None, None, reason) instead of raising."""
    try:
        security, frame = load_asset(db, symbol, start, provider, base_ccy)
        return security, frame, None
    except DataGapError as exc:
        return None, None, str(exc)
    except Exception as exc:  # provider outage etc. - reported as a gap, never silently ignored
        return None, None, f"{symbol}: {type(exc).__name__}: {str(exc)[:120]}"
