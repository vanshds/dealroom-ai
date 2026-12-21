"""Deal document metadata (M6.1).

Metadata only - no extracted text, chunks, or embeddings live here (see
document_page.py, document_chunk.py, document_embedding.py). Kept separate
from the SEC financial tables entirely: a DealDocument never feeds
financial_values, and no financial model references it.
"""

import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DOCUMENT_TYPES = (
    "annual_report",
    "earnings_call",
    "investor_presentation",
    "merger_agreement",
    "management_presentation",
    "due_diligence",
    "other",
)

DOCUMENT_STATUSES = ("uploaded", "processing", "processed", "failed")


class DealDocument(Base):
    __tablename__ = "deal_documents"
    __table_args__ = (
        # Idempotent duplicate detection: the same file re-uploaded for the
        # same company resolves to the same document rather than a new row.
        UniqueConstraint("company_id", "file_hash", name="uq_deal_documents_company_file_hash"),
        CheckConstraint(
            "document_type IN ('annual_report', 'earnings_call', 'investor_presentation', "
            "'merger_agreement', 'management_presentation', 'due_diligence', 'other')",
            name="ck_deal_documents_document_type",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'processing', 'processed', 'failed')",
            name="ck_deal_documents_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    # Nullable: a document is uploaded against a company first (M6 predates
    # Deal); associating it with a specific deal is optional and done
    # afterward, and a document must survive its deal being deleted.
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("deals.id", ondelete="SET NULL"), index=True, nullable=True)

    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # SHA-256 hex digest
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)

    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="uploaded", server_default="uploaded")
    failure_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    uploaded_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
