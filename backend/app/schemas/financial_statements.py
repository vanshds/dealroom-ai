"""Read-only schemas exposing the M2.1 financial tables over the API
(supports M9.5's Company Financials page). Purely additive - no new
tables, no change to how M2.1/M2.2 data is stored or ingested."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class FinancialLineItemValue(BaseModel):
    code: str
    name: str
    value: Decimal
    unit: str
    scale: str
    value_type: str
    currency: str | None
    source: str | None
    source_reference: str | None


class FinancialStatementRead(BaseModel):
    statement_type: str
    source: str | None
    source_reference: str | None
    line_items: list[FinancialLineItemValue]


class FinancialPeriodRead(BaseModel):
    fiscal_year: int
    fiscal_period: str
    period_type: str
    period_start: date
    period_end: date
    statements: list[FinancialStatementRead]


class CompanyFinancialsResponse(BaseModel):
    company_id: int
    periods: list[FinancialPeriodRead]
