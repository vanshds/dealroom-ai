"""Portfolio monitor: measures conditions on a live portfolio. It only MEASURES - turning a condition into an alert (with
the materiality filter) happens in portfolio_alerts, and explanations are written from these numbers, never the other way."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio.models import PfNews, PfSecurity
from app.portfolio.numeric import LOCK
from app.portfolio.risk import TRADING_DAYS

# Materiality thresholds: a condition must clear these to be surfaced at all. They are deliberately conservative so that
# ordinary day-to-day noise never creates an alert, and they are returned with every alert so the rule is transparent.
THRESHOLDS = {
    "top_holding": 0.35, "top3": 0.60, "sector": 0.50,
    "corr_recent_days": 63, "corr_recent_min": 0.50, "corr_increase": 0.15,
    "drawdown_floor": -0.08,
    "benchmark_days": 63, "benchmark_gap": -0.05,
    "vol_recent_days": 21, "vol_baseline_days": 252, "vol_ratio": 1.5, "vol_recent_min": 0.20,
    "underperf_sessions": 5, "underperf_cumulative": -0.02,
    "news_days": 7, "news_negative_count": 3, "news_mean": -0.40, "news_min_weight": 0.15,
}


def _cond(key: str, category: str, triggered: bool, metrics: dict, rule: str, reason: str | None = None) -> dict:
    return {"key": key, "category": category, "triggered": bool(triggered) and reason is None, "evaluated": reason is None, "metrics": metrics, "rule": rule, "reason": reason}


def concentration_conditions(analysis: dict) -> list[dict]:
    weights = sorted((h["weight_current"] for h in analysis["holdings"]), reverse=True)
    syms = {h["weight_current"]: h["symbol"] for h in analysis["holdings"]}
    out = []
    t = THRESHOLDS
    if len(weights) < 2:
        return [_cond("concentration", "concentration", False, {}, "", "a single-holding portfolio is fully concentrated by construction")]
    top, top3 = weights[0], sum(weights[:3])
    top3_syms = [h["symbol"] for h in sorted(analysis["holdings"], key=lambda h: -h["weight_current"])[:3]]
    n = len(weights)
    # top-three share is only notable relative to equal weighting (five equal holdings have a 60% top-three share by construction)
    top3_material = n > 3 and top3 >= t["top3"] and top3 >= 1.25 * (3.0 / n)
    out.append(_cond("concentration", "concentration", (top >= t["top_holding"] or top3_material),
                     {"top_holding": top3_syms[0], "top_holding_weight": top, "top3_weight": top3, "top3": top3_syms, "holdings": len(weights)},
                     f"top holding ≥ {t['top_holding']:.0%}, or top three ≥ {t['top3']:.0%} and at least 1.25x their equal-weight share (more than three holdings)"))
    sectors = [s for s in analysis["construction"]["sector_exposure"] if s["name"] != "Unclassified"]
    if sectors:
        s0 = sectors[0]
        members = [h["symbol"] for h in analysis["holdings"] if h["sector"] == s0["name"]]
        out.append(_cond("sector", "sector_exposure", s0["weight"] >= t["sector"] and len(analysis["holdings"]) > 2, {"sector": s0["name"], "weight": s0["weight"], "members": members},
                         f"largest sector ≥ {t['sector']:.0%} of the portfolio"))
    else:
        out.append(_cond("sector", "sector_exposure", False, {}, "", "no sector classification is available"))
    return out


def correlation_condition(analysis: dict) -> dict:
    t = THRESHOLDS
    hr: pd.DataFrame = analysis["_internal"]["holding_returns"]
    cols = [h["symbol"] for h in analysis["holdings"] if h["symbol"] in hr.columns]
    if len(cols) < 2:
        return _cond("correlation", "correlation", False, {}, "", "correlation needs at least two holdings")
    df = hr[cols].dropna()
    n_recent = t["corr_recent_days"]
    if len(df) < n_recent + 60:
        return _cond("correlation", "correlation", False, {"observations": len(df)}, "", f"only {len(df)} common trading days (need {n_recent + 60} to compare recent and earlier correlation)")

    def avg_corr(frame: pd.DataFrame) -> float:
        with LOCK:
            m = frame.corr().to_numpy()
        iu = np.triu_indices_from(m, k=1)
        return float(np.nanmean(m[iu]))

    recent, earlier = avg_corr(df.iloc[-n_recent:]), avg_corr(df.iloc[:-n_recent])
    return _cond("correlation", "correlation", recent >= t["corr_recent_min"] and recent - earlier >= t["corr_increase"],
                 {"recent_avg_correlation": recent, "earlier_avg_correlation": earlier, "change": recent - earlier, "recent_days": n_recent},
                 f"recent {n_recent}-day average pairwise correlation ≥ {t['corr_recent_min']:.2f} and up ≥ {t['corr_increase']:.2f} versus earlier history")


def drawdown_condition(analysis: dict) -> dict:
    t = THRESHOLDS
    values: pd.Series = analysis["_internal"]["values"]
    if len(values) < 60:
        return _cond("drawdown", "drawdown", False, {}, "", f"only {len(values)} days of history")
    dd = values / values.cummax() - 1
    current, median = float(dd.iloc[-1]), float(dd.median())
    deeper_share = float((dd < current).mean())
    return _cond("drawdown", "drawdown", current <= t["drawdown_floor"] and current < median,
                 {"current_drawdown": current, "median_drawdown": median, "share_of_days_deeper": deeper_share, "peak_date": values.loc[:values.index[-1]].idxmax().date().isoformat()},
                 f"current drawdown ≤ {t['drawdown_floor']:.0%} and deeper than the portfolio's own median drawdown")


def benchmark_condition(analysis: dict) -> list[dict]:
    t = THRESHOLDS
    pr, br = analysis["_internal"]["price_returns"], analysis["_internal"]["bench_returns"]
    if br is None:
        return [_cond("benchmark", "benchmark", False, {}, "", "no benchmark series"), _cond("underperformance_streak", "performance", False, {}, "", "no benchmark series")]
    joined = pd.concat([pr.rename("p"), br.rename("b")], axis=1).dropna()
    n = t["benchmark_days"]
    if len(joined) < n:
        reason = f"only {len(joined)} overlapping days (need {n})"
        return [_cond("benchmark", "benchmark", False, {}, "", reason), _cond("underperformance_streak", "performance", False, {}, "", reason)]
    tail = joined.iloc[-n:]
    gap = float((1 + tail["p"]).prod() - (1 + tail["b"]).prod())
    cond1 = _cond("benchmark", "benchmark", gap <= t["benchmark_gap"], {"window_days": n, "portfolio_price_return": float((1 + tail["p"]).prod() - 1), "benchmark_price_return": float((1 + tail["b"]).prod() - 1), "gap": gap,
                                                                      "benchmark": analysis["metrics"]["benchmark"]["label"]},
                  f"trailing {n}-day price return at least {abs(t['benchmark_gap']):.0%} behind the benchmark")
    k = t["underperf_sessions"]
    last = joined.iloc[-k:]
    active = last["p"] - last["b"]
    cum = float((1 + last["p"]).prod() - (1 + last["b"]).prod())
    cond2 = _cond("underperformance_streak", "performance", bool((active < 0).all()) and cum <= t["underperf_cumulative"], {"sessions": k, "sessions_underperforming": int((active < 0).sum()), "cumulative_gap": cum},
                  f"{k} consecutive sessions behind the benchmark with a cumulative shortfall ≥ {abs(t['underperf_cumulative']):.0%}")
    return [cond1, cond2]


def volatility_condition(analysis: dict) -> dict:
    t = THRESHOLDS
    r: pd.Series = analysis["_internal"]["returns"]
    if len(r) < 126:
        return _cond("volatility", "volatility", False, {}, "", f"only {len(r)} return days (need 126)")
    recent = float(r.iloc[-t["vol_recent_days"]:].std(ddof=1) * TRADING_DAYS ** 0.5)
    base = float(r.iloc[-t["vol_baseline_days"]:].std(ddof=1) * TRADING_DAYS ** 0.5)
    ratio = recent / base if base > 0 else float("nan")
    return _cond("volatility", "volatility", ratio >= t["vol_ratio"] and recent >= t["vol_recent_min"], {"recent_volatility": recent, "baseline_volatility": base, "ratio": ratio, "recent_days": t["vol_recent_days"]},
                 f"{t['vol_recent_days']}-day volatility ≥ {t['vol_ratio']:.1f}x the {t['vol_baseline_days']}-day level and ≥ {t['vol_recent_min']:.0%} annualized")


def news_condition(db: Session, analysis: dict) -> dict:
    t = THRESHOLDS
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=t["news_days"])
    findings = []
    for h in analysis["holdings"]:
        if h["weight_current"] < t["news_min_weight"]:
            continue
        sec = db.scalars(select(PfSecurity).where(PfSecurity.symbol == h["symbol"])).first()
        if sec is None:
            continue
        rows = list(db.scalars(select(PfNews).where(PfNews.security_id == sec.id, PfNews.published_at >= cutoff)))
        neg = [n for n in rows if n.sentiment == "negative"]
        if rows:
            mean = sum(n.sentiment_score for n in rows) / len(rows)
            if len(neg) >= t["news_negative_count"] and mean <= t["news_mean"]:
                findings.append({"symbol": h["symbol"], "weight": h["weight_current"], "negative_articles": len(neg), "articles": len(rows), "mean_tone": mean,
                                 "headlines": [{"headline": n.headline, "source": n.source, "url": n.url, "published_at": n.published_at.isoformat()} for n in sorted(neg, key=lambda n: n.sentiment_score)[:3]]})
    return _cond("news", "news", bool(findings), {"findings": findings, "basis": "cached headlines only (open the News tab to refresh)"},
                 f"≥ {t['news_negative_count']} negative articles in {t['news_days']} days with mean tone ≤ {t['news_mean']:.2f} for a holding ≥ {t['news_min_weight']:.0%} of the portfolio")


def evaluate(db: Session, analysis: dict) -> list[dict]:
    conds = concentration_conditions(analysis)
    conds.append(correlation_condition(analysis))
    conds.append(drawdown_condition(analysis))
    conds += benchmark_condition(analysis)
    conds.append(volatility_condition(analysis))
    conds.append(news_condition(db, analysis))
    return conds


def risk_trend(analysis: dict) -> dict:
    """'Has my portfolio become riskier?' - recent versus longer-run measures, all computed (no judgement words invented)."""
    r: pd.Series = analysis["_internal"]["returns"]
    out: dict = {"available": len(r) >= 126}
    if not out["available"]:
        out["reason"] = f"only {len(r)} return days (need 126)"
        return out
    recent, base = float(r.iloc[-21:].std(ddof=1) * TRADING_DAYS ** 0.5), float(r.iloc[-252:].std(ddof=1) * TRADING_DAYS ** 0.5)
    values = analysis["_internal"]["values"]
    dd = values / values.cummax() - 1
    corr = correlation_condition(analysis)
    out.update(recent_volatility=recent, baseline_volatility=base, volatility_ratio=recent / base if base else None, current_drawdown=float(dd.iloc[-1]),
               median_drawdown=float(dd.median()), correlation=corr["metrics"] if corr["evaluated"] else None)
    return out
