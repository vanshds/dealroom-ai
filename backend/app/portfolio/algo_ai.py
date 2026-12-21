"""AI Strategy Analyst: answers questions about a strategy using ONLY its stored deterministic results. The LLM (optional) may reword
the computed answer; any figure it adds that is not in the results causes its text to be discarded."""

from __future__ import annotations

import re

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio import algo_service as svc
from app.portfolio.algo_models import AlgoRun, AlgoStrategy
from app.portfolio.grounding import explain_with_llm

SYSTEM = ("You are a quantitative strategy analyst. Rewrite the computed ANSWER DATA as a short plain-language explanation using ONLY its numbers. Never add a figure that is not in it, never predict future performance, "
          "never recommend trading. Say what the evidence shows and what it cannot show. Under 140 words.")
EXAMPLES = ["Why did this strategy fail in 2022?", "Why is out-of-sample performance weaker?", "Which parameters are fragile?", "Does transaction cost matter?", "Where does this strategy historically struggle?",
            "Compare Strategy A and B.", "Why is drawdown high?"]


def pc(x, d=1):
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def latest_runs(db: Session, strategy_id: int, version: int | None = None) -> dict:
    v = svc.get_version(db, strategy_id, version)
    out = {}
    for r in db.scalars(select(AlgoRun).where(AlgoRun.version_id == v.id, AlgoRun.status == "completed").order_by(AlgoRun.id)):
        out[r.kind] = r.result
    return {"version": v, "runs": out}


def _resp(answer, kn=None, why=None, limits=None, sources=None, state="COMPLETED"):
    return {"state": state, "answer": answer, "method": "engine", "sections": {"key_numbers": kn or [], "why": why or [], "limitations": limits or [], "sources": sources or []}}


def _bench_year(series: dict, year: int) -> float | None:
    if not series.get("benchmark"):
        return None
    s = pd.Series(series["benchmark"], index=pd.to_datetime(series["dates"]))
    y = s[s.index.year == year]
    prev = s[s.index.year == year - 1]
    if y.empty:
        return None
    base = prev.iloc[-1] if not prev.empty else y.iloc[0]
    return float(y.iloc[-1] / base - 1)


def _year_answer(bt: dict, year: int) -> dict:
    ann = bt["annual_returns"]
    if str(year) not in ann:
        return _resp(f"The backtest has no results for {year}: it covers {bt['effective_start']} to {bt['end']}.", state="NO_EVIDENCE", sources=["backtest"])
    s = bt["series"]
    eq = pd.Series(s["equity"], index=pd.to_datetime(s["dates"]))
    y = eq[eq.index.year == year]
    dd_year = float((y / y.cummax() - 1).min()) if len(y) > 1 else None
    b = _bench_year(s, year)
    contrib = bt["contribution_by_year"].get(str(year), {})
    worst = sorted(contrib.items(), key=lambda kv: kv[1])[:3]
    best = sorted(contrib.items(), key=lambda kv: -kv[1])[:3]
    kn = [{"label": f"Strategy return {year}", "value": pc(ann[str(year)])}, {"label": f"Benchmark return {year}", "value": pc(b)}, {"label": f"Worst drawdown within {year}", "value": pc(dd_year)}]
    kn += [{"label": f"Largest detractor {k}", "value": f"{v:,.0f}"} for k, v in worst[:2]] + [{"label": f"Largest contributor {k}", "value": f"{v:,.0f}"} for k, v in best[:1]]
    return _resp(f"In {year} the strategy returned {pc(ann[str(year)])}" + (f" against {pc(b)} for the benchmark" if b is not None else "") + (f", with a worst peak-to-trough decline of {pc(dd_year)} inside the year." if dd_year is not None else "."),
                 kn, [f"Largest detractors by profit/loss that year: {', '.join(f'{k} ({v:,.0f})' for k, v in worst)}." if worst else "No contribution data for that year."],
                 ["The engine measures what happened; it does not attribute the year to causes beyond holdings' contributions."], ["backtest.annual_returns", "backtest.contribution_by_year", "backtest.series"])


def answer(db: Session, strategy_id: int, question: str, llm=None, version: int | None = None) -> dict:
    ctx = latest_runs(db, strategy_id, version)
    runs = ctx["runs"]
    q = question.lower()
    bt = runs.get("backtest")
    if re.search(r"compare|versus| vs ", q) and re.search(r"strategy|\ba\b|\bb\b", q):
        out = _compare(db, strategy_id)
    elif not bt and not (re.search(r"parameter|fragile", q) and "robustness" in runs):
        out = _resp("There is no completed backtest for this version yet, so there are no results to analyse. Run a backtest first.", state="NO_EVIDENCE", sources=["algo runs"])
    elif (m := re.search(r"\b(19|20)\d{2}\b", q)) and bt:
        out = _year_answer(bt, int(m.group(0)))
    elif re.search(r"out[- ]of[- ]sample|walk[- ]forward|in[- ]sample", q):
        wf = runs.get("walkforward")
        if not wf:
            out = _resp("Walk-forward validation has not been run for this version; there is no out-of-sample evidence yet.", state="NO_EVIDENCE", sources=["walkforward"])
        else:
            s = wf["summary"]
            kn = [{"label": f"{k} in-sample → out-of-sample", "value": f"{pc(s[k]['in_sample']) if k != 'sharpe' else (round(s[k]['in_sample'], 2) if s[k]['in_sample'] is not None else 'n/a')} → {pc(s[k]['out_of_sample']) if k != 'sharpe' else (round(s[k]['out_of_sample'], 2) if s[k]['out_of_sample'] is not None else 'n/a')}"} for k in ("cagr", "sharpe", "volatility", "max_drawdown")]
            out = _resp((s.get("flag") or "Out-of-sample results are shown against in-sample below.") + f" Evaluated windows: {s['windows_evaluated']} of {s['windows']}.", kn,
                        [wf["selection"]], ["Few test windows give noisy evidence; each window covers a single market environment."], ["walkforward"])
    elif re.search(r"parameter|fragile|robust|overfit", q):
        rb = runs.get("robustness")
        if not rb:
            out = _resp("A parameter-robustness run has not been performed for this version.", state="NO_EVIDENCE", sources=["robustness"])
        elif not rb.get("available"):
            out = _resp(rb.get("reason", "Robustness could not be assessed."), state="NO_EVIDENCE", sources=["robustness"])
        else:
            bc, rc = rb["best_cell"], rb["recommended_cell"]
            out = _resp(("Fragile peak detected: " if rb["fragile_peak"] else "No fragile peak: ") + f"the best {rb['metric']} ({bc['value']:.2f}) is at {rb['x_param']}={bc['x']}" + (f", {rb['y_param']}={bc['y']}" if bc["y"] is not None else "") + ". "
                        + (" ".join(rb["overfitting_flags"]) if rb["overfitting_flags"] else "No overfitting flag was raised."),
                        [{"label": "Best cell", "value": f"{bc['x']} / {bc['y']}"}, {"label": "Most stable region centre", "value": f"{rc['x']} / {rc['y']}"}, {"label": "Share of combinations with positive result", "value": pc(rb["positive_share"], 0)}],
                        [rc["why"]], ["The grid covers only the ranges you chose."], ["robustness"])
    elif re.search(r"cost|slippage|commission|fee", q):
        ca = bt.get("cost_attribution")
        out = _resp(f"Gross return {pc(ca['gross_return'])} minus costs {pc(ca['costs_drag'])} equals net return {pc(ca['net_return'])}; costs total {ca['total_costs']:,.0f} on {ca['traded_value']:,.0f} traded (annualised turnover {pc(bt['metrics']['turnover_annualized'], 0)}).",
                    [{"label": "Gross return", "value": pc(ca["gross_return"])}, {"label": "Cost drag", "value": pc(ca["costs_drag"])}, {"label": "Net return", "value": pc(ca["net_return"])}], [ca["note"]],
                    ["Real costs vary with liquidity and size; the configured basis points are assumptions."], ["backtest.cost_attribution"]) if ca else _resp("Cost attribution is unavailable.", state="NO_EVIDENCE")
    elif re.search(r"struggle|worst|weak|regime|bear", q):
        rg = runs.get("regime")
        worst_years = sorted(bt["annual_returns"].items(), key=lambda kv: kv[1])[:3]
        kn = [{"label": f"Worst year {y}", "value": pc(v)} for y, v in worst_years]
        why = []
        if rg and rg.get("weakest_regime_vs_benchmark"):
            row = next(r for r in rg["rows"] if r["regime"] == rg["weakest_regime_vs_benchmark"])
            kn.append({"label": "Weakest regime vs benchmark", "value": f"{row['regime']}: {pc(row['relative_annualized'])} per year"})
            why.append(rg["definitions"])
        out = _resp("The strategy's weakest periods by calendar year are shown below" + (f"; relative to the benchmark it was weakest in {rg['weakest_regime_vs_benchmark']}." if rg and rg.get("weakest_regime_vs_benchmark") else "; run regime analysis to see regime-level weakness."),
                    kn, why, ["Regime labels are mechanical rules, not forecasts."], ["backtest.annual_returns", "regime"])
    elif re.search(r"drawdown", q):
        ep = bt["drawdown_episodes"][:1]
        m = bt["metrics"]
        avg = m.get("avg_holdings")
        kn = [{"label": "Maximum drawdown", "value": pc(m["max_drawdown"]["value"])}, {"label": "Average holdings", "value": f"{avg:.1f}" if avg else "n/a"}, {"label": "Volatility", "value": pc(m["volatility"]["value"])}]
        if ep:
            kn.append({"label": "Deepest episode", "value": f"{ep[0]['peak_date']} → {ep[0]['trough_date']} ({pc(ep[0]['depth'])})"})
        top_losers = sorted(bt["contribution"].items(), key=lambda kv: kv[1])[:2]
        out = _resp(f"Maximum drawdown was {pc(m['max_drawdown']['value'])}" + (f" ({ep[0]['peak_date']} to {ep[0]['trough_date']})" if ep else "") + f", with about {avg:.0f} holdings on average and {pc(m['volatility']['value'])} volatility." if avg else ".",
                    kn, [f"Largest all-period detractors: {', '.join(f'{k} ({v:,.0f})' for k, v in top_losers)}."] if top_losers else [], ["A drawdown reflects the combination of concentration, volatility and the market path."], ["backtest.metrics", "backtest.drawdown_episodes"])
    else:
        m = bt["metrics"]
        out = _resp(f"Net of costs the strategy returned {pc(m['total_return'])} ({pc(m['cagr']['value'])} a year) with {pc(m['volatility']['value'])} volatility, a Sharpe of {m['sharpe']['value']:.2f} and a maximum drawdown of {pc(m['max_drawdown']['value'])}." if m["sharpe"]["value"] is not None else "Summary unavailable.",
                    [{"label": "Total return", "value": pc(m["total_return"])}, {"label": "CAGR", "value": pc(m["cagr"]["value"])}, {"label": "Max drawdown", "value": pc(m["max_drawdown"]["value"])}], [], ["Past performance does not predict future results."], ["backtest.metrics"])
    out["strategy"] = db.get(AlgoStrategy, strategy_id).name
    out["examples"] = EXAMPLES
    if llm is not None and out["state"] == "COMPLETED":
        ai = explain_with_llm(llm, SYSTEM, {"answer_data": out["answer"], "key_numbers": out["sections"]["key_numbers"], "why": out["sections"]["why"]}, question, 1200)
        out["ai"] = ai
        if ai["state"] != "COMPLETED":
            out["note"] = ai.get("note")
    return out


def _compare(db: Session, strategy_id: int) -> dict:
    sts = list(db.scalars(select(AlgoStrategy).order_by(AlgoStrategy.id.desc()).limit(2)))
    if strategy_id not in [s.id for s in sts]:
        sts = [db.get(AlgoStrategy, strategy_id)] + [s for s in sts if s.id != strategy_id][:1]
    rows = []
    for st in sts:
        r = db.scalars(select(AlgoRun).where(AlgoRun.strategy_id == st.id, AlgoRun.kind == "backtest", AlgoRun.status == "completed").order_by(AlgoRun.id.desc())).first()
        if r:
            rows.append((st.name, r.result["metrics"]))
    if len(rows) < 2:
        return _resp("Comparison needs completed backtests for two strategies.", state="NO_EVIDENCE", sources=["backtest"])
    kn = [{"label": f"{n}", "value": f"CAGR {pc(m['cagr']['value'])}, Sharpe {m['sharpe']['value']:.2f}, max drawdown {pc(m['max_drawdown']['value'])}"} for n, m in rows]
    a, b = rows[0][1], rows[1][1]
    better = rows[0][0] if (a["sharpe"]["value"] or -9) >= (b["sharpe"]["value"] or -9) else rows[1][0]
    return _resp(f"{better} has the higher Sharpe ratio over its own backtest window; the windows may differ, so use the Compare view for a common-period comparison.", kn, [],
                 ["Backtest windows and universes may differ between the two strategies."], ["backtest.metrics"])
