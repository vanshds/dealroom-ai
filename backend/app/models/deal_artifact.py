"""Persistent, generated deal artifacts (M7/M8 outputs saved to a Deal).

M7 (due diligence) and M8 (Deal Analyst/Memo/Management Call/IC Materials)
remain the sole generation engines - none of their calculations, LLM
prompts, or grounding rules are reimplemented here. This table only stores
the JSON response one of those services already returns, tagged with which
deal and which artifact type it belongs to, so the Deal Workspace has
something to show without regenerating on every page view ("generate,
view, regenerate, save" - each generate call appends a new row rather than
overwriting, so history/regeneration is never destructive; callers read
the latest row for "current state").
"""

import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ARTIFACT_TYPES = (
    "risk_extraction",
    "dd_summary",
    "deal_analyst",
    "deal_memo",
    "management_call",
    "ic_materials",
)


class DealArtifact(Base):
    __tablename__ = "deal_artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ('risk_extraction', 'dd_summary', 'deal_analyst', "
            "'deal_memo', 'management_call', 'ic_materials')",
            name="ck_deal_artifacts_artifact_type",
        ),
        Index("ix_deal_artifacts_deal_id_artifact_type", "deal_id", "artifact_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), nullable=False, index=True)
    artifact_type: Mapped[str] = mapped_column(String(50), nullable=False)

    content: Mapped[dict] = mapped_column(JSONB, nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    grounding_status: Mapped[str | None] = mapped_column(String(30), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
