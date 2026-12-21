"""Deterministic text chunking for retrieval (M6.4).

Chunks are built from a single concatenation of all pages (in extraction
order), sliced with a fixed-size sliding window and overlap - the same
input always produces the same chunks, byte for byte. Every chunk keeps
its page range so provenance is never lost, and no LLM is involved.
"""

from __future__ import annotations

import hashlib

from app.core.config import get_settings
from app.schemas.document_chunk import DocumentChunk
from app.schemas.document_extraction import DocumentPage

_PAGE_SEPARATOR = "\n"


def _chunk_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_pages(
    document_id: int,
    pages: list[DocumentPage],
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[DocumentChunk]:
    settings = get_settings()
    chunk_size = chunk_size if chunk_size is not None else settings.document_chunk_size
    overlap = overlap if overlap is not None else settings.document_chunk_overlap

    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be non-negative and smaller than chunk_size.")

    full_text = ""
    page_spans: list[tuple[int, int, int]] = []  # (page_number, start, end) within full_text
    for page in pages:
        start = len(full_text)
        full_text += page.text
        end = len(full_text)
        page_spans.append((page.page_number, start, end))
        full_text += _PAGE_SEPARATOR

    def pages_for_span(span_start: int, span_end: int) -> tuple[int, int] | None:
        overlapping = [p for p, s, e in page_spans if s < span_end and e > span_start]
        if not overlapping:
            return None
        return min(overlapping), max(overlapping)

    chunks: list[DocumentChunk] = []
    step = chunk_size - overlap
    position = 0
    chunk_index = 0
    text_length = len(full_text)

    while position < text_length:
        window_end = min(position + chunk_size, text_length)
        window_text = full_text[position:window_end]
        stripped = window_text.strip()

        if stripped:
            page_range = pages_for_span(position, window_end)
            if page_range is not None:
                page_start, page_end = page_range
                chunks.append(
                    DocumentChunk(
                        document_id=document_id,
                        chunk_index=chunk_index,
                        page_start=page_start,
                        page_end=page_end,
                        text=window_text,
                        character_count=len(window_text),
                        token_count=len(stripped.split()),
                        chunk_hash=_chunk_hash(window_text),
                    )
                )
                chunk_index += 1

        if window_end >= text_length:
            break
        position += step

    return chunks
