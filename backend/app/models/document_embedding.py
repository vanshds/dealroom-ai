"""Vector embeddings for document chunks (M6.6).

Stored entirely separately from the SEC financial tables - an embedding is
retrieval infrastructure, never a financial value. `embedding_dimension`
and `embedding_model` are stored alongside the vector itself so provenance
(which provider/model produced this vector) is never lost, even though the
pgvector column's dimension is fixed at the schema level (see the
migration and docs/architecture/m6-document-intelligence.md's "known
limitations" for why re-embedding at a different dimension needs a new
migration).
"""

import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

EMBEDDING_DIMENSION = 384  # must match the Vector() column width below and Settings.embedding_dimension


class DocumentEmbedding(Base):
    __tablename__ = "document_embeddings"
    __table_args__ = (
        # One embedding per (chunk, model): re-embedding with a different
        # model adds a row rather than overwriting provenance; re-embedding
        # with the same model during reprocessing replaces it (see
        # document_pipeline_service's delete-then-recreate idempotency).
        UniqueConstraint("chunk_id", "embedding_model", name="uq_document_embeddings_chunk_model"),
        # HNSW index for cosine-distance similarity search. Declared here so
        # `alembic check` recognizes the hand-written index the migration
        # creates via raw SQL (autogenerate does not emit pgvector index
        # DDL itself, but it does compare declared vs. reflected indexes).
        Index(
            "ix_document_embeddings_embedding_cosine",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    chunk_id: Mapped[int] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="CASCADE"), index=True, nullable=False
    )

    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSION), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
