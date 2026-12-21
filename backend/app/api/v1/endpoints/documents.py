"""Deal Document API endpoints (M6.9).

Thin by design: file storage, extraction, chunking, embedding, and
retrieval logic all live in app.services.* - this module only shapes HTTP
requests/responses around them.
"""

from math import ceil

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.exceptions import ValidationFailedError
from app.models.document_chunk import DocumentChunk as DocumentChunkModel
from app.models.document_page import DocumentPage as DocumentPageModel
from app.schemas.deal_document import DealDocumentListResponse, DealDocumentRead, DocumentType
from app.schemas.document_chunk import DocumentChunkRead
from app.schemas.document_extraction import DocumentPageRead
from app.schemas.document_retrieval import DocumentSearchRequest, DocumentSearchResponse
from app.services import deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.document_retrieval_service import search_by_text

router = APIRouter()


@router.post("", response_model=DealDocumentRead, status_code=201)
async def upload_document(
    db: Session = Depends(get_db),
    file: UploadFile = File(...),
    company_id: int = Form(...),
    document_type: DocumentType = Form(...),
    title: str = Form(...),
    source: str | None = Form(default=None),
    source_reference: str | None = Form(default=None),
    deal_id: int | None = Form(default=None),
) -> DealDocumentRead:
    content = await file.read()
    stored = document_storage.store_file(company_id, content, file.content_type or "application/octet-stream")

    document, _created = deal_document_service.create_document(
        db,
        company_id=company_id,
        document_type=document_type,
        title=title,
        file_name=file.filename or "unknown",
        file_hash=stored.file_hash,
        mime_type=file.content_type or "application/octet-stream",
        file_size=stored.file_size,
        source=source,
        source_reference=stored.storage_path,
        deal_id=deal_id,
    )
    return document


@router.get("/{document_id}", response_model=DealDocumentRead)
def get_document(document_id: int, db: Session = Depends(get_db)) -> DealDocumentRead:
    return deal_document_service.get_document(db, document_id)


@router.get("", response_model=DealDocumentListResponse)
def list_documents(
    db: Session = Depends(get_db),
    company_id: int | None = Query(default=None),
    document_type: DocumentType | None = Query(default=None),
    deal_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> DealDocumentListResponse:
    items, total = deal_document_service.list_documents(
        db, company_id=company_id, document_type=document_type, deal_id=deal_id, page=page, page_size=page_size
    )
    return DealDocumentListResponse(
        items=items, total=total, page=page, page_size=page_size, pages=ceil(total / page_size) if total else 0
    )


@router.post("/{document_id}/process", response_model=DealDocumentRead)
def process_document_endpoint(document_id: int, db: Session = Depends(get_db)) -> DealDocumentRead:
    return process_document(db, document_id)


class LinkDealRequest(BaseModel):
    deal_id: int


@router.post("/{document_id}/link-deal", response_model=DealDocumentRead)
def link_document_to_deal(document_id: int, payload: LinkDealRequest, db: Session = Depends(get_db)) -> DealDocumentRead:
    try:
        return deal_document_service.link_document_to_deal(db, document_id, payload.deal_id)
    except ValueError as exc:
        raise ValidationFailedError(str(exc)) from exc


@router.post("/{document_id}/unlink-deal", response_model=DealDocumentRead)
def unlink_document_from_deal(document_id: int, db: Session = Depends(get_db)) -> DealDocumentRead:
    return deal_document_service.unlink_document_from_deal(db, document_id)


@router.get("/{document_id}/pages", response_model=list[DocumentPageRead])
def get_document_pages(document_id: int, db: Session = Depends(get_db)) -> list[DocumentPageModel]:
    deal_document_service.get_document(db, document_id)  # 404s if the document itself doesn't exist
    stmt = (
        select(DocumentPageModel)
        .where(DocumentPageModel.document_id == document_id)
        .order_by(DocumentPageModel.page_number)
    )
    return list(db.scalars(stmt).all())


@router.get("/{document_id}/chunks", response_model=list[DocumentChunkRead])
def get_document_chunks(document_id: int, db: Session = Depends(get_db)) -> list[DocumentChunkModel]:
    deal_document_service.get_document(db, document_id)  # 404s if the document itself doesn't exist
    stmt = (
        select(DocumentChunkModel)
        .where(DocumentChunkModel.document_id == document_id)
        .order_by(DocumentChunkModel.chunk_index)
    )
    return list(db.scalars(stmt).all())


@router.post("/search", response_model=DocumentSearchResponse)
def search_documents(payload: DocumentSearchRequest, db: Session = Depends(get_db)) -> DocumentSearchResponse:
    results = search_by_text(
        db,
        company_id=payload.company_id,
        query_text=payload.query_text,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )
    return DocumentSearchResponse(results=results, query_text=payload.query_text, total_results=len(results))
