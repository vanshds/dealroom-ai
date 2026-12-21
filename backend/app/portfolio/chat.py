"""Portfolio AI chat. The LLM only explains numbers the deterministic engines already produced.

Pipeline: question -> deterministic facts bundle (from analysis.analyze) + optional window facts (calendar year /
period asked about) -> either a deterministic answer for well-defined intents, or an LLM explanation. LLM text that
contains a figure not present in the facts is rejected and replaced with the deterministic summary."""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal

import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio import service
from app.portfolio.analysis import analyze
from app.portfolio.market_data import DataGapError, MarketDataProvider
from app.portfolio.schemas import ChatRequest

EXAMPLES = [
    "Why did my portfolio fall in 2022?",
    "What are my biggest risks?",
    "Which holding contributes most to return?",
    "Compare my portfolios.",
    "How concentrated is my portfolio?",
    "How did my portfolio do versus the benchmark?",
    "What if another COVID-like pandemic happens?",
    "What happens if technology falls 10%?",
    "Is anything concerning in my portfolio?",
    "Which holding contributes most to my risk?",
    "Show me a lower-concentration alternative.",
    "Has my portfolio become riskier?",
    "What's changed since I created this portfolio?",
]

_FIGURE = re.compile(r"-?\d[\d,]*(?:\.\d+)?%?")


def _d(iso):
    try:
        return dt.date.fromisoformat(iso[:10]).strftime("%d %b %Y") if iso else "n/a"
    except ValueError:
        return str(iso)


def _pct(x, digits=1):
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def _money(x, ccy):
    return "n/a" if x is None else f"{ccy} {x:,.0f}"


def _val(m):
    return m.get("value") if isinstance(m, dict) else m


def window_facts(values: pd.Series, flows: pd.Series, question: str, holding_returns: pd.DataFrame | None = None) -> dict | None:
    """If the question names a year (e.g. 2022), compute that window's return/drawdown from the actual value series."""
    match = re.search(r"\b(19|20)\d{2}\b", question)
    if not match:
        return None
    year = int(match.group(0))
    window = values[(values.index >= pd.Timestamp(year, 1, 1)) & (values.index <= pd.Timestamp(year, 12, 31))]
    if len(window) < 5:
        return {"year": year, "available": False, "reason": f"The portfolio has no price history covering {year}."}
    start_value, end_value = float(window.iloc[0]), float(window.iloc[-1])
    in_flows = float(flows.reindex(window.index).fillna(0).iloc[1:].sum())
    peak = window.cummax()
    dd = (window / peak - 1)
    holdings = {}
    if holding_returns is not None:
        in_window = holding_returns[(holding_returns.index >= window.index[0]) & (holding_returns.index <= window.index[-1])]
        holdings = {c: float((1 + in_window[c].dropna()).prod() - 1) for c in in_window.columns if in_window[c].notna().sum() > 1}
    return {"holding_returns": holdings, "year": year, "available": True, "first_date": window.index[0].date().isoformat(), "last_date": window.index[-1].date().isoformat(),
            "return": (end_value - in_flows) / start_value - 1, "worst_drawdown": float(dd.min()), "worst_drawdown_date": dd.idxmin().date().isoformat(),
            "partial_year": window.index[0] > pd.Timestamp(year, 1, 10) or window.index[-1] < pd.Timestamp(year, 12, 20)}


def facts_for(a: dict, question: str) -> dict:
    ccy = a["portfolio"]["base_currency"]
    m, risk = a["metrics"], a["metrics"]["risk"]
    holdings = sorted(a["holdings"], key=lambda h: -(h["contribution_pct"] or 0))
    return {
        "name": a["portfolio"]["name"], "mock": a["portfolio"]["mode"] == "mock", "currency": ccy, "start_date": a["execution_start"], "as_of": a["as_of"],
        "invested": a["summary"]["invested"], "current_value": a["summary"]["current_value"], "absolute_gain": a["summary"]["absolute_gain"],
        "total_return": _val(a["summary"]["total_return"]), "annualized_return": _val(a["summary"]["annualized_return"]),
        "volatility": _val(risk["volatility"]), "sharpe": _val(risk["sharpe"]), "sortino": _val(risk["sortino"]), "beta": _val(risk.get("beta")),
        "max_drawdown": risk["max_drawdown"], "var_95_1d_pct": _val(risk["var"]["var_pct"]),
        "benchmark": {"label": m["benchmark"]["label"], "price_label": m["benchmark"].get("price_label"), "available": m["benchmark"]["available"],
                      "benchmark_price_return": m["benchmark"].get("total_return"), "portfolio_price_return": m["benchmark"].get("portfolio_price_return"),
                      "excess_price_return": m["benchmark"].get("excess_price_return")},
        "top_holding": a["construction"]["concentration"]["top_holding"], "top_holding_pct": _val(a["construction"]["concentration"]["top_holding_pct"]),
        "effective_holdings": _val(a["construction"]["concentration"]["effective_holdings"]), "avg_correlation": _val(a["construction"]["average_correlation"]),
        "sectors": a["construction"]["sector_exposure"][:5],
        "scorecard": {"overall": a["scorecard"]["overall_score"], "profile": a["scorecard"]["profile"], "excluded": a["scorecard"]["excluded"],
                      "dimensions": {k: v["score"] for k, v in a["scorecard"]["dimensions"].items()}},
        "holdings": [{"symbol": h["symbol"], "weight": h["weight_current"], "return": h["return_pct"], "contribution": h["contribution_pct"]} for h in holdings],
        "drawdown_episodes": a["drawdown_episodes"][:3], "data_gaps": a["data_gaps"],
        "window": window_facts(a["_internal"]["values"], a["_internal"]["flows"], question, a["_internal"]["holding_returns"]),
    }


# ───────────────────────────── deterministic answers ─────────────────────────────


def _structured(f: dict, question: str) -> dict:
    """Deterministic answer split into ANSWER / KEY NUMBERS / WHY / LIMITATIONS / SOURCES. Every figure is read from the engine facts."""
    q, ccy = question.lower(), f["currency"]
    answer: list[str] = []
    why: list[str] = []
    keys: list[tuple[str, str]] = []
    sources: list[str] = []
    limits: list[str] = []
    w = f.get("window")
    if w and w["available"]:
        answer.append(f"In {w['year']} the portfolio returned {_pct(w['return'])}, with a worst peak-to-trough decline of {_pct(w['worst_drawdown'])} (low on {_d(w['worst_drawdown_date'])}).")
        keys += [(f"{w['year']} return", _pct(w["return"])), (f"{w['year']} worst drawdown", _pct(w["worst_drawdown"]))]
        sources.append("portfolio value series (analysis.series.portfolio)")
        if w["partial_year"]:
            limits.append(f"Coverage of {w['year']} is partial ({_d(w['first_date'])} to {_d(w['last_date'])}).")
        movers = sorted(w.get("holding_returns", {}).items(), key=lambda kv: kv[1])
        if movers:
            why.append("Holding returns over that window: " + ", ".join(f"{sym} {_pct(r)}" for sym, r in movers) + ".")
            sources.append("per-holding daily returns")
        limits.append(f"The engine measures what moved; it does not attribute the {w['year']} move to causes. See the News tab for events.")
    elif w:
        answer.append(w["reason"])
        limits.append(w["reason"])
    other_intent = bool(w) or any(k in q for k in ("contribut", "driver", "best", "top performer", "concentrat", "diversif", "benchmark", "versus", " vs", "s&p", "nifty", "beat", "return", "perform", "how is", "how did", "summary", "overview"))
    if any(k in q for k in ("risk", "danger", "worst")) or not other_intent:
        mdd = f["max_drawdown"]
        answer.append(f"Annualized volatility is {_pct(f['volatility'])} and the maximum drawdown is {_pct(mdd.get('value'))}" + (f" (peak {_d(mdd['peak_date'])}, trough {_d(mdd['trough_date'])})." if mdd.get("peak_date") else "."))
        keys += [("Volatility (ann.)", _pct(f["volatility"])), ("Max drawdown", _pct(mdd.get("value"))), ("Sharpe", "n/a" if f["sharpe"] is None else f"{f['sharpe']:.2f}"), ("Beta", "n/a" if f["beta"] is None else f"{f['beta']:.2f}")]
        sources += ["metrics.risk.volatility", "metrics.risk.max_drawdown", "metrics.risk.sharpe", "metrics.risk.beta"]
        low = sorted([(k, v) for k, v in f["scorecard"]["dimensions"].items() if v is not None], key=lambda kv: kv[1])[:2]
        if low:
            why.append("Weakest health-score dimensions: " + ", ".join(f"{k.replace('_', ' ')} ({v}/100)" for k, v in low) + ".")
            sources.append("scorecard.dimensions")
    if any(k in q for k in ("contribut", "driver", "best", "top performer")):
        top = [h for h in f["holdings"] if h["contribution"] is not None][:3]
        answer.append("Largest contributors to return: " + ", ".join(f"{h['symbol']} ({_pct(h['contribution'])} of invested capital)" for h in top) + ".")
        keys += [(f"{h['symbol']} contribution", _pct(h["contribution"])) for h in top]
        sources.append("holdings[].contribution_pct")
    if any(k in q for k in ("concentrat", "diversif")):
        answer.append(f"The top holding, {f['top_holding']}, is {_pct(f['top_holding_pct'])} of the portfolio; the effective number of holdings is {'n/a' if f['effective_holdings'] is None else round(f['effective_holdings'], 1)}.")
        keys += [("Top holding", f"{f['top_holding']} {_pct(f['top_holding_pct'])}"), ("Average correlation", "n/a" if f["avg_correlation"] is None else f"{f['avg_correlation']:.2f}")]
        sources += ["construction.concentration", "construction.average_correlation"]
    if any(k in q for k in ("benchmark", "versus", " vs", "s&p", "nifty", "beat")):
        b = f["benchmark"]
        if b["available"]:
            answer.append(f"Like-for-like, the portfolio's price return was {_pct(b['portfolio_price_return'])} against {_pct(b['benchmark_price_return'])} for the {b['price_label']}, an excess of {_pct(b['excess_price_return'])}.")
            keys += [("Portfolio price return", _pct(b["portfolio_price_return"])), (b["price_label"], _pct(b["benchmark_price_return"])), ("Portfolio total return (incl. dividends)", _pct(f["total_return"]))]
            limits.append("The benchmark excludes dividends, so it is compared with the portfolio's price return; total return is shown separately.")
            sources.append("metrics.benchmark")
        else:
            answer.append("Benchmark data is unavailable.")
            limits.append("Benchmark data is unavailable for this portfolio.")
    if not answer or any(k in q for k in ("return", "perform", "how is", "how did", "summary", "overview")):
        answer.append(f"Since {_d(f['start_date'])}, {_money(f['invested'], ccy)} became {_money(f['current_value'], ccy)} ({_pct(f['total_return'])} total return, {_pct(f['annualized_return'])} annualized) as of {_d(f['as_of'])}.")
        keys += [("Total return (incl. dividends)", _pct(f["total_return"])), ("CAGR", _pct(f["annualized_return"]))]
        sources += ["summary.total_return", "summary.annualized_return"]
    for gap in f.get("data_gaps", [])[:3]:
        limits.append(f"Unavailable: {gap['area'].replace('_', ' ')} - {gap['reason']}")
    limits.append("Historical analysis only; not financial advice.")
    seen: set[str] = set()
    return {"answer": " ".join(answer), "key_numbers": [{"label": k, "value": v} for k, v in dict(keys).items()], "why": why,
            "limitations": limits, "sources": [x for x in sources if not (x in seen or seen.add(x))]}


def _deterministic(f: dict, question: str) -> str:
    st = _structured(f, question)
    return " ".join([st["answer"], *st["why"]])


def _numbers(text: str) -> set[str]:
    out = set()
    for token in _FIGURE.findall(text):
        plain = token.rstrip("%").replace(",", "")
        try:
            value = Decimal(plain)
        except Exception:  # noqa: BLE001
            continue
        if token.endswith("%") or "." in plain or abs(value) >= 100:
            out.add(str(abs(value).normalize()))
    return out


def _allowed(facts: dict) -> set[str]:
    allowed: set[str] = set()
    for token in re.findall(r"-?\d+(?:\.\d+)?", json.dumps(facts, default=str)):
        try:
            value = Decimal(token)
        except Exception:  # noqa: BLE001
            continue
        for candidate in (value, value * 100, value / 1000, value / 1_000_000):
            for places in range(0, 5):
                allowed.add(str(abs(candidate.quantize(Decimal(1).scaleb(-places))).normalize()))
    return allowed


SYSTEM = ("You are Portfolio AI, an analyst assistant. Answer ONLY from the FACTS JSON. Never compute or invent figures, never predict prices, "
          "never recommend buying or selling. If the facts do not contain what is asked, say exactly what is unavailable. Keep answers under 150 words, "
          "cite figures exactly as given (as percentages where fractional), and mention MOCK PORTFOLIO if mock is true. This is not financial advice.")


def answer(db: Session, req: ChatRequest, llm, provider: MarketDataProvider | None = None) -> dict:
    ids = req.portfolio_ids
    if not ids:
        from sqlalchemy import select

        from app.portfolio.models import Portfolio

        ids = list(db.scalars(select(Portfolio.id).order_by(Portfolio.created_at.desc()).limit(1)))
    if not ids:
        return {"state": "NO_EVIDENCE", "answer": "There are no portfolios yet. Create one first, then ask about it.", "facts_used": [], "examples": EXAMPLES}
    from app.portfolio import chat_planner

    intent = chat_planner.route(req.question)
    if intent:
        try:
            target = service.get_portfolio(db, ids[0])
        except service.PortfolioNotFound as exc:
            return {"state": "RETRIEVAL_ERROR", "answer": str(exc), "facts_used": [], "examples": EXAMPLES}
        out = chat_planner.handle(db, intent, req.question, target, llm if req.use_llm else None, provider)
        return {"facts_used": [target.name], "unavailable": [], "examples": EXAMPLES, **out}
    facts, unavailable = [], []
    for pid in ids:
        try:
            portfolio = service.get_portfolio(db, pid)
            facts.append(facts_for(analyze(db, portfolio, risk_free=req.risk_free_rate, provider=provider, include_series=False), req.question))
        except DataGapError as exc:
            unavailable.append({"portfolio_id": pid, "reason": str(exc)})
        except service.PortfolioNotFound as exc:
            unavailable.append({"portfolio_id": pid, "reason": str(exc)})
    if not facts:
        return {"state": "RETRIEVAL_ERROR", "answer": "Portfolio data could not be computed: " + "; ".join(u["reason"] for u in unavailable), "facts_used": [], "examples": EXAMPLES}

    deterministic = " ".join((f"[{f['name']}] " if len(facts) > 1 else "") + _structured(f, req.question)["answer"] for f in facts)
    structured = [_structured(f, req.question) for f in facts]
    sections = {
        "key_numbers": [{**k, "label": (f"{facts[n]['name']}: " if len(facts) > 1 else "") + k["label"]} for n, st in enumerate(structured) for k in st["key_numbers"]],
        "why": [x for st in structured for x in st["why"]], "limitations": list(dict.fromkeys(x for st in structured for x in st["limitations"])),
        "sources": list(dict.fromkeys(x for st in structured for x in st["sources"])),
    }
    base = {"facts_used": [f["name"] for f in facts], "unavailable": unavailable, "disclaimer": "Informational analysis only; not financial advice.", "examples": EXAMPLES, "sections": sections}
    if not req.use_llm or llm is None:
        return {**base, "state": "COMPLETED", "answer": deterministic, "method": "deterministic"}
    try:
        response = llm.generate(system=SYSTEM, messages=[{"role": "user", "content": f"FACTS:\n{json.dumps(facts, default=str)}\n\nQUESTION: {req.question}"}], temperature=0.2, max_tokens=1800)
        text = (response.text or "").replace("**", "").replace("__", "").strip()
        extra = _numbers(text) - _allowed(facts)
        if not text:
            raise ValueError("empty response")
        if extra:
            return {**base, "state": "PARTIAL", "answer": deterministic, "method": "deterministic",
                    "note": "The AI explanation was discarded because it contained figures not present in the computed results."}
        return {**base, "state": "COMPLETED", "answer": text, "method": "llm", "model": response.model}
    except Exception as exc:  # noqa: BLE001
        return {**base, "state": "PROVIDER_ERROR", "answer": deterministic, "method": "deterministic", "note": f"AI explanation unavailable ({type(exc).__name__}); showing the computed answer."}
