"""Tests for text extraction (M6.3)."""

from __future__ import annotations

import io

import docx
import pytest

from app.services.document_extraction_service import (
    DocumentExtractionError,
    extract_docx,
    extract_document,
    extract_pdf,
    extract_txt,
)
from tests.pdf_test_helpers import build_corrupt_pdf, build_pdf


def _build_docx(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# --- PDF ---


def test_pdf_extraction_preserves_page_number_text_and_order() -> None:
    pdf_bytes = build_pdf(["Page one text", "Page two text", "Page three text"])
    pages = extract_pdf(document_id=1, content=pdf_bytes)

    assert [p.page_number for p in pages] == [1, 2, 3]
    assert pages[0].text.strip() == "Page one text"
    assert pages[1].text.strip() == "Page two text"
    assert pages[2].text.strip() == "Page three text"
    assert all(p.document_id == 1 for p in pages)


def test_pdf_extraction_handles_empty_page_without_dropping_it() -> None:
    pdf_bytes = build_pdf(["Some text", "", "More text"])
    pages = extract_pdf(document_id=1, content=pdf_bytes)

    assert len(pages) == 3
    assert pages[1].text == ""
    assert pages[1].character_count == 0
    assert pages[1].extraction_status == "text"  # empty is not the same as failed


def test_corrupt_pdf_raises_extraction_error_with_reason() -> None:
    with pytest.raises(DocumentExtractionError):
        extract_pdf(document_id=1, content=build_corrupt_pdf())


# --- TXT ---


def test_txt_extraction_returns_single_page_with_full_text() -> None:
    content = "Line one\nLine two\nLine three".encode("utf-8")
    pages = extract_txt(document_id=2, content=content)

    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert pages[0].text == "Line one\nLine two\nLine three"
    assert pages[0].character_count == len(pages[0].text)


def test_txt_extraction_rejects_undecodable_bytes() -> None:
    with pytest.raises(DocumentExtractionError):
        extract_txt(document_id=2, content=b"\xff\xfe\x00invalid utf-8 \x80\x81")


# --- DOCX ---


def test_docx_extraction_joins_paragraphs_in_order() -> None:
    content = _build_docx(["First paragraph", "Second paragraph", "Third paragraph"])
    pages = extract_docx(document_id=3, content=content)

    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert pages[0].text == "First paragraph\nSecond paragraph\nThird paragraph"


def test_docx_extraction_handles_empty_document() -> None:
    content = _build_docx([])
    pages = extract_docx(document_id=3, content=content)

    assert len(pages) == 1
    assert pages[0].text == ""
    assert pages[0].character_count == 0


# --- Dispatch ---


def test_extract_document_dispatches_by_mime_type() -> None:
    pdf_result = extract_document(1, build_pdf(["hello"]), "application/pdf")
    assert pdf_result.document_id == 1
    assert len(pdf_result.pages) == 1

    txt_result = extract_document(2, b"plain text", "text/plain")
    assert len(txt_result.pages) == 1

    docx_result = extract_document(
        3, _build_docx(["doc text"]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert len(docx_result.pages) == 1


def test_extract_document_rejects_unsupported_mime_type() -> None:
    with pytest.raises(DocumentExtractionError):
        extract_document(1, b"data", "image/png")
