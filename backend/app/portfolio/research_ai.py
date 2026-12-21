"""AI equity research: KEY FACTS / KEY DEBATES / KEY RISKS / KEY CATALYSTS / VALUATION CONTEXT / WHAT WOULD CHANGE THE VIEW.

All substance is assembled deterministically from the dossier's numbers. The LLM may only organise and explain those
sections; any figure it states that is not in them causes the narrative to be discarded (grounding guard). No BUY/SELL
view and no target price is ever produced."""

from __future__ import annotations

import re

from app.portfolio.grounding import explain_with_llm

SYSTEM = ("You are an equity research assistant. Write a concise, balanced research note using ONLY the facts in the FACTS JSON. Cover key facts, key debates, key risks, key catalysts, "
          "valuation context and what would change the view. Never state a figure that is not in the facts, never give a price target, never say buy, sell or hold, and never present a catalyst or scenario "
          "as a certain outcome. If something is not in the facts, say it is unavailable. Under 220 words.")


def _biz_source(d: dict) -> str:
    """Name where the business text really came from."""
    return "SEC 10-K" if d["business"].get("filed") else "Yahoo Finance company profile" if d["business"].get("source") else "no business text"


def _indian_grouping(n: int) -> str:
    """2670210 -> 26,70,210 (last three digits, then pairs)."""
    digits = str(abs(n))
    if len(digits) <= 3:
        return digits
    head, tail, groups = digits[:-3], digits[-3:], []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def money(x: float | None, ccy: str = "") -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    sign = "-" if x < 0 else ""
    if ccy == "INR":  # Indian readers count in lakh and crore, not millions and billions
        if a >= 1e12:
            return f"{sign}INR {a / 1e12:.2f} lakh crore"
        if a >= 1e7:
            return f"{sign}INR {_indian_grouping(round(a / 1e7))} crore"
        if a >= 1e5:
            return f"{sign}INR {a / 1e5:.2f} lakh"
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if a >= div:
            return f"{sign}{ccy} {a / div:.1f}{suf}".replace("  ", " ").strip()
    return f"{sign}{ccy} {a:,.0f}".strip()


def pc(x: float | None, d: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def mv(d: dict, *path):
    cur = d
    for k in path:
        cur = cur.get(k) if isinstance(cur, dict) else None
    return cur.get("value") if isinstance(cur, dict) and "value" in cur else cur


def _row(d: dict, key: str) -> list:
    return next((r["values"] for r in d["financials"]["rows"] if r["key"] == key), [])


def key_sections(d: dict) -> dict:
    q, v, h = d["quality"], d["valuation"], d["header"]
    ccy = h["currency"] or ""
    per = d["financials"]["periods"]
    facts: list[dict] = []

    def fact(text, ref):
        facts.append({"text": text, "ref": ref})

    rev = _row(d, "revenue")
    if rev and rev[-1] is not None:
        g = mv(q, "revenue_growth")
        c3 = mv(q, "revenue_cagr_3y")
        fact(f"Revenue was {money(rev[-1], ccy)} in the fiscal year ended {per[-1]}" + (f", {pc(g)} higher than the prior year" if g is not None and g >= 0 else f", {pc(abs(g))} lower than the prior year" if g is not None else "") +
             (f"; three-year compound growth {pc(c3)}" if c3 is not None else "") + ".", "financials.revenue")
    om, nm, fm = mv(q, "operating_margin"), mv(q, "net_margin"), mv(q, "fcf_margin")
    omrow = [x for x in _row(d, "operating_margin") if x is not None]
    if om is not None:
        trend = f" (versus {pc(omrow[-4])} three years earlier)" if len(omrow) >= 4 else ""
        fact(f"Operating margin is {pc(om)}{trend}; net margin {pc(nm)}; free-cash-flow margin {pc(fm)}.", "quality.operating_margin")
    if mv(q, "roe") is not None or mv(q, "roic") is not None:
        fact(f"Return on equity {pc(mv(q, 'roe'))}, return on invested capital {pc(mv(q, 'roic'))} (derived from reported statements).", "quality.roe")
    nd = mv(q, "net_debt_to_ebitda")
    if nd is not None:
        fact(f"Leverage: net debt is {nd:.1f}x EBITDA; debt/equity {mv(q, 'debt_to_equity'):.2f}x" if mv(q, "debt_to_equity") is not None else f"Leverage: net debt is {nd:.1f}x EBITDA.", "quality.net_debt_to_ebitda")
    r1 = d["price"]["ranges"].get("1Y", {})
    if r1.get("available"):
        fact(f"Over one year the share price returned {pc(r1['price_return'])} against {pc(r1.get('benchmark_return'))} for the benchmark ({d['price']['benchmark']}).", "price.ranges.1Y")
    beta = mv(h, "beta")
    if beta is not None:
        fact(f"Beta is {beta:.2f}.", "header.beta")
    pe = mv(v, "pe_ttm_provider") or mv(v, "pe")
    if pe:
        fact(f"The shares trade on {pe:.1f}x trailing earnings" + (f" and {mv(v, 'ev_ebitda'):.1f}x EV/EBITDA" if mv(v, "ev_ebitda") else "") + ".", "valuation.pe")

    # debates: tensions in the numbers
    debates: list[dict] = []
    ctx = v["history"].get("pe", {}).get("context")
    g3 = mv(q, "revenue_cagr_3y")
    if ctx and ctx["percentile"] >= 0.7 and g3 is not None:
        debates.append({"question": "Can growth justify a valuation near the top of its own range?", "evidence": f"P/E {v['history']['pe']['current']:.1f}x is above {ctx['percentile'] * 100:.0f}% of its last {ctx['n']} annual readings (median {ctx['median']:.1f}x) while three-year revenue growth is {pc(g3)}.",
                        "gap": "The data cannot say whether growth will re-accelerate."})
    elif ctx and ctx["percentile"] <= 0.3:
        debates.append({"question": "Is a valuation near the low end of its own range a sign of value or of deteriorating prospects?", "evidence": f"P/E {v['history']['pe']['current']:.1f}x is below {100 - ctx['percentile'] * 100:.0f}% of its last {ctx['n']} readings (median {ctx['median']:.1f}x).",
                        "gap": "The data cannot distinguish a temporary de-rating from a lasting one."})
    if len(omrow) >= 4 and abs(omrow[-1] - omrow[-4]) >= 0.02:
        up = omrow[-1] > omrow[-4]
        debates.append({"question": f"Is the margin {'expansion' if up else 'compression'} durable?", "evidence": f"Operating margin moved {abs(omrow[-1] - omrow[-4]) * 100:.1f} pp {'up' if up else 'down'} over three years ({pc(omrow[-4])} → {pc(omrow[-1])}).",
                        "gap": "Drivers (price, mix, cost) are not separable in annual consolidated data."})
    fc = mv(q, "fcf_conversion")
    if fc is not None and (fc < 0.8 or fc > 1.2):
        debates.append({"question": "What explains the gap between earnings and cash flow?", "evidence": f"Free cash flow is {fc:.2f}x net income.", "gap": "Working-capital and one-off effects need the cash-flow statement detail."})
    if nd is not None and nd > 2:
        debates.append({"question": "How much balance-sheet capacity is left?", "evidence": f"Net debt is {nd:.1f}x EBITDA" + (f" with interest cover of {mv(q, 'interest_coverage'):.1f}x" if mv(q, "interest_coverage") else "") + ".", "gap": "Debt maturities and covenants are not in the data."})
    ps = v["peer_statistics"].get("pe")
    if ps and pe and abs(pe / ps["median"] - 1) > 0.25:
        debates.append({"question": "Why does the market value this company differently from peers?", "evidence": f"P/E {pe:.1f}x versus a peer median of {ps['median']:.1f}x ({ps['n']} peers).", "gap": "Peers are provider-selected and may differ in business mix."})
    if not debates:
        debates.append({"question": "No pronounced tension was found in the measured data.", "evidence": "Growth, margins, cash conversion, leverage and valuation are within ranges that do not conflict on the available history.", "gap": "Qualitative debates (competition, regulation, technology) need the risk register and filings."})

    risks = [{"category": r["category"], "risk": r["risk"], "evidence": r["evidence"], "source": r["source"], "kind": r["kind"]} for r in d["risks"][:6]]
    cat = [c for grp in ("near_term", "medium_term") for c in d["catalysts"][grp]][:5]
    val_ctx: list[str] = []
    if pe:
        val_ctx.append(f"Trailing P/E {pe:.1f}x" + (f"; forward P/E {mv(v, 'forward_pe_provider'):.1f}x (provider consensus, indicative)" if mv(v, "forward_pe_provider") else "") + ".")
    for name, item in v["history"].items():
        c = item.get("context")
        if c and item.get("current"):
            val_ctx.append(f"{item['label']} {item['current']:.1f}x versus its {c['n']}-year range {c['min']:.1f}-{c['max']:.1f}x (median {c['median']:.1f}x; {'current is at the top of that range' if c['percentile'] >= 0.999 else 'current is at the bottom of that range' if c['percentile'] <= 0.001 else f"current is above {c['percentile'] * 100:.0f}% of readings"}).")
    for key, st in v["peer_statistics"].items():
        val_ctx.append(f"Peer {st['label']} median {st['median']:.2f}{'' if key in ('pe', 'ev_ebitda', 'ev_revenue') else ''} (IQR {st['p25']:.2f}-{st['p75']:.2f}, {st['n']} peers).")
    if mv(v, "fcf_yield") is not None:
        val_ctx.append(f"Free-cash-flow yield {pc(mv(v, 'fcf_yield'))}.")
    val_ctx.append(v["no_target_price"])

    change: list[str] = []
    gro = [x for x in _row(d, "revenue_growth") if x is not None]
    if len(gro) >= 4:
        change.append(f"Revenue growth falling below its five-year low of {pc(min(gro[-5:]))} would contradict a stable-growth view (latest {pc(gro[-1])}).")
    if len(omrow) >= 4:
        change.append(f"Operating margin dropping below its recent low of {pc(min(omrow[-5:]))} (latest {pc(omrow[-1])}) would signal structural pressure; sustained levels above its high of {pc(max(omrow[-5:]))} would support the margin-expansion view.")
    if nd is not None:
        change.append(f"Net debt/EBITDA rising materially above the current {nd:.1f}x would reduce financial flexibility.")
    if ctx:
        change.append(f"A P/E re-rating toward the historical median of {ctx['median']:.1f}x (current {v['history']['pe']['current']:.1f}x) would change the valuation picture independent of operations.")
    if not change:
        change.append("There is not enough multi-year history to derive measurable invalidation markers.")
    return {"key_facts": facts, "key_debates": debates, "key_risks": risks, "key_catalysts": [{"title": c["title"], "evidence": c["evidence"], "basis": c["basis"]} for c in cat],
            "valuation_context": val_ctx, "what_would_change_the_view": change,
            "note": "Sections are assembled from computed data; they contain no price target and no buy/sell view."}


def ai_summary(d: dict, llm) -> dict:
    sections = key_sections(d)
    facts = {"company": d["header"]["company"], "sections": sections}
    ai = explain_with_llm(llm, SYSTEM, facts, "Write the research note.") if llm is not None else {"state": "NOT_REQUESTED", "text": None, "note": None}
    return {"sections": sections, "ai": ai}


def what_changed(d: dict, llm) -> dict:
    """WHAT CHANGED? - recent headlines, price move and earnings reaction, summarised from retrieved evidence only."""
    items = d["news"]["items"][:10]
    r1m, r3m = d["price"]["ranges"].get("1M", {}), d["price"]["ranges"].get("3M", {})
    ev = (d["earnings"].get("events") or [])[-1:] if d["earnings"].get("available") else []
    tone = {k: sum(1 for i in items if i["sentiment"] == k) for k in ("positive", "neutral", "negative")}
    lines = []
    if r1m.get("available"):
        lines.append(f"Price: {pc(r1m['price_return'])} over one month and {pc(r3m.get('price_return'))} over three months" + (f" (benchmark {pc(r1m.get('benchmark_return'))} over one month)." if r1m.get("benchmark_return") is not None else "."))
    if ev:
        lines.append(f"Latest earnings reaction: {pc(ev[0]['reaction'])} after the {ev[0]['announced']} announcement.")
    if items:
        lines.append(f"{len(items)} recent articles ({tone['positive']} positive, {tone['neutral']} neutral, {tone['negative']} negative headlines). Most recent: “{items[0]['headline']}” ({items[0]['source']}, {items[0]['published_at'][:10]}).")
    else:
        lines.append("No recent news articles were retrieved.")
    base = {"deterministic": lines, "headlines": [{k: i[k] for k in ("headline", "source", "published_at", "url", "sentiment")} for i in items]}
    facts = {"company": d["header"]["company"], "price": {"1M": r1m.get("price_return"), "3M": r3m.get("price_return")}, "headlines": base["headlines"], "latest_earnings_reaction": ev[0]["reaction"] if ev else None, "tone": tone}
    ai = explain_with_llm(llm, "Summarise what changed recently for this company in under 80 words using only the facts: headlines (cite source names), price moves and earnings reaction. No predictions, no recommendations.", facts, "What changed?", 600) if llm is not None and items else {"state": "NOT_REQUESTED", "text": None, "note": None}
    return {**base, "ai": ai}


# ───────────────────────────── Q&A ─────────────────────────────

INTENTS = [
    ("scenarios", r"bull|base case|bear|scenario"), ("debates", r"debate|summari[sz]e the investment|investment case"), ("change_view", r"invalidate|would change|wrong|thesis|break the"),
    ("earnings", r"earnings|latest results|quarter|last report|guidance"), ("valuation", r"valuation|multiple|expensive|cheap|p/e|why is .* different"), ("peers", r"peer|compare|versus|competitor"),
    ("risks", r"risk"), ("margins", r"margin|profitab"), ("revenue", r"revenue|sales|growth driver|what drives"), ("overview", r"explain|overview|what does|tell me about|describe|who is"),
]


def _resp(answer, kn=None, why=None, limits=None, sources=None, state="COMPLETED", **extra):
    return {"state": state, "answer": answer, "method": "engine", "sections": {"key_numbers": kn or [], "why": why or [], "limitations": limits or [], "sources": sources or []}, **extra}


def route(question: str) -> str | None:
    q = question.lower()
    for name, pat in INTENTS:
        if re.search(pat, q):
            return name
    return None


def deterministic_answer(d: dict, intent: str) -> dict:
    sec = key_sections(d)
    q, v, ccy = d["quality"], d["valuation"], d["header"]["currency"] or ""
    if intent == "overview":
        biz = (d["business"]["overview"] or "")[:700]
        text = (f"{d['header']['company']} ({d['header']['ticker']}) — {d['header']['sector'] or 'sector n/a'}, {d['header']['industry'] or 'industry n/a'}. " + (f"From its latest annual report: {biz}" if biz else "A business description is not available from the data sources.") )
        return _resp(text, [{"label": "Market cap", "value": money(mv(d["header"], "market_cap"), ccy)}] + [{"label": "Fact", "value": f["text"]} for f in sec["key_facts"][:4]], [], [] if biz else [d["business"].get("reason") or "No business text."], [_biz_source(d), "financial statements"])
    if intent == "revenue":
        rev, gr = _row(d, "revenue"), _row(d, "revenue_growth")
        per = d["financials"]["periods"]
        kn = [{"label": f"Revenue {p[:4]}", "value": money(r, ccy)} for p, r in list(zip(per, rev))[-5:] if r is not None] + [{"label": f"Growth {p[:4]}", "value": pc(g)} for p, g in list(zip(per, gr))[-5:] if g is not None]
        return _resp(f"Reported revenue and its growth are shown below. " + (f"Three-year compound growth is {pc(mv(q, 'revenue_cagr_3y'))}." if mv(q, 'revenue_cagr_3y') is not None else ""), kn,
                     ["What drives revenue (segments, volume versus price, geography) is not in the consolidated annual data used here; the company's business description gives the qualitative drivers."],
                     ["Segment and driver-level revenue is unavailable from the free data sources."], ["financial statements", _biz_source(d)])
    if intent == "margins":
        per = d["financials"]["periods"]
        rows = {k: _row(d, k) for k in ("gross_margin", "operating_margin", "net_margin")}
        kn = [{"label": f"{k.replace('_', ' ').title()} {p[:4]}", "value": pc(x)} for k, vals in rows.items() for p, x in list(zip(per, vals))[-4:] if x is not None]
        gm, om = [x for x in rows["gross_margin"] if x is not None], [x for x in rows["operating_margin"] if x is not None]
        why = []
        if len(gm) >= 4 and len(om) >= 4:
            dg, do = gm[-1] - gm[-4], om[-1] - om[-4]
            why.append(f"Over three years gross margin moved {dg * 100:+.1f} pp and operating margin {do * 100:+.1f} pp, so {'operating expenses explain the difference' if abs(do - dg) > 0.01 else 'the change is mostly at the gross-margin level'}.")
        return _resp("Margin history from the reported statements.", kn, why, ["Why margins changed (pricing, mix, input costs, opex) requires segment and cost detail that the annual data does not contain."], ["financial statements"])
    if intent == "risks":
        return _resp(f"{len(d['risks'])} risks were identified from measured data and the company's own filing.", [{"label": r["category"], "value": r["risk"]} for r in sec["key_risks"]], [r["evidence"] for r in sec["key_risks"][:3]],
                     ["Filing-stated risks are verbatim headings; financial risks are rule-based on thresholds shown in their evidence."], ["risk register", _biz_source(d)])
    if intent == "peers":
        peers = d["peers"]
        if not peers["available"]:
            return _resp(f"Peer comparison is unavailable: {peers['reason']}", state="NO_EVIDENCE", sources=["peer discovery"])
        kn = [{"label": p["symbol"], "value": f"P/E {p['pe']:.1f}x, op. margin {pc(p['operating_margin'])}, ROE {pc(p['roe'])}" if p.get("pe") is not None and p.get("operating_margin") is not None and p.get("roe") is not None else p["symbol"]} for p in peers["peers"]]
        return _resp("How the provider-identified peers compare.", kn, v["peer_statistics"] and [f"Peer median {s['label']}: {s['median']:.2f}" for s in v["peer_statistics"].values()], [peers["selection"]], ["Finnhub peers and metrics"])
    if intent == "valuation":
        return _resp("Valuation context from the computed multiples, the company's own history and peers.", [{"label": "Valuation", "value": t} for t in sec["valuation_context"]], [],
                     ["Provider TTM multiples and our derived multiples use different earnings bases and can differ.", v["no_target_price"]], ["valuation block", "Finnhub annual series"])
    if intent == "earnings":
        e = d["earnings"]
        if not e.get("available"):
            return _resp(f"Earnings history is unavailable: {e.get('reason')}", state="NO_EVIDENCE", sources=["SEC 8-K"])
        last = e["events"][-1]
        kn = [{"label": f"{x['announced']} reaction", "value": f"{pc(x['reaction'])}" + (f" (EPS surprise {x['eps_surprise_pct']:.1f}%)" if x.get("eps_surprise_pct") is not None else "")} for x in e["events"][-4:]]
        nxt = e.get("next")
        return _resp(f"The latest announcement ({last['announced']}) was followed by a {pc(last['reaction'])} share-price reaction; across {e['distribution']['n']} announcements the median reaction was {pc(e['distribution']['median'])}." + (f" The next release is expected {nxt['date']}." if nxt else ""),
                     kn, [], ["Reported results versus expectations beyond the EPS-surprise percentages shown are not available from free sources."], ["SEC 8-K Item 2.02 dates", "price history", "Finnhub earnings"])
    if intent == "change_view":
        return _resp("Measured markers that would contradict the current picture:", [{"label": "Marker", "value": t} for t in sec["what_would_change_the_view"]], [], ["These are statistical markers from the company's own history, not predictions."], ["quality metrics", "valuation block"])
    if intent == "debates":
        return _resp("The main tensions in the data:", [{"label": x["question"], "value": x["evidence"]} for x in sec["key_debates"]], [x["gap"] for x in sec["key_debates"]], [], ["quality metrics", "valuation block"])
    if intent == "scenarios":
        s = d["scenarios"]
        if not s["available"]:
            return _resp(s["reason"], state="NO_EVIDENCE", sources=["operating scenarios"])
        kn = [{"label": f"{name.title()} (year {s['horizon_years']})", "value": f"revenue {money(sc['years'][-1]['revenue'], ccy)}, operating margin {pc(sc['assumptions']['operating_margin'])}"} for name, sc in s["scenarios"].items()]
        return _resp("Bull / base / bear operating scenarios built from the company's own historical dispersion.", kn, [s["method"]], ["Modelled, not forecasts; no price target is derived."], ["operating scenarios"])
    return _resp("I could not map that question to an analysis section.", state="NO_EVIDENCE")


def answer(d: dict, question: str, llm) -> dict:
    intent = route(question)
    if intent:
        out = deterministic_answer(d, intent)
        out["intent"] = intent
        if llm is not None and out["state"] == "COMPLETED":
            ai = explain_with_llm(llm, SYSTEM.replace("Write a concise, balanced research note", "Answer the question briefly"), {"answer_data": out["answer"], "key_numbers": out["sections"]["key_numbers"], "why": out["sections"]["why"],
                                                                                                                               "limitations": out["sections"]["limitations"]}, question, 1500)
            out["ai"] = ai
            if ai["state"] not in ("COMPLETED",):
                out["note"] = ai.get("note")
        return out
    sec = key_sections(d)
    facts = {"company": d["header"]["company"], "sections": sec}
    ai = explain_with_llm(llm, SYSTEM.replace("Write a concise, balanced research note", "Answer the question"), facts, question, 1500) if llm is not None else {"state": "NO_PROVIDER", "text": None, "note": "No AI provider"}
    if ai["state"] == "COMPLETED":
        return _resp(ai["text"], [{"label": "Fact", "value": f["text"]} for f in sec["key_facts"][:4]], [], ["AI wording of computed facts; see the sections for the numbers."], ["key sections"], method="llm", intent="free", ai=ai)
    base = deterministic_answer(d, "overview")
    base.update(state=ai["state"] if ai["state"] in ("PROVIDER_ERROR", "PARTIAL") else "COMPLETED", note=ai.get("note"), intent="free")
    return base
