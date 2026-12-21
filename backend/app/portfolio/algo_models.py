"""Algorithm Lab persistence: strategies, immutable versions, runs (backtest / walk-forward / robustness / ...) and paper-trading accounts."""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy import Integer, Date, DateTime, Float, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> Mapped[datetime.datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AlgoStrategy(Base):
    __tablename__ = "algo_strategies"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    thesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime.datetime] = _now()
    versions: Mapped[list["AlgoVersion"]] = relationship(back_populates="strategy", cascade="all, delete-orphan", order_by="AlgoVersion.version")


class AlgoVersion(Base):
    """Immutable: a changed rule or parameter is always a NEW row; earlier versions (and their results) are never overwritten."""

    __tablename__ = "algo_versions"
    __table_args__ = (UniqueConstraint("strategy_id", "version", name="uq_algo_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("algo_strategies.id", ondelete="CASCADE"), index=True, nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    spec: Mapped[dict] = mapped_column(JSONB, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = _now()
    strategy: Mapped[AlgoStrategy] = relationship(back_populates="versions")


class AlgoRun(Base):
    __tablename__ = "algo_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("algo_strategies.id", ondelete="CASCADE"), index=True, nullable=False)
    version_id: Mapped[int] = mapped_column(ForeignKey("algo_versions.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # backtest | walkforward | robustness | montecarlo | regime | optimization
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")  # queued | running | completed | failed
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = _now()
    finished_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AlgoPaper(Base):
    __tablename__ = "algo_paper"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("algo_strategies.id", ondelete="CASCADE"), index=True, nullable=False)
    version_id: Mapped[int] = mapped_column(ForeignKey("algo_versions.id", ondelete="CASCADE"), nullable=False)
    capital: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    start_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime.datetime] = _now()
