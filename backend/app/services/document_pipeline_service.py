"""Document processing pipeline (M6.8).

upload (already persisted as a DealDocument, status=uploaded)
  -> file storage read
  -> text extraction
  -> pages persisted
  -> chunking
  -> embeddings
  -> vector persistence
  -> status=processed

Idempotent: reprocessing a document deletes and recreates its pages,
chunks, and embeddings rather than appending to them, so rerunning never
duplicates data. No financial calculation and no LLM call happens anywhere
in this module.
"""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal_document import DealDocument
from app.models.document_chunk import DocumentChunk as DocumentChunkModel
from app.models.document_embedding import DocumentEmbedding
from app.models.document_page import DocumentPage as DocumentPageModel
from app.services import deal_document_service, document_storage
from app.services.document_chunking_service import chunk_pages
from app.services.document_extraction_service import DocumentExtractionError, extract_document
from app.services.embedding_service import EmbeddingProviderError, get_embedding_provider


def _clear_existing_derived_data(db: Session, document_id: int) -> None:
    """Deletes this document's existing pages/chunks (embeddings cascade
    from chunk deletion via the DB FK) so reprocessing starts clean."""
    db.execute(delete(DocumentChunkModel).where(DocumentChunkModel.document_id == document_id))
    db.execute(delete(DocumentPageModel).where(DocumentPageModel.document_id == document_id))
    db.flush()


def process_document(db: Session, document_id: int) -> DealDocument:
    document = deal_document_service.get_document(db, document_id)
    if document.source_reference is None:
        raise NotFoundError(f"Document {document_id} has no stored file to process.")

    document = deal_document_service.mark_processing(db, document)

    try:
        content = document_storage.read_file(document.source_reference)
        extraction = extract_document(document.id, content, document.mime_type)
        chunks = chunk_pages(document.id, extraction.pages)

        _clear_existing_derived_data(db, document.id)

        for page in extraction.pages:
            db.add(
                DocumentPageModel(
                    document_id=document.id,
                    page_number=page.page_number,
                    text=page.text,
                    character_count=page.character_count,
                    extraction_status=page.extraction_status,
                    extraction_error=page.extraction_error,
                )
            )
        db.flush()

        chunk_models: list[DocumentChunkModel] = []
        for chunk in chunks:
            chunk_model = DocumentChunkModel(
                document_id=document.id,
                chunk_index=chunk.chunk_index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                text=chunk.text,
                character_count=chunk.character_count,
                token_count=chunk.token_count,
                chunk_hash=chunk.chunk_hash,
            )
            db.add(chunk_model)
            chunk_models.append(chunk_model)
        db.flush()

        if chunk_models:
            provider = get_embedding_provider()
            batch = provider.embed_batch([c.text for c in chunk_models])
            for chunk_model, embedding_result in zip(chunk_models, batch.results):
                db.add(
                    DocumentEmbedding(
                        chunk_id=chunk_model.id,
                        embedding=embedding_result.vector,
                        embedding_model=embedding_result.model,
                        embedding_dimension=embedding_result.dimension,
                    )
                )
            db.flush()

        db.commit()
        return deal_document_service.mark_processed(db, document)

    except (DocumentExtractionError, EmbeddingProviderError) as exc:
        db.rollback()
        return deal_document_service.mark_failed(db, document, str(exc))
    except Exception as exc:  # noqa: BLE001 - any unexpected failure must still land the document in `failed`, never a false `processed`
        db.rollback()
        return deal_document_service.mark_failed(db, document, f"Unexpected processing error: {exc}")
