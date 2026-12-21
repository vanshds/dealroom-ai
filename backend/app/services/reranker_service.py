"""Reranking stage for the RAG pipeline.

Retrieval (semantic + lexical, fused) produces a candidate pool; a reranker
reorders that pool by query relevance before the top-k becomes LLM evidence.

- LocalReranker: deterministic, dependency-free (query-term coverage, phrase
  matches, and the retrieval score). Used in dev/tests and as the automatic
  fallback - an unavailable external reranker never makes search unusable.
- CohereReranker / VoyageReranker: thin httpx adapters, selected purely by
  configuration (RERANKER_PROVIDER / RERANKER_API_KEY / RERANKER_MODEL).
  API keys stay server-side and are never logged or returned.
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod

import httpx

from app.core.config import get_settings
from app.schemas.document_retrieval import RetrievalResult

logger = logging.getLogger(__name__)

_WORD = re.compile(r"[a-z0-9$%.]+")
_STOP = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were what which with does do any".split()
)


def _terms(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.lower()) if t not in _STOP and len(t) > 1]


class Reranker(ABC):
    name: str

    @abstractmethod
    def rerank(self, query: str, candidates: list[RetrievalResult], top_k: int) -> list[RetrievalResult]:
        """Return up to top_k candidates, best first. Must only reorder/select
        the given candidates - never invent or alter evidence."""


class LocalReranker(Reranker):
    name = "local"

    def rerank(self, query: str, candidates: list[RetrievalResult], top_k: int) -> list[RetrievalResult]:
        query_terms = _terms(query)
        if not query_terms or not candidates:
            return candidates[:top_k]
        unique_terms = list(dict.fromkeys(query_terms))
        bigrams = [" ".join(pair) for pair in zip(query_terms, query_terms[1:])]
        max_score = max((c.similarity_score for c in candidates), default=0.0) or 1.0

        def score(candidate: RetrievalResult) -> float:
            text = candidate.text.lower()
            candidate_terms = set(_terms(text))
            coverage = sum(1 for t in unique_terms if t in candidate_terms) / len(unique_terms)
            phrase = sum(1 for b in bigrams if b in text) / len(bigrams) if bigrams else 0.0
            retrieval = max(candidate.similarity_score, 0.0) / max_score
            return 0.5 * coverage + 0.25 * phrase + 0.25 * retrieval

        ranked = sorted(candidates, key=lambda c: (-score(c), c.chunk_id))
        return ranked[:top_k]


class _HttpReranker(Reranker):
    url: str
    default_model: str

    def __init__(self, api_key: str, model: str | None, timeout: int) -> None:
        self._api_key = api_key
        self._model = model or self.default_model
        self._timeout = timeout

    def _post(self, query: str, documents: list[str], top_k: int) -> list[dict]:
        raise NotImplementedError

    def rerank(self, query: str, candidates: list[RetrievalResult], top_k: int) -> list[RetrievalResult]:
        if not candidates:
            return []
        results = self._post(query, [c.text for c in candidates], top_k)
        ordered: list[RetrievalResult] = []
        seen: set[int] = set()
        for item in results:
            index = item.get("index")
            if isinstance(index, int) and 0 <= index < len(candidates) and index not in seen:
                ordered.append(candidates[index])
                seen.add(index)
        if not ordered:
            raise ValueError("reranker returned no usable results")
        return ordered[:top_k]


class CohereReranker(_HttpReranker):
    name = "cohere"
    url = "https://api.cohere.com/v2/rerank"
    default_model = "rerank-v3.5"

    def _post(self, query: str, documents: list[str], top_k: int) -> list[dict]:
        response = httpx.post(
            self.url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"model": self._model, "query": query, "documents": documents, "top_n": top_k},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json().get("results", [])


class VoyageReranker(_HttpReranker):
    name = "voyage"
    url = "https://api.voyageai.com/v1/rerank"
    default_model = "rerank-2"

    def _post(self, query: str, documents: list[str], top_k: int) -> list[dict]:
        response = httpx.post(
            self.url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"model": self._model, "query": query, "documents": documents, "top_k": top_k},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json().get("data", [])


def get_reranker() -> Reranker:
    settings = get_settings()
    provider = (settings.reranker_provider or "local").lower()
    if provider in ("cohere", "voyage"):
        if not settings.reranker_api_key:
            logger.warning("RERANKER_PROVIDER=%s but no RERANKER_API_KEY; using local reranker", provider)
            return LocalReranker()
        cls = CohereReranker if provider == "cohere" else VoyageReranker
        return cls(settings.reranker_api_key, settings.reranker_model, settings.reranker_timeout_seconds)
    return LocalReranker()


def rerank_with_fallback(
    query: str, candidates: list[RetrievalResult], top_k: int, reranker: Reranker | None = None
) -> tuple[list[RetrievalResult], str, str | None]:
    """Returns (results, reranker_used, fallback_reason). An external
    reranker failure degrades to the local reranker and reports why - it
    never raises and never returns fewer candidates than the fallback would."""
    reranker = reranker or get_reranker()
    try:
        return reranker.rerank(query, candidates, top_k), reranker.name, None
    except Exception as exc:  # noqa: BLE001 - any external failure must degrade, not break search
        # Log only the exception type: provider errors can echo request headers.
        logger.warning("reranker %s failed (%s); falling back to local", reranker.name, type(exc).__name__)
        return LocalReranker().rerank(query, candidates, top_k), "local", f"{reranker.name} failed: {type(exc).__name__}"
