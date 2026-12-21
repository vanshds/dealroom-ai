"""Schemas for persisted deal artifacts (saved M7/M8 generation outputs)."""

from __future__ import annotations

import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ArtifactType = Literal[
    "risk_extraction", "dd_summary", "deal_analyst", "deal_memo", "management_call", "ic_materials"
]


class DealArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    artifact_type: ArtifactType
    content: dict[str, Any]
    model_name: str | None
    grounding_status: str | None
    created_at: datetime.datetime


class DealArtifactListResponse(BaseModel):
    items: list[DealArtifactRead]
    total: int
