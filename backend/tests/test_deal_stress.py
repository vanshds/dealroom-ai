"""Deal Stress Agent tests: deterministic provenance, classification,
breakpoints, base-case immutability, isolation, AI-interpretation guards."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.deal_scenario import DealScenario
from app.schemas.dcf import DCFAssumptions
from app.schemas.deal_stress import LLMStressInterpretation
from app.services.dcf_service import run_dcf
from app.services.deal_scenario_record_service import _resolve_missing_inputs, create_scenario
from app.services.deal_scenario_service import build_deal_scenario
from app.services.deal_stress_service import (
    HIGH_SWING,
    MEDIUM_SWING,
    apply_as_scenario,
    run_stress,
    run_what_if,
)
from app.services.llm_provider import MockLLMProvider
from tests.intel_helpers import add_annual_period, new_deal_with_companies, scenario_inputs


def _setup(db: Session, *, financing: str = "40000", synergy: str = "8000"):
    deal, buyer, target = new_deal_with_companies(db)
    add_annual_period(db, buyer.id, 2025, {"revenue": Decimal("900000"), "net_income": Decimal("100000"),
                                           "total_assets": Decimal("2000000"), "stockholders_equity": Decimal("800000")})
    add_annual_period(db, target.id, 2025, {"revenue": Decimal("400000"), "net_income": Decimal("4000"), "operating_income": Decimal("30000"),
                                            "total_assets": Decimal("200000"), "stockholders_equity": Decimal("80000"),
                                            "total_debt": Decimal("20000"), "cash_and_equivalents": Decimal("5000"),
                                            "operating_cash_flow": Decimal("12000"), "capital_expenditures": Decimal("3000"),
                                            "depreciation_and_amortization": Decimal("2000")})
    inputs = scenario_inputs(
        buyer.id, target.id, offer_price_per_share=Decimal("50"), target_shares_outstanding=Decimal("1000"),
        buyer_shares_outstanding=Decimal("5000"), acquirer_share_price=Decimal("100"),
        cash_consideration_percent=Decimal("0.5"), stock_consideration_percent=Decimal("0.5"),
        financing_amount=Decimal(financing), interest_rate=Decimal("0.10"), tax_rate=Decimal("0.25"),
        synergy_amount=Decimal(synergy), synergy_realization_percent=Decimal("1"),
    )
    scenario = create_scenario(db, deal.id, name="Base Case", inputs=inputs)
    return deal, buyer, target, scenario


def _engine_outcome(db: Session, scenario: DealScenario, **overrides) -> Decimal:
    from app.schemas.deal_scenario import DealScenarioInputs

    inputs, _ = _resolve_missing_inputs(db, DealScenarioInputs.model_validate(scenario.inputs))
    data = inputs.model_dump()
    data.update(overrides)
    if "cash_consideration_percent" in overrides:
        data["stock_consideration_percent"] = Decimal(1) - overrides["cash_consideration_percent"]
    return build_deal_scenario(db, DealScenarioInputs.model_validate(data)).eps_accretion_dilution_percent.value


def test_base_outcome_comes_from_the_deterministic_engine(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    assert run.state == "COMPLETED"
    assert Decimal(run.result["base"]["outcome"]) == _engine_outcome(db_session, scenario)


def test_every_tested_point_equals_an_independent_engine_run(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    checked = 0
    for row in run.result["fragility_map"]:
        for point in row["points"][:2]:
            if point["outcome"] is None:
                continue
            expected = _engine_outcome(db_session, scenario, **{row["variable"]: Decimal(point["value"])})
            assert Decimal(point["outcome"]) == expected
            checked += 1
    assert checked >= 8


def test_sensitivity_classification_follows_calculated_swing(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    rows = [r for r in run.result["fragility_map"] if r["classification"] != "UNAVAILABLE"]
    assert rows
    for row in rows:
        swing = Decimal(row["swing"])
        expected = "HIGH SENSITIVITY" if swing >= HIGH_SWING else "MEDIUM SENSITIVITY" if swing >= MEDIUM_SWING else "LOW SENSITIVITY"
        assert row["classification"] == expected
    by_var = {r["variable"]: r for r in rows}
    # financing and synergy variables are tested because the scenario has financing and synergies
    assert "interest_rate" in by_var and "synergy_amount" in by_var and "financing_amount" in by_var
    assert by_var["synergy_amount"]["swing_pp"] is not None


def test_variables_that_do_not_apply_are_reported_not_invented(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session, financing="0", synergy="0")
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    by_var = {r["variable"]: r for r in run.result["fragility_map"]}
    for variable in ("financing_amount", "interest_rate", "synergy_amount", "synergy_realization_percent"):
        assert by_var[variable]["classification"] == "UNAVAILABLE" and by_var[variable]["reason"]


def test_two_way_grid_is_complete_and_matches_engine(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    grid = run.result["two_way"]
    assert grid and len(grid["cells"]) == len(grid["x_values"]) * len(grid["y_values"])
    cell = next(c for c in grid["cells"] if c["outcome"] is not None)
    expected = _engine_outcome(db_session, scenario, **{grid["x_variable"]: Decimal(cell[grid["x_variable"]]),
                                                         grid["y_variable"]: Decimal(cell[grid["y_variable"]])})
    assert Decimal(cell["outcome"]) == expected


def test_breakpoints_are_real_zero_crossings_of_the_engine_outcome(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    found = [b for b in run.result["breakpoints"] if b["found"]]
    assert {b["variable"] for b in found} >= {"synergy_realization_percent", "interest_rate", "offer_price_per_share"}
    for b in found:
        value = Decimal(b["value"])
        at_value = _engine_outcome(db_session, scenario, **{b["variable"]: value})
        assert abs(at_value) < Decimal("0.001")  # the engine's own outcome is ~0 at the reported breakpoint
        lo, hi = (Decimal(x) for x in b["search_range"])
        eps_lo = _engine_outcome(db_session, scenario, **{b["variable"]: lo})
        eps_hi = _engine_outcome(db_session, scenario, **{b["variable"]: hi})
        assert (eps_lo > 0) != (eps_hi > 0)  # sign change within the range => crossing is bracketed


def test_no_breakpoint_is_reported_when_outcome_never_changes_sign(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session, financing="1", synergy="1")  # nearly irrelevant levers
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    not_found = [b for b in run.result["breakpoints"] if not b["found"]]
    assert not_found and all(b["reason"] for b in not_found)


def test_base_case_is_never_modified_and_what_if_is_not_persisted(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    before = (dict(scenario.inputs), dict(scenario.results), scenario.name)
    count_before = db_session.query(DealScenario).filter(DealScenario.deal_id == deal.id).count()

    run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    what_if = run_what_if(db_session, deal.id, scenario.id, {"offer_price_per_share": Decimal("40")})

    db_session.refresh(scenario)
    assert (dict(scenario.inputs), dict(scenario.results), scenario.name) == before
    assert db_session.query(DealScenario).filter(DealScenario.deal_id == deal.id).count() == count_before
    assert what_if.saved is False and what_if.outcome is not None
    assert Decimal(what_if.outcome) == _engine_outcome(db_session, scenario, offer_price_per_share=Decimal("40"))
    assert Decimal(what_if.delta_percentage_points) == ((Decimal(what_if.outcome) - Decimal(what_if.base_outcome)) * 100).quantize(Decimal("0.01"))


def test_apply_creates_a_new_scenario_and_leaves_the_base_alone(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    before = (dict(scenario.inputs), dict(scenario.results))
    applied = apply_as_scenario(db_session, deal.id, scenario.id, {"synergy_amount": Decimal("12000")}, "Stress: higher synergies")
    assert applied.saved and applied.scenario_id != scenario.id
    created = db_session.get(DealScenario, applied.scenario_id)
    assert created.name == "Stress: higher synergies" and created.deal_id == deal.id
    assert Decimal(str(created.inputs["synergy_amount"])) == Decimal("12000")
    db_session.refresh(scenario)
    assert (dict(scenario.inputs), dict(scenario.results)) == before


def test_unknown_variable_and_foreign_scenario_are_rejected(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    other_deal, _b2, _t2 = new_deal_with_companies(db_session)
    with pytest.raises(ValidationFailedError):
        run_what_if(db_session, deal.id, scenario.id, {"revenue": Decimal("1")})
    with pytest.raises(NotFoundError):
        run_stress(db_session, other_deal.id, scenario_id=scenario.id, use_llm=False)
    with pytest.raises(NotFoundError):
        run_what_if(db_session, other_deal.id, scenario.id, {"tax_rate": Decimal("0.2")})


def test_run_budget_is_a_hard_bound(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False, max_runs=10)
    assert run.result["engine_runs"] <= 10 and run.result["budget_exhausted"] is True
    assert run.state == "PARTIAL" and "budget" in run.error.lower()


def test_dcf_check_uses_the_dcf_engine_and_reports_support_for_the_price(db_session: Session) -> None:
    deal, _b, target, scenario = _setup(db_session)
    assumptions = DCFAssumptions(
        projection_years=5, revenue_growth=Decimal("0.05"), operating_margin=Decimal("0.10"), tax_rate=Decimal("0.25"),
        da_percent_of_revenue=Decimal("0.02"), capex_percent_of_revenue=Decimal("0.03"),
        wc_change_percent_of_revenue=Decimal("0.01"), terminal_growth=Decimal("0.02"), wacc=Decimal("0.09"),
    )
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False, dcf_assumptions=assumptions)
    dcf = run.result["dcf"]
    direct = run_dcf(db_session, target.id, assumptions)
    assert dcf["valid"] is True and Decimal(dcf["dcf_equity_value"]) == direct.equity_value.value
    assert dcf["supports_price"] == (direct.equity_value.value >= Decimal(dcf["equity_purchase_price"]))
    assert {b["field"] for b in dcf["breakpoints"]} == {"revenue_growth", "wacc"}


# --- AI interpretation guards -------------------------------------------------


def test_ai_interpretation_is_used_only_when_it_adds_no_new_numbers(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    first = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    top = max((r for r in first.result["fragility_map"] if r["classification"] != "UNAVAILABLE"), key=lambda r: Decimal(r["swing"]))

    good = MockLLMProvider()
    good.queue_response(LLMStressInterpretation(
        explanation=f"The outcome is most sensitive to {top['label'].lower()}, with a {top['swing_pp']} percentage point swing.",
        priority_variables=[top["variable"], "not_a_variable"],
        suggested_tests=[{"variable": "interest_rate", "low": "0.06", "high": "0.08", "rationale": "narrow the band"},
                         {"variable": "bogus", "low": "1", "high": "2"}, {"variable": "tax_rate", "low": "0.3", "high": "0.2"}],
    ))
    accepted = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=True, provider=good)
    assert accepted.interpretation["source"] == "ai"
    assert accepted.interpretation["priority_variables"] == [top["variable"]]
    assert [t["variable"] for t in accepted.interpretation["suggested_tests"]] == ["interest_rate"]  # unknown var and inverted range dropped

    bad = MockLLMProvider()
    bad.queue_response(LLMStressInterpretation(explanation="The deal becomes dilutive if financing costs exceed 17.3% which is plainly risky."))
    rejected = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=True, provider=bad)
    assert rejected.interpretation["source"] == "deterministic"
    assert "17.3" in rejected.interpretation["rejected_ai_explanation"]


def test_provider_failure_keeps_deterministic_results_and_is_partial(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    failing = MockLLMProvider()
    failing.queue_response(RuntimeError("429 quota exhausted"))
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=True, provider=failing)
    assert run.state == "PARTIAL" and "429" in run.error
    assert run.result["fragility_map"] and run.interpretation["source"] == "deterministic"
    assert "most sensitive" in run.interpretation["explanation"]


def test_default_mock_placeholder_is_never_shown_as_ai_text(db_session: Session) -> None:
    deal, _b, _t, scenario = _setup(db_session)
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=True, provider=MockLLMProvider())
    assert run.interpretation["source"] == "deterministic" and "mock-llm" not in run.interpretation["explanation"]


def test_base_without_eps_is_no_evidence_not_a_fabricated_table(db_session: Session) -> None:
    deal, buyer, target = new_deal_with_companies(db_session)  # no financial data at all
    scenario = create_scenario(db_session, deal.id, name="Empty", inputs=scenario_inputs(buyer.id, target.id))
    run = run_stress(db_session, deal.id, scenario_id=scenario.id, use_llm=False)
    assert run.state == "NO_EVIDENCE" and "unavailable" in run.error.lower()
    assert "fragility_map" not in run.result
