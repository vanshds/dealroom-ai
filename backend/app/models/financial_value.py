"""Precise financial values attached to statements and line items."""

import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class FinancialValue(Base):
    __tablename__ = "financial_values"
    __table_args__ = (
        UniqueConstraint("statement_id", "line_item_id", name="uq_financial_value_line_item"),
        CheckConstraint("value_type IN ('reported', 'derived')", name="ck_financial_value_type"),
        # A closed, deterministic vocabulary for magnitude - mirrors the
        # standard XBRL/financial-reporting scale words. Prevents drift like
        # "Units"/"units"/"Millions"/"million" all meaning the same thing.
        CheckConstraint(
            "scale IN ('units', 'thousands', 'millions', 'billions')",
            name="ck_financial_value_scale",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    statement_id: Mapped[int] = mapped_column(
        ForeignKey("financial_statements.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_item_id: Mapped[int] = mapped_column(
        ForeignKey("financial_line_items.id"), index=True, nullable=False
    )
    value: Mapped[Decimal] = mapped_column(Numeric(28, 10), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    unit: Mapped[str] = mapped_column(String(50), nullable=False, default="currency", server_default="currency")
    scale: Mapped[str] = mapped_column(String(30), nullable=False, default="units", server_default="units")
    value_type: Mapped[str] = mapped_column(String(20), nullable=False, default="reported", server_default="reported")
    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    statement = relationship("FinancialStatement", back_populates="values")
    line_item = relationship("FinancialLineItem", back_populates="values")
