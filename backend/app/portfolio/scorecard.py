"""Portfolio scorecard: eight transparent dimensions, each 0-100 from a stated formula over calculated metrics.

There is deliberately no opaque "AI score". An overall score is the weighted mean of the dimensions that could be
computed (weights renormalised); dimensions with missing data are listed with the reason and excluded.
The profile label is an analytical classification of the calculated metrics - not financial advice.
"""

from __future__ import annotations

WEIGHTS = {
    "diversification": 0.20, "concentration": 0.15, "volatility": 0.15, "downside_risk": 0.15,
    "sector_exposure": 0.10, "correlation": 0.10, "liquidity": 0.05, "benchmark_relative": 0.10,
}

FORMULAS = {
    "diversification": "50% effective holdings (1 holding = 0, 10+ = 100) + 30% correlation score + 20% sector score (missing parts renormalised)",
    "concentration": "60% largest-holding score (10% weight = 100, 60%+ = 0) + 40% HHI score (HHI 0.10 = 100, 0.50+ = 0)",
    "volatility": "annualized volatility: 10% or less = 100, 50% or more = 0 (linear)",
    "downside_risk": "70% max-drawdown score (5% = 100, 60%+ = 0) + 30% Sortino score (Sortino 2+ = 100, 0 or below = 0); Sortino omitted if unavailable",
    "sector_exposure": "effective number of sectors = 1 / sector HHI: 1 = 0, 6+ = 100 (needs sector data for at least half of the portfolio)",
    "correlation": "average pairwise correlation of holdings: 0.2 or less = 100, 0.9 or more = 0 (linear)",
    "liquidity": "worst days-to-liquidate at 10% of average daily traded value: 1 day or less = 100, 20+ days = 0",
    "benchmark_relative": "annualized return minus benchmark annualized return (same window, or total excess if under a year): -20pp = 0, 0 = 50, +20pp = 100",
}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _score(value: float | None) -> int | None:
    return None if value is None else int(round(_clamp(value / 100.0) * 100))


def _mix(parts: list[tuple[float, float | None]]) -> float | None:
    available = [(w, v) for w, v in parts if v is not None]
    if not available:
        return None
    total = sum(w for w, _ in available)
    return sum(w * v for w, v in available) / total


def build_scorecard(m: dict) -> dict:
    """`m` carries already-calculated inputs; any may be None when the engine could not compute it:
    effective_holdings, top_holding_pct, hhi, avg_correlation, sector_effective, sector_known_weight, volatility,
    max_drawdown (negative number), sortino, benchmark_excess, max_days_to_liquidate."""
    dims: dict[str, dict] = {}

    def add(name: str, value: float | None, inputs: dict, reason: str | None = None) -> None:
        dims[name] = {"score": _score(value), "weight": WEIGHTS[name], "inputs": inputs, "formula": FORMULAS[name],
                      "reason": None if value is not None else (reason or "required data unavailable")}

    eff, top, hhi = m.get("effective_holdings"), m.get("top_holding_pct"), m.get("hhi")
    corr, sector_eff, sector_known = m.get("avg_correlation"), m.get("sector_effective"), m.get("sector_known_weight")
    vol, mdd, sortino_v = m.get("volatility"), m.get("max_drawdown"), m.get("sortino")
    excess, days = m.get("benchmark_excess"), m.get("max_days_to_liquidate")

    eff_score = None if eff is None else 100 * _clamp((eff - 1) / 9)
    corr_score = None if corr is None else 100 * _clamp((0.9 - corr) / 0.7)
    sector_score = None if (sector_eff is None or (sector_known is not None and sector_known < 0.5)) else 100 * _clamp((sector_eff - 1) / 5)
    add("diversification", _mix([(0.5, eff_score), (0.3, corr_score), (0.2, sector_score)]),
        {"effective_holdings": eff, "correlation_score": corr_score, "sector_score": sector_score}, "needs at least one holding")
    top_score = None if top is None else 100 * _clamp(1 - (top - 0.10) / 0.50)
    hhi_score = None if hhi is None else 100 * _clamp(1 - (hhi - 0.10) / 0.40)
    add("concentration", _mix([(0.6, top_score), (0.4, hhi_score)]), {"top_holding_pct": top, "hhi": hhi}, "needs at least one holding")
    add("volatility", None if vol is None else 100 * _clamp(1 - (vol - 0.10) / 0.40), {"annualized_volatility": vol}, "volatility unavailable (insufficient history)")
    mdd_score = None if mdd is None else 100 * _clamp(1 - (abs(mdd) - 0.05) / 0.55)
    sortino_score = None if sortino_v is None else 100 * _clamp(sortino_v / 2)
    add("downside_risk", _mix([(0.7, mdd_score), (0.3, sortino_score)]), {"max_drawdown": mdd, "sortino": sortino_v}, "drawdown unavailable (insufficient history)")
    add("sector_exposure", sector_score, {"effective_sectors": sector_eff, "classified_weight": sector_known}, "sector data missing for half or more of the portfolio")
    add("correlation", corr_score, {"average_correlation": corr}, "needs at least two holdings with overlapping history")
    add("liquidity", None if days is None else 100 * _clamp(1 - (days - 1) / 19), {"worst_days_to_liquidate": days}, "trading volume data unavailable")
    add("benchmark_relative", None if excess is None else 100 * _clamp((excess + 0.20) / 0.40), {"excess_return_vs_benchmark": excess}, "benchmark comparison unavailable")

    available = {k: v for k, v in dims.items() if v["score"] is not None}
    total_weight = sum(v["weight"] for v in available.values())
    overall = round(sum(v["score"] * v["weight"] for v in available.values()) / total_weight) if available else None
    stars = None if overall is None else round(overall / 20 * 2) / 2

    return {
        "dimensions": dims, "overall_score": overall, "stars": stars,
        "excluded": {k: v["reason"] for k, v in dims.items() if v["score"] is None},
        "profile": classify_profile(dims, vol), "weights_note": "Overall = weighted mean of available dimensions (weights renormalised).",
        "disclaimer": "An analytical classification of calculated metrics. It is not financial advice or a recommendation.",
    }


def classify_profile(dims: dict, vol: float | None) -> str | None:
    div = dims["diversification"]["score"]
    conc = dims["concentration"]["score"]
    if div is None and vol is None:
        return None
    breadth = "unclassified diversification" if div is None else "highly diversified" if div >= 75 else "moderately diversified" if div >= 50 else "weakly diversified"
    if conc is not None and conc < 40:
        breadth += ", concentrated"
    if vol is None:
        return breadth.capitalize()
    style = "conservative" if vol < 0.15 else "balanced" if vol < 0.25 else "growth-oriented" if vol < 0.35 else "aggressive"
    return f"{breadth.capitalize()} / {style}"
