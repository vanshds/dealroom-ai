"""Business logic for deal document metadata (M6.1).

Metadata only: no file bytes, no extraction, no embeddings. See
document_storage.py, document_extraction_service.py, and
document_pipeline_service.py for those stages.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_document import DealDocument


def find_by_hash(db: Session, company_id: int, file_hash: str) -> DealDocument | None:
    stmt = select(DealDocument).where(
        DealDocument.company_id == company_id, DealDocument.file_hash == file_hash
    )
    return db.scalars(stmt).first()


def create_document(
    db: Session,
    *,
    company_id: int,
    document_type: str,
    title: str,
    file_name: str,
    file_hash: str,
    mime_type: str,
    file_size: int,
    source: str | None,
    source_reference: str | None,
    deal_id: int | None = None,
) -> tuple[DealDocument, bool]:
    """Creates a document, or returns the existing one for the same
    (company_id, file_hash) - idempotent duplicate detection per M6.1.
    Returns (document, created). `deal_id` is optional: a document belongs
    to a company regardless, and may additionally be scoped to one deal."""
    existing = find_by_hash(db, company_id, file_hash)
    if existing is not None:
        return existing, False

    document = DealDocument(
        company_id=company_id,
        document_type=document_type,
        title=title,
        file_name=file_name,
        file_hash=file_hash,
        mime_type=mime_type,
        file_size=file_size,
        source=source,
        source_reference=source_reference,
        status="uploaded",
        deal_id=deal_id,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document, True


def get_document(db: Session, document_id: int) -> DealDocument:
    document = db.get(DealDocument, document_id)
    if document is None:
        raise NotFoundError(f"Document {document_id} not found.")
    return document


def list_documents(
    db: Session,
    *,
    company_id: int | None = None,
    document_type: str | None = None,
    deal_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[DealDocument], int]:
    stmt = select(DealDocument)
    if company_id is not None:
        stmt = stmt.where(DealDocument.company_id == company_id)
    if document_type is not None:
        stmt = stmt.where(DealDocument.document_type == document_type)
    if deal_id is not None:
        stmt = stmt.where(DealDocument.deal_id == deal_id)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    stmt = stmt.order_by(DealDocument.id).offset((page - 1) * page_size).limit(page_size)
    items = list(db.scalars(stmt).all())
    return items, total


def link_document_to_deal(db: Session, document_id: int, deal_id: int) -> DealDocument:
    document = get_document(db, document_id)
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    if document.company_id not in (deal.buyer_company_id, deal.target_company_id):
        raise ValueError(
            f"Document {document_id} belongs to company {document.company_id}, "
            f"which is neither the buyer nor the target of deal {deal_id}."
        )
    document.deal_id = deal_id
    db.commit()
    db.refresh(document)
    return document


def unlink_document_from_deal(db: Session, document_id: int) -> DealDocument:
    document = get_document(db, document_id)
    document.deal_id = None
    db.commit()
    db.refresh(document)
    return document


def mark_processing(db: Session, document: DealDocument) -> DealDocument:
    document.status = "processing"
    document.failure_reason = None
    db.commit()
    db.refresh(document)
    return document


def mark_processed(db: Session, document: DealDocument) -> DealDocument:
    document.status = "processed"
    document.failure_reason = None
    document.processed_at = func.now()
    db.commit()
    db.refresh(document)
    return document


def mark_failed(db: Session, document: DealDocument, reason: str) -> DealDocument:
    document.status = "failed"
    document.failure_reason = reason
    db.commit()
    db.refresh(document)
    return document
