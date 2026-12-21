"""Text extraction for uploaded documents (M6.3).

PDF and DOCX extraction use pypdf / python-docx respectively - both purely
deterministic parsers, no LLM and no OCR. A page/document that yields no
extractable text (e.g. a scanned image PDF) is recorded as empty
(character_count=0), never silently dropped and never fabricated.
"""

from __future__ import annotations

import io

import docx
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.schemas.document_extraction import DocumentExtractionResult, DocumentPage

SUPPORTED_MIME_TYPES = (
    "application/pdf",
    "text/plain",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
)


class DocumentExtractionError(Exception):
    """Raised when a document's text cannot be extracted at all.

    Carries a human-readable reason so the caller (the processing
    pipeline) can mark the document `failed` with a useful explanation
    rather than leaving it stuck or falsely marked processed.
    """


def extract_pdf(document_id: int, content: bytes) -> list[DocumentPage]:
    try:
        reader = PdfReader(io.BytesIO(content))
    except PdfReadError as exc:
        raise DocumentExtractionError(f"Could not read PDF: {exc}") from exc

    if len(reader.pages) == 0:
        raise DocumentExtractionError("PDF contains no pages.")

    pages: list[DocumentPage] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
            pages.append(
                DocumentPage(document_id=document_id, page_number=index, text=text, character_count=len(text))
            )
        except Exception as exc:  # noqa: BLE001 - a single unreadable page must not fail the whole document
            pages.append(
                DocumentPage(
                    document_id=document_id,
                    page_number=index,
                    text="",
                    character_count=0,
                    extraction_status="extraction_error",
                    extraction_error=str(exc),
                )
            )
    return pages


def extract_txt(document_id: int, content: bytes) -> list[DocumentPage]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentExtractionError(f"Could not decode text file as UTF-8: {exc}") from exc

    return [DocumentPage(document_id=document_id, page_number=1, text=text, character_count=len(text))]


def _docx_text_in_order(document) -> str:
    """Paragraphs AND tables in document order. Table rows are rendered as
    pipe-delimited lines ("Revenue | 9,000 | 9,500") so table figures stay
    searchable and available to table-aware claim extraction."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    lines: list[str] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            lines.append(Paragraph(child, document).text)
        elif tag == "tbl":
            lines.append("")
            for row in Table(child, document).rows:
                cells = []
                for cell in row.cells:
                    text = " ".join(cell.text.split())
                    if not cells or cells[-1] != text or not text:  # merged cells repeat their text
                        cells.append(text)
                lines.append("| " + " | ".join(cells) + " |")
            lines.append("")
    return "\n".join(lines)


def extract_docx(document_id: int, content: bytes) -> list[DocumentPage]:
    """DOCX has no fixed pagination model (page breaks depend on rendering,
    not the file format), so the whole document is treated as one page.
    This is a documented limitation, not a fabrication - the text itself is
    extracted completely and in order."""
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:  # noqa: BLE001 - python-docx raises varied, undocumented exception types
        raise DocumentExtractionError(f"Could not read DOCX: {exc}") from exc

    text = _docx_text_in_order(document)
    return [DocumentPage(document_id=document_id, page_number=1, text=text, character_count=len(text))]


def extract_document(document_id: int, content: bytes, mime_type: str) -> DocumentExtractionResult:
    if mime_type == "application/pdf":
        pages = extract_pdf(document_id, content)
    elif mime_type == "text/plain":
        pages = extract_txt(document_id, content)
    elif mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        pages = extract_docx(document_id, content)
    else:
        raise DocumentExtractionError(f"Unsupported MIME type for extraction: {mime_type}")

    return DocumentExtractionResult(document_id=document_id, pages=pages)
