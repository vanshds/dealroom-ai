"""Deterministic DCF valuation engine (M3.3).

Pure Python arithmetic on Decimal - no LLM anywhere in this module. Every
assumption is caller-supplied and explicit (see DCFAssumptions); nothing
here invents a growth rate, margin, or discount rate. Historical inputs
(base revenue) come from the same M2.1 tables the rest of this project
reads; net debt / equity value follow the same "only compute from a
concept that actually exists, otherwise explain why not" rule as
financial_analysis_service and comparable_companies_service - total_debt
can be unavailable for a given period (see
comparable_companies_service's module docstring), so equity_value is
unavailable for every real company today even though enterprise_value is
fully computable.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.dcf import (
    DCFAssumptions,
    DCFResult,
    HistoricalFcfPoint,
    SensitivityCell,
    SensitivityResult,
    YearProjection,
)
from app.schemas.financial_analysis import MetricResult, PeriodRef
from app.services.financial_data_access import explain_missing_net_debt_inputs, load_values_by_period

REVENUE = "revenue"
OPERATING_CASH_FLOW = "operating_cash_flow"
CAPITAL_EXPENDITURES = "capital_expenditures"
TOTAL_DEBT = "total_debt"
CASH_AND_EQUIVALENTS = "cash_and_equivalents"

def _period_ref(period) -> PeriodRef:
    return PeriodRef(
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        period_type=period.period_type,
        period_end=period.period_end,
    )


def historical_free_cash_flow(db: Session, company_id: int) -> list[HistoricalFcfPoint]:
    """FCF = operating_cash_flow - capital_expenditures for every annual
    period on file, oldest first. A period missing either concept reports
    free_cash_flow=None with a reason, rather than being silently dropped -
    the caller can see exactly which years are unusable and why."""
    by_period = load_values_by_period(db, company_id)
    annual_periods = sorted(
        (p for p in by_period if p.period_type == "annual"), key=lambda p: p.period_end
    )

    points: list[HistoricalFcfPoint] = []
    for period in annual_periods:
        values = by_period[period]
        if OPERATING_CASH_FLOW in values and CAPITAL_EXPENDITURES in values:
            fcf = values[OPERATING_CASH_FLOW] - values[CAPITAL_EXPENDITURES]
            points.append(HistoricalFcfPoint(period=_period_ref(period), free_cash_flow=fcf))
        else:
            missing = [c for c in (OPERATING_CASH_FLOW, CAPITAL_EXPENDITURES) if c not in values]
            points.append(
                HistoricalFcfPoint(
                    period=_period_ref(period),
                    reason=f"missing concept(s) for this period: {', '.join(missing)}",
                )
            )
    return points


def _project_years(base_revenue: Decimal, assumptions: DCFAssumptions) -> list[YearProjection]:
    projections: list[YearProjection] = []
    revenue = base_revenue
    for year in range(1, assumptions.projection_years + 1):
        revenue = revenue * (1 + assumptions.revenue_growth)
        ebit = revenue * assumptions.operating_margin
        nopat = ebit * (1 - assumptions.tax_rate)
        da = revenue * assumptions.da_percent_of_revenue
        capex = revenue * assumptions.capex_percent_of_revenue
        wc_investment = revenue * assumptions.wc_change_percent_of_revenue
        unlevered_fcf = nopat + da - capex - wc_investment
        discount_factor = Decimal(1) / (Decimal(1) + assumptions.wacc) ** year
        present_value = unlevered_fcf * discount_factor

        projections.append(
            YearProjection(
                year=year,
                revenue=revenue,
                ebit=ebit,
                nopat=nopat,
                depreciation_and_amortization=da,
                capital_expenditures=capex,
                working_capital_investment=wc_investment,
                unlevered_free_cash_flow=unlevered_fcf,
                discount_factor=discount_factor,
                present_value=present_value,
            )
        )
    return projections


def run_dcf(db: Session, company_id: int, assumptions: DCFAssumptions) -> DCFResult:
    """Run a single DCF scenario for one company.

    `assumptions` is validated on construction (DCFAssumptions raises
    ValueError if wacc <= terminal_growth or wacc <= -1) - by the time it
    reaches here it's already internally consistent. What this function
    still checks is data availability: whether the company has a usable
    historical revenue figure to build the forecast from at all.
    """
    by_period = load_values_by_period(db, company_id)
    annual_periods = sorted(
        (p for p in by_period if p.period_type == "annual"), key=lambda p: p.period_end, reverse=True
    )

    historical_fcf = historical_free_cash_flow(db, company_id)

    if not annual_periods:
        return DCFResult(
            company_id=company_id,
            valid=False,
            error="no annual financial period available for this company",
            historical_fcf=historical_fcf,
        )

    base_period = annual_periods[0]
    base_values = by_period[base_period]

    if REVENUE not in base_values:
        return DCFResult(
            company_id=company_id,
            valid=False,
            error="no revenue figure available in the most recent annual period to build a forecast from",
            base_period=_period_ref(base_period),
            historical_fcf=historical_fcf,
        )

    base_revenue = base_values[REVENUE]
    if base_revenue <= 0:
        return DCFResult(
            company_id=company_id,
            valid=False,
            error=f"base-year revenue ({base_revenue}) must be positive to build a percentage-growth forecast",
            base_period=_period_ref(base_period),
            base_revenue=base_revenue,
            historical_fcf=historical_fcf,
        )

    projections = _project_years(base_revenue, assumptions)
    terminal_fcf = projections[-1].unlevered_free_cash_flow * (1 + assumptions.terminal_growth)
    terminal_value = terminal_fcf / (assumptions.wacc - assumptions.terminal_growth)
    pv_terminal_value = terminal_value * projections[-1].discount_factor

    sum_pv_fcf = sum((p.present_value for p in projections), Decimal(0))
    enterprise_value = sum_pv_fcf + pv_terminal_value

    missing_reason = explain_missing_net_debt_inputs(db, company_id, base_period, base_values)
    if missing_reason is not None:
        # Enterprise value above does not depend on net debt and is unaffected.
        net_debt = MetricResult(value=None, reason=missing_reason)
        equity_value = MetricResult(value=None, reason=missing_reason)
    else:
        net_debt_value = base_values[TOTAL_DEBT] - base_values[CASH_AND_EQUIVALENTS]
        net_debt = MetricResult(value=net_debt_value)
        equity_value = MetricResult(value=enterprise_value - net_debt_value)

    return DCFResult(
        company_id=company_id,
        valid=True,
        base_period=_period_ref(base_period),
        base_revenue=base_revenue,
        historical_fcf=historical_fcf,
        assumptions=assumptions,
        projections=projections,
        terminal_value=terminal_value,
        present_value_of_terminal_value=pv_terminal_value,
        sum_of_present_value_of_fcf=sum_pv_fcf,
        enterprise_value=enterprise_value,
        net_debt=net_debt,
        equity_value=equity_value,
    )


def run_sensitivity(
    db: Session,
    company_id: int,
    base_assumptions_kwargs: dict,
    wacc_values: list[Decimal],
    terminal_growth_values: list[Decimal],
) -> SensitivityResult:
    """Runs the DCF once per (wacc, terminal_growth) combination.

    `base_assumptions_kwargs` holds every DCFAssumptions field EXCEPT wacc
    and terminal_growth, which this function overrides per cell. An
    individual invalid combination (wacc <= terminal_growth) produces one
    invalid cell, not a failed entire grid.
    """
    cells: list[SensitivityCell] = []
    for wacc in wacc_values:
        for g in terminal_growth_values:
            try:
                assumptions = DCFAssumptions(**base_assumptions_kwargs, wacc=wacc, terminal_growth=g)
            except ValueError as exc:
                cells.append(
                    SensitivityCell(wacc=wacc, terminal_growth=g, valid=False, error=str(exc))
                )
                continue

            result = run_dcf(db, company_id, assumptions)
            if not result.valid:
                cells.append(
                    SensitivityCell(wacc=wacc, terminal_growth=g, valid=False, error=result.error)
                )
            else:
                cells.append(
                    SensitivityCell(
                        wacc=wacc,
                        terminal_growth=g,
                        valid=True,
                        enterprise_value=result.enterprise_value,
                        equity_value=result.equity_value.value,
                    )
                )

    return SensitivityResult(company_id=company_id, cells=cells)
