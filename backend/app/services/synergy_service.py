"""Synergy Simulator (M5).

Pure computation over caller-supplied synergy assumptions - no database
access, and no modification of or dependency on M4.1-M4.4. A caller
building a full deal scenario can take this module's after-tax figures and
feed them into M4.4's DealScenarioInputs.synergy_amount /
synergy_realization_percent (or directly into M4.2's
other_net_income_adjustments), exactly the way M4.4 already composes
M4.1-M4.3, but neither this module nor those are edited to wire that up.
"""

from __future__ import annotations

from decimal import Decimal

from app.schemas.financial_analysis import MetricResult
from app.schemas.synergy import (
    SynergyItem,
    SynergyItemResult,
    SynergySimulationResult,
    SynergyYearResult,
)

MISSING_TAX_RATE = "tax_rate not provided for this synergy item"


def _realized_fraction(year: int, realization_year: int, realization_percent: Decimal) -> Decimal:
    """Linear ramp from 0 in year 0 to realization_percent at realization_year,
    then flat at realization_percent for every year after."""
    if year >= realization_year:
        return realization_percent
    return realization_percent * Decimal(year) / Decimal(realization_year)


def compute_synergy_item(item: SynergyItem, projection_years: int) -> SynergyItemResult:
    years: list[SynergyYearResult] = []
    cumulative = Decimal(0)
    cumulative_available = True

    for year in range(1, projection_years + 1):
        fraction = _realized_fraction(year, item.realization_year, item.realization_percent)
        gross = item.annual_run_rate_amount
        realized = gross * fraction

        if item.tax_rate is None:
            tax_effected = MetricResult(value=None, reason=MISSING_TAX_RATE)
            cumulative_available = False
        else:
            tax_effected = MetricResult(value=realized * (1 - item.tax_rate))

        if cumulative_available:
            cumulative += tax_effected.value
            cumulative_result = MetricResult(value=cumulative)
        else:
            cumulative_result = MetricResult(value=None, reason=MISSING_TAX_RATE)

        years.append(
            SynergyYearResult(
                year=year,
                realized_fraction=fraction,
                annual_gross_synergy=gross,
                annual_realized_synergy=realized,
                tax_effected_synergy=tax_effected,
                cumulative_tax_effected_synergy=cumulative_result,
            )
        )

    return SynergyItemResult(
        category=item.category,
        name=item.name,
        annual_run_rate_amount=item.annual_run_rate_amount,
        realization_percent=item.realization_percent,
        realization_year=item.realization_year,
        tax_rate=item.tax_rate,
        years=years,
    )


def simulate_synergies(items: list[SynergyItem], projection_years: int) -> SynergySimulationResult:
    item_results = [compute_synergy_item(item, projection_years) for item in items]

    total_run_rate_by_category: dict[str, Decimal] = {}
    for item in items:
        total_run_rate_by_category[item.category] = (
            total_run_rate_by_category.get(item.category, Decimal(0)) + item.annual_run_rate_amount
        )

    total_realized_by_year: list[MetricResult] = []
    total_tax_effected_by_year: list[MetricResult] = []

    for year_index in range(projection_years):
        realized_sum = sum(
            (item_result.years[year_index].annual_realized_synergy for item_result in item_results),
            Decimal(0),
        )
        total_realized_by_year.append(MetricResult(value=realized_sum))

        missing_item_names = [
            item_result.name
            for item_result in item_results
            if item_result.years[year_index].tax_effected_synergy.value is None
        ]
        if missing_item_names:
            total_tax_effected_by_year.append(
                MetricResult(
                    value=None,
                    reason=f"tax_rate missing for: {', '.join(missing_item_names)}",
                )
            )
        else:
            tax_effected_sum = sum(
                (item_result.years[year_index].tax_effected_synergy.value for item_result in item_results),
                Decimal(0),
            )
            total_tax_effected_by_year.append(MetricResult(value=tax_effected_sum))

    return SynergySimulationResult(
        projection_years=projection_years,
        items=item_results,
        total_run_rate_by_category=total_run_rate_by_category,
        total_realized_synergy_by_year=total_realized_by_year,
        total_tax_effected_synergy_by_year=total_tax_effected_by_year,
    )
