"""Normalized financial statement records."""

import datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class FinancialStatement(Base):
    __tablename__ = "financial_statements"
    __table_args__ = (
        UniqueConstraint(
            "period_id",
            "statement_type",
            "source",
            "source_reference",
            name="uq_financial_statement_source",
        ),
        CheckConstraint(
            "statement_type IN ('income_statement', 'balance_sheet', 'cash_flow')",
            name="ck_financial_statement_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(
        ForeignKey("financial_periods.id", ondelete="CASCADE"), index=True, nullable=False
    )
    statement_type: Mapped[str] = mapped_column(String(30), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    reported_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    retrieved_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    period = relationship("FinancialPeriod", back_populates="statements")
    values = relationship(
        "FinancialValue",
        back_populates="statement",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
