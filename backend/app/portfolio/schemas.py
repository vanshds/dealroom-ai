"""API input/output schemas for Portfolio AI."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Market = Literal["US", "IN", "MIXED"]


class HoldingInput(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    mode: Literal["amount", "percent", "quantity"] = "amount"
    value: Decimal = Field(gt=0)  # amount in base currency | percent of initial value (0-100) | number of shares as traded
    purchase_price: Decimal | None = Field(default=None, gt=0)  # quantity mode only: the price you paid (local currency, as traded)
    purchase_date: dt.date | None = None  # defaults to the portfolio start date

    @field_validator("symbol")
    @classmethod
    def _clean(cls, v: str) -> str:
        return v.strip()


class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    market: Market = "US"
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    start_date: dt.date
    initial_value: Decimal = Field(gt=0)
    mode: Literal["real", "mock"] = "real"
    benchmark_symbol: str | None = None
    notes: str | None = None
    holdings: list[HoldingInput] = Field(min_length=1)

    @field_validator("base_currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class PortfolioUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    notes: str | None = None
    benchmark_symbol: str | None = None
    start_date: dt.date | None = None
    initial_value: Decimal | None = Field(default=None, gt=0)
    holdings: list[HoldingInput] | None = Field(default=None, min_length=1)


class RebalanceRequest(BaseModel):
    date: dt.date | None = None  # defaults to the latest trading day
    mode: Literal["equal", "weights"] = "equal"
    weights: dict[str, float] | None = None  # symbol -> percent (0-100); must total 100


class DuplicateRequest(BaseModel):
    name: str | None = None
    mode: Literal["real", "mock"] | None = None


class AnalysisParams(BaseModel):
    risk_free_rate: float = Field(default=0.0, ge=0, le=0.25)
    start_date: dt.date | None = None  # same-start comparison / what-if: rebuild with these weights from another date


class ScenarioParams(BaseModel):
    risk_free_rate: float = Field(default=0.0, ge=0, le=0.25)
    drift: Literal["historical", "zero"] = "historical"
    paths: int = Field(default=4000, ge=500, le=20000)


class CompareParams(BaseModel):
    portfolio_ids: list[int] = Field(min_length=2, max_length=6)
    same_start_date: dt.date | None = None
    risk_free_rate: float = Field(default=0.0, ge=0, le=0.25)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    portfolio_ids: list[int] = Field(default_factory=list, max_length=6)
    use_llm: bool = True
    risk_free_rate: float = Field(default=0.0, ge=0, le=0.25)


class CustomShock(BaseModel):
    target: str = Field(min_length=1, max_length=60)   # held symbol / ticker, sector, or index name
    pct: float = Field(ge=-95, le=300)                  # percent move; -20 means -20%


class StressRequest(BaseModel):
    scenario: str = Field(default="", max_length=600)
    custom_shocks: list[CustomShock] | None = Field(default=None, max_length=12)
    spillover: bool | None = None
    use_llm: bool = True


class ResearchChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    use_llm: bool = True
