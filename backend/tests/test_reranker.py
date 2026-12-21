from __future__ import annotations

import pytest

from app.schemas.document_retrieval import RetrievalResult
from app.services import reranker_service
from app.services.document_retrieval_service import decompose_query
from app.services.reranker_service import LocalReranker, Reranker, rerank_with_fallback


def _r(cid: int, text: str, score: float = 0.5) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=cid, document_id=1, chunk_index=cid, page_start=1, page_end=1, text=text,
        similarity_score=score, document_title="d", document_type="other", source_reference=None,
    )


def test_local_reranker_promotes_query_term_coverage_over_raw_retrieval_score() -> None:
    candidates = [
        _r(1, "General commentary about the weather and offices.", score=0.9),
        _r(2, "Top customers account for 47% of revenue; customer concentration is high.", score=0.4),
    ]
    out = LocalReranker().rerank("customer concentration revenue", candidates, top_k=2)
    assert [c.chunk_id for c in out] == [2, 1]


def test_local_reranker_is_deterministic_and_only_selects_given_candidates() -> None:
    candidates = [_r(i, f"text {i}", score=0.5) for i in range(5)]
    first = LocalReranker().rerank("anything", candidates, top_k=3)
    second = LocalReranker().rerank("anything", candidates, top_k=3)
    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]
    assert {c.chunk_id for c in first} <= {c.chunk_id for c in candidates}
    assert len(first) == 3


def test_external_reranker_failure_falls_back_to_local_and_reports_reason() -> None:
    class Broken(Reranker):
        name = "cohere"

        def rerank(self, query, candidates, top_k):
            raise RuntimeError("secret-key-abc in message")

    candidates = [_r(1, "revenue growth"), _r(2, "unrelated")]
    out, used, reason = rerank_with_fallback("revenue growth", candidates, 2, reranker=Broken())
    assert used == "local" and out[0].chunk_id == 1
    assert reason == "cohere failed: RuntimeError"
    assert "secret-key" not in reason  # provider message (which could echo credentials) never surfaces


def test_unconfigured_external_provider_uses_local(monkeypatch: pytest.MonkeyPatch) -> None:
    class S:
        reranker_provider = "cohere"
        reranker_api_key = None
        reranker_model = None
        reranker_timeout_seconds = 5

    monkeypatch.setattr(reranker_service, "get_settings", lambda: S())
    assert reranker_service.get_reranker().name == "local"


def test_http_reranker_reorders_by_provider_indices(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fake(reranker_service.CohereReranker):
        def _post(self, query, documents, top_k):
            return [{"index": 1}, {"index": 0}, {"index": 99}]

    out = Fake("k", None, 5).rerank("q", [_r(10, "a"), _r(20, "b")], 5)
    assert [c.chunk_id for c in out] == [20, 10]  # out-of-range index ignored


def test_decompose_query_splits_compound_questions_only() -> None:
    assert decompose_query("What is the revenue?") == ["What is the revenue?"]
    parts = decompose_query("What are the top customers? How long are the contracts?")
    assert len(parts) == 2
    assert decompose_query("What are the risks and what are the mitigants")[0].startswith("What are the risks")
