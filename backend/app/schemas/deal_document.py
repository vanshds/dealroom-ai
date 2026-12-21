"""Pydantic schemas for the Deal Document API contract (M6.1)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DocumentType = Literal[
    "annual_report",
    "earnings_call",
    "investor_presentation",
    "merger_agreement",
    "management_presentation",
    "due_diligence",
    "other",
]

DocumentStatus = Literal["uploaded", "processing", "processed", "failed"]


class DealDocumentCreate(BaseModel):
    company_id: int
    document_type: DocumentType
    title: str = Field(min_length=1, max_length=255)
    source: str | None = Field(default=None, max_length=100)
    source_reference: str | None = Field(default=None, max_length=500)


class DealDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    deal_id: int | None = None
    document_type: str
    title: str
    file_name: str
    file_hash: str
    mime_type: str
    file_size: int
    source: str | None
    source_reference: str | None
    status: str
    failure_reason: str | None
    uploaded_at: datetime
    processed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DealDocumentListResponse(BaseModel):
    items: list[DealDocumentRead]
    total: int
    page: int
    page_size: int
    pages: int
