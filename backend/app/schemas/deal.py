"""Pydantic schemas for persistent deal entities."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DealType = Literal["buy_side", "sell_side", "merger_of_equals", "other"]
DealStatus = Literal["draft", "active", "closed", "archived"]


class DealBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    deal_type: DealType = "buy_side"
    buyer_company_id: int = Field(gt=0)
    target_company_id: int = Field(gt=0)
    status: DealStatus = "draft"
    description: str | None = Field(default=None, max_length=2000)


class DealCreate(DealBase):
    pass


class DealUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    deal_type: DealType | None = None
    buyer_company_id: int | None = Field(default=None, gt=0)
    target_company_id: int | None = Field(default=None, gt=0)
    status: DealStatus | None = None
    description: str | None = Field(default=None, max_length=2000)


class DealRead(DealBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class DealListResponse(BaseModel):
    items: list[DealRead]
    total: int
    page: int
    page_size: int
    pages: int
