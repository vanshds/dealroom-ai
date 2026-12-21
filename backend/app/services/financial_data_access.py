"""Shared read access to the M2.1 financial tables, grouped by period.

Extracted from financial_analysis_service so the comparable-companies
engine (M3.2) doesn't duplicate the same join/grouping logic. Read-only -
no schema changes, no writes.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue


@dataclass(frozen=True)
class Period:
    fiscal_year: int
    fiscal_period: str
    period_type: str
    period_end: date


def load_values_by_period(db: Session, company_id: int) -> dict[Period, dict[str, Decimal]]:
    """All concept values for a company, grouped by period.

    A period is shared across statement types (income/balance/cash-flow all
    reference the same FinancialPeriod row), so this joins through
    FinancialStatement to reunite them under one dict per period.
    """
    rows = db.execute(
        select(
            FinancialPeriod.fiscal_year,
            FinancialPeriod.fiscal_period,
            FinancialPeriod.period_type,
            FinancialPeriod.period_end,
            FinancialLineItem.code,
            FinancialValue.value,
        )
        .select_from(FinancialValue)
        .join(FinancialStatement, FinancialStatement.id == FinancialValue.statement_id)
        .join(FinancialPeriod, FinancialPeriod.id == FinancialStatement.period_id)
        .join(FinancialLineItem, FinancialLineItem.id == FinancialValue.line_item_id)
        .where(FinancialPeriod.company_id == company_id)
    ).all()

    by_period: dict[Period, dict[str, Decimal]] = defaultdict(dict)
    for fiscal_year, fiscal_period, period_type, period_end, code, value in rows:
        period = Period(fiscal_year, fiscal_period, period_type, period_end)
        by_period[period][code] = value

    for values in by_period.values():
        _resolve_total_debt(values)
        _resolve_depreciation_and_amortization(values)
        _resolve_gross_profit(values)
        _resolve_operating_income(values)

    return dict(by_period)


def _resolve_depreciation_and_amortization(values: dict[str, Decimal]) -> None:
    """Mirrors _resolve_total_debt: some issuers (e.g. Abbott Laboratories)
    never tag a single combined D&A concept, only depreciation and
    intangible-asset amortization separately. Derives the combined figure
    from whichever component(s) ARE present, so EBITDA (= EBIT + D&A) stays
    derivable for these companies instead of permanently unavailable."""
    if "depreciation_and_amortization" in values:
        return
    depreciation = values.get("depreciation")
    amortization = values.get("amortization_of_intangibles")
    if depreciation is not None or amortization is not None:
        values["depreciation_and_amortization"] = (depreciation or Decimal(0)) + (amortization or Decimal(0))


def _resolve_total_debt(values: dict[str, Decimal]) -> None:
    """Some issuers never tag a single "total debt" concept - they tag
    long-term debt and/or the current portion separately instead (e.g.
    Abbott Laboratories tags LongTermDebtNoncurrent and ShortTermBorrowings,
    never DebtInstrumentCarryingAmount). Derives total_debt as the sum of
    whichever components ARE present, mutating `values` in place, so every
    caller of load_values_by_period/latest_annual_values (financial
    analysis AND comparable companies) sees the same resolved figure rather
    than each needing its own copy of this derivation.

    A component that's absent usually means the issuer genuinely has none
    of that specific kind of debt this period (mirrors the
    preferred_stock/minority_interest $0-default in
    financial_analysis_service) - but only when at least one debt component
    IS present, so a company with no debt tags at all still correctly has
    no total_debt key at all, rather than a fabricated $0.
    """
    if "total_debt" in values:
        return
    long_term_debt = values.get("long_term_debt")
    current_debt = values.get("current_debt")
    if long_term_debt is not None or current_debt is not None:
        values["total_debt"] = (long_term_debt or Decimal(0)) + (current_debt or Decimal(0))


def latest_annual_values(db: Session, company_id: int) -> tuple[Period | None, dict[str, Decimal]]:
    """The single most recent annual period's concept values, or (None, {})."""
    by_period = load_values_by_period(db, company_id)
    annual_periods = sorted(
        (p for p in by_period if p.period_type == "annual"), key=lambda p: p.period_end, reverse=True
    )
    if not annual_periods:
        return None, {}
    latest = annual_periods[0]
    return latest, by_period[latest]


def _resolve_gross_profit(values: dict[str, Decimal]) -> None:
    """Many issuers never tag GrossProfit but do tag revenue and cost of
    revenue. Gross profit = revenue - cost of revenue is an exact accounting
    identity (not an estimate), so derive it when - and only when - both
    inputs are present and gross_profit itself was not reported."""
    if "gross_profit" in values:
        return
    revenue = values.get("revenue")
    cost = values.get("cost_of_revenue")
    if revenue is not None and cost is not None:
        values["gross_profit"] = revenue - cost


def _resolve_operating_income(values: dict[str, Decimal]) -> None:
    """Fallback chain when OperatingIncomeLoss is not tagged:
    1. revenue - total costs and expenses (exact identity), else
    2. pre-tax income + interest expense (EBIT).
    Reported operating income is never overridden."""
    if "operating_income" in values:
        return
    revenue = values.get("revenue")
    costs = values.get("costs_and_expenses")
    if revenue is not None and costs is not None:
        values["operating_income"] = revenue - costs
        return
    pretax = values.get("pretax_income")
    interest = values.get("interest_expense")
    if pretax is not None and interest is not None:
        values["operating_income"] = pretax + interest


# ---------------------------------------------------------------------------
# Exact reasons for missing net-debt inputs
# ---------------------------------------------------------------------------


def _fmt_money(value: Decimal) -> str:
    from app.services.number_format import format_amount

    return format_amount(value, "usd")


def _period_label(period: Period) -> str:
    kind = "FY" if period.period_type == "annual" else f"{period.fiscal_period} "
    return f"{kind}{period.fiscal_year} (period ended {period.period_end.isoformat()})"


def explain_missing_net_debt_inputs(
    db: Session, company_id: int, period: Period, values: dict[str, Decimal]
) -> str | None:
    """None when both total debt and cash exist for `period`; otherwise the
    exact reason, naming the period, what SEC concepts DealRoom reads, and -
    without substituting them - any other period that does have the figure.
    DealRoom never assumes $0 debt or $0 cash."""
    from app.integrations.sec.mapping import CONCEPTS_BY_CODE

    problems: list[str] = []
    if "total_debt" not in values:
        total = ", ".join(CONCEPTS_BY_CODE["total_debt"].candidate_tags)
        long_term = ", ".join(CONCEPTS_BY_CODE["long_term_debt"].candidate_tags)
        current = ", ".join(CONCEPTS_BY_CODE["current_debt"].candidate_tags)
        message = (
            f"Total debt is unavailable for {_period_label(period)}: none of the SEC debt concepts DealRoom reads "
            f"(total: {total}; long-term: {long_term}; current: {current}) were reported for that exact period. "
            "Some issuers report borrowings only as several separate instruments or only in segment breakdowns, "
            "which cannot be summed safely into one figure."
        )
        by_period = load_values_by_period(db, company_id)
        newer = sorted(
            (p for p, v in by_period.items() if p.period_end > period.period_end and "total_debt" in v), key=lambda p: p.period_end
        )
        older = sorted(
            (p for p, v in by_period.items() if p.period_end < period.period_end and p.period_type == period.period_type and "total_debt" in v),
            key=lambda p: p.period_end, reverse=True,
        )
        if older:
            message += f" The prior {period.period_type} period {_period_label(older[0])} reports {_fmt_money(by_period[older[0]]['total_debt'])}, but a different date is not substituted."
        if newer:
            message += f" A later period {_period_label(newer[0])} reports {_fmt_money(by_period[newer[0]]['total_debt'])}, but a different date is not substituted."
        problems.append(message)
    if "cash_and_equivalents" not in values:
        problems.append(
            f"Cash and cash equivalents is not reported for {_period_label(period)}, so net debt cannot be computed (DealRoom does not assume $0 cash)."
        )
    if not problems:
        return None
    return " ".join(problems) + " Net debt, equity value and EV-based multiples are therefore unavailable rather than estimated."
