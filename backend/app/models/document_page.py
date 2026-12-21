"""Extracted document pages (M6.3).

Persisted (not just an in-memory representation) so page-level provenance
survives across requests and reprocessing is idempotent: rerunning
extraction replaces a document's pages rather than accumulating duplicates.
"""

import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number", name="uq_document_pages_document_page_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("deal_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )

    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    character_count: Mapped[int] = mapped_column(Integer, nullable=False)

    # "text" or "extraction_error" - an empty/failed page's text stays "" and
    # is never fabricated; extraction_error records why, if extraction
    # itself raised for just this page rather than failing the whole document.
    extraction_status: Mapped[str] = mapped_column(String(20), nullable=False, default="text", server_default="text")
    extraction_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
