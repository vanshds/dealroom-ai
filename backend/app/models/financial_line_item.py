"""Extensible normalized financial line-item catalog."""

import datetime

from sqlalchemy import CheckConstraint, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class FinancialLineItem(Base):
    __tablename__ = "financial_line_items"
    __table_args__ = (
        UniqueConstraint("statement_type", "code", name="uq_financial_line_item_code"),
        CheckConstraint(
            "statement_type IN ('income_statement', 'balance_sheet', 'cash_flow')",
            name="ck_financial_line_item_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    statement_type: Mapped[str] = mapped_column(String(30), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    values = relationship("FinancialValue", back_populates="line_item")
