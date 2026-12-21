"""Tests for the LLM provider abstraction (M7.1)."""

from __future__ import annotations

from typing import Literal

import pytest
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.exceptions import LLMParsingError, LLMProviderError
from app.services.llm_provider import (
    MockLLMProvider,
    build_default_structured_response,
    get_llm_provider,
)


class _SampleOutput(BaseModel):
    answer: str
    grounding_assessment: Literal["grounded", "partially_grounded", "insufficient_evidence"]
    cited_evidence_indices: list[int] = []


def test_mock_generate_returns_deterministic_default_without_queued_response() -> None:
    provider = MockLLMProvider()
    response = provider.generate(system="sys", messages=[{"role": "user", "content": "hello"}])
    assert response.model == provider.model_name
    assert "hello" in response.text


def test_mock_generate_returns_queued_text() -> None:
    provider = MockLLMProvider()
    provider.queue_response("the queued answer")
    response = provider.generate(system="sys", messages=[{"role": "user", "content": "hi"}])
    assert response.text == "the queued answer"


def test_mock_generate_raises_queued_exception() -> None:
    provider = MockLLMProvider()
    provider.queue_response(LLMProviderError("simulated outage"))
    with pytest.raises(LLMProviderError):
        provider.generate(system="sys", messages=[{"role": "user", "content": "hi"}])


def test_mock_generate_structured_returns_queued_instance() -> None:
    provider = MockLLMProvider()
    expected = _SampleOutput(answer="grounded answer", grounding_assessment="grounded", cited_evidence_indices=[0, 1])
    provider.queue_response(expected)

    result = provider.generate_structured(
        system="sys", messages=[{"role": "user", "content": "q"}], output_schema=_SampleOutput
    )
    assert result is expected


def test_mock_generate_structured_rejects_wrong_type_in_queue() -> None:
    provider = MockLLMProvider()
    provider.queue_response("just a string, not the schema")

    with pytest.raises(LLMParsingError):
        provider.generate_structured(
            system="sys", messages=[{"role": "user", "content": "q"}], output_schema=_SampleOutput
        )


def test_mock_generate_structured_default_is_insufficient_evidence_biased() -> None:
    provider = MockLLMProvider()
    result = provider.generate_structured(
        system="sys", messages=[{"role": "user", "content": "q"}], output_schema=_SampleOutput
    )
    assert result.grounding_assessment == "insufficient_evidence"
    assert result.cited_evidence_indices == []
    assert isinstance(result.answer, str)


def test_build_default_structured_response_is_schema_valid() -> None:
    default = build_default_structured_response(_SampleOutput)
    assert isinstance(default, _SampleOutput)


def test_call_log_records_every_call() -> None:
    provider = MockLLMProvider()
    provider.generate(system="sys1", messages=[{"role": "user", "content": "a"}])
    provider.generate_structured(
        system="sys2", messages=[{"role": "user", "content": "b"}], output_schema=_SampleOutput
    )
    assert len(provider.call_log) == 2
    assert provider.call_log[0]["structured"] is False
    assert provider.call_log[1]["structured"] is True


def test_get_llm_provider_returns_mock_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    get_settings.cache_clear()
    try:
        provider = get_llm_provider()
        assert isinstance(provider, MockLLMProvider)
        assert provider.model_name == get_settings().llm_model
    finally:
        get_settings.cache_clear()


def test_get_llm_provider_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "made-up-provider")
    get_settings.cache_clear()
    try:
        with pytest.raises(LLMProviderError):
            get_llm_provider()
    finally:
        get_settings.cache_clear()


def test_get_llm_provider_anthropic_does_not_require_network_at_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    """Constructing the real adapter must not itself make a network call -
    only calling generate()/generate_structured() should reach the API."""
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-not-a-real-key")
    get_settings.cache_clear()
    try:
        provider = get_llm_provider()
        assert provider.model_name == get_settings().llm_model
    finally:
        get_settings.cache_clear()
