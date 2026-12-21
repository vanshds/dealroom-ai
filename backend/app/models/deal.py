"""Persistent deal entity for the M&A workflow."""

import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Deal(Base):
    __tablename__ = "deals"
    __table_args__ = (
        CheckConstraint(
            "deal_type IN ('buy_side', 'sell_side', 'merger_of_equals', 'other')",
            name="ck_deals_deal_type",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'closed', 'archived')",
            name="ck_deals_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    deal_type: Mapped[str] = mapped_column(String(50), nullable=False, default="buy_side")
    buyer_company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    target_company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft")
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    buyer_company = relationship("Company", foreign_keys=[buyer_company_id], back_populates="deals_as_buyer")
    target_company = relationship("Company", foreign_keys=[target_company_id], back_populates="deals_as_target")
