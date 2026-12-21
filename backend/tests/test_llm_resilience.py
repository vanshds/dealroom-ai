"""Rate-limit orchestration tests (fake clock/sleep - nothing really waits)."""

from __future__ import annotations

import threading

import pytest
from pydantic import BaseModel

from app.core.exceptions import LLMParsingError, LLMProviderError
from app.schemas.llm import LLMResponse
from app.services.llm_provider import LLMProvider
from app.services.llm_provider import get_llm_provider as real_get_llm_provider  # bound before conftest swaps in the mock
from app.services.llm_resilience import (
    ResilientLLMProvider,
    estimate_tokens,
    parse_retry_hint_seconds,
)


class _Out(BaseModel):
    ok: bool = True


class _Scripted(LLMProvider):
    """Provider that plays back a script of results/exceptions."""

    def __init__(self, script, model_name="scripted") -> None:
        self.model_name = model_name
        self.script = list(script)
        self.calls = 0
        self.in_flight = 0
        self.max_in_flight = 0

    def _next(self):
        self.calls += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            item = self.script.pop(0) if self.script else "default"
            if isinstance(item, Exception):
                raise item
            return item
        finally:
            self.in_flight -= 1

    def generate(self, *, system, messages, temperature=None, max_tokens=None):
        return LLMResponse(text=str(self._next()), model=self.model_name, stop_reason="end_turn")

    def generate_structured(self, *, system, messages, output_schema, temperature=None, max_tokens=None):
        self._next()
        return output_schema()


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _wrap(primary, clock: _Clock, **kwargs) -> ResilientLLMProvider:
    return ResilientLLMProvider(primary, sleep=clock.sleep, clock=clock.time, **kwargs)


GROQ_429 = ("Groq API error: 429 {\"error\":{\"message\":\"Rate limit reached for model `x` on tokens per minute (TPM): "
            "Limit 8000, Used 7900, Requested 1200. Please try again in 6.5s. Need more tokens?\"}}")
GEMINI_DAILY = "Gemini API error: 429 RESOURCE_EXHAUSTED ... Please retry in 6h36m48.5s."


def test_retry_hint_parsing() -> None:
    assert parse_retry_hint_seconds(GROQ_429) == pytest.approx(6.5)
    assert parse_retry_hint_seconds("please try again in 1m30s") == pytest.approx(90)
    assert parse_retry_hint_seconds(GEMINI_DAILY) == pytest.approx(6 * 3600 + 36 * 60 + 48.5)
    assert parse_retry_hint_seconds("try again in 250ms") == pytest.approx(0.25)
    assert parse_retry_hint_seconds("Groq API error: 500 boom") is None


def test_429_is_retried_after_the_providers_own_hint_then_succeeds() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError(GROQ_429), "answer"])
    result = _wrap(primary, clock).generate(system="s", messages=[{"role": "user", "content": "q"}])
    assert result.text == "answer" and primary.calls == 2
    assert clock.sleeps == [pytest.approx(6.75)]  # 6.5s hint + 0.25s margin, not a blind backoff


def test_errors_without_a_hint_use_exponential_backoff() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError("500 a"), LLMProviderError("500 b"), LLMProviderError("500 c"), "ok"])
    _wrap(primary, clock, max_retries=3, base_backoff_seconds=2.0).generate(system="s", messages=[])
    assert [round(x, 2) for x in clock.sleeps] == [2.25, 4.25, 8.25]


def test_exhausted_retries_raise_the_provider_error_when_there_is_no_fallback() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError("500 down")] * 10)
    with pytest.raises(LLMProviderError, match="500 down"):
        _wrap(primary, clock, max_retries=2).generate(system="s", messages=[])
    assert primary.calls == 3


def test_daily_quota_hint_is_not_waited_out_and_fails_over_immediately() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError(GEMINI_DAILY)])
    fallback = _Scripted(["from fallback"], model_name="fb")
    provider = _wrap(primary, clock, fallback=fallback)
    assert provider.generate(system="s", messages=[]).text == "from fallback"
    assert primary.calls == 1 and clock.sleeps == [] and provider.stats["fallbacks"] == 1


def test_fallback_used_after_retries_and_both_failing_reports_both_errors() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError("primary 503")] * 5)
    fallback = _Scripted([LLMProviderError("fallback 401")])
    with pytest.raises(LLMProviderError) as exc_info:
        _wrap(primary, clock, fallback=fallback, max_retries=1).generate(system="s", messages=[])
    assert "primary 503" in str(exc_info.value) and "fallback 401" in str(exc_info.value)


def test_lazy_fallback_is_only_built_when_needed_and_a_broken_fallback_degrades_to_no_fallback() -> None:
    clock = _Clock()
    built = []

    def factory():
        built.append(1)
        return _Scripted(["fb"])

    ok = _wrap(_Scripted(["fine"]), clock, fallback=factory)
    ok.generate(system="s", messages=[])
    assert built == []  # never built while the primary works

    def broken_factory():
        raise LLMProviderError("GEMINI_API_KEY missing")

    failing = _wrap(_Scripted([LLMProviderError("500")] * 3), clock, fallback=broken_factory, max_retries=1)
    with pytest.raises(LLMProviderError, match="500"):
        failing.generate(system="s", messages=[])


def test_parse_errors_are_never_retried_or_failed_over() -> None:
    clock = _Clock()
    primary = _Scripted([LLMParsingError("bad json")])
    fallback = _Scripted(["x"])
    with pytest.raises(LLMParsingError):
        _wrap(primary, clock, fallback=fallback).generate(system="s", messages=[])
    assert primary.calls == 1 and fallback.calls == 0 and clock.sleeps == []


def test_token_budget_delays_a_call_until_it_fits_the_window() -> None:
    clock = _Clock()
    primary = _Scripted([])
    provider = _wrap(primary, clock, tokens_per_minute=1000, default_max_tokens=300, max_wait_seconds=120)
    msg = [{"role": "user", "content": "x" * 1600}]  # ~400 prompt tokens + 300 response = ~700 estimated
    assert estimate_tokens("", msg, 300) == 700
    provider.generate(system="", messages=msg)
    assert clock.sleeps == []  # first call fits
    provider.generate(system="", messages=msg)  # 1400 > 1000: must wait for the first to leave the 60s window
    assert provider.stats["waited_seconds"] == pytest.approx(60.0, abs=0.01)


def test_request_budget_spaces_calls() -> None:
    clock = _Clock()
    provider = _wrap(_Scripted([]), clock, requests_per_minute=2, max_wait_seconds=120)
    for _ in range(3):
        provider.generate(system="s", messages=[])
    assert provider.stats["waited_seconds"] == pytest.approx(60.0, abs=0.01)  # third call waited for the first to age out


def test_a_wait_beyond_the_cap_fails_fast_instead_of_blocking() -> None:
    clock = _Clock()
    provider = _wrap(_Scripted([]), clock, requests_per_minute=1, max_wait_seconds=10)
    provider.generate(system="s", messages=[])
    with pytest.raises(LLMProviderError, match="budget exhausted"):
        provider.generate(system="s", messages=[])


def test_calls_are_serialized_one_at_a_time() -> None:
    primary = _Scripted([])
    provider = ResilientLLMProvider(primary)  # real clock/sleep; no budgets so nothing waits
    threads = [threading.Thread(target=lambda: provider.generate(system="s", messages=[])) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert primary.calls == 8 and primary.max_in_flight == 1


def test_structured_calls_go_through_the_same_orchestration() -> None:
    clock = _Clock()
    primary = _Scripted([LLMProviderError(GROQ_429)])
    result = _wrap(primary, clock).generate_structured(system="s", messages=[], output_schema=_Out)
    assert result == _Out() and primary.calls == 2 and clock.sleeps


def test_oversized_single_request_is_passed_through_to_the_provider() -> None:
    """A request bigger than the whole per-minute budget can never 'fit'; the wrapper must not block forever."""
    clock = _Clock()
    provider = _wrap(_Scripted([]), clock, tokens_per_minute=100, default_max_tokens=500)
    assert provider.generate(system="s", messages=[]).text == "default"


def test_factory_wraps_real_providers_and_builds_the_configured_fallback_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import llm_provider

    class S:
        llm_provider = "groq"
        llm_model = "openai/gpt-oss-120b"
        llm_temperature = 0.0
        llm_max_tokens = 100
        llm_timeout_seconds = 5
        llm_max_retries = 2
        groq_api_key = "k"
        groq_base_url = "https://api.groq.com/openai/v1"
        gemini_api_key = "g"
        llm_api_key = None
        llm_requests_per_minute = 30
        llm_tokens_per_minute = 8000
        llm_retry_attempts = 3
        llm_max_wait_seconds = 45.0
        llm_fallback_provider = "gemini"
        llm_fallback_model = "gemini-2.5-flash"

    built: list[tuple[str, str]] = []
    real_build = llm_provider._build_provider

    def spy(name, model, *, wrapped):
        built.append((name, model))
        if name == "gemini":
            return _Scripted(["gem"], model_name=model)
        return real_build(name, model, wrapped=wrapped)

    monkeypatch.setattr(llm_provider, "get_settings", lambda: S())
    monkeypatch.setattr(llm_provider, "_build_provider", spy)
    provider = real_get_llm_provider()
    assert isinstance(provider, ResilientLLMProvider) and provider._rpm == 30 and provider._tpm == 8000
    assert built == [("groq", "openai/gpt-oss-120b")]  # fallback not constructed until needed
    provider._get_fallback()
    assert built[-1] == ("gemini", "gemini-2.5-flash")
