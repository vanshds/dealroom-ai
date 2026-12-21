"""Financial reporting periods linked to Company."""

import datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class FinancialPeriod(Base):
    __tablename__ = "financial_periods"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "fiscal_year",
            "fiscal_period",
            "period_start",
            "period_end",
            name="uq_financial_period_identity",
        ),
        CheckConstraint(
            "period_type IN ('annual', 'quarterly')",
            name="ck_financial_period_type",
        ),
        CheckConstraint("period_end >= period_start", name="ck_financial_period_dates"),
        CheckConstraint(
            "(period_type = 'annual' AND fiscal_period = 'FY') OR "
            "(period_type = 'quarterly' AND fiscal_period IN ('Q1', 'Q2', 'Q3', 'Q4'))",
            name="ck_financial_period_label",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    fiscal_period: Mapped[str] = mapped_column(String(10), nullable=False)
    period_type: Mapped[str] = mapped_column(String(20), nullable=False)
    period_start: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    period_end: Mapped[datetime.date] = mapped_column(Date, index=True, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    company = relationship("Company", back_populates="financial_periods")
    statements = relationship(
        "FinancialStatement",
        back_populates="period",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
