"""Company ORM model.

The Company is the foundational entity for the deal-intelligence workflow -
target screening, comps, and eventually the AI deal analyst all key off of
it. Nothing here is specific to any single workflow stage.
"""

import datetime

from sqlalchemy import Boolean, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        # A ticker is only unique per exchange (the same symbol can exist on
        # multiple exchanges); NULL ticker/exchange (private companies) are
        # each treated as distinct by Postgres, so this doesn't collide them.
        UniqueConstraint("ticker", "exchange", name="uq_companies_ticker_exchange"),
        UniqueConstraint("source", "source_company_id", name="uq_companies_source_company_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    legal_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    ticker: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    exchange: Mapped[str | None] = mapped_column(String(50), nullable=True)
    country: Mapped[str] = mapped_column(String(2), nullable=False, index=True)
    sector: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false", index=True)
    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_company_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    financial_periods = relationship(
        "FinancialPeriod",
        back_populates="company",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    deals_as_buyer = relationship(
        "Deal",
        foreign_keys="Deal.buyer_company_id",
        back_populates="buyer_company",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    deals_as_target = relationship(
        "Deal",
        foreign_keys="Deal.target_company_id",
        back_populates="target_company",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
