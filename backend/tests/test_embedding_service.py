"""Tests for the embedding provider abstraction (M6.5)."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.services.embedding_service import (
    DeterministicDevEmbeddingProvider,
    EmbeddingProviderError,
    get_embedding_provider,
)


def test_dev_provider_is_deterministic_for_the_same_text() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=16)
    first = provider.embed_batch(["hello world"])
    second = provider.embed_batch(["hello world"])

    assert first.results[0].vector == second.results[0].vector


def test_dev_provider_produces_different_vectors_for_different_text() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=16)
    result = provider.embed_batch(["text one", "text two"])

    assert result.results[0].vector != result.results[1].vector


def test_dev_provider_respects_configured_dimension() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=32)
    result = provider.embed_batch(["some text"])

    assert len(result.results[0].vector) == 32
    assert result.results[0].dimension == 32


def test_dev_provider_supports_batch_embedding() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=8)
    texts = ["a", "b", "c", "d"]
    result = provider.embed_batch(texts)

    assert len(result.results) == 4
    assert [r.text for r in result.results] == texts


def test_dev_provider_rejects_empty_batch() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=8)
    with pytest.raises(EmbeddingProviderError):
        provider.embed_batch([])


def test_dev_provider_rejects_non_positive_dimension() -> None:
    with pytest.raises(EmbeddingProviderError):
        DeterministicDevEmbeddingProvider(model="test-model", dimension=0)


def test_get_embedding_provider_returns_dev_provider_by_default() -> None:
    provider = get_embedding_provider()
    assert isinstance(provider, DeterministicDevEmbeddingProvider)
    assert provider.model == get_settings().embedding_model
    assert provider.dimension == get_settings().embedding_dimension


def test_get_embedding_provider_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    get_settings.cache_clear()
    try:
        with pytest.raises(EmbeddingProviderError):
            get_embedding_provider()
    finally:
        get_settings.cache_clear()


def test_embedding_vectors_are_unit_normalized() -> None:
    provider = DeterministicDevEmbeddingProvider(model="test-model", dimension=64)
    vector = provider.embed_batch(["normalize me"]).results[0].vector
    magnitude = sum(v * v for v in vector) ** 0.5
    assert magnitude == pytest.approx(1.0, abs=1e-9)
