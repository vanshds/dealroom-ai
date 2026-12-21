"""Schemas for the embedding provider abstraction (M6.5)."""

from pydantic import BaseModel


class EmbeddingResult(BaseModel):
    text: str
    vector: list[float]
    model: str
    dimension: int


class EmbeddingBatchResult(BaseModel):
    results: list[EmbeddingResult]
    model: str
    dimension: int
