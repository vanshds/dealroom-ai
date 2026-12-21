"""Tests for the document processing pipeline (M6.8) - upload through
embeddings, using the real DB and a temp file storage root."""

from __future__ import annotations

from sqlalchemy import select

from app.models.document_chunk import DocumentChunk
from app.models.document_embedding import DocumentEmbedding
from app.models.document_page import DocumentPage
from app.schemas.company import CompanyCreate
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from tests.pdf_test_helpers import build_corrupt_pdf, build_pdf


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload(db_session, company_id: int, content: bytes, mime_type: str, title: str):
    stored = document_storage.store_file(company_id, content, mime_type)
    document, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type="other",
        title=title,
        file_name="test-file",
        file_hash=stored.file_hash,
        mime_type=mime_type,
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    return document


def test_pipeline_processes_a_document_end_to_end(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Pipeline Co.")
    content = build_pdf(["First page has real text content", "Second page has more content"])
    document = _upload(db_session, company_id, content, "application/pdf", "Test PDF")

    result = process_document(db_session, document.id)

    assert result.status == "processed"
    assert result.processed_at is not None
    assert result.failure_reason is None

    pages = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == document.id)).all()
    assert len(pages) == 2

    chunks = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()
    assert len(chunks) > 0

    chunk_ids = [c.id for c in chunks]
    embeddings = db_session.scalars(
        select(DocumentEmbedding).where(DocumentEmbedding.chunk_id.in_(chunk_ids))
    ).all()
    assert len(embeddings) == len(chunks)
    assert all(e.embedding_dimension == len(e.embedding) for e in embeddings)


def test_reprocessing_is_idempotent_and_does_not_duplicate_rows(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Idempotent Pipeline Co.")
    content = build_pdf(["Some content to chunk and embed"])
    document = _upload(db_session, company_id, content, "application/pdf", "Reprocess Test")

    process_document(db_session, document.id)
    pages_first = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == document.id)).all()
    chunks_first = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()

    process_document(db_session, document.id)
    pages_second = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == document.id)).all()
    chunks_second = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()
    chunk_ids_second = [c.id for c in chunks_second]
    embeddings_second = db_session.scalars(
        select(DocumentEmbedding).where(DocumentEmbedding.chunk_id.in_(chunk_ids_second))
    ).all()

    assert len(pages_second) == len(pages_first)
    assert len(chunks_second) == len(chunks_first)
    assert len(embeddings_second) == len(chunks_second)


def test_failed_extraction_marks_document_failed_with_reason_and_no_orphaned_data(
    db_session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "Failure Pipeline Co.")
    document = _upload(db_session, company_id, build_corrupt_pdf(), "application/pdf", "Corrupt PDF")

    result = process_document(db_session, document.id)

    assert result.status == "failed"
    assert result.failure_reason is not None
    assert result.processed_at is None

    pages = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == document.id)).all()
    chunks = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()
    assert pages == []
    assert chunks == []


def test_txt_document_processes_successfully(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Txt Pipeline Co.")
    document = _upload(db_session, company_id, b"Plain text document content.", "text/plain", "Notes")

    result = process_document(db_session, document.id)

    assert result.status == "processed"
    chunks = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()
    assert len(chunks) == 1
    assert chunks[0].text.strip() == "Plain text document content."
