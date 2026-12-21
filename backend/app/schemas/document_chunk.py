"""Schemas for document chunks (M6.4)."""

from pydantic import BaseModel, ConfigDict


class DocumentChunk(BaseModel):
    document_id: int
    chunk_index: int
    page_start: int
    page_end: int
    text: str
    character_count: int
    token_count: int | None
    chunk_hash: str


class DocumentChunkRead(DocumentChunk):
    model_config = ConfigDict(from_attributes=True)

    id: int
