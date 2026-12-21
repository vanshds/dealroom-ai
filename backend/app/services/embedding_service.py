"""Embedding provider abstraction (M6.5).

Chunking and retrieval code depend only on `EmbeddingProvider` /
`get_embedding_provider()`, never on a specific vendor - a real API-backed
provider (e.g. OpenAI) can be added later by implementing the same
interface and switching `EMBEDDING_PROVIDER`, with no change required to
document_chunking_service.py or document_retrieval_service.py.
"""

from __future__ import annotations

import hashlib
import struct
from abc import ABC, abstractmethod

from fastapi import status

from app.core.config import get_settings
from app.core.exceptions import DealRoomError
from app.schemas.embedding import EmbeddingBatchResult, EmbeddingResult


class EmbeddingProviderError(DealRoomError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    detail = "Embedding provider error."


class EmbeddingProvider(ABC):
    model: str
    dimension: int

    @abstractmethod
    def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
        """Embeds one or more texts. Must be deterministic: the same text
        with the same provider/model always yields the same vector."""


class DeterministicDevEmbeddingProvider(EmbeddingProvider):
    """Offline, dependency-free provider for development and tests.

    Not a real semantic embedding model - it derives a unit vector from a
    SHA-256 hash of the input text, so identical text always produces an
    identical vector and different text produces different vectors, without
    any external API call or credential. This is enough to exercise
    storage, retrieval, and ordering logic deterministically; it is not
    intended to produce meaningful semantic similarity.
    """

    def __init__(self, model: str, dimension: int) -> None:
        if dimension <= 0:
            raise EmbeddingProviderError("Embedding dimension must be positive.")
        self.model = model
        self.dimension = dimension

    def _embed_one(self, text: str) -> list[float]:
        values: list[float] = []
        counter = 0
        while len(values) < self.dimension:
            digest = hashlib.sha256(f"{text}:{counter}".encode("utf-8")).digest()
            # Unpack the 32-byte digest as 8 unsigned 32-bit ints, scaled to [-1, 1].
            for chunk in struct.iter_unpack(">I", digest):
                values.append((chunk[0] / 0xFFFFFFFF) * 2 - 1)
                if len(values) >= self.dimension:
                    break
            counter += 1

        magnitude = sum(v * v for v in values) ** 0.5
        if magnitude > 0:
            values = [v / magnitude for v in values]
        return values

    def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
        if not texts:
            raise EmbeddingProviderError("At least one text is required to embed.")
        results = [
            EmbeddingResult(text=text, vector=self._embed_one(text), model=self.model, dimension=self.dimension)
            for text in texts
        ]
        return EmbeddingBatchResult(results=results, model=self.model, dimension=self.dimension)


def get_embedding_provider() -> EmbeddingProvider:
    settings = get_settings()
    provider_name = settings.embedding_provider.lower()

    if provider_name == "dev":
        return DeterministicDevEmbeddingProvider(model=settings.embedding_model, dimension=settings.embedding_dimension)

    raise EmbeddingProviderError(
        f"Embedding provider '{provider_name}' is not implemented. "
        "Only 'dev' (deterministic, offline) is currently available."
    )
