"""Plain-language explanations of Algorithm Lab results, and the validation gate.

Everything here is deterministic: sentences are assembled from the stored numbers, so they can be checked against the tables. The
explanations teach what a number means and what it cannot show; they never predict returns or recommend trading."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio.algo_models import AlgoRun, AlgoVersion


def _g(d, *path, default=None):
    cur = d
    for k in path:
        cur = cur.get(k) if isinstance(cur, dict) else None
        if cur is None:
            return default
    return cur


def _pc(x, d=1, sign=False):
    if x is None:
        return "n/a"
    return f"{x * 100:+.{d}f}%" if sign else f"{x * 100:.{d}f}%"


def _n(x, d=2):
    return "n/a" if x is None else f"{x:.{d}f}"


def _money(x):
    return "n/a" if x is None else f"{x:,.0f}"


def _item(title: str, text: str, tone: str = "info") -> dict:
    return {"title": title, "text": text, "tone": tone}


def _sharpe_words(s):
    if s is None:
        return "Sharpe could not be computed."
    if s < 0:
        return "A negative Sharpe means the strategy earned less than a risk-free deposit for the risk taken."
    if s < 0.5:
        return "A Sharpe below 0.5 is weak: the return was small for the swings endured."
    if s < 1:
        return "A Sharpe between 0.5 and 1 is reasonable, roughly in line with a broad stock index."
    return "A Sharpe above 1 is strong, which in a backtest is also a reason to look for overfitting or luck before believing it."


# ───────────────────────────── explanations ─────────────────────────────


def explain_backtest(res: dict) -> list[dict]:
    m = res.get("metrics") or {}
    out: list[dict] = []
    cap, final, total, cagr = m.get("initial_capital"), m.get("final_value"), m.get("total_return"), _g(m, "cagr", "value")
    out.append(_item("What happened", f"{_money(cap)} grew to {_money(final)} over the test window ({_pc(total, 1, True)} in total, about {_pc(cagr, 1, True)} a year) after all trading costs. "
                     "This is what the rules would have done on past prices; it says nothing certain about the future.", "good" if (total or 0) > 0 else "warn"))
    bench = m.get("benchmark_return")
    if bench is not None and total is not None:
        diff = total - bench
        out.append(_item("Versus the market", f"The benchmark returned {_pc(bench, 1, True)} over the same window, so the strategy {'beat' if diff > 0 else 'trailed'} it by {_pc(abs(diff), 1)} points. "
                         + ("Beating the benchmark in one backtest is not proof of skill: check whether it did so with more risk." if diff > 0 else "Many simple rules trail a plain index fund once costs are paid; that is a normal finding, not a bug."), "good" if diff > 0 else "warn"))
    sh = _g(m, "sharpe", "value")
    out.append(_item("Return for the risk taken", f"Sharpe ratio {_n(sh)}, volatility {_pc(_g(m, 'volatility', 'value'))}. {_sharpe_words(sh)}", "info"))
    mdd = _g(m, "max_drawdown", "value")
    if mdd is not None:
        out.append(_item("Worst fall", f"At its worst the strategy was {_pc(abs(mdd), 1)} below its previous peak. On {_money(cap)} that is a paper loss of about {_money(abs(mdd) * (cap or 0))} from the high, "
                         "so ask yourself whether you would have held on through it.", "warn" if mdd < -0.3 else "info"))
    to, cost = m.get("turnover_annualized"), m.get("costs_pct_of_capital")
    if to is not None:
        heavy = to > 4
        out.append(_item("Trading and costs", f"The portfolio turned over about {_pc(to, 0)} of its value each year and paid {_pc(cost, 2)} of starting capital in costs in total. "
                         + ("That is heavy trading, so the result is sensitive to the cost assumptions; try doubling them." if heavy else "Turnover is moderate, so costs are not the main driver of the result."), "warn" if heavy else "info"))
    beta = _g(m, "beta", "value")
    if beta is not None:
        out.append(_item("Market exposure", f"Beta is {_n(beta)}: for each 1% the benchmark moved, the strategy tended to move {_n(beta)}%. A high beta means part of the return is simply taking market risk.", "info"))
    if res.get("survivorship_bias"):
        out.append(_item("Biased upward", "The stock list is today's list, so companies that failed or were dropped are missing. That flatters every backtest on an index universe. Treat the result as an upper bound.", "warn"))
    return out


def explain_walkforward(res: dict) -> list[dict]:
    s = res.get("summary") or {}
    out = [_item("What this test does", f"The history was cut into {s.get('windows', 0)} windows. For each one the rules (and parameters, if any) were fitted on {res.get('train_years')} years and then judged on the next {res.get('test_years')} year(s) they had never seen. "
                 "It is the closest thing to a fair exam in a backtest.")]
    if not s.get("windows_evaluated"):
        out.append(_item("No result", "The strategy picked no holdings in the test windows, so there is nothing to judge. Give it a longer history or looser rules.", "warn"))
        return out
    isr, osr, ret = _g(s, "sharpe", "in_sample"), _g(s, "sharpe", "out_of_sample"), s.get("sharpe_retention")
    out.append(_item("Fitted data versus unseen data", f"Average Sharpe was {_n(isr)} on the data the rules were fitted to and {_n(osr)} on unseen data. "
                     + (f"The strategy kept {_pc(ret, 0)} of its in-sample Sharpe out of sample." if ret is not None else "Retention could not be computed because the in-sample Sharpe was not positive."), "info"))
    if s.get("flag"):
        out.append(_item("Why the score dropped", s["flag"] + " Rules tuned to the past often capture noise that does not repeat. The usual remedies are fewer parameters, simpler rules, longer look-backs and a wider universe, "
                         "not a better-looking parameter.", "warn"))
    elif _lost_money(s):
        out.append(_item("Lost money on unseen data", "The rule did not earn a positive return for its risk on data it had not seen, so it does not pass, however consistent it was.", "warn"))
    elif ret is not None:
        out.append(_item("Held up out of sample", "Performance on unseen data stayed close to the fitted data, which is what a rule capturing something real tends to look like. It is encouraging, not a guarantee.", "good"))
    chosen = {tuple(sorted((r.get("chosen_params") or {}).items())) for r in res.get("rows", []) if r.get("chosen_params")}
    if len(chosen) > 2:
        out.append(_item("Unstable parameters", f"The 'best' parameters changed in {len(chosen)} different ways across windows. If the best setting keeps moving, none of them is dependable.", "warn"))
    return out


def explain_robustness(res: dict) -> list[dict]:
    if not res.get("available"):
        return [_item("No sensitivity map", res.get("reason") or "There were too few valid parameter combinations to judge.", "warn")]
    out = [_item("What this test does", "The strategy was re-run with nearby parameter values. A real effect works across a neighbourhood of settings; a lucky one only works at a single spike.")]
    if res.get("overfitting_suspected"):
        out.append(_item("Fragile result", " ".join(res.get("overfitting_flags") or []) or "The best result is an isolated peak.", "warn"))
    else:
        out.append(_item("Stable region", "Neighbouring settings give similar results, so the outcome does not hinge on one number.", "good"))
    rc = res.get("recommended_cell")
    if rc:
        out.append(_item("Where to look", f"The most stable area is around {rc.get('x')}" + (f" and {rc.get('y')}" if rc.get("y") is not None else "") + ", not the single best cell. Pick settings from a plateau, never from a peak.", "info"))
    return out


def explain_montecarlo(res: dict) -> list[dict]:
    fv, dd = res.get("final_value") or {}, res.get("max_drawdown") or {}
    cap = res.get("starting_capital")
    return [
        _item("What this shows", f"{res.get('paths', 0):,} possible futures were simulated by reshuffling the strategy's own past daily results. It shows how much luck in the order of returns matters. It is not a forecast."),
        _item("Range of outcomes", f"After {res.get('horizon_days')} trading days, the middle outcome is {_money(fv.get('p50'))} from {_money(cap)}. The unlucky 1-in-20 case ends near {_money(fv.get('p5'))} and the lucky 1-in-20 case near {_money(fv.get('p95'))}.", "info"),
        _item("Chance of losing money", f"In {_pc(res.get('probability_of_loss'), 0)} of simulated paths the strategy ended below its starting value, and in {_pc(res.get('probability_drawdown_over_20'), 0)} it fell more than 20% from a peak at some point. Typical worst fall was {_pc(abs(dd.get('p50') or 0), 0)}.",
              "warn" if (res.get("probability_of_loss") or 0) > 0.3 else "info"),
        _item("Limit", res.get("caveat") or "", "info"),
    ]


def explain_regimes(res: dict) -> list[dict]:
    rows = [r for r in res.get("rows", []) if r.get("available")]
    out = [_item("What this shows", "The history is split into market conditions (rising, falling, high volatility and so on) using simple rules on the benchmark. It shows when the rules work and when they struggle.")]
    if rows:
        worst = min(rows, key=lambda r: r.get("relative_annualized", 0))
        best = max(rows, key=lambda r: r.get("relative_annualized", 0))
        out.append(_item("Where it struggles", f"The weakest period versus the benchmark was '{worst['regime']}' ({_pc(worst['relative_annualized'], 1, True)} a year relative). The strongest was '{best['regime']}' ({_pc(best['relative_annualized'], 1, True)}). "
                         "Every rule has a climate it dislikes; knowing yours is part of using it.", "info"))
    return out


def explain_portfolio_test(res: dict) -> list[dict]:
    v = res.get("verdict") or {}
    out = [_item("The question", f"If this portfolio's holdings had been traded by this rule instead of held as they are, would you have been better off? Both start with the same money; the rule pays trading costs and the held portfolio pays only a one-off entry cost.")]
    out.append(_item("Answer", v.get("headline", "n/a"), "good" if v.get("beat_hold") else "warn"))
    for line in v.get("lines", []):
        out.append(_item("Detail", line, "info"))
    for n in res.get("notes", []):
        out.append(_item("Caveat", n, "warn"))
    return out


EXPLAINERS = {"backtest": explain_backtest, "walkforward": explain_walkforward, "robustness": explain_robustness, "montecarlo": explain_montecarlo, "regime": explain_regimes, "portfolio_test": explain_portfolio_test}


def explain_run(run: AlgoRun) -> dict:
    if run.status != "completed" or not run.result:
        return {"run_id": run.id, "kind": run.kind, "items": [], "note": "Explanations appear when the run has completed."}
    fn = EXPLAINERS.get(run.kind)
    items = fn(run.result) if fn else []
    return {"run_id": run.id, "kind": run.kind, "items": items, "note": "Generated from the stored numbers by fixed rules; no prediction, no advice."}


# ───────────────────────────── validation gate ─────────────────────────────

MIN_WINDOWS = 2


def _lost_money(summary: dict) -> bool:
    """True unless both the unseen-data return and Sharpe are positive (a missing figure does not count as positive)."""
    cagr, sharpe = _g(summary, "cagr", "out_of_sample"), _g(summary, "sharpe", "out_of_sample")
    return cagr is None or sharpe is None or cagr <= 0 or sharpe <= 0


def _latest(db: Session, version: AlgoVersion, kind: str) -> AlgoRun | None:
    return db.scalars(select(AlgoRun).where(AlgoRun.version_id == version.id, AlgoRun.kind == kind, AlgoRun.status == "completed").order_by(AlgoRun.id.desc())).first()


def validation_status(db: Session, version: AlgoVersion) -> dict:
    """Is this version fit to be paper-traded? Required: a completed backtest; a walk-forward with at least two evaluated windows that is not
    flagged for overfitting; and, when the strategy declares a parameter grid, a robustness map that is not flagged. A Monte Carlo run is
    recommended, never required. Passing means 'no red flag found', not 'works'."""
    checks: list[dict] = []
    bt_run, wf_run, rb_run, mc_run = (_latest(db, version, k) for k in ("backtest", "walkforward", "robustness", "montecarlo"))

    if bt_run is None:
        checks.append({"key": "backtest", "label": "Backtest with costs", "state": "missing", "required": True, "detail": "Run a backtest first.", "action": "backtest"})
    else:
        m = bt_run.result.get("metrics", {})
        checks.append({"key": "backtest", "label": "Backtest with costs", "state": "pass", "required": True, "action": "backtest",
                       "detail": f"Net CAGR {_pc(_g(m, 'cagr', 'value'), 1, True)}, Sharpe {_n(_g(m, 'sharpe', 'value'))}, worst fall {_pc(_g(m, 'max_drawdown', 'value'), 0)}."})

    if wf_run is None:
        checks.append({"key": "walkforward", "label": "Walk-forward test on unseen data", "state": "missing", "required": True, "action": "walkforward",
                       "detail": "Fit on past windows and judge on the next unseen window. This is the test that catches overfitting."})
    else:
        s = wf_run.result.get("summary", {})
        n = s.get("windows_evaluated", 0)
        if n < MIN_WINDOWS:
            checks.append({"key": "walkforward", "label": "Walk-forward test on unseen data", "state": "fail", "required": True, "action": "walkforward",
                           "detail": f"Only {n} window(s) could be evaluated; at least {MIN_WINDOWS} are needed. The history is too short or the rule selected nothing."})
        elif s.get("flag"):
            checks.append({"key": "walkforward", "label": "Walk-forward test on unseen data", "state": "fail", "required": True, "action": "walkforward", "detail": s["flag"]})
        elif _lost_money(s):
            checks.append({"key": "walkforward", "label": "Walk-forward test on unseen data", "state": "fail", "required": True, "action": "walkforward",
                           "detail": f"The rule did not make money on unseen data (average CAGR {_pc(_g(s, 'cagr', 'out_of_sample'), 1, True)}, Sharpe {_n(_g(s, 'sharpe', 'out_of_sample'))})."})
        else:
            ret = s.get("sharpe_retention")
            checks.append({"key": "walkforward", "label": "Walk-forward test on unseen data", "state": "pass", "required": True, "action": "walkforward",
                           "detail": f"{n} unseen windows; out-of-sample Sharpe {_n(_g(s, 'sharpe', 'out_of_sample'))}" + (f", {_pc(ret, 0)} of in-sample." if ret is not None else ".")})

    if (version.spec or {}).get("param_grid"):
        if rb_run is None:
            checks.append({"key": "robustness", "label": "Parameter robustness", "state": "missing", "required": True, "action": "robustness", "detail": "This strategy has tunable parameters; check that nearby settings give similar results."})
        elif not rb_run.result.get("available", True) or rb_run.result.get("overfitting_suspected"):
            checks.append({"key": "robustness", "label": "Parameter robustness", "state": "fail", "required": True, "action": "robustness",
                           "detail": " ".join(rb_run.result.get("overfitting_flags") or []) or rb_run.result.get("reason") or "The result is a fragile peak."})
        else:
            checks.append({"key": "robustness", "label": "Parameter robustness", "state": "pass", "required": True, "action": "robustness", "detail": "Nearby parameter values give similar results."})

    checks.append({"key": "montecarlo", "label": "Monte Carlo luck check (recommended)", "state": "pass" if mc_run else "missing", "required": False, "action": "montecarlo",
                   "detail": ("Loss probability " + _pc(mc_run.result.get("probability_of_loss"), 0) + ".") if mc_run else "Optional: shows how much the result depends on the order of good and bad days."})

    required = [c for c in checks if c["required"]]
    failed = [c for c in required if c["state"] == "fail"]
    missing = [c for c in required if c["state"] == "missing"]
    validated = not failed and not missing
    status = "validated" if validated else "needs_work" if failed else "incomplete"
    headline = {"validated": "Validated: no overfitting red flag found. This is not proof the rule will work.",
                "needs_work": "Not validated: " + "; ".join(c["label"] for c in failed) + " raised a red flag.",
                "incomplete": "Not validated yet: run " + ", ".join(c["label"].lower() for c in missing) + "."}[status]
    return {"status": status, "validated": validated, "headline": headline, "checks": checks, "version": version.version}
