"""Tests for the Synergy Simulator (M5). No database needed - synergy
inputs are pure caller-supplied assumptions, same reasoning as M4.3's
accretion/dilution tests."""

from __future__ import annotations

from decimal import Decimal

from app.schemas.synergy import SynergyItem
from app.services.synergy_service import simulate_synergies


def _item(**overrides) -> SynergyItem:
    base = dict(
        category="cost",
        name="Test Synergy",
        annual_run_rate_amount=Decimal("1000"),
        realization_percent=Decimal("1"),
        realization_year=1,
        tax_rate=Decimal("0.25"),
    )
    base.update(overrides)
    return SynergyItem(**base)


# --- Full realization ---


def test_full_realization_from_year_one() -> None:
    item = _item(realization_percent=Decimal("1"), realization_year=1)
    result = simulate_synergies([item], projection_years=3)

    for year_result in result.items[0].years:
        assert year_result.realized_fraction == Decimal("1")
        assert year_result.annual_gross_synergy == Decimal("1000")
        assert year_result.annual_realized_synergy == Decimal("1000")
        # tax-effected = 1000 * (1 - 0.25) = 750
        assert year_result.tax_effected_synergy.value == Decimal("750")

    assert result.items[0].years[2].cumulative_tax_effected_synergy.value == Decimal("2250")


# --- Partial realization ---


def test_partial_realization_percent_applies_flat_from_year_one() -> None:
    item = _item(realization_percent=Decimal("0.6"), realization_year=1)
    result = simulate_synergies([item], projection_years=2)

    year_1, year_2 = result.items[0].years
    assert year_1.realized_fraction == Decimal("0.6")
    assert year_1.annual_realized_synergy == Decimal("600")
    assert year_2.realized_fraction == Decimal("0.6")
    assert year_2.annual_realized_synergy == Decimal("600")


# --- Multi-year ramp ---


def test_multi_year_ramp_builds_linearly_then_holds_flat() -> None:
    item = _item(realization_percent=Decimal("1"), realization_year=3, tax_rate=Decimal("0"))
    result = simulate_synergies([item], projection_years=4)

    years = result.items[0].years
    assert years[0].realized_fraction == Decimal("1") / Decimal("3")
    assert years[1].realized_fraction == Decimal("2") / Decimal("3")
    assert years[2].realized_fraction == Decimal("1")
    assert years[3].realized_fraction == Decimal("1")  # holds flat after realization_year

    assert years[0].annual_realized_synergy == Decimal("1000") * (Decimal("1") / Decimal("3"))
    assert years[2].annual_realized_synergy == Decimal("1000")


# --- Tax effect ---


def test_tax_effect_reduces_realized_synergy_by_tax_rate() -> None:
    item = _item(annual_run_rate_amount=Decimal("2000"), realization_percent=Decimal("1"), realization_year=1, tax_rate=Decimal("0.3"))
    result = simulate_synergies([item], projection_years=1)

    year = result.items[0].years[0]
    assert year.annual_realized_synergy == Decimal("2000")
    # 2000 * (1 - 0.3) = 1400
    assert year.tax_effected_synergy.value == Decimal("1400")


def test_zero_tax_rate_leaves_realized_synergy_unchanged() -> None:
    item = _item(tax_rate=Decimal("0"))
    result = simulate_synergies([item], projection_years=1)

    year = result.items[0].years[0]
    assert year.tax_effected_synergy.value == year.annual_realized_synergy


# --- Missing inputs must stay unavailable, never silently zero ---


def test_missing_tax_rate_makes_tax_effected_and_cumulative_unavailable_not_zero() -> None:
    item = _item(tax_rate=None)
    result = simulate_synergies([item], projection_years=2)

    for year_result in result.items[0].years:
        # Pretax figures remain fully computable.
        assert year_result.annual_gross_synergy == Decimal("1000")
        assert year_result.annual_realized_synergy == Decimal("1000")
        # After-tax figures are explicitly unavailable, not defaulted to 0.
        assert year_result.tax_effected_synergy.value is None
        assert year_result.tax_effected_synergy.reason is not None
        assert year_result.cumulative_tax_effected_synergy.value is None

    # Aggregate totals propagate the same unavailability rather than
    # silently summing only the items that do have a tax rate.
    assert result.total_tax_effected_synergy_by_year[0].value is None
    assert result.total_tax_effected_synergy_by_year[0].reason is not None
    # Pretax aggregate total is unaffected by the missing tax rate.
    assert result.total_realized_synergy_by_year[0].value == Decimal("1000")


def test_one_item_missing_tax_rate_makes_only_the_aggregate_tax_total_unavailable() -> None:
    with_tax = _item(name="Has Tax", tax_rate=Decimal("0.2"))
    without_tax = _item(name="No Tax", tax_rate=None)
    result = simulate_synergies([with_tax, without_tax], projection_years=1)

    # Aggregate tax-effected total is unavailable because at least one item is missing tax_rate.
    assert result.total_tax_effected_synergy_by_year[0].value is None
    assert "No Tax" in result.total_tax_effected_synergy_by_year[0].reason
    # The individual item that DID have a tax rate is still fully computed.
    has_tax_year = next(r for r in result.items if r.name == "Has Tax").years[0]
    assert has_tax_year.tax_effected_synergy.value == Decimal("800")
    # Pretax aggregate is unaffected and sums both items.
    assert result.total_realized_synergy_by_year[0].value == Decimal("2000")


# --- Multiple items / category aggregation (reconciliation transparency) ---


def test_multiple_categories_aggregate_run_rate_and_year_totals() -> None:
    revenue_item = _item(category="revenue", name="Cross-sell", annual_run_rate_amount=Decimal("500"), tax_rate=Decimal("0.25"))
    cost_item = _item(category="cost", name="Facilities", annual_run_rate_amount=Decimal("300"), tax_rate=Decimal("0.25"))
    headcount_item = _item(category="headcount", name="Org overlap", annual_run_rate_amount=Decimal("200"), tax_rate=Decimal("0.25"))

    result = simulate_synergies([revenue_item, cost_item, headcount_item], projection_years=1)

    assert result.total_run_rate_by_category == {
        "revenue": Decimal("500"),
        "cost": Decimal("300"),
        "headcount": Decimal("200"),
    }
    # realized (pretax) = 500+300+200 = 1000; tax-effected = 1000*0.75 = 750
    assert result.total_realized_synergy_by_year[0].value == Decimal("1000")
    assert result.total_tax_effected_synergy_by_year[0].value == Decimal("750")


def test_empty_synergy_list_produces_zero_totals_not_missing() -> None:
    result = simulate_synergies([], projection_years=2)

    assert result.items == []
    assert result.total_run_rate_by_category == {}
    assert all(year.value == Decimal("0") for year in result.total_realized_synergy_by_year)
    assert all(year.value == Decimal("0") for year in result.total_tax_effected_synergy_by_year)
