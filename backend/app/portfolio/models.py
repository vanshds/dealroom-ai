"""Portfolio AI persistence. Standalone from DealRoom AI: nothing here references deals, companies or financial
statements. Prices are stored exactly as the market-data provider returned them (never synthesised)."""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy import Integer, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> Mapped[datetime.datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PfSecurity(Base):
    __tablename__ = "pf_securities"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)  # provider symbol, e.g. AMZN, RELIANCE.NS
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    exchange: Mapped[str | None] = mapped_column(String(40), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    market: Mapped[str] = mapped_column(String(8), nullable=False)  # US | IN | OTHER
    sector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quote_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime.datetime] = _now()


class PfPrice(Base):
    __tablename__ = "pf_prices"
    __table_args__ = (UniqueConstraint("security_id", "price_date", name="uq_pf_prices_security_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("pf_securities.id", ondelete="CASCADE"), index=True, nullable=False)
    price_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)  # split-adjusted close
    adj_close: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)  # split + dividend adjusted close
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class PfCorporateAction(Base):
    __tablename__ = "pf_corporate_actions"
    __table_args__ = (UniqueConstraint("security_id", "action_date", "kind", name="uq_pf_actions"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("pf_securities.id", ondelete="CASCADE"), index=True, nullable=False)
    action_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # split | dividend
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)  # split: new shares per old share; dividend: amount/share


class PfPriceCoverage(Base):
    __tablename__ = "pf_price_coverage"

    security_id: Mapped[int] = mapped_column(ForeignKey("pf_securities.id", ondelete="CASCADE"), primary_key=True)
    first_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    last_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    requested_start: Mapped[datetime.date] = mapped_column(Date, nullable=False)  # earliest start we have asked the provider for
    fetched_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Portfolio(Base):
    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    market: Mapped[str] = mapped_column(String(8), nullable=False)  # US | IN | MIXED
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    start_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    initial_value: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default="real")  # real | mock (mock = no real money)
    benchmark_symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_viewed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_viewed_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    created_at: Mapped[datetime.datetime] = _now()
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    holdings: Mapped[list["PortfolioHolding"]] = relationship(back_populates="portfolio", cascade="all, delete-orphan", order_by="PortfolioHolding.id")


class PortfolioHolding(Base):
    __tablename__ = "portfolio_holdings"

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True, nullable=False)
    security_id: Mapped[int] = mapped_column(ForeignKey("pf_securities.id"), nullable=False)
    input_mode: Mapped[str] = mapped_column(String(12), nullable=False)  # amount | percent | quantity
    input_value: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    purchase_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)  # only for quantity mode, user-asserted
    purchase_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)  # per-holding override of the portfolio start
    created_at: Mapped[datetime.datetime] = _now()

    portfolio: Mapped[Portfolio] = relationship(back_populates="holdings")
    security: Mapped[PfSecurity] = relationship()


class PortfolioEvent(Base):
    __tablename__ = "portfolio_events"
    __table_args__ = (Index("ix_portfolio_events_portfolio_date", "portfolio_id", "event_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    event_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # created | edit | rebalance | note
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime.datetime] = _now()


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (UniqueConstraint("portfolio_id", "as_of", name="uq_portfolio_snapshot_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True, nullable=False)
    as_of: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    created_at: Mapped[datetime.datetime] = _now()


class PfNews(Base):
    __tablename__ = "pf_news"
    __table_args__ = (UniqueConstraint("security_id", "url", name="uq_pf_news_security_url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("pf_securities.id", ondelete="CASCADE"), index=True, nullable=False)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(160), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)  # google_news | finnhub
    sentiment: Mapped[str] = mapped_column(String(10), nullable=False)  # positive | neutral | negative
    sentiment_score: Mapped[float] = mapped_column(Float, nullable=False)  # -1..1, of the TEXT only
    sentiment_method: Mapped[str] = mapped_column(String(24), nullable=False)  # llm | lexicon
    fetched_at: Mapped[datetime.datetime] = _now()
