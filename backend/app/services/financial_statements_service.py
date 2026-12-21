"""Read-only access to the M2.1 financial tables shaped for the API
(M9.5). No writes, no recalculation - just a structured view over
FinancialPeriod/FinancialStatement/FinancialValue/FinancialLineItem."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.financial_statements import (
    CompanyFinancialsResponse,
    FinancialLineItemValue,
    FinancialPeriodRead,
    FinancialStatementRead,
)


def get_company_financials(
    db: Session, company_id: int, period_type: str | None = None
) -> CompanyFinancialsResponse:
    stmt = select(FinancialPeriod).where(FinancialPeriod.company_id == company_id)
    if period_type is not None:
        stmt = stmt.where(FinancialPeriod.period_type == period_type)
    periods = db.scalars(stmt.order_by(FinancialPeriod.period_end.desc())).all()

    period_reads: list[FinancialPeriodRead] = []
    for period in periods:
        statements = db.scalars(
            select(FinancialStatement).where(FinancialStatement.period_id == period.id)
        ).all()

        statement_reads: list[FinancialStatementRead] = []
        for statement in statements:
            rows = db.execute(
                select(FinancialValue, FinancialLineItem)
                .join(FinancialLineItem, FinancialLineItem.id == FinancialValue.line_item_id)
                .where(FinancialValue.statement_id == statement.id)
                .order_by(FinancialLineItem.code)
            ).all()
            line_items = [
                FinancialLineItemValue(
                    code=line_item.code, name=line_item.name, value=value.value, unit=value.unit,
                    scale=value.scale, value_type=value.value_type, currency=value.currency,
                    source=value.source, source_reference=value.source_reference,
                )
                for value, line_item in rows
            ]
            statement_reads.append(
                FinancialStatementRead(
                    statement_type=statement.statement_type, source=statement.source,
                    source_reference=statement.source_reference, line_items=line_items,
                )
            )

        period_reads.append(
            FinancialPeriodRead(
                fiscal_year=period.fiscal_year, fiscal_period=period.fiscal_period,
                period_type=period.period_type, period_start=period.period_start,
                period_end=period.period_end, statements=statement_reads,
            )
        )

    return CompanyFinancialsResponse(company_id=company_id, periods=period_reads)
