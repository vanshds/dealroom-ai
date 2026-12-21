"""FMP API Client.

Targets FMP's current "stable" API (https://financialmodelingprep.com/stable).
The older /api/v3 surface this client originally targeted was retired for
any account/key created or subscribed after 2025-08-31 - FMP returns
403 "Legacy Endpoint" for every v3 call in that case. All endpoint paths,
query-parameter shapes (symbol as a query param, not a path segment), and
response shapes below were verified live against the real API during this
migration, not guessed from documentation (FMP's docs site blocks
automated fetches).
"""

import datetime
import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class FMPError(Exception):
    pass


class FMPClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        settings = get_settings()
        self.api_key = api_key or settings.fmp_api_key
        if not self.api_key:
            raise ValueError("FMP_API_KEY is not configured")

        self.base_url = base_url or settings.fmp_base_url
        self.timeout = settings.fmp_timeout
        self.max_retries = settings.fmp_max_retries

        self.session = requests.Session()

        # Exponential backoff for 429 and transient 5xx
        retry_strategy = Retry(
            total=self.max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _get(self, endpoint: str, params: dict | None = None) -> Any:
        params = dict(params or {})
        params["apikey"] = self.api_key
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"

        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
        except requests.exceptions.RequestException as exc:
            # Never log/raise str(exc) directly - requests embeds the full
            # request URL (including the apikey query param) in its
            # exception messages, and a bare `{e}` here or in a caller's
            # traceback would leak the key into logs.
            logger.error("FMP request error on %s (%s)", endpoint, type(exc).__name__)
            raise FMPError(f"Request error calling FMP endpoint '{endpoint}': {type(exc).__name__}") from None

        if not response.ok:
            logger.error("FMP HTTP error %s on %s", response.status_code, endpoint)
            raise FMPError(f"HTTP {response.status_code} calling FMP endpoint '{endpoint}'") from None

        # FMP occasionally returns a 200 with an empty or non-JSON body
        # (e.g. a delisted/invalid symbol) - never let that surface as an
        # unhandled JSONDecodeError.
        try:
            data = response.json()
        except ValueError:
            logger.warning("FMP returned a non-JSON/empty body on %s", endpoint)
            return []

        # FMP sometimes returns a 200 with an error in JSON
        if isinstance(data, dict) and data.get("Error Message"):
            raise FMPError(f"FMP API error on '{endpoint}': {data.get('Error Message')}")

        return data

    def get_profile(self, symbol: str) -> list[dict]:
        """Company profile - security identity (ticker, exchange, CIK, ISIN, CUSIP)."""
        return self._get("profile", params={"symbol": symbol})

    def get_historical_prices_raw(self, symbol: str, date_from: datetime.date, date_to: datetime.date) -> list[dict]:
        """Unadjusted daily OHLCV."""
        return self._get(
            "historical-price-eod/full",
            params={"symbol": symbol, "from": date_from.isoformat(), "to": date_to.isoformat()},
        )

    def get_historical_prices_dividend_adjusted(
        self, symbol: str, date_from: datetime.date, date_to: datetime.date
    ) -> list[dict]:
        """Dividend+split-adjusted close, for adjusted_close - kept separate
        from raw OHLCV so both raw and adjusted price semantics are
        preserved rather than collapsed into one number."""
        return self._get(
            "historical-price-eod/dividend-adjusted",
            params={"symbol": symbol, "from": date_from.isoformat(), "to": date_to.isoformat()},
        )

    def get_enterprise_values(self, symbol: str, period: str = "annual") -> list[dict]:
        """Historical shares outstanding, market cap, debt, and cash by
        fiscal period end date - the current plan tier caps this endpoint
        at its default page size (no `limit` override permitted), which in
        practice returns roughly the last 5 annual (or ~20 quarterly)
        periods."""
        return self._get("enterprise-values", params={"symbol": symbol, "period": period})

    def get_stock_splits(self, symbol: str) -> list[dict]:
        return self._get("splits", params={"symbol": symbol})

    def get_dividends(self, symbol: str) -> list[dict]:
        return self._get("dividends", params={"symbol": symbol})
