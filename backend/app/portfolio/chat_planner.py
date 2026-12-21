"""Planner / stress-lab intents for Portfolio AI chat. Every answer is composed from engine outputs (stress engine, monitor,
ranking, planner); the AI is never asked to calculate anything here."""

from __future__ import annotations

import re

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.portfolio import portfolio_alerts, portfolio_monitor, portfolio_planner, portfolio_ranking, scenario_engine, service
from app.portfolio.analysis import analyze
from app.portfolio.market_data import DataGapError, MarketDataProvider
from app.portfolio.models import Portfolio
from app.portfolio.schemas import CompareParams

WHAT_IF = re.compile(r"^\s*(what if|what happens if|what would happen if|what would happen to my portfolio if|suppose|imagine|assume|if )", re.I)
ALERTS = re.compile(r"concern|alert|anything wrong|worried|red flag|should i be|watch out|anything.*(notice|flag)|why am i getting", re.I)
ALTERNATIVE = re.compile(r"alternative|lower[- ]concentration|less concentrated|more diversified|rebalance idea|better.*mix", re.I)
RISK_CONTRIB = re.compile(r"contribut\w* (most )?to (my )?(portfolio )?risk|risk contribution|which holding.*(risk|volatil)|biggest.*risk driver", re.I)
RISKIER = re.compile(r"riskier|more risky|risk (has )?increased|become.*risk", re.I)
SINCE_CREATED = re.compile(r"since i created|changed since|since creation|since (it was )?created|what's changed|what has changed", re.I)
COMPARE_PREVIOUS = re.compile(r"compare.*(previous|earlier|last|other|older) portfolio|previous portfolio", re.I)


def _pct(x, d=1):
    return "n/a" if x is None else f"{x * 100:+.{d}f}%"


def _money(x, ccy):
    return "n/a" if x is None else f"{ccy} {x:,.0f}"


def _resp(state: str, answer: str, key_numbers=None, why=None, limitations=None, sources=None, **extra) -> dict:
    return {"state": state, "answer": answer, "method": extra.pop("method", "engine"), "sections": {"key_numbers": key_numbers or [], "why": why or [], "limitations": limitations or [], "sources": sources or []},
            "disclaimer": "Informational analysis only; not financial advice.", **extra}


def route(question: str) -> str | None:
    q = question.strip()
    if WHAT_IF.search(q):
        return "stress"
    if COMPARE_PREVIOUS.search(q):
        return "compare_previous"
    if RISK_CONTRIB.search(q):
        return "risk_contribution"
    if ALTERNATIVE.search(q):
        return "alternative"
    if RISKIER.search(q):
        return "riskier"
    if SINCE_CREATED.search(q):
        return "since_created"
    if ALERTS.search(q):
        return "alerts"
    return None


def handle(db: Session, kind: str, question: str, portfolio: Portfolio, llm, provider: MarketDataProvider | None = None) -> dict:
    ccy = portfolio.base_currency
    try:
        if kind == "stress":
            res = scenario_engine.run_stress(db, portfolio, question, provider=provider, llm=llm, use_llm=True)
            if not res.get("supported"):
                return _resp("NO_EVIDENCE", res["reason"], limitations=["The scenario could not be mapped to something the engine can quantify."], sources=["scenario_parser"], stress=res)
            pi = res["portfolio_impact"]
            if pi.get("change_pct") is None:
                return _resp("PARTIAL", f"{res['headline']['statement']} {pi.get('reason') or 'No portfolio-level figure could be computed.'}", sources=["scenario_engine"], stress=res,
                             limitations=res["uncertainty"]["unavailable"][:4])
            rng = pi.get("range")
            text = (f"{res['headline']['statement']} {res['scenario']['kind_label']}: the portfolio would change by {_pct(pi['change_pct'])} "
                    f"({_money(pi['current_value'], ccy)} → {_money(pi['scenario_value'], ccy)}).")
            if rng:
                text += f" Across {rng['n']} comparable periods it ranged from {_pct(rng['low_pct'])} to {_pct(rng['high_pct'])}."
            if pi.get("dispersion_warning"):
                text += " " + pi["dispersion_warning"]
            worst = sorted([h for h in res["holding_impacts"] if h["impact_pct"] is not None], key=lambda h: h["impact_pct"])[:3]
            kn = [{"label": "Current value", "value": _money(pi["current_value"], ccy)}, {"label": "Scenario value", "value": _money(pi["scenario_value"], ccy)},
                  {"label": "Estimated change", "value": f"{_money(pi['change_abs'], ccy)} / {_pct(pi['change_pct'])}"}] + [{"label": f"{h['symbol']} impact ({h['basis'].lower()})", "value": _pct(h["impact_pct"])} for h in worst]
            why = list(res["why"]["mechanisms"][:3])
            ai = res["why"].get("ai") or {}
            if ai.get("state") == "COMPLETED" and ai.get("text"):
                why.insert(0, ai["text"])
            return _resp("COMPLETED" if ai.get("state") in ("COMPLETED", "NOT_REQUESTED") else ai["state"], text, kn, why,
                         res["uncertainty"]["statements"][:2] + res["uncertainty"]["unavailable"][:2] + ["Open the Stress Lab tab for the full holding, evidence and uncertainty breakdown."],
                         ["scenario_parser", "historical_scenario_matcher", "scenario_engine"], stress=res, note=ai.get("note"))
        analysis = analyze(db, portfolio, provider=provider, include_series=False)
        if kind == "alerts":
            conds = portfolio_monitor.evaluate(db, analysis)
            alerts = portfolio_alerts.build_alerts(analysis, conds)
            evaluated = sum(c["evaluated"] for c in conds)
            if not alerts:
                return _resp("COMPLETED", f"Nothing material to flag. {evaluated} checks were evaluated (concentration, sector, correlation, drawdown, benchmark, volatility, news) and none cleared its materiality threshold.",
                             [{"label": "Checks evaluated", "value": str(evaluated)}], [], ["Alerts appear only when a measured condition clears a stated threshold; ordinary daily movement does not create one."], ["portfolio_monitor"], alerts=[])
            kn = [{"label": a["title"].title(), "value": a["what_changed"][0]} for a in alerts[:4]]
            return _resp("COMPLETED", f"{len(alerts)} condition{'s' if len(alerts) != 1 else ''} cleared the materiality threshold: " + "; ".join(a["title"].lower() for a in alerts) + ". These are things to examine, not instructions.",
                         kn, [a["why_it_matters"] for a in alerts[:3]], [f"Rule: {a['rule']}" for a in alerts[:3]], ["portfolio_monitor", "portfolio_alerts"], alerts=alerts)
        if kind == "alternative":
            alt = portfolio_planner.alternatives(db, portfolio, provider)
            if not alt["available"]:
                return _resp("NO_EVIDENCE", alt["reason"], sources=["portfolio_planner"])
            lo = next(o for o in alt["options"] if o["name"] == alt["lower_concentration"])
            cur = alt["current"]
            kn = [{"label": "Current top weight", "value": f"{cur['top_weight'] * 100:.0f}%"}, {"label": f"{lo['name']} top weight", "value": f"{lo['top_weight'] * 100:.0f}%"},
                  {"label": "Volatility current → alternative", "value": f"{cur['volatility'] * 100:.1f}% → {lo['volatility'] * 100:.1f}%"},
                  {"label": "Max drawdown current → alternative", "value": f"{cur['max_drawdown'] * 100:.1f}% → {lo['max_drawdown'] * 100:.1f}%"}]
            return _resp("COMPLETED", f"A lower-concentration weighting of the same holdings is {lo['name'].lower()}: {lo['description']} Over the common history it would have had the stated volatility and drawdown below. "
                         "This is an analytical option to compare, not a recommendation.", kn, [], [alt["method_note"]], ["portfolio_planner"], alternatives=alt)
        if kind == "risk_contribution":
            rc = analysis["advanced"]["risk_contribution"]
            if not rc["available"]:
                return _resp("NO_EVIDENCE", f"Risk contribution is unavailable: {rc['reason']}.", sources=["risk_advanced"])
            top = rc["holdings"][:3]
            return _resp("COMPLETED", f"{top[0]['symbol']} contributes the most to portfolio risk: {top[0]['pct_of_risk'] * 100:.0f}% of volatility from a {top[0]['weight'] * 100:.0f}% weight.",
                         [{"label": f"{h['symbol']} share of risk (weight)", "value": f"{h['pct_of_risk'] * 100:.0f}% ({h['weight'] * 100:.0f}%)"} for h in top] + [{"label": "Diversification ratio", "value": f"{rc['diversification_ratio']:.2f}"}],
                         ["Contribution to risk = weight x marginal contribution; it exceeds weight when a holding is more volatile or more correlated with the rest."], [rc["note"]], ["risk_advanced.risk_contribution"])
        if kind == "riskier":
            t = portfolio_monitor.risk_trend(analysis)
            if not t["available"]:
                return _resp("NO_EVIDENCE", f"There is not enough history to judge a trend: {t['reason']}.", sources=["portfolio_monitor"])
            kn = [{"label": "21-day volatility", "value": f"{t['recent_volatility'] * 100:.1f}%"}, {"label": "1-year volatility", "value": f"{t['baseline_volatility'] * 100:.1f}%"}, {"label": "Current drawdown", "value": f"{t['current_drawdown'] * 100:.1f}%"}]
            more = t["volatility_ratio"] is not None and t["volatility_ratio"] > 1.15
            return _resp("COMPLETED", f"Recent volatility is {t['recent_volatility'] * 100:.1f}% versus {t['baseline_volatility'] * 100:.1f}% over the past year, so measured volatility is currently {'higher' if more else 'in line with or below'} its longer-run level.",
                         kn, [], ["Volatility is backward-looking and says nothing certain about the future."], ["portfolio_monitor.risk_trend"])
        if kind == "since_created":
            lm = portfolio_ranking.live_metrics(portfolio, analysis)
            kn = [{"label": "Created", "value": lm["created"]}, {"label": "Value at creation", "value": _money(lm["value_at_creation"], ccy)}, {"label": "Current value", "value": _money(lm["current_value"], ccy)},
                  {"label": "Return since creation (live)", "value": _pct(lm["since_creation"], 2)}, {"label": "Today", "value": _pct(lm["today"], 2)}, {"label": "Historical simulation return (separate)", "value": _pct(lm["historical_simulation_return"])}]
            return _resp("COMPLETED", f"Since you created this portfolio on {lm['created']} it has returned {_pct(lm['since_creation'], 2)} over {lm['trading_days']} trading days; the last session was {_pct(lm['today'], 2)}. "
                         "This live figure is separate from the historical simulation return.", kn, [], [v for v in lm["gaps"].values()][:2], ["portfolio_ranking.live_metrics"])
        if kind == "compare_previous":
            others = list(db.scalars(select(Portfolio).where(or_(Portfolio.created_at < portfolio.created_at, and_(Portfolio.created_at == portfolio.created_at, Portfolio.id < portfolio.id))).order_by(Portfolio.created_at.desc(), Portfolio.id.desc()).limit(1)))
            if not others:
                return _resp("NO_EVIDENCE", "There is no earlier portfolio to compare with.", sources=["service.compare"])
            cmp = service.compare(db, CompareParams(portfolio_ids=[others[0].id, portfolio.id]), provider)
            rows = {r["key"]: r for r in cmp["table"]}
            kn = [{"label": rows[k]["label"], "value": f"{_fmt(rows[k]['values'][0], rows[k]['format'], ccy)} (previous) vs {_fmt(rows[k]['values'][1], rows[k]['format'], ccy)} (current)"}
                  for k in ("total_return", "volatility", "max_drawdown", "top_holding", "overall_score") if k in rows]
            return _resp("COMPLETED", f"Comparing '{others[0].name}' (previous) with '{portfolio.name}' (current) over their own histories; open Compare to align both to a common start date.", kn, [], ["Metrics cover each portfolio's own period unless you align them in Compare."], ["service.compare"])
    except DataGapError as exc:
        return _resp("RETRIEVAL_ERROR", f"Portfolio data could not be computed: {exc}", sources=[kind])
    return _resp("NO_EVIDENCE", "That question is not handled by the planner.")


def _fmt(v, fmt, ccy):
    if v is None:
        return "n/a"
    if isinstance(v, str):
        return v
    return _money(v, ccy) if fmt == "money" else f"{v * 100:.1f}%" if fmt == "pct" else f"{v:.2f}"
