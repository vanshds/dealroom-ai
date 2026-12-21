"""Groq provider adapter + provider-selection tests (no network: httpx is faked)."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from app.core.exceptions import LLMParsingError, LLMProviderError
from app.services import llm_provider
from app.services.llm_provider import GroqLLMProvider, MockLLMProvider, get_llm_provider


class _Answer(BaseModel):
    verdict: str
    score: int


class _FakeResponse:
    def __init__(self, status: int, body: dict | str, headers: dict | None = None) -> None:
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return self._body


def _completion(content: str) -> dict:
    return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}


def _provider(**kw) -> GroqLLMProvider:
    return GroqLLMProvider(model="llama-3.3-70b-versatile", api_key="test-key-123", temperature=0.0, max_tokens=256, **kw)


def test_structured_response_is_parsed_and_request_shape_is_correct(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def fake_post(url, headers, json, timeout):  # noqa: A002
        captured.update(url=url, headers=headers, payload=json)
        return _FakeResponse(200, _completion('{"verdict": "ok", "score": 3}'))

    monkeypatch.setattr(httpx, "post", fake_post)
    result = _provider().generate_structured(system="Be precise.", messages=[{"role": "user", "content": "Rate it"}], output_schema=_Answer)
    assert result == _Answer(verdict="ok", score=3)
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-key-123"
    assert captured["payload"]["model"] == "llama-3.3-70b-versatile"
    assert captured["payload"]["response_format"] == {"type": "json_object"}
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert "JSON schema" in captured["payload"]["messages"][0]["content"] and "Be precise." in captured["payload"]["messages"][0]["content"]


def test_free_text_generate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(200, _completion("hello")))
    response = _provider().generate(system="s", messages=[{"role": "user", "content": "hi"}])
    assert response.text == "hello" and response.model == "llama-3.3-70b-versatile"


def test_invalid_json_or_schema_mismatch_raises_parsing_error_never_a_partial_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(200, _completion("not json")))
    with pytest.raises(LLMParsingError):
        _provider().generate_structured(system="s", messages=[], output_schema=_Answer)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(200, _completion('{"verdict": "ok"}')))
    with pytest.raises(LLMParsingError):
        _provider().generate_structured(system="s", messages=[], output_schema=_Answer)


def test_rate_limit_is_retried_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_post(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResponse(429, "rate limited", headers={"retry-after": "0"})
        return _FakeResponse(200, _completion("done"))

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(llm_provider.time, "sleep", lambda s: None)
    assert _provider().generate(system="s", messages=[]).text == "done"
    assert calls["n"] == 2


def test_persistent_rate_limit_raises_provider_error_without_leaking_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(429, "quota exceeded"))
    monkeypatch.setattr(llm_provider.time, "sleep", lambda s: None)
    with pytest.raises(LLMProviderError) as exc_info:
        _provider(max_retries=1).generate(system="s", messages=[])
    assert "429" in str(exc_info.value) and "test-key-123" not in str(exc_info.value)


def test_client_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_post(*a, **k):
        calls["n"] += 1
        return _FakeResponse(401, "invalid api key")

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(LLMProviderError):
        _provider().generate(system="s", messages=[])
    assert calls["n"] == 1


def test_network_failure_becomes_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(llm_provider.time, "sleep", lambda s: None)
    with pytest.raises(LLMProviderError):
        _provider(max_retries=1).generate(system="s", messages=[])


def test_missing_key_is_rejected_at_construction() -> None:
    with pytest.raises(LLMProviderError, match="GROQ_API_KEY"):
        GroqLLMProvider(model="m", api_key=None, temperature=0.0, max_tokens=10)


class _Settings:
    llm_provider = "groq"
    llm_model = "llama-3.3-70b-versatile"
    llm_temperature = 0.0
    llm_max_tokens = 100
    llm_timeout_seconds = 5
    llm_max_retries = 0
    groq_api_key = "k"
    groq_base_url = "https://api.groq.com/openai/v1"
    gemini_api_key = None
    llm_api_key = "legacy"
    llm_requests_per_minute = 0
    llm_tokens_per_minute = 0
    llm_retry_attempts = 1
    llm_max_wait_seconds = 5.0
    llm_fallback_provider = ""
    llm_fallback_model = ""


def test_factory_selects_provider_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _Settings()
    monkeypatch.setattr(llm_provider, "get_settings", lambda: settings)
    wrapped = get_llm_provider()
    assert isinstance(wrapped._primary, GroqLLMProvider) and wrapped.model_name == "llama-3.3-70b-versatile"
    assert wrapped._primary.max_retries == 0  # the wrapper owns retries; no nested waits
    settings.llm_provider = "mock"
    assert isinstance(get_llm_provider(), MockLLMProvider)
    settings.llm_provider = "nonsense"
    with pytest.raises(LLMProviderError, match="groq"):
        get_llm_provider()


def test_gemini_uses_gemini_key_then_falls_back_to_legacy_key(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list = []

    class _Fake(MockLLMProvider):
        def __init__(self, **kwargs):
            super().__init__(model_name="fake-gemini")
            seen.append(kwargs["api_key"])

    settings = _Settings()
    settings.llm_provider = "gemini"
    monkeypatch.setattr(llm_provider, "get_settings", lambda: settings)
    monkeypatch.setattr(llm_provider, "GeminiLLMProvider", _Fake)
    get_llm_provider()
    settings.gemini_api_key = "gem-key"
    get_llm_provider()
    assert seen == ["legacy", "gem-key"]
