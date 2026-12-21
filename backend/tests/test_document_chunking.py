"""Tests for document chunking (M6.4)."""

from __future__ import annotations

import pytest

from app.schemas.document_extraction import DocumentPage
from app.services.document_chunking_service import chunk_pages


def _page(page_number: int, text: str) -> DocumentPage:
    return DocumentPage(document_id=1, page_number=page_number, text=text, character_count=len(text))


def test_chunking_is_deterministic_for_the_same_input() -> None:
    pages = [_page(1, "A" * 500), _page(2, "B" * 500)]
    first = chunk_pages(1, pages, chunk_size=200, overlap=50)
    second = chunk_pages(1, pages, chunk_size=200, overlap=50)

    assert [c.text for c in first] == [c.text for c in second]
    assert [c.chunk_hash for c in first] == [c.chunk_hash for c in second]


def test_chunk_indices_are_sequential_and_preserve_order() -> None:
    pages = [_page(1, "word " * 200)]
    chunks = chunk_pages(1, pages, chunk_size=100, overlap=20)

    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    # Reconstructing chunk_index -> text order should match the original text's order.
    assert len(chunks) > 1


def test_chunk_overlap_shares_text_between_consecutive_chunks() -> None:
    pages = [_page(1, "0123456789" * 20)]  # 200 deterministic characters
    chunks = chunk_pages(1, pages, chunk_size=100, overlap=30)

    assert len(chunks) >= 2
    end_of_first = chunks[0].text[-30:]
    start_of_second = chunks[1].text[:30]
    assert end_of_first == start_of_second


def test_every_chunk_maps_back_to_its_document_and_page_range() -> None:
    pages = [_page(1, "first page text " * 20), _page(2, "second page text " * 20)]
    chunks = chunk_pages(document_id=42, pages=pages, chunk_size=150, overlap=20)

    assert all(c.document_id == 42 for c in chunks)
    assert all(1 <= c.page_start <= 2 and 1 <= c.page_end <= 2 for c in chunks)
    assert all(c.page_start <= c.page_end for c in chunks)


def test_chunk_spanning_two_pages_reports_both_in_its_range() -> None:
    pages = [_page(1, "X" * 60), _page(2, "Y" * 60)]
    chunks = chunk_pages(document_id=1, pages=pages, chunk_size=100, overlap=0)

    spanning = [c for c in chunks if c.page_start != c.page_end]
    assert spanning, "expected at least one chunk to span the page boundary"
    assert spanning[0].page_start == 1
    assert spanning[0].page_end == 2


def test_empty_pages_produce_no_chunks() -> None:
    pages = [_page(1, ""), _page(2, "   ")]
    chunks = chunk_pages(1, pages, chunk_size=100, overlap=10)
    assert chunks == []


def test_no_pages_produce_no_chunks() -> None:
    chunks = chunk_pages(1, [], chunk_size=100, overlap=10)
    assert chunks == []


def test_chunk_size_and_overlap_are_configurable() -> None:
    pages = [_page(1, "z" * 1000)]
    small_chunks = chunk_pages(1, pages, chunk_size=100, overlap=0)
    large_chunks = chunk_pages(1, pages, chunk_size=500, overlap=0)

    assert len(small_chunks) > len(large_chunks)


def test_invalid_overlap_configuration_is_rejected() -> None:
    pages = [_page(1, "text")]
    with pytest.raises(ValueError):
        chunk_pages(1, pages, chunk_size=100, overlap=100)
    with pytest.raises(ValueError):
        chunk_pages(1, pages, chunk_size=100, overlap=150)


def test_chunk_hash_reflects_exact_text_content() -> None:
    pages = [_page(1, "consistent text " * 30)]
    chunks = chunk_pages(1, pages, chunk_size=100, overlap=0)

    import hashlib

    for chunk in chunks:
        assert chunk.chunk_hash == hashlib.sha256(chunk.text.encode("utf-8")).hexdigest()


def test_token_count_is_populated() -> None:
    pages = [_page(1, "one two three four five six seven")]
    chunks = chunk_pages(1, pages, chunk_size=1000, overlap=0)

    assert len(chunks) == 1
    assert chunks[0].token_count == 7
