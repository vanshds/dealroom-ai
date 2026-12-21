"""Schemas for Management Meeting Intelligence."""

from __future__ import annotations

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai_state import AIState
from app.schemas.deal_truth import ClaimRead

OPEN_REQUEST_STATUSES = ("OPEN", "ANSWERED", "PARTIALLY_ANSWERED", "DISMISSED")


class MeetingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    title: str
    source_kind: str
    file_name: str | None
    state: AIState
    error: str | None
    provider: str | None
    summary: dict
    speaker_map: dict
    duration_seconds: float | None
    included_in_analyst: bool
    created_at: datetime.datetime


class SegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int
    idx: int
    speaker: str
    display_speaker: str = ""
    start_seconds: float | None
    end_seconds: float | None
    text: str
    topic: str | None


class OpenRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    meeting_id: int | None
    question: str
    owner: str | None
    source_timestamp: float | None
    source_text: str | None
    category: str | None
    status: str
    sent_to_dd: bool
    is_management_question: bool
    created_at: datetime.datetime


class MeetingDetail(BaseModel):
    meeting: MeetingRead
    segments: list[SegmentRead] = Field(default_factory=list)
    claims: list[ClaimRead] = Field(default_factory=list)
    open_requests: list[OpenRequestRead] = Field(default_factory=list)


class TranscriptSubmit(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    transcript_text: str = Field(min_length=1)
    use_llm: bool = True


class SpeakerRename(BaseModel):
    speaker_map: dict[str, str]


class OpenRequestUpdate(BaseModel):
    status: Literal["OPEN", "ANSWERED", "PARTIALLY_ANSWERED", "DISMISSED"]


class MeetingAction(BaseModel):
    action: Literal["send_to_dd", "add_to_deal_truth", "add_management_question", "update_deal_analyst"]
    target_id: int | None = None  # open_request id (send_to_dd / add_management_question) or claim id (add_to_deal_truth)


class MeetingActionResult(BaseModel):
    action: str
    persisted: str
    record_id: int | None = None
    detail: str | None = None


class LLMMeetingSummary(BaseModel):
    executive_summary: str = ""
    key_topics: list[str] = Field(default_factory=list)
