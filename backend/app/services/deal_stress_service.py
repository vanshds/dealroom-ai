"""Deal Stress Agent.

Bounded scenario exploration around a saved deal scenario. EVERY financial
number comes from the existing deterministic engines
(`build_deal_scenario`, `run_dcf`); this module only perturbs inputs, calls
them, ranks the calculated swings, finds breakpoints by bisection, and asks
an LLM (optionally) to INTERPRET the finished table. An explanation that
contains a figure not present in the calculated results is rejected. The
base scenario is never modified: what-ifs are computed in memory and only
become a new, separately named scenario via an explicit "apply" call.

Outcome metric: EPS accretion/(dilution) as the engine reports it (a ratio:
-0.05 = -5%). Sensitivity classes are by the calculated swing across the
tested range: HIGH >= 5 percentage points, MEDIUM >= 1, LOW < 1.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.deal import Deal
from app.models.deal_intelligence import DealStressRun
from app.models.deal_scenario import DealScenario
from app.prompts.deal_stress import INTERPRET_SYSTEM_PROMPT, build_interpret_message
from app.schemas.dcf import DCFAssumptions
from app.schemas.deal_scenario import DealScenarioInputs, DealScenarioResult
from app.schemas.deal_stress import (
    STRESS_VARIABLES,
    LLMStressInterpretation,
    StressRunRead,
    WhatIfResult,
)
from app.services import deal_scenario_record_service
from app.services.dcf_service import run_dcf
from app.services.deal_scenario_record_service import _resolve_missing_inputs
from app.services.deal_scenario_service import build_deal_scenario
from app.services.due_diligence_service import run_grounded_extraction
from app.services.llm_provider import LLMProvider, get_llm_provider

HIGH_SWING = Decimal("0.05")
MEDIUM_SWING = Decimal("0.01")
BISECTION_STEPS = 22

LABELS = {
    "offer_price_per_share": "Offer price per share",
    "financing_amount": "Financing amount",
    "interest_rate": "Financing interest rate",
    "tax_rate": "Tax rate",
    "synergy_amount": "Synergy amount",
    "synergy_realization_percent": "Synergy realization",
    "cash_consideration_percent": "Cash share of consideration",
}

# variable -> (mode, steps). 'mul': base x step ; 'add': base + step. Clamped per variable.
_STEPS: dict[str, tuple[str, tuple[Decimal, ...]]] = {
    "offer_price_per_share": ("mul", tuple(Decimal(x) for x in ("0.8", "0.9", "1.1", "1.2"))),
    "financing_amount": ("mul", tuple(Decimal(x) for x in ("0.5", "0.75", "1.25", "1.5"))),
    "interest_rate": ("add", tuple(Decimal(x) for x in ("-0.02", "-0.01", "0.01", "0.02"))),
    "tax_rate": ("add", tuple(Decimal(x) for x in ("-0.05", "-0.025", "0.025", "0.05"))),
    "synergy_amount": ("mul", tuple(Decimal(x) for x in ("0.5", "0.75", "1.25", "1.5"))),
    "synergy_realization_percent": ("mul", tuple(Decimal(x) for x in ("0.5", "0.75", "1.25"))),
    "cash_consideration_percent": ("add", tuple(Decimal(x) for x in ("-0.2", "-0.1", "0.1", "0.2"))),
}
_CLAMP = {
    "interest_rate": (Decimal(0), Decimal("1")), "tax_rate": (Decimal(0), Decimal(1)),
    "synergy_realization_percent": (Decimal(0), Decimal(1)), "cash_consideration_percent": (Decimal(0), Decimal(1)),
}
# Search bounds for breakpoint bisection: (low, high) as multiplier of base for 'mul', absolute for others.
_BREAKPOINT_BOUNDS = {
    "offer_price_per_share": ("mul", Decimal("0.25"), Decimal("3")),
    "interest_rate": ("abs", Decimal(0), None),  # high = base + 0.20
    "synergy_realization_percent": ("abs", Decimal(0), Decimal(1)),
    "synergy_amount": ("mul", Decimal(0), Decimal("4")),
}


class _Budget:
    def __init__(self, max_runs: int) -> None:
        self.left = max_runs
        self.used = 0

    def take(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        self.used += 1
        return True


@dataclass
class _Engine:
    db: Session
    base_inputs: DealScenarioInputs
    budget: _Budget

    def run(self, overrides: dict[str, Decimal]) -> tuple[DealScenarioResult | None, str | None]:
        """Returns (result, reason). reason is set when the engine could not
        compute the variant (budget exhausted or invalid inputs)."""
        if not self.budget.take():
            return None, "run budget exhausted"
        data = self.base_inputs.model_dump()
        data.update(overrides)
        if "cash_consideration_percent" in overrides:
            data["stock_consideration_percent"] = Decimal(1) - overrides["cash_consideration_percent"]
        try:
            return build_deal_scenario(self.db, DealScenarioInputs.model_validate(data)), None
        except Exception as exc:  # noqa: BLE001 - an invalid variant is reported, never crashes the run
            return None, f"{type(exc).__name__}: {exc}"[:200]

    def outcome(self, overrides: dict[str, Decimal]) -> tuple[Decimal | None, str | None]:
        result, reason = self.run(overrides)
        if result is None:
            return None, reason
        metric = result.eps_accretion_dilution_percent
        return (metric.value, None) if metric.value is not None else (None, metric.reason or "EPS accretion unavailable")


def _pp(value: Decimal | None) -> str | None:
    return None if value is None else str((value * 100).quantize(Decimal("0.01")))


def _clamped(variable: str, value: Decimal) -> Decimal:
    low, high = _CLAMP.get(variable, (None, None))
    if low is not None:
        value = max(value, low)
    if high is not None:
        value = min(value, high)
    return value


def _tested_values(variable: str, base: Decimal) -> list[Decimal]:
    mode, steps = _STEPS[variable]
    values = [_clamped(variable, base * s if mode == "mul" else base + s) for s in steps]
    seen: set[Decimal] = set()
    unique = []
    for v in values:
        if v != base and v not in seen and v >= 0:
            seen.add(v)
            unique.append(v)
    return sorted(unique)


def _applicable(variable: str, base: DealScenarioInputs) -> str | None:
    """None if the variable can be stress-tested, else why not."""
    value = getattr(base, variable)
    if variable == "financing_amount" and value == 0:
        return "base scenario has no financing"
    if variable == "interest_rate" and base.financing_amount == 0:
        return "base scenario has no financing, so the interest rate has no effect"
    if variable == "synergy_amount" and value == 0:
        return "base scenario assumes no synergies"
    if variable == "synergy_realization_percent" and base.synergy_amount == 0:
        return "base scenario assumes no synergies"
    return None


def _one_way(engine: _Engine, base_outcome: Decimal) -> list[dict]:
    rows = []
    for variable in STRESS_VARIABLES:
        base_value = getattr(engine.base_inputs, variable)
        skip = _applicable(variable, engine.base_inputs)
        if skip:
            rows.append({"variable": variable, "label": LABELS[variable], "base_value": str(base_value),
                         "classification": "UNAVAILABLE", "reason": skip, "points": []})
            continue
        points = []
        for value in _tested_values(variable, base_value):
            outcome, reason = engine.outcome({variable: value})
            points.append({"value": str(value), "outcome": None if outcome is None else str(outcome), "reason": reason})
        computed = [Decimal(p["outcome"]) for p in points if p["outcome"] is not None]
        if not computed:
            rows.append({"variable": variable, "label": LABELS[variable], "base_value": str(base_value),
                         "classification": "UNAVAILABLE", "reason": points[0]["reason"] if points else "no tested values", "points": points})
            continue
        low_out, high_out = min(computed + [base_outcome]), max(computed + [base_outcome])
        swing = high_out - low_out
        rows.append({
            "variable": variable, "label": LABELS[variable], "base_value": str(base_value), "points": points,
            "tested_range": [str(min(Decimal(p["value"]) for p in points)), str(max(Decimal(p["value"]) for p in points))],
            "outcome_min": str(low_out), "outcome_max": str(high_out), "swing": str(swing), "swing_pp": _pp(swing),
            "classification": "HIGH SENSITIVITY" if swing >= HIGH_SWING else "MEDIUM SENSITIVITY" if swing >= MEDIUM_SWING else "LOW SENSITIVITY",
        })
    return rows


def _bisect(engine: _Engine, variable: str, base_outcome: Decimal) -> dict:
    """Find the value of `variable` where EPS accretion crosses zero, within
    the variable's bounds. Reports 'no breakpoint within range' when the
    outcome does not change sign (never extrapolates)."""
    base_value = getattr(engine.base_inputs, variable)
    mode, low_bound, high_bound = _BREAKPOINT_BOUNDS[variable]
    low = base_value * low_bound if mode == "mul" else low_bound
    high = base_value * high_bound if mode == "mul" else (high_bound if high_bound is not None else base_value + Decimal("0.20"))
    entry = {"variable": variable, "label": LABELS[variable], "base_value": str(base_value),
             "search_range": [str(low), str(high)], "metric": "EPS accretion/(dilution) = 0"}
    f_low, r1 = engine.outcome({variable: low})
    f_high, r2 = engine.outcome({variable: high})
    if f_low is None or f_high is None:
        return {**entry, "found": False, "reason": r1 or r2 or "outcome unavailable at range ends"}
    if (f_low > 0) == (f_high > 0) or f_low == 0 or f_high == 0:
        if f_low == 0 or f_high == 0:
            value = low if f_low == 0 else high
            return {**entry, "found": True, "value": str(value), "outcome_at_value": "0"}
        return {**entry, "found": False, "reason": "no sign change within the tested range",
                "outcome_at_low": str(f_low), "outcome_at_high": str(f_high)}
    for _ in range(BISECTION_STEPS):
        mid = (low + high) / 2
        f_mid, reason = engine.outcome({variable: mid})
        if f_mid is None:
            return {**entry, "found": False, "reason": reason or "outcome unavailable during search"}
        if (f_mid > 0) == (f_low > 0):
            low, f_low = mid, f_mid
        else:
            high = mid
    value = (low + high) / 2
    base_accretive = base_outcome > 0
    return {**entry, "found": True, "value": str(value.quantize(Decimal("0.0001"))),
            "base_outcome_is_accretive": base_accretive,
            "outcome_at_value": str((engine.outcome({variable: value})[0] or Decimal(0)).quantize(Decimal("0.000001")))}


def _two_way(engine: _Engine, first: dict, second: dict) -> dict:
    v1, v2 = first["variable"], second["variable"]
    values1 = [Decimal(first["base_value"])] + [Decimal(p["value"]) for p in first["points"]]
    values2 = [Decimal(second["base_value"])] + [Decimal(p["value"]) for p in second["points"]]
    values1, values2 = sorted(set(values1)), sorted(set(values2))
    cells = []
    for a in values1:
        for b in values2:
            outcome, reason = engine.outcome({v1: a, v2: b})
            cells.append({v1: str(a), v2: str(b), "outcome": None if outcome is None else str(outcome), "reason": reason})
    return {"x_variable": v1, "y_variable": v2, "x_label": LABELS[v1], "y_label": LABELS[v2],
            "x_values": [str(v) for v in values1], "y_values": [str(v) for v in values2], "cells": cells}


def _dcf_check(db: Session, deal: Deal, base: DealScenarioResult, assumptions: DCFAssumptions, budget: _Budget) -> dict:
    """DCF vs the price paid, plus the lowest growth / highest WACC at which
    the DCF equity value still covers the equity purchase price."""
    price = base.deal.equity_purchase_price

    def equity_value(a: DCFAssumptions) -> Decimal | None:
        if not budget.take():
            return None
        result = run_dcf(db, deal.target_company_id, a)
        return result.equity_value.value if result.valid else None

    base_value = equity_value(assumptions)
    check: dict = {"equity_purchase_price": str(price), "dcf_equity_value": None if base_value is None else str(base_value),
                   "assumptions": assumptions.model_dump(mode="json")}
    if base_value is None:
        return {**check, "valid": False, "reason": "DCF could not be computed for the target with these assumptions"}
    check["valid"] = True
    check["supports_price"] = base_value >= price

    def search(field: str, low: Decimal, high: Decimal, supported_at_low: bool) -> dict:
        def supports(x: Decimal) -> bool | None:
            data = assumptions.model_dump()
            data[field] = x
            try:
                value = equity_value(DCFAssumptions.model_validate(data))
            except Exception:  # noqa: BLE001 - invalid combination (e.g. wacc <= growth) ends the search side
                return None
            return None if value is None else value >= price

        s_low, s_high = supports(low), supports(high)
        if s_low is None or s_high is None or s_low == s_high:
            return {"field": field, "found": False, "search_range": [str(low), str(high)],
                    "reason": "DCF support for the price does not change within the tested range"}
        for _ in range(16):
            mid = (low + high) / 2
            s_mid = supports(mid)
            if s_mid is None:
                break
            if s_mid == s_low:
                low = mid
            else:
                high = mid
        return {"field": field, "found": True, "value": str(((low + high) / 2).quantize(Decimal("0.0001"))),
                "search_range": [str(low), str(high)]}

    growth = search("revenue_growth", Decimal("-0.10"), Decimal("0.30"), False)
    growth["meaning"] = "revenue growth at which DCF equity value equals the equity purchase price"
    wacc = search("wacc", assumptions.terminal_growth + Decimal("0.005"), Decimal("0.25"), True)
    wacc["meaning"] = "WACC at which DCF equity value equals the equity purchase price"
    check["breakpoints"] = [growth, wacc]
    return check


# ---------------------------------------------------------------------------
# Interpretation (LLM) with a no-new-numbers guard
# ---------------------------------------------------------------------------

_FIGURE = re.compile(r"-?\d+(?:\.\d+)?%?")


def _figures_in(text: str) -> set[str]:
    out = set()
    for token in _FIGURE.findall(text):
        plain = token.rstrip("%")
        try:
            value = Decimal(plain)
        except Exception:  # noqa: BLE001
            continue
        if token.endswith("%") or "." in plain or abs(value) >= 100:
            out.add(str(abs(value).normalize()))
    return out


def _allowed_figures(result: dict) -> set[str]:
    import json

    allowed: set[str] = set()
    raw = json.dumps(result)
    for token in re.findall(r"-?\d+(?:\.\d+)?", raw):
        try:
            value = Decimal(token)
        except Exception:  # noqa: BLE001
            continue
        for candidate in (value, value * 100):
            for places in (0, 1, 2, 3, 4):
                allowed.add(str(abs(candidate.quantize(Decimal(1).scaleb(-places))).normalize()))
    return allowed


def _results_text(result: dict) -> str:
    lines = []
    base = result["base"]
    lines.append(f"Base EPS accretion/(dilution): {base['outcome_pp']}%  (transaction value {base['transaction_value']})")
    for row in result["fragility_map"]:
        if row["classification"] == "UNAVAILABLE":
            lines.append(f"- {row['variable']}: not tested ({row['reason']})")
        else:
            lines.append(f"- {row['variable']}: {row['classification']}; swing {row['swing_pp']} percentage points over {row['tested_range'][0]} to {row['tested_range'][1]}")
    for b in result["breakpoints"]:
        lines.append(f"- breakpoint {b['variable']}: " + (f"EPS accretion crosses zero at {b['value']}" if b["found"] else f"none ({b['reason']})"))
    dcf = result.get("dcf")
    if dcf and dcf.get("valid"):
        lines.append(f"- DCF equity value {dcf['dcf_equity_value']} vs equity purchase price {dcf['equity_purchase_price']}")
    return "\n".join(lines)


def deterministic_explanation(result: dict) -> str:
    ranked = [r for r in result["fragility_map"] if r["classification"] != "UNAVAILABLE"]
    ranked.sort(key=lambda r: Decimal(r["swing"]), reverse=True)
    if not ranked:
        return "No variable could be stress-tested for this scenario."
    top = ranked[0]
    parts = [f"EPS accretion/(dilution) is most sensitive to {top['label'].lower()} ({top['classification'].lower()}, "
             f"{top['swing_pp']} percentage point swing across the tested range)."]
    found = [b for b in result["breakpoints"] if b["found"]]
    if found:
        b = found[0]
        parts.append(f"EPS accretion crosses zero when {b['label'].lower()} reaches {b['value']}.")
    return " ".join(parts)


def _interpret(result: dict, provider: LLMProvider, budget_used: list[int]) -> tuple[dict, str | None]:
    interpretation = {"source": "deterministic", "explanation": deterministic_explanation(result),
                      "priority_variables": [], "suggested_tests": [], "rejected_ai_explanation": None}
    output, error = run_grounded_extraction(
        provider, system_prompt=INTERPRET_SYSTEM_PROMPT,
        user_message=build_interpret_message(_results_text(result)), output_schema=LLMStressInterpretation,
    )
    budget_used[0] += 1
    if error is not None:
        return interpretation, error
    if output is None:
        return interpretation, None
    text = output.explanation.strip()
    if text and not text.startswith("[mock-llm"):
        unknown = _figures_in(text) - _allowed_figures(result)
        if unknown:
            interpretation["rejected_ai_explanation"] = f"AI explanation discarded: it contained figures not in the calculated results ({', '.join(sorted(unknown))})."
        else:
            interpretation.update(source="ai", explanation=text)
    priority = [v for v in output.priority_variables if v in STRESS_VARIABLES][:3]
    interpretation["priority_variables"] = priority
    tests = []
    for test in output.suggested_tests[:3]:
        if test.variable in STRESS_VARIABLES and test.low < test.high:
            tests.append({"variable": test.variable, "label": LABELS[test.variable], "low": str(test.low),
                          "high": str(test.high), "rationale": test.rationale})
    interpretation["suggested_tests"] = tests
    return interpretation, None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _scenario(db: Session, deal_id: int, scenario_id: int) -> DealScenario:
    return deal_scenario_record_service.get_scenario(db, deal_id, scenario_id)


def _base_inputs(db: Session, scenario: DealScenario) -> DealScenarioInputs:
    resolved, _ = _resolve_missing_inputs(db, DealScenarioInputs.model_validate(scenario.inputs))
    return resolved


def run_stress(
    db: Session,
    deal_id: int,
    *,
    scenario_id: int,
    max_runs: int = 200,
    use_llm: bool = True,
    dcf_assumptions: DCFAssumptions | None = None,
    provider: LLMProvider | None = None,
) -> StressRunRead:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    scenario = _scenario(db, deal_id, scenario_id)
    config = {"scenario_id": scenario_id, "max_runs": max_runs, "use_llm": use_llm,
              "outcome_metric": "eps_accretion_dilution_percent",
              "thresholds": {"high_swing_pp": "5", "medium_swing_pp": "1"}}
    run = DealStressRun(deal_id=deal_id, scenario_id=scenario_id, state="RUNNING", config=config)
    db.add(run)
    db.commit()

    try:
        _execute(db, run, deal, scenario, max_runs=max_runs, use_llm=use_llm, dcf_assumptions=dcf_assumptions, provider=provider)
    except Exception as exc:  # noqa: BLE001 - leave a FAILED run, not a stuck RUNNING one
        db.rollback()
        run = db.get(DealStressRun, run.id)
        run.state, run.error = "FAILED", f"{type(exc).__name__}: {exc}"[:500]
        db.commit()
    return StressRunRead.model_validate(db.get(DealStressRun, run.id))


def _execute(db, run, deal, scenario, *, max_runs, use_llm, dcf_assumptions, provider) -> None:
    budget = _Budget(max_runs)
    base_inputs = _base_inputs(db, scenario)
    engine = _Engine(db, base_inputs, budget)
    base_result, reason = engine.run({})
    if base_result is None:
        run.state, run.error = "VALIDATION_ERROR", f"Base scenario could not be calculated: {reason}"
        db.commit()
        return
    base_outcome = base_result.eps_accretion_dilution_percent.value
    if base_outcome is None:
        run.state = "NO_EVIDENCE"
        run.error = f"EPS accretion/(dilution) is unavailable for the base scenario: {base_result.eps_accretion_dilution_percent.reason}"
        run.result = {"base": {"outcome": None, "reason": base_result.eps_accretion_dilution_percent.reason,
                               "transaction_value": str(base_result.transaction_value)}}
        db.commit()
        return

    fragility = _one_way(engine, base_outcome)
    ranked = sorted((r for r in fragility if r["classification"] != "UNAVAILABLE"), key=lambda r: Decimal(r["swing"]), reverse=True)
    two_way = _two_way(engine, ranked[0], ranked[1]) if len(ranked) >= 2 else None

    breakpoints = [_bisect(engine, v, base_outcome) for v in _BREAKPOINT_BOUNDS if _applicable(v, base_inputs) is None]

    dcf = None
    if dcf_assumptions is not None:
        dcf = _dcf_check(db, deal, base_result, dcf_assumptions, budget)

    result = {
        "base": {"outcome": str(base_outcome), "outcome_pp": _pp(base_outcome), "transaction_value": str(base_result.transaction_value),
                 "equity_purchase_price": str(base_result.deal.equity_purchase_price)},
        "fragility_map": fragility, "two_way": two_way, "breakpoints": breakpoints, "dcf": dcf,
        "engine_runs": budget.used, "run_budget": max_runs, "budget_exhausted": budget.left <= 0,
    }
    run.result = result

    llm_error = None
    interpretation = {"source": "deterministic", "explanation": deterministic_explanation(result),
                      "priority_variables": [], "suggested_tests": [], "rejected_ai_explanation": None}
    if use_llm:
        interpretation, llm_error = _interpret(result, provider or get_llm_provider(), [0])
    run.interpretation = interpretation
    run.state = "PARTIAL" if (llm_error or budget.left <= 0) else "COMPLETED"
    run.error = f"AI interpretation unavailable: {llm_error}"[:500] if llm_error else (
        "Run budget exhausted; some tests were not computed." if budget.left <= 0 else None)
    db.commit()


def list_stress_runs(db: Session, deal_id: int) -> list[DealStressRun]:
    return list(db.scalars(select(DealStressRun).where(DealStressRun.deal_id == deal_id).order_by(DealStressRun.id.desc())).all())


def latest_stress_run(db: Session, deal_id: int) -> DealStressRun | None:
    return db.scalars(
        select(DealStressRun).where(DealStressRun.deal_id == deal_id, DealStressRun.state.in_(("COMPLETED", "PARTIAL")))
        .order_by(DealStressRun.id.desc())
    ).first()


def _validated_overrides(overrides: dict[str, Decimal]) -> dict[str, Decimal]:
    unknown = [k for k in overrides if k not in STRESS_VARIABLES]
    if unknown:
        raise ValidationFailedError(f"Unknown stress variable(s): {', '.join(unknown)}.")
    return overrides


def run_what_if(db: Session, deal_id: int, scenario_id: int, overrides: dict[str, Decimal]) -> WhatIfResult:
    """Compute a single what-if in memory. Nothing is saved; the base is untouched."""
    _validated_overrides(overrides)
    scenario = _scenario(db, deal_id, scenario_id)
    engine = _Engine(db, _base_inputs(db, scenario), _Budget(2))
    base_result, _ = engine.run({})
    base_outcome = base_result.eps_accretion_dilution_percent.value if base_result else None
    result, reason = engine.run(overrides)
    outcome = result.eps_accretion_dilution_percent.value if result else None
    delta = (outcome - base_outcome) if (outcome is not None and base_outcome is not None) else None
    return WhatIfResult(
        overrides={k: str(v) for k, v in overrides.items()},
        base_outcome=None if base_outcome is None else str(base_outcome),
        outcome=None if outcome is None else str(outcome), delta_percentage_points=_pp(delta),
        transaction_value=str(result.transaction_value) if result else None,
        reason=reason or (result.eps_accretion_dilution_percent.reason if result and outcome is None else None),
    )


def apply_as_scenario(db: Session, deal_id: int, scenario_id: int, overrides: dict[str, Decimal], name: str) -> WhatIfResult:
    """Saves the what-if as a NEW scenario via the normal scenario service.
    The base scenario row is never modified."""
    _validated_overrides(overrides)
    scenario = _scenario(db, deal_id, scenario_id)
    data = DealScenarioInputs.model_validate(scenario.inputs).model_dump()
    data.update(overrides)
    if "cash_consideration_percent" in overrides:
        data["stock_consideration_percent"] = Decimal(1) - overrides["cash_consideration_percent"]
    inputs = DealScenarioInputs.model_validate(data)
    created = deal_scenario_record_service.create_scenario(db, deal_id, name=name, inputs=inputs)
    outcome = (created.results.get("eps_accretion_dilution_percent") or {}).get("value")
    base = (scenario.results.get("eps_accretion_dilution_percent") or {}).get("value")
    delta = (Decimal(str(outcome)) - Decimal(str(base))) if outcome is not None and base is not None else None
    return WhatIfResult(
        overrides={k: str(v) for k, v in overrides.items()}, base_outcome=None if base is None else str(base),
        outcome=None if outcome is None else str(outcome), delta_percentage_points=_pp(delta),
        transaction_value=str(created.results.get("transaction_value")), saved=True, scenario_id=created.id,
    )
