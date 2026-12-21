"""Semantic retrieval over document chunks via pgvector (M6.7).

Company isolation is enforced in the query itself (a join through
DealDocument filtered on company_id), not as a post-filter - a chunk from
another company is never fetched, let alone returned.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.deal_document import DealDocument
from app.models.document_chunk import DocumentChunk
from app.models.document_embedding import DocumentEmbedding
from app.schemas.document_retrieval import RetrievalResult
from app.services.embedding_service import get_embedding_provider
from app.services.reranker_service import rerank_with_fallback


def semantic_search(
    db: Session,
    *,
    company_id: int,
    query_embedding: list[float],
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    document_ids: list[int] | None = None,
) -> list[RetrievalResult]:
    distance = DocumentEmbedding.embedding.cosine_distance(query_embedding)

    stmt = (
        select(
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.page_start,
            DocumentChunk.page_end,
            DocumentChunk.text,
            DealDocument.title.label("document_title"),
            DealDocument.document_type,
            DealDocument.source_reference,
            distance.label("distance"),
        )
        .join(DocumentEmbedding, DocumentEmbedding.chunk_id == DocumentChunk.id)
        .join(DealDocument, DealDocument.id == DocumentChunk.document_id)
        .where(DealDocument.company_id == company_id)
    )

    if document_type is not None:
        stmt = stmt.where(DealDocument.document_type == document_type)
    if document_id is not None:
        stmt = stmt.where(DocumentChunk.document_id == document_id)
    if document_ids is not None:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))

    # Deterministic ordering: distance first, then chunk_id as a stable
    # tie-breaker so identical-distance results always come back in the
    # same order.
    stmt = stmt.order_by(distance.asc(), DocumentChunk.id.asc()).limit(top_k)

    rows = db.execute(stmt).all()
    return [
        RetrievalResult(
            chunk_id=row.chunk_id,
            document_id=row.document_id,
            chunk_index=row.chunk_index,
            page_start=row.page_start,
            page_end=row.page_end,
            text=row.text,
            similarity_score=1 - float(row.distance),
            document_title=row.document_title,
            document_type=row.document_type,
            source_reference=row.source_reference,
        )
        for row in rows
    ]


_RRF_K = 60  # standard reciprocal-rank-fusion damping constant
_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were what which with does do any".split()
)


def decompose_query(query_text: str) -> list[str]:
    """Splits a compound question ("A? B?" / "A; B" / "A and what B") into
    focused sub-questions so each facet gets its own retrieval. Returns the
    original query alone for a single question. Capped at 3 facets."""
    text = query_text.strip()
    pattern = r"\?\s+|;\s+|\s+and\s+(?=(?:what|how|are|is|does|do|which|who|when)\b)"
    parts = [p.strip(" ?.") for p in re.split(pattern, text, flags=re.I) if p and p.strip(" ?.")]
    if len(parts) <= 1:
        return [text]
    return [p + "?" for p in parts[:3]]


def expand_query(query_text: str) -> list[str]:
    """Deterministic query expansion (no LLM call, so it cannot hit quota or
    add non-determinism): the full question plus a keyword-only variant that
    drops filler words, which matches terse filing language better."""
    variants = [query_text.strip()]
    keywords = [w for w in query_text.replace("?", " ").replace(",", " ").split() if w.lower() not in _STOPWORDS]
    keyword_variant = " ".join(keywords)
    if keyword_variant and keyword_variant.lower() != variants[0].lower():
        variants.append(keyword_variant)
    return variants


def keyword_search(
    db: Session,
    *,
    company_id: int,
    query_text: str,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    document_ids: list[int] | None = None,
) -> list[RetrievalResult]:
    """Lexical (Postgres full-text) retrieval - catches exact terms, names and
    figures that embeddings blur. Same company isolation as semantic_search."""
    tsvector = func.to_tsvector("english", DocumentChunk.text)
    tsquery = func.websearch_to_tsquery("english", query_text)
    rank = func.ts_rank(tsvector, tsquery)
    stmt = (
        select(
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.page_start,
            DocumentChunk.page_end,
            DocumentChunk.text,
            DealDocument.title.label("document_title"),
            DealDocument.document_type,
            DealDocument.source_reference,
            rank.label("rank"),
        )
        .join(DealDocument, DealDocument.id == DocumentChunk.document_id)
        .where(DealDocument.company_id == company_id, tsvector.op("@@")(tsquery))
    )
    if document_type is not None:
        stmt = stmt.where(DealDocument.document_type == document_type)
    if document_id is not None:
        stmt = stmt.where(DocumentChunk.document_id == document_id)
    if document_ids is not None:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))
    stmt = stmt.order_by(rank.desc(), DocumentChunk.id.asc()).limit(top_k)
    return [
        RetrievalResult(
            chunk_id=r.chunk_id, document_id=r.document_id, chunk_index=r.chunk_index,
            page_start=r.page_start, page_end=r.page_end, text=r.text,
            similarity_score=float(r.rank), document_title=r.document_title,
            document_type=r.document_type, source_reference=r.source_reference,
        )
        for r in db.execute(stmt).all()
    ]


def fuse_rankings(rankings: list[list[RetrievalResult]], top_k: int) -> list[RetrievalResult]:
    """Reciprocal rank fusion: a chunk ranked well by several retrievers/query
    variants beats one ranked first by only one. Ties broken by chunk_id for
    deterministic output. similarity_score keeps the best semantic score seen."""
    scores: dict[int, float] = {}
    best: dict[int, RetrievalResult] = {}
    for ranking in rankings:
        for rank, result in enumerate(ranking):
            scores[result.chunk_id] = scores.get(result.chunk_id, 0.0) + 1.0 / (_RRF_K + rank + 1)
            if result.chunk_id not in best:
                best[result.chunk_id] = result
    ordered = sorted(scores, key=lambda cid: (-scores[cid], cid))[:top_k]
    return [best[cid] for cid in ordered]


def search_by_text(
    db: Session,
    *,
    company_id: int,
    query_text: str,
    document_type: str | None = None,
    document_id: int | None = None,
    top_k: int = 10,
    document_ids: list[int] | None = None,
) -> list[RetrievalResult]:
    """Hybrid retrieval: semantic + lexical search over expanded query
    variants, fused with reciprocal rank fusion. Semantic search runs
    first and always; the lexical leg only adds recall."""
    provider = get_embedding_provider()
    variants: list[str] = []
    for facet in decompose_query(query_text):
        for variant in expand_query(facet):
            if variant not in variants:
                variants.append(variant)
    batch = provider.embed_batch(variants)
    pool = max(top_k * 2, 20)
    rankings: list[list[RetrievalResult]] = []
    for variant, embedded in zip(variants, batch.results):
        rankings.append(
            semantic_search(
                db, company_id=company_id, query_embedding=embedded.vector,
                document_type=document_type, document_id=document_id, top_k=pool, document_ids=document_ids,
            )
        )
        rankings.append(
            keyword_search(
                db, company_id=company_id, query_text=variant,
                document_type=document_type, document_id=document_id, top_k=pool, document_ids=document_ids,
            )
        )
    candidates = fuse_rankings(rankings, pool)
    reranked, _reranker_used, _fallback_reason = rerank_with_fallback(query_text, candidates, top_k)
    return reranked
