"""Persistence for generated deal artifacts (saved M7/M8 outputs).

Purely a save/read layer - the M7 (due diligence) and M8 (Deal Analyst,
Memo, Management Call, IC Materials) services remain the only place any of
this content is generated. Each save appends a new row so "regenerate"
never destroys the previous version; "view" without regenerating just
reads the latest row for that (deal_id, artifact_type) pair.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_artifact import DealArtifact


def _get_deal_or_404(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def _to_content_dict(content: BaseModel | dict[str, Any]) -> dict[str, Any]:
    if isinstance(content, BaseModel):
        return content.model_dump(mode="json")
    return content


def save_artifact(
    db: Session,
    deal_id: int,
    artifact_type: str,
    content: BaseModel | dict[str, Any],
    *,
    model_name: str | None = None,
    grounding_status: str | None = None,
) -> DealArtifact:
    _get_deal_or_404(db, deal_id)
    artifact = DealArtifact(
        deal_id=deal_id,
        artifact_type=artifact_type,
        content=_to_content_dict(content),
        model_name=model_name,
        grounding_status=grounding_status,
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    return artifact


def get_latest_artifact(db: Session, deal_id: int, artifact_type: str) -> DealArtifact | None:
    _get_deal_or_404(db, deal_id)
    stmt = (
        select(DealArtifact)
        .where(DealArtifact.deal_id == deal_id, DealArtifact.artifact_type == artifact_type)
        .order_by(DealArtifact.created_at.desc(), DealArtifact.id.desc())
        .limit(1)
    )
    return db.scalars(stmt).first()


def list_artifact_history(db: Session, deal_id: int, artifact_type: str) -> list[DealArtifact]:
    _get_deal_or_404(db, deal_id)
    stmt = (
        select(DealArtifact)
        .where(DealArtifact.deal_id == deal_id, DealArtifact.artifact_type == artifact_type)
        .order_by(DealArtifact.created_at.desc(), DealArtifact.id.desc())
    )
    return list(db.scalars(stmt).all())
