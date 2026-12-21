"""Minimal SEC EDGAR HTTP client.

Talks to exactly two official SEC EDGAR endpoints (Company Submissions and
Company Facts). Deliberately dumb: it does no XBRL interpretation - that is
the parser's job. This module owns only HTTP concerns: auth header,
timeouts, retries, and status-code handling.

SEC's own developer guidance (https://www.sec.gov/os/webmaster-faq#developers)
requires a descriptive User-Agent identifying the application and a contact
address, and asks callers to keep request rates reasonable. Both are
enforced here rather than left to the caller.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

from app.integrations.sec.exceptions import (
    SecConfigurationError,
    SecConnectionError,
    SecMalformedResponseError,
    SecNotFoundError,
    SecRateLimitError,
    SecServerError,
    SecUnexpectedStatusError,
)

logger = logging.getLogger("app.integrations.sec")

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_SECONDS = 1.5
# Self-imposed minimum gap between outgoing requests. SEC doesn't publish a
# hard numeric rate limit for these endpoints, but its guidance asks
# automated tools to be conservative; this keeps a 5-company pilot well
# under any reasonable threshold without needing an external library.
MIN_REQUEST_INTERVAL_SECONDS = 0.3


@dataclass
class SecHttpResult:
    url: str
    status_code: int
    payload: dict


class SecEdgarClient:
    def __init__(
        self,
        user_agent: str | None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
        min_request_interval: float = MIN_REQUEST_INTERVAL_SECONDS,
    ) -> None:
        if not user_agent or not user_agent.strip():
            raise SecConfigurationError(
                "SEC_USER_AGENT is not configured. SEC requires a descriptive "
                "User-Agent with a contact address for automated requests - "
                "set SEC_USER_AGENT in your .env before running SEC ingestion."
            )
        self._user_agent = user_agent.strip()
        self._timeout = timeout
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._min_request_interval = min_request_interval
        self._last_request_at: float | None = None

    def get_company_submissions(self, cik: int) -> dict:
        return self._get_json(SUBMISSIONS_URL.format(cik=cik))

    def get_company_facts(self, cik: int) -> dict:
        return self._get_json(COMPANY_FACTS_URL.format(cik=cik))

    # -- internals ---------------------------------------------------

    def _throttle(self) -> None:
        if self._last_request_at is None:
            return
        elapsed = time.monotonic() - self._last_request_at
        remaining = self._min_request_interval - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def _get_json(self, url: str) -> dict:
        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            self._throttle()
            self._last_request_at = time.monotonic()
            logger.info("SEC GET %s (attempt %d/%d)", url, attempt, self._max_retries)

            try:
                response = httpx.get(
                    url,
                    headers={"User-Agent": self._user_agent, "Accept": "application/json"},
                    timeout=self._timeout,
                    # SSL verification is never disabled.
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                logger.warning("SEC request timed out (attempt %d): %s", attempt, url)
                self._sleep_backoff(attempt)
                continue
            except httpx.ConnectError as exc:
                last_error = exc
                logger.warning("SEC connection error (attempt %d): %s", attempt, url)
                self._sleep_backoff(attempt)
                continue

            status = response.status_code
            logger.info("SEC response %s for %s", status, url)

            if status == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise SecMalformedResponseError(
                        f"SEC returned 200 but the body was not valid JSON: {url}"
                    ) from exc

            if status == 404:
                raise SecNotFoundError(f"SEC resource not found (404): {url}")

            if status == 429:
                last_error = SecRateLimitError(f"SEC rate-limited the request (429): {url}")
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                logger.warning("SEC rate limit (attempt %d): %s", attempt, url)
                self._sleep_backoff(attempt, override=retry_after)
                continue

            if 500 <= status < 600:
                last_error = SecServerError(f"SEC server error ({status}): {url}")
                logger.warning("SEC server error %d (attempt %d): %s", status, attempt, url)
                self._sleep_backoff(attempt)
                continue

            raise SecUnexpectedStatusError(f"Unexpected SEC status {status} for {url}")

        # Retries exhausted - surface the most specific error we saw.
        if isinstance(last_error, (SecRateLimitError, SecServerError)):
            raise last_error
        raise SecConnectionError(
            f"SEC request failed after {self._max_retries} attempts: {url}"
        ) from last_error

    def _sleep_backoff(self, attempt: int, override: float | None = None) -> None:
        if attempt >= self._max_retries:
            return
        delay = override if override is not None else self._backoff_seconds * attempt
        time.sleep(delay)


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None
