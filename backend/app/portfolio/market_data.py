"""Market data layer.

`MarketDataProvider` is the only thing the rest of Portfolio AI knows about price sources. YahooProvider is the
real adapter (public chart/search endpoints: daily bars with split-adjusted and dividend-adjusted closes, plus
split and dividend events). MockMarketDataProvider exists for tests ONLY - the application never synthesises
prices; if the provider cannot supply history, the caller gets a DataGapError naming the gap.
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal

import httpx

logger = logging.getLogger(__name__)

US_EXCHANGES = {"NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS", "NYSEARCA", "NASDAQ", "NYSE", "OQB", "NIM"}
IN_EXCHANGES = {"NSI", "BSE", "NSE", "BOM"}
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

INDEX_MARKET = {"^GSPC": "US", "^IXIC": "US", "^DJI": "US", "^RUT": "US", "^NSEI": "IN", "^BSESN": "IN", "^NSEBANK": "IN"}
BENCHMARKS: dict[str, tuple[str, str]] = {  # symbol -> (label, market)
    "^GSPC": ("S&P 500", "US"), "^IXIC": ("NASDAQ Composite", "US"), "^DJI": ("Dow Jones Industrial Average", "US"),
    "^NSEI": ("NIFTY 50", "IN"), "^BSESN": ("S&P BSE SENSEX", "IN"),
}
DEFAULT_BENCHMARK_BY_CURRENCY = {"USD": "^GSPC", "INR": "^NSEI"}


class DataGapError(Exception):
    """Required market data does not exist or could not be obtained. The message is user-facing and exact."""


class ProviderUnavailableError(DataGapError):
    """The market-data provider could not be reached or refused the request (not the same as 'no such data')."""


@dataclass(frozen=True)
class SecurityInfo:
    symbol: str
    name: str
    exchange: str | None
    currency: str
    market: str  # US | IN | OTHER
    sector: str | None = None
    industry: str | None = None
    quote_type: str | None = None


@dataclass(frozen=True)
class Bar:
    date: dt.date
    close: Decimal  # split-adjusted
    adj_close: Decimal  # split + dividend adjusted
    volume: int | None = None


@dataclass
class HistoryResult:
    info: SecurityInfo | None
    bars: list[Bar]
    splits: list[tuple[dt.date, Decimal]] = field(default_factory=list)  # (date, new shares per old share)
    dividends: list[tuple[dt.date, Decimal]] = field(default_factory=list)  # (date, amount per share)
    first_trade_date: dt.date | None = None


def infer_market(symbol: str, exchange: str | None) -> str:
    upper = symbol.upper()
    if upper in INDEX_MARKET:
        return INDEX_MARKET[upper]
    if upper.endswith((".NS", ".BO")) or (exchange or "").upper() in IN_EXCHANGES:
        return "IN"
    if (exchange or "").upper() in US_EXCHANGES or "." not in upper:
        return "US" if (exchange or "").upper() in US_EXCHANGES or exchange is None else "OTHER"
    return "OTHER"


class MarketDataProvider(ABC):
    name: str

    @abstractmethod
    def search(self, query: str, market: str | None = None, limit: int = 10) -> list[SecurityInfo]: ...

    @abstractmethod
    def history(self, symbol: str, start: dt.date, end: dt.date) -> HistoryResult: ...


@lru_cache(maxsize=1)
def _ssl_context():
    """Loading the certificate store takes a few hundred milliseconds, so do it once rather than on every request."""
    return httpx.create_ssl_context()


class YahooProvider(MarketDataProvider):
    name = "yahoo"
    _CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    _SEARCH = "https://query1.finance.yahoo.com/v1/finance/search"

    def __init__(self, timeout: float = 25.0, retries: int = 3) -> None:
        self._timeout = timeout
        self._retries = retries

    def _get(self, url: str, params: dict) -> dict:
        last = "unknown error"
        for attempt in range(self._retries):
            try:
                response = httpx.get(url, params=params, headers={"User-Agent": _UA}, timeout=self._timeout, follow_redirects=True, verify=_ssl_context())
            except httpx.HTTPError as exc:
                last = f"network error ({type(exc).__name__})"
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code == 404:
                    raise DataGapError("The market-data provider has no data for this symbol.")
                last = f"HTTP {response.status_code}"
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
            time.sleep(0.8 * (attempt + 1))
        raise ProviderUnavailableError(f"Market-data provider unavailable ({last}).")

    def search(self, query: str, market: str | None = None, limit: int = 10) -> list[SecurityInfo]:
        payload = self._get(self._SEARCH, {"q": query, "quotesCount": 25, "newsCount": 0, "listsCount": 0})
        results: list[SecurityInfo] = []
        for item in payload.get("quotes", []):
            quote_type = item.get("quoteType")
            symbol = item.get("symbol")
            if not symbol or quote_type not in ("EQUITY", "ETF", "INDEX"):
                continue
            exchange = item.get("exchange")
            found_market = infer_market(symbol, exchange)
            if market in ("US", "IN") and found_market != market:
                continue
            results.append(
                SecurityInfo(
                    symbol=symbol, name=item.get("shortname") or item.get("longname") or symbol, exchange=exchange,
                    currency="INR" if found_market == "IN" else "USD", market=found_market,
                    sector=item.get("sector") or item.get("sectorDisp"), industry=item.get("industry") or item.get("industryDisp"),
                    quote_type=quote_type,
                )
            )
        # NSE listings before BSE for India; keep provider order otherwise.
        results.sort(key=lambda s: 0 if s.symbol.endswith(".NS") else 1 if s.symbol.endswith(".BO") else 0)
        return results[:limit]

    def history(self, symbol: str, start: dt.date, end: dt.date) -> HistoryResult:
        period1 = int(dt.datetime.combine(start, dt.time.min, tzinfo=dt.timezone.utc).timestamp())
        period2 = int(dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min, tzinfo=dt.timezone.utc).timestamp())
        payload = self._get(self._CHART.format(symbol=symbol), {"period1": period1, "period2": period2, "interval": "1d", "events": "div,splits"})
        chart = payload.get("chart", {})
        if chart.get("error"):
            raise DataGapError(f"No market data for {symbol}: {chart['error'].get('description', 'unknown provider error')}")
        results = chart.get("result") or []
        if not results:
            raise DataGapError(f"No market data returned for {symbol}.")
        data = results[0]
        meta = data.get("meta", {})
        offset = int(meta.get("gmtoffset") or 0)
        timestamps = data.get("timestamp") or []
        quote = (data.get("indicators", {}).get("quote") or [{}])[0]
        adjclose = ((data.get("indicators", {}).get("adjclose") or [{}])[0]).get("adjclose") or []
        closes, volumes = quote.get("close") or [], quote.get("volume") or []

        bars: list[Bar] = []
        for i, ts in enumerate(timestamps):
            close = closes[i] if i < len(closes) else None
            if close is None:
                continue
            adj = adjclose[i] if i < len(adjclose) and adjclose[i] is not None else close
            day = (dt.datetime.fromtimestamp(ts + offset, dt.timezone.utc)).date()
            volume = volumes[i] if i < len(volumes) else None
            bars.append(Bar(day, Decimal(str(close)), Decimal(str(adj)), int(volume) if volume is not None else None))

        events = data.get("events") or {}
        splits = sorted(
            (dt.datetime.fromtimestamp(e["date"] + offset, dt.timezone.utc).date(), Decimal(str(e["numerator"])) / Decimal(str(e["denominator"])))
            for e in (events.get("splits") or {}).values() if e.get("denominator")
        )
        dividends = sorted(
            (dt.datetime.fromtimestamp(e["date"] + offset, dt.timezone.utc).date(), Decimal(str(e["amount"])))
            for e in (events.get("dividends") or {}).values()
        )
        first_trade = (dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=meta["firstTradeDate"])).date() if meta.get("firstTradeDate") else None
        exchange = meta.get("exchangeName")
        info = SecurityInfo(
            symbol=symbol, name=meta.get("longName") or meta.get("shortName") or symbol, exchange=exchange,
            currency=meta.get("currency") or ("INR" if symbol.endswith((".NS", ".BO")) else "USD"),
            market=infer_market(symbol, exchange), quote_type=meta.get("instrumentType"),
        )
        return HistoryResult(info=info, bars=bars, splits=splits, dividends=dividends, first_trade_date=first_trade)


class MockMarketDataProvider(MarketDataProvider):
    """Deterministic provider for TESTS. Series and security info are supplied explicitly by the test."""

    name = "mock"

    def __init__(self) -> None:
        self.securities: dict[str, SecurityInfo] = {}
        self.histories: dict[str, HistoryResult] = {}
        self.history_calls: list[tuple[str, dt.date, dt.date]] = []
        self.fail_with: Exception | None = None

    def add(self, info: SecurityInfo, bars: list[Bar], splits=None, dividends=None) -> None:
        self.securities[info.symbol] = info
        self.histories[info.symbol] = HistoryResult(info=info, bars=bars, splits=list(splits or []), dividends=list(dividends or []),
                                                    first_trade_date=bars[0].date if bars else None)

    def search(self, query: str, market: str | None = None, limit: int = 10) -> list[SecurityInfo]:
        if self.fail_with:
            raise self.fail_with
        q = query.lower()
        found = [s for s in self.securities.values() if q in s.symbol.lower() or q in s.name.lower()]
        return [s for s in found if market in (None, s.market)][:limit]

    def history(self, symbol: str, start: dt.date, end: dt.date) -> HistoryResult:
        self.history_calls.append((symbol, start, end))
        if self.fail_with:
            raise self.fail_with
        if symbol not in self.histories:
            raise DataGapError(f"No market data for {symbol}.")
        full = self.histories[symbol]
        return HistoryResult(
            info=full.info, bars=[b for b in full.bars if start <= b.date <= end],
            splits=[s for s in full.splits if start <= s[0] <= end], dividends=[d for d in full.dividends if start <= d[0] <= end],
            first_trade_date=full.first_trade_date,
        )


_provider: MarketDataProvider | None = None


def get_market_provider() -> MarketDataProvider:
    global _provider
    if _provider is None:
        _provider = YahooProvider()
    return _provider


def set_market_provider(provider: MarketDataProvider | None) -> None:
    """Tests inject the mock here; None restores the default (Yahoo)."""
    global _provider
    _provider = provider
