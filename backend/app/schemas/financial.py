"""Pydantic foundation schemas for normalized financial data."""

import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

StatementType = Literal["income_statement", "balance_sheet", "cash_flow"]
PeriodType = Literal["annual", "quarterly"]
FiscalPeriod = Literal["FY", "Q1", "Q2", "Q3", "Q4"]
ValueType = Literal["reported", "derived"]
# Closed, deterministic magnitude vocabulary - mirrors the DB CHECK
# constraint on financial_values.scale (ck_financial_value_scale). Kept
# intentionally small: only what the current SEC ingestion architecture
# (and the pre-existing manual-entry test data) actually needs.
ScaleType = Literal["units", "thousands", "millions", "billions"]


class FinancialPeriodBase(BaseModel):
    company_id: int = Field(gt=0)
    fiscal_year: int = Field(ge=1900, le=2200)
    fiscal_period: FiscalPeriod
    period_type: PeriodType
    period_start: datetime.date
    period_end: datetime.date

    @model_validator(mode="after")
    def validate_period(self) -> "FinancialPeriodBase":
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        if self.period_type == "annual" and self.fiscal_period != "FY":
            raise ValueError("annual periods must use fiscal_period FY")
        if self.period_type == "quarterly" and self.fiscal_period == "FY":
            raise ValueError("quarterly periods must use fiscal_period Q1, Q2, Q3, or Q4")
        return self


class FinancialPeriodCreate(FinancialPeriodBase):
    pass


class FinancialPeriodRead(FinancialPeriodBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class FinancialStatementBase(BaseModel):
    period_id: int = Field(gt=0)
    statement_type: StatementType
    source: str = Field(min_length=1, max_length=100)
    source_reference: str = Field(min_length=1, max_length=255)
    reported_date: datetime.date | None = None
    retrieved_at: datetime.datetime | None = None

    @field_validator("source", "source_reference")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value must not be blank")
        return value


class FinancialStatementCreate(FinancialStatementBase):
    pass


class FinancialStatementRead(FinancialStatementBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class FinancialLineItemBase(BaseModel):
    statement_type: StatementType
    code: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None

    @field_validator("code", "name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value must not be blank")
        return value


class FinancialLineItemCreate(FinancialLineItemBase):
    pass


class FinancialLineItemRead(FinancialLineItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class FinancialValueBase(BaseModel):
    statement_id: int = Field(gt=0)
    line_item_id: int = Field(gt=0)
    value: Decimal
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    unit: str = Field(default="currency", min_length=1, max_length=50)
    scale: ScaleType = "units"
    value_type: ValueType = "reported"
    source: str | None = Field(default=None, max_length=100)
    source_reference: str | None = Field(default=None, max_length=255)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        return value.strip().upper()

    @field_validator("scale", mode="before")
    @classmethod
    def normalize_scale(cls, value: object) -> object:
        """Case-insensitive, whitespace-tolerant before validating against
        the closed ScaleType set - "Millions", " millions ", "MILLIONS" all
        normalize to "millions" rather than being rejected outright."""
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("unit", "source", "source_reference")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class FinancialValueCreate(FinancialValueBase):
    pass


class FinancialValueRead(FinancialValueBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime
