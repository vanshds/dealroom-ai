"""Market data models for Phase A.

Contains Security Identity, Market Prices, Shares History, Corporate Actions,
Market Snapshots, and Market Data Provenance.
"""

import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Index,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base


class Security(Base):
    __tablename__ = "securities"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    security_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    ticker: Mapped[str | None] = mapped_column(String(20), index=True)
    exchange: Mapped[str | None] = mapped_column(String(50))
    cik: Mapped[str | None] = mapped_column(String(20))
    provider_symbol: Mapped[str | None] = mapped_column(String(50))
    isin: Mapped[str | None] = mapped_column(String(12), index=True)
    cusip: Mapped[str | None] = mapped_column(String(9), index=True)
    
    start_date: Mapped[datetime.date | None] = mapped_column(Date)
    end_date: Mapped[datetime.date | None] = mapped_column(Date)
    active_flag: Mapped[bool] = mapped_column(Boolean, default=True)
    
    mapping_confidence: Mapped[str | None] = mapped_column(String(50))
    mapping_source: Mapped[str | None] = mapped_column(String(100))
    
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    company = relationship("Company")


class MarketPrice(Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        UniqueConstraint("security_id", "price_date", "provider_name", name="uq_market_prices_security_date_provider"),
        Index("ix_market_prices_security_date", "security_id", "price_date"),
        Index("ix_market_prices_company_date", "company_id", "price_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("securities.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[str | None] = mapped_column(String(100))
    provider_name: Mapped[str] = mapped_column(String(100))
    provider_symbol: Mapped[str] = mapped_column(String(50))
    exchange: Mapped[str | None] = mapped_column(String(50))
    price_date: Mapped[datetime.date] = mapped_column(Date, index=True)
    
    open_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    high_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    low_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    close_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    adjusted_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    volume: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str | None] = mapped_column(String(3))
    
    source_reference: Mapped[str | None] = mapped_column(String(255))
    retrieval_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    quality_status: Mapped[str | None] = mapped_column(String(50))
    raw_payload_hash: Mapped[str | None] = mapped_column(String(255))


class SharesOutstandingHistory(Base):
    __tablename__ = "shares_outstanding_history"
    __table_args__ = (
        UniqueConstraint("security_id", "as_of_date", "source_provider", name="uq_shares_history_sec_date_prov"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("securities.id", ondelete="CASCADE"), index=True)
    as_of_date: Mapped[datetime.date] = mapped_column(Date, index=True)
    
    shares_basic: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    shares_diluted: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    share_class: Mapped[str | None] = mapped_column(String(50))
    
    source_provider: Mapped[str] = mapped_column(String(100))
    source_reference: Mapped[str | None] = mapped_column(String(255))
    effective_date: Mapped[datetime.date | None] = mapped_column(Date)
    
    retrieval_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    quality_status: Mapped[str | None] = mapped_column(String(50))


class CorporateAction(Base):
    __tablename__ = "corporate_actions"
    __table_args__ = (
        UniqueConstraint("security_id", "action_type", "ex_date", name="uq_corp_actions_sec_type_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("securities.id", ondelete="CASCADE"), index=True)
    action_type: Mapped[str] = mapped_column(String(50))
    effective_date: Mapped[datetime.date | None] = mapped_column(Date)
    ex_date: Mapped[datetime.date] = mapped_column(Date, index=True)
    record_date: Mapped[datetime.date | None] = mapped_column(Date)
    
    ratio: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    description: Mapped[str | None] = mapped_column(Text)
    adjustment_factor: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    
    source_provider: Mapped[str] = mapped_column(String(100))
    source_reference: Mapped[str | None] = mapped_column(String(255))
    retrieval_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (
        UniqueConstraint("security_id", "as_of_date", name="uq_market_snapshots_sec_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("securities.id", ondelete="CASCADE"), index=True)
    as_of_date: Mapped[datetime.date] = mapped_column(Date, index=True)
    
    share_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    shares_outstanding: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    diluted_shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    debt_total: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    cash_total: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    net_debt: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    enterprise_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    
    source_provider: Mapped[str] = mapped_column(String(100))
    retrieval_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    quality_status: Mapped[str | None] = mapped_column(String(50))


class MarketDataProvenance(Base):
    __tablename__ = "market_data_provenance"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_name: Mapped[str] = mapped_column(String(100))
    endpoint: Mapped[str] = mapped_column(String(255))
    request_identifier: Mapped[str | None] = mapped_column(String(255))
    response_hash: Mapped[str | None] = mapped_column(String(255))
    retrieval_timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    raw_payload_reference: Mapped[str | None] = mapped_column(Text)
    normalized_table: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)
    
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
