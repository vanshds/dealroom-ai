"""Persistence for the advanced AI intelligence layer.

These tables store AI/analysis OUTPUT and the evidence it rests on; they
never store computed financial results as a source of truth (the
deterministic engines stay authoritative) and they reference existing
documents/chunks/deals/scenarios by id rather than copying them.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.document_embedding import EMBEDDING_DIMENSION


def _now_column() -> Mapped[datetime.datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# --------------------------------------------------------------------------
# Autonomous DD Investigator
# --------------------------------------------------------------------------


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    max_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    iterations_run: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = _now_column()


class InvestigationStep(Base):
    __tablename__ = "investigation_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    phase: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="COMPLETED")
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime.datetime] = _now_column()


class InvestigationFinding(Base):
    __tablename__ = "investigation_findings"
    __table_args__ = (Index("ix_investigation_findings_deal_severity", "deal_id", "severity"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)  # critical|high|medium|low|info
    evidence_strength: Mapped[str] = mapped_column(String(20), nullable=False)  # strong|moderate|weak|none
    financial_exposure: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    affected_metric: Mapped[str | None] = mapped_column(String(100), nullable=True)
    supporting_citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    contradictory_citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    missing_information: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    follow_up_questions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open|confirmed|dismissed|unverified
    origin: Mapped[str] = mapped_column(String(30), nullable=False, default="documents")  # documents|financial_data|deal_truth|meeting
    created_at: Mapped[datetime.datetime] = _now_column()


# --------------------------------------------------------------------------
# Deal Truth Engine
# --------------------------------------------------------------------------


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (Index("ix_claims_deal_metric", "deal_id", "metric"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)  # document|database|scenario|meeting
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # document_id / meeting_id
    source_label: Mapped[str] = mapped_column(String(255), nullable=False)
    entity: Mapped[str | None] = mapped_column(String(255), nullable=True)
    metric: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(38, 10), nullable=True)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)  # usd|ratio|count|text
    period: Mapped[str | None] = mapped_column(String(30), nullable=True)
    period_end: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    claim_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="historical")  # historical|forecast|target
    qualifier: Mapped[str | None] = mapped_column(String(40), nullable=True)  # adjusted|pro_forma|organic|gaap...
    text: Mapped[str] = mapped_column(Text, nullable=False)  # original wording (verbatim)
    citation: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="unchecked")
    in_deal_truth: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime.datetime] = _now_column()


class ClaimContradiction(Base):
    __tablename__ = "claim_contradictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    metric: Mapped[str] = mapped_column(String(80), nullable=False)
    period: Mapped[str | None] = mapped_column(String(30), nullable=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # numeric|forecast|definition|date|stale
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    claim_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    comparison: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    implication: Mapped[str | None] = mapped_column(Text, nullable=True)
    follow_up_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[datetime.datetime] = _now_column()


# --------------------------------------------------------------------------
# Management Meeting Intelligence
# --------------------------------------------------------------------------


class ManagementMeeting(Base):
    __tablename__ = "management_meetings"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="audio")  # audio|transcript
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    speaker_map: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    included_in_analyst: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime.datetime] = _now_column()


class MeetingSegment(Base):
    __tablename__ = "meeting_segments"

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(
        ForeignKey("management_meetings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(80), nullable=False)
    start_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str | None] = mapped_column(String(40), nullable=True)


class OpenRequest(Base):
    __tablename__ = "open_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    meeting_id: Mapped[int | None] = mapped_column(
        ForeignKey("management_meetings.id", ondelete="CASCADE"), index=True, nullable=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_timestamp: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="OPEN")
    sent_to_dd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_management_question: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime.datetime] = _now_column()
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


# --------------------------------------------------------------------------
# Deal Stress Agent
# --------------------------------------------------------------------------


class DealStressRun(Base):
    __tablename__ = "deal_stress_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    scenario_id: Mapped[int | None] = mapped_column(
        ForeignKey("deal_scenarios.id", ondelete="SET NULL"), index=True, nullable=True
    )
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # One-way / two-way grids, breakpoints and fragility map: every number
    # in here was produced by the deterministic scenario engine.
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    interpretation: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = _now_column()


# --------------------------------------------------------------------------
# Deal Memory
# --------------------------------------------------------------------------


class DealKnowledge(Base):
    __tablename__ = "deal_knowledge"
    __table_args__ = (Index("ix_deal_knowledge_kind_category", "kind", "category"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # profile|assumption|risk|claim|contradiction|question|structure|lesson
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # Only entries from deals the user explicitly shared into institutional
    # memory are ever visible to OTHER deals' similar-deal retrieval.
    shareable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSION), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime.datetime] = _now_column()


class DealOutcome(Base):
    __tablename__ = "deal_outcomes"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    metric: Mapped[str] = mapped_column(String(100), nullable=False)
    projected: Mapped[Decimal] = mapped_column(Numeric(38, 10), nullable=False)
    actual: Mapped[Decimal] = mapped_column(Numeric(38, 10), nullable=False)
    variance: Mapped[Decimal] = mapped_column(Numeric(38, 10), nullable=False)  # actual - projected
    variance_percent: Mapped[Decimal | None] = mapped_column(Numeric(38, 10), nullable=True)
    unit: Mapped[str] = mapped_column(String(20), nullable=False, default="usd")
    cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    shareable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recorded_at: Mapped[datetime.datetime] = _now_column()
