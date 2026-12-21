"""Schemas for extracted document text (M6.3)."""

from pydantic import BaseModel, ConfigDict


class DocumentPage(BaseModel):
    document_id: int
    page_number: int
    text: str
    character_count: int
    extraction_status: str = "text"  # "text" or "extraction_error"
    extraction_error: str | None = None


class DocumentPageRead(DocumentPage):
    model_config = ConfigDict(from_attributes=True)

    id: int


class DocumentExtractionResult(BaseModel):
    document_id: int
    pages: list[DocumentPage]
