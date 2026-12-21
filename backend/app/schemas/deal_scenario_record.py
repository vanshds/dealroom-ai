"""Schemas for persisted deal scenarios (saved snapshots of M4.4 runs)."""

from __future__ import annotations

import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.deal_scenario import DealScenarioInputs, DealScenarioResult


class DealScenarioCreate(BaseModel):
    name: str
    inputs: DealScenarioInputs


class DealScenarioUpdate(BaseModel):
    name: str | None = None
    inputs: DealScenarioInputs | None = None


class ResolvedFieldInfo(BaseModel):
    value: str
    source: str | None
    as_of_date: str | None


class DealScenarioRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    name: str
    inputs: DealScenarioInputs
    results: DealScenarioResult
    # Which of the fields above were filled in automatically from existing
    # market data (e.g. acquirer_share_price) rather than typed by the user,
    # and where each came from - empty if every input was user-provided.
    resolved_fields: dict[str, ResolvedFieldInfo]
    created_at: datetime.datetime
    updated_at: datetime.datetime


class DealScenarioListResponse(BaseModel):
    items: list[DealScenarioRecordRead]
    total: int
