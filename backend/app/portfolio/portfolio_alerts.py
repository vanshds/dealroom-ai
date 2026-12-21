"""Alerts: turn triggered monitor conditions into suggestions with a fixed format -
WHAT CHANGED / WHY IT MATTERS / WHAT CAN I EXPLORE - and nothing that says to buy or sell.

Materiality filtering happens in the monitor's thresholds (a condition that does not clear them is never an alert);
here we add severity (how far past the threshold) and ordering. All text is built from the measured numbers."""

from __future__ import annotations

from app.portfolio.portfolio_monitor import THRESHOLDS as T

SEVERITY_ORDER = {"elevated": 0, "watch": 1}


def _pct(x: float, d: int = 0) -> str:
    return f"{x * 100:.{d}f}%"


def _stress(label: str, query: str) -> dict:
    return {"kind": "stress", "label": label, "query": query}


def _view(label: str, tab: str) -> dict:
    return {"kind": "view", "label": label, "tab": tab}


ALT = {"kind": "alternative", "label": "COMPARE ALTERNATIVE PORTFOLIO"}


def _sector_query(sector: str, pct: int) -> str:
    return f"What if {sector.lower()} stocks fall {pct}%?"


def alert_for(cond: dict, analysis: dict) -> dict | None:
    if not cond["triggered"]:
        return None
    m, key = cond["metrics"], cond["key"]
    pid = analysis["portfolio"]["id"]
    base = {"id": f"{pid}:{key}", "portfolio_id": pid, "portfolio_name": analysis["portfolio"]["name"], "key": key, "category": cond["category"], "rule": cond["rule"], "metrics": m, "basis": "CALCULATED"}
    sev = "watch"
    if key == "concentration":
        if m["top_holding_weight"] >= T["top_holding"] * 1.4 or m["top3_weight"] >= T["top3"] * 1.2:
            sev = "elevated"
        return {**base, "severity": sev, "title": "PORTFOLIO CONCENTRATION",
                "what_changed": [f"Top holding {m['top_holding']}: {_pct(m['top_holding_weight'])} of the portfolio", f"Top {min(3, m['holdings'])} holdings ({', '.join(m['top3'])}): {_pct(m['top3_weight'])}"],
                "why_it_matters": "When a few positions dominate, a decline in any one of them moves the whole portfolio, and company-specific events matter more than diversification.",
                "explore": [_stress(f"-10% {m['top_holding']} STRESS TEST", f"What if {m['top_holding']} falls 10%?"), _view("VIEW RISK CONTRIBUTION", "Metrics"), ALT]}
    if key == "sector":
        sev = "elevated" if m["weight"] >= T["sector"] * 1.3 else "watch"
        return {**base, "severity": sev, "title": f"{m['sector'].upper()} EXPOSURE",
                "what_changed": [f"{m['sector']} represents {_pct(m['weight'])} of the portfolio", f"Holdings: {', '.join(m['members'])}"],
                "why_it_matters": f"A single sector concentration means sector-wide news, rate moves or valuation changes hit most of the portfolio at once.",
                "explore": [_stress(f"-5% {m['sector'].upper()} STRESS TEST", _sector_query(m["sector"], 5)), _view("VIEW CORRELATION", "Metrics"), ALT]}
    if key == "correlation":
        sev = "elevated" if m["recent_avg_correlation"] >= 0.7 else "watch"
        return {**base, "severity": sev, "title": "RISING CORRELATION",
                "what_changed": [f"Average pairwise correlation over the last {m['recent_days']} trading days: {m['recent_avg_correlation']:.2f}", f"Earlier history: {m['earlier_avg_correlation']:.2f} (change {m['change']:+.2f})"],
                "why_it_matters": "Holdings that move together provide less diversification, especially in sell-offs, so the portfolio can fall more than its individual weights suggest.",
                "explore": [_view("VIEW CORRELATION", "Metrics"), _stress("-10% S&P 500 STRESS TEST", "What if the S&P 500 falls 10%?"), ALT]}
    if key == "drawdown":
        sev = "elevated" if m["current_drawdown"] <= -0.15 else "watch"
        return {**base, "severity": sev, "title": "DRAWDOWN BEYOND HISTORICAL MEDIAN",
                "what_changed": [f"Current drawdown from the peak ({m['peak_date']}): {_pct(m['current_drawdown'], 1)}", f"The portfolio's own median drawdown: {_pct(m['median_drawdown'], 1)}; {_pct(m['share_of_days_deeper'])} of past days were deeper"],
                "why_it_matters": "A drawdown deeper than the portfolio's typical experience can signal a regime change or a concentrated loss worth understanding before deciding anything.",
                "explore": [_view("VIEW DRAWDOWN HISTORY", "Metrics"), _stress("-10% S&P 500 STRESS TEST", "What if the S&P 500 falls 10%?"), _view("OPEN SIMULATOR", "Simulator")]}
    if key == "benchmark":
        sev = "elevated" if m["gap"] <= -0.10 else "watch"
        return {**base, "severity": sev, "title": "BENCHMARK UNDERPERFORMANCE",
                "what_changed": [f"Trailing {m['window_days']}-day price return: portfolio {_pct(m['portfolio_price_return'], 1)} versus {m['benchmark']} {_pct(m['benchmark_price_return'], 1)}", f"Shortfall: {_pct(abs(m['gap']), 1)}"],
                "why_it_matters": "Persistent underperformance relative to the benchmark means the portfolio's mix is driving results away from the market; whether that is intended is for you to judge.",
                "explore": [_view("VIEW BENCHMARK-RELATIVE METRICS", "Metrics"), _view("OPEN SIMULATOR", "Simulator"), ALT]}
    if key == "volatility":
        sev = "elevated" if m["ratio"] >= 2.0 else "watch"
        return {**base, "severity": sev, "title": "VOLATILITY HAS RISEN",
                "what_changed": [f"{m['recent_days']}-day annualized volatility: {_pct(m['recent_volatility'], 1)}", f"Longer-run level: {_pct(m['baseline_volatility'], 1)} ({m['ratio']:.1f}x)"],
                "why_it_matters": "Higher volatility means larger day-to-day swings in value; the same holdings are currently behaving as a riskier portfolio than their longer-run record.",
                "explore": [_view("VIEW RISK METRICS", "Metrics"), _stress("-10% S&P 500 STRESS TEST", "What if the S&P 500 falls 10%?"), ALT]}
    if key == "underperformance_streak":
        return {**base, "severity": "watch", "title": "CONSECUTIVE UNDERPERFORMANCE",
                "what_changed": [f"{m['sessions_underperforming']} of the last {m['sessions']} sessions behind the benchmark", f"Cumulative shortfall: {_pct(abs(m['cumulative_gap']), 1)}"],
                "why_it_matters": "A short streak is often noise; it is flagged here only because the cumulative gap cleared the materiality threshold.",
                "explore": [_view("VIEW BENCHMARK-RELATIVE METRICS", "Metrics"), _view("OPEN SIMULATOR", "Simulator")]}
    if key == "news":
        f0 = m["findings"][0]
        return {**base, "severity": "watch", "title": "NEGATIVE NEWS ON A LARGE HOLDING",
                "what_changed": [f"{f['symbol']} ({_pct(f['weight'])} of the portfolio): {f['negative_articles']} negative articles of {f['articles']} in the last {T['news_days']} days (mean tone {f['mean_tone']:+.2f})" for f in m["findings"]],
                "why_it_matters": "Headline tone is not a price forecast, but a cluster of negative coverage on a large position is worth reading alongside its weight.",
                "explore": [_view("OPEN NEWS", "News"), _stress(f"-10% {f0['symbol']} STRESS TEST", f"What if {f0['symbol']} falls 10%?")], "headlines": f0["headlines"]}
    return None


def build_alerts(analysis: dict, conditions: list[dict]) -> list[dict]:
    alerts = [a for a in (alert_for(c, analysis) for c in conditions) if a]
    alerts.sort(key=lambda a: (SEVERITY_ORDER[a["severity"]], a["category"]))
    return alerts


def checks_summary(conditions: list[dict]) -> list[dict]:
    """What was examined and why it did or did not alert - transparency for 'is anything concerning?'."""
    return [{"key": c["key"], "category": c["category"], "evaluated": c["evaluated"], "triggered": c["triggered"], "rule": c["rule"], "reason": c["reason"]} for c in conditions]
