"""Schemas for semantic retrieval (M6.7)."""

from pydantic import BaseModel, Field

from app.schemas.deal_document import DocumentType


class DocumentSearchRequest(BaseModel):
    company_id: int
    query_text: str = Field(min_length=1)
    document_type: DocumentType | None = None
    document_id: int | None = None
    top_k: int = Field(default=10, ge=1, le=100)


class RetrievalResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_index: int
    page_start: int
    page_end: int
    text: str
    similarity_score: float
    document_title: str
    document_type: str
    source_reference: str | None


class DocumentSearchResponse(BaseModel):
    results: list[RetrievalResult]
    query_text: str
    total_results: int
