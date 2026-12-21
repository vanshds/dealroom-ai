"""Finnhub API client.

A second, independent market-data provider used to backfill a quote or
snapshot for companies FMP's already-ingested universe doesn't cover. It is
never part of the FMP ingestion pipeline.

Same security discipline as app.integrations.fmp.client.FMPClient: never
logs or raises `str(exc)` directly, since `requests`'s own exception
messages embed the full request URL including the `token` query param.
"""

import logging
from typing import Any

import requests

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class FinnhubError(Exception):
    pass


class FinnhubClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        settings = get_settings()
        self.api_key = api_key or settings.finnhub_api_key
        if not self.api_key:
            raise ValueError("FINNHUB_API_KEY is not configured")

        self.base_url = base_url or settings.finnhub_base_url
        self.timeout = settings.finnhub_timeout
        self.session = requests.Session()

    def _get(self, endpoint: str, params: dict | None = None) -> Any:
        params = dict(params or {})
        params["token"] = self.api_key
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"

        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
        except requests.exceptions.RequestException as exc:
            logger.error("Finnhub request error on %s (%s)", endpoint, type(exc).__name__)
            raise FinnhubError(f"Request error calling Finnhub endpoint '{endpoint}': {type(exc).__name__}") from None

        if not response.ok:
            logger.error("Finnhub HTTP error %s on %s", response.status_code, endpoint)
            raise FinnhubError(f"HTTP {response.status_code} calling Finnhub endpoint '{endpoint}'") from None

        try:
            data = response.json()
        except ValueError:
            logger.warning("Finnhub returned a non-JSON/empty body on %s", endpoint)
            return {}

        if isinstance(data, dict) and data.get("error"):
            raise FinnhubError(f"Finnhub API error on '{endpoint}': {data.get('error')}")

        return data

    def get_quote(self, symbol: str) -> dict:
        """Current price snapshot: {c: current, h, l, o, pc: prev close, t: unix timestamp}."""
        return self._get("quote", params={"symbol": symbol})

    def get_company_profile(self, symbol: str) -> dict:
        """Static profile incl. shareOutstanding (millions) and marketCapitalization (millions)."""
        return self._get("stock/profile2", params={"symbol": symbol})
