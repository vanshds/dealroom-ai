"""Schemas for the Deal Stress Agent."""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai_state import AIState
from app.schemas.dcf import DCFAssumptions

STRESS_VARIABLES = (
    "offer_price_per_share", "financing_amount", "interest_rate", "tax_rate",
    "synergy_amount", "synergy_realization_percent", "cash_consideration_percent",
)


class StressRunRequest(BaseModel):
    scenario_id: int
    max_runs: int = Field(default=200, ge=10, le=500)
    use_llm: bool = True
    dcf_assumptions: DCFAssumptions | None = None


class WhatIfRequest(BaseModel):
    scenario_id: int
    overrides: dict[str, Decimal]


class ApplyScenarioRequest(WhatIfRequest):
    name: str = Field(min_length=1, max_length=100)


class LLMSuggestedTest(BaseModel):
    variable: str
    low: Decimal
    high: Decimal
    rationale: str = ""


class LLMStressInterpretation(BaseModel):
    explanation: str = ""
    priority_variables: list[str] = Field(default_factory=list)
    suggested_tests: list[LLMSuggestedTest] = Field(default_factory=list)


class StressRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_id: int
    scenario_id: int | None
    state: AIState
    config: dict
    result: dict
    interpretation: dict
    error: str | None
    created_at: datetime.datetime


class WhatIfResult(BaseModel):
    overrides: dict[str, str]
    base_outcome: str | None
    outcome: str | None
    delta_percentage_points: str | None
    transaction_value: str | None
    reason: str | None = None
    saved: bool = False
    scenario_id: int | None = None


Classification = Literal["HIGH SENSITIVITY", "MEDIUM SENSITIVITY", "LOW SENSITIVITY", "UNAVAILABLE"]
