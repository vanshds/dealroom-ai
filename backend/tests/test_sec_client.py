"""Tests for the SEC EDGAR HTTP client.

All network calls are mocked via monkeypatching httpx.get - normal pytest
runs never touch the real SEC API.
"""

from __future__ import annotations

import httpx
import pytest

from app.integrations.sec.client import SecEdgarClient
from app.integrations.sec.exceptions import (
    SecConfigurationError,
    SecConnectionError,
    SecMalformedResponseError,
    SecNotFoundError,
    SecRateLimitError,
    SecServerError,
)


class _FakeResponse:
    def __init__(self, status_code: int, json_body=None, text_body: str | None = None, headers=None):
        self.status_code = status_code
        self._json_body = json_body
        self._text_body = text_body if text_body is not None else "{}"
        self.headers = headers or {}

    def json(self):
        if self._json_body is None:
            raise ValueError("not json")
        return self._json_body


def test_missing_user_agent_raises_configuration_error() -> None:
    with pytest.raises(SecConfigurationError):
        SecEdgarClient(user_agent=None)
    with pytest.raises(SecConfigurationError):
        SecEdgarClient(user_agent="   ")


def test_successful_response_returns_json(monkeypatch: pytest.MonkeyPatch) -> None:
    client = SecEdgarClient(user_agent="Test test@example.com", min_request_interval=0)

    def fake_get(url, headers, timeout):
        assert headers["User-Agent"] == "Test test@example.com"
        return _FakeResponse(200, json_body={"cik": 320193, "entityName": "Apple Inc."})

    monkeypatch.setattr(httpx, "get", fake_get)

    result = client.get_company_facts(320193)
    assert result["cik"] == 320193


def test_404_raises_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    client = SecEdgarClient(user_agent="Test test@example.com", min_request_interval=0)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResponse(404))

    with pytest.raises(SecNotFoundError):
        client.get_company_facts(999999999)


def test_429_retries_then_raises_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def fake_get(*a, **k):
        calls["count"] += 1
        return _FakeResponse(429, headers={"Retry-After": "0"})

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=3, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(SecRateLimitError):
        client.get_company_facts(320193)
    assert calls["count"] == 3  # respected max_retries, didn't loop forever


def test_5xx_retries_then_raises_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def fake_get(*a, **k):
        calls["count"] += 1
        return _FakeResponse(503)

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=2, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(SecServerError):
        client.get_company_facts(320193)
    assert calls["count"] == 2


def test_transient_5xx_then_success_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def fake_get(*a, **k):
        calls["count"] += 1
        if calls["count"] < 2:
            return _FakeResponse(503)
        return _FakeResponse(200, json_body={"cik": 1, "entityName": "X"})

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=3, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    result = client.get_company_facts(1)
    assert result["cik"] == 1
    assert calls["count"] == 2


def test_timeout_raises_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(*a, **k):
        raise httpx.TimeoutException("timed out")

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=2, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(SecConnectionError):
        client.get_company_facts(1)


def test_network_connect_error_raises_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(*a, **k):
        raise httpx.ConnectError("no route to host")

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=2, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(SecConnectionError):
        client.get_company_facts(1)


def test_malformed_json_raises_malformed_response_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = SecEdgarClient(user_agent="Test test@example.com", min_request_interval=0)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResponse(200, json_body=None))

    with pytest.raises(SecMalformedResponseError):
        client.get_company_facts(1)


def test_does_not_retry_forever(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guards against an aggressive/unbounded retry loop."""
    calls = {"count": 0}

    def fake_get(*a, **k):
        calls["count"] += 1
        return _FakeResponse(500)

    client = SecEdgarClient(
        user_agent="Test test@example.com", max_retries=3, backoff_seconds=0, min_request_interval=0
    )
    monkeypatch.setattr(httpx, "get", fake_get)

    with pytest.raises(SecServerError):
        client.get_company_facts(1)
    assert calls["count"] == 3
