"""Risk & statistics engine. Pure functions over pandas Series/DataFrames; deterministic.

Every metric returns a Metric: either a value or an explicit reason it could not be computed. Nothing is ever
estimated to fill a gap. Conventions (all stated in the API's methodology notes):
- 252 trading days per year; daily returns are time-weighted (cash flows removed);
- volatility = stdev(daily returns) * sqrt(252);
- Sharpe/Sortino use daily excess returns over the risk-free rate (default 0% - an assumption the caller can change);
- Sortino's downside deviation = sqrt(mean(min(excess, 0)^2)) (target = risk-free rate);
- historical VaR/CVaR need >= 250 daily observations.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS = 252
MIN_OBS_STATS = 30  # below this, ratio statistics are not meaningful
MIN_OBS_VAR = 250
MIN_OBS_BETA = 60


@dataclass
class Metric:
    value: float | None
    reason: str | None = None
    note: str | None = None

    def as_dict(self) -> dict:
        return {"value": None if self.value is None or not np.isfinite(self.value) else float(self.value), "reason": self.reason, "note": self.note}


def _gap(reason: str) -> Metric:
    return Metric(None, reason)


def total_return(initial: float, current: float) -> Metric:
    if initial <= 0:
        return _gap("initial invested amount is zero")
    return Metric(current / initial - 1)


def annualized_return(initial: float, current: float, start: dt.date, end: dt.date) -> Metric:
    days = (end - start).days
    if initial <= 0:
        return _gap("initial invested amount is zero")
    if days < 30:
        return _gap(f"only {days} days of history - too short to annualize meaningfully")
    return Metric((current / initial) ** (365.25 / days) - 1, note="CAGR over calendar days since the start date")


def volatility(returns: pd.Series) -> Metric:
    if len(returns) < MIN_OBS_STATS:
        return _gap(f"needs at least {MIN_OBS_STATS} daily observations (have {len(returns)})")
    return Metric(float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS)))


def daily_stats(returns: pd.Series) -> dict:
    if returns.empty:
        return {"mean": _gap("no daily returns").as_dict(), "best": _gap("no daily returns").as_dict(), "worst": _gap("no daily returns").as_dict(),
                "positive_days_pct": _gap("no daily returns").as_dict()}
    return {
        "mean": Metric(float(returns.mean())).as_dict(),
        "best": {**Metric(float(returns.max())).as_dict(), "date": returns.idxmax().date().isoformat()},
        "worst": {**Metric(float(returns.min())).as_dict(), "date": returns.idxmin().date().isoformat()},
        "positive_days_pct": Metric(float((returns > 0).mean())).as_dict(),
    }


def monthly_returns(values: pd.Series, flows: pd.Series | None = None) -> pd.DataFrame:
    """Compounded time-weighted monthly returns: DataFrame with columns month (YYYY-MM) and return."""
    if values.empty:
        return pd.DataFrame(columns=["month", "return"])
    flows = flows if flows is not None else pd.Series(0.0, index=values.index)
    daily = ((values - flows) / values.shift(1) - 1).iloc[1:].replace([np.inf, -np.inf], np.nan).dropna()
    if daily.empty:
        return pd.DataFrame(columns=["month", "return"])
    grouped = (1 + daily).groupby(daily.index.to_period("M")).prod() - 1
    return pd.DataFrame({"month": [str(p) for p in grouped.index], "return": grouped.to_numpy()})


def _excess(returns: pd.Series, risk_free: float) -> pd.Series:
    return returns - risk_free / TRADING_DAYS


def sharpe(returns: pd.Series, risk_free: float = 0.0) -> Metric:
    if len(returns) < MIN_OBS_STATS:
        return _gap(f"needs at least {MIN_OBS_STATS} daily observations (have {len(returns)})")
    excess = _excess(returns, risk_free)
    sd = excess.std(ddof=1)
    if sd == 0 or not np.isfinite(sd):
        return _gap("zero return variance")
    return Metric(float(excess.mean() / sd * np.sqrt(TRADING_DAYS)), note=f"risk-free rate assumed {risk_free:.2%}")


def downside_deviation(returns: pd.Series, risk_free: float = 0.0) -> Metric:
    if len(returns) < MIN_OBS_STATS:
        return _gap(f"needs at least {MIN_OBS_STATS} daily observations (have {len(returns)})")
    shortfall = np.minimum(_excess(returns, risk_free), 0.0)
    return Metric(float(np.sqrt((shortfall ** 2).mean()) * np.sqrt(TRADING_DAYS)))


def sortino(returns: pd.Series, risk_free: float = 0.0) -> Metric:
    if len(returns) < MIN_OBS_STATS:
        return _gap(f"needs at least {MIN_OBS_STATS} daily observations (have {len(returns)})")
    dd = np.sqrt((np.minimum(_excess(returns, risk_free), 0.0) ** 2).mean())
    if dd == 0:
        return _gap("no downside observations below the target return")
    return Metric(float(_excess(returns, risk_free).mean() / dd * np.sqrt(TRADING_DAYS)), note=f"risk-free rate assumed {risk_free:.2%}")


def drawdown_series(values: pd.Series) -> pd.Series:
    return values / values.cummax() - 1


def max_drawdown(values: pd.Series) -> dict:
    if len(values) < 2:
        return {**_gap("not enough history").as_dict(), "peak_date": None, "trough_date": None, "recovery_date": None}
    dd = drawdown_series(values)
    trough = dd.idxmin()
    peak = values.loc[:trough].idxmax()
    recovered = values.loc[trough:]
    recovery = recovered[recovered >= values.loc[peak]]
    return {
        **Metric(float(dd.min())).as_dict(), "peak_date": peak.date().isoformat(), "trough_date": trough.date().isoformat(),
        "recovery_date": recovery.index[0].date().isoformat() if not recovery.empty else None,
    }


def drawdown_episodes(values: pd.Series, min_depth: float = 0.05, limit: int = 5) -> list[dict]:
    """Distinct drawdown episodes (peak -> trough -> recovery) deeper than min_depth, deepest first."""
    if len(values) < 2:
        return []
    peak_value = values.cummax()
    dd = values / peak_value - 1
    episodes: list[dict] = []
    in_dd, start = False, None
    for ts, depth in dd.items():
        if depth < 0 and not in_dd:
            in_dd, start = True, ts
        if depth == 0 and in_dd:
            segment = dd.loc[start:ts]
            episodes.append({"start": start, "end": ts, "recovered": True, "depth": float(segment.min()), "trough": segment.idxmin()})
            in_dd = False
    if in_dd:
        segment = dd.loc[start:]
        episodes.append({"start": start, "end": values.index[-1], "recovered": False, "depth": float(segment.min()), "trough": segment.idxmin()})
    out = []
    for e in sorted((e for e in episodes if e["depth"] <= -min_depth), key=lambda e: e["depth"])[:limit]:
        peak_date = values.loc[:e["trough"]].idxmax()
        out.append({"peak_date": peak_date.date().isoformat(), "trough_date": e["trough"].date().isoformat(),
                    "recovery_date": e["end"].date().isoformat() if e["recovered"] else None, "depth": e["depth"]})
    return out


def var_cvar(returns: pd.Series, value: float, confidence: float = 0.95) -> dict:
    if len(returns) < MIN_OBS_VAR:
        reason = f"historical VaR needs at least {MIN_OBS_VAR} daily observations (have {len(returns)})"
        return {"var_pct": _gap(reason).as_dict(), "cvar_pct": _gap(reason).as_dict(), "var_amount": _gap(reason).as_dict(), "confidence": confidence}
    cutoff = float(np.percentile(returns, (1 - confidence) * 100))
    tail = returns[returns <= cutoff]
    cvar = float(tail.mean()) if not tail.empty else cutoff
    return {
        "var_pct": Metric(-cutoff, note="1-day historical simulation").as_dict(), "cvar_pct": Metric(-cvar, note="average loss beyond VaR").as_dict(),
        "var_amount": Metric(-cutoff * value).as_dict(), "confidence": confidence,
    }


def rolling_volatility(returns: pd.Series, window: int = 63) -> pd.Series:
    return (returns.rolling(window).std(ddof=1) * np.sqrt(TRADING_DAYS)).dropna()


def beta_alpha(returns: pd.Series, benchmark_returns: pd.Series, risk_free: float = 0.0) -> dict:
    joined = pd.concat([returns, benchmark_returns], axis=1, join="inner").dropna()
    joined.columns = ["p", "b"]
    if len(joined) < MIN_OBS_BETA:
        reason = f"beta needs at least {MIN_OBS_BETA} overlapping daily observations with the benchmark (have {len(joined)})"
        return {"beta": _gap(reason).as_dict(), "alpha_annual": _gap(reason).as_dict(), "correlation": _gap(reason).as_dict(),
                "tracking_error": _gap(reason).as_dict(), "observations": len(joined)}
    var_b = joined["b"].var(ddof=1)
    if var_b == 0:
        reason = "benchmark has zero variance"
        return {"beta": _gap(reason).as_dict(), "alpha_annual": _gap(reason).as_dict(), "correlation": _gap(reason).as_dict(),
                "tracking_error": _gap(reason).as_dict(), "observations": len(joined)}
    beta = float(joined["p"].cov(joined["b"]) / var_b)
    alpha_daily = (joined["p"].mean() - risk_free / TRADING_DAYS) - beta * (joined["b"].mean() - risk_free / TRADING_DAYS)
    return {
        "beta": Metric(beta).as_dict(), "alpha_annual": Metric(float(alpha_daily * TRADING_DAYS), note="Jensen's alpha, annualized").as_dict(),
        "correlation": Metric(float(joined["p"].corr(joined["b"]))).as_dict(),
        "tracking_error": Metric(float((joined["p"] - joined["b"]).std(ddof=1) * np.sqrt(TRADING_DAYS))).as_dict(), "observations": len(joined),
    }


def correlation_matrix(returns_by_holding: pd.DataFrame) -> pd.DataFrame | None:
    clean = returns_by_holding.dropna(how="all")
    if clean.shape[1] < 2 or len(clean.dropna()) < MIN_OBS_STATS:
        return None
    return clean.corr(min_periods=MIN_OBS_STATS)


def average_pairwise_correlation(matrix: pd.DataFrame | None) -> Metric:
    if matrix is None:
        return _gap("needs at least two holdings with overlapping history")
    n = matrix.shape[0]
    upper = matrix.to_numpy()[np.triu_indices(n, k=1)]
    upper = upper[np.isfinite(upper)]
    return Metric(float(upper.mean())) if upper.size else _gap("no overlapping history between holdings")


def concentration(weights: dict[str, float]) -> dict:
    values = np.array([w for w in weights.values() if w > 0], dtype=float)
    if values.size == 0:
        return {"holdings": 0, "top_holding": None, "top_holding_pct": _gap("no holdings").as_dict(), "hhi": _gap("no holdings").as_dict(), "effective_holdings": _gap("no holdings").as_dict()}
    values = values / values.sum()
    top_symbol = max(weights, key=weights.get)
    hhi = float((values ** 2).sum())
    return {"holdings": int(values.size), "top_holding": top_symbol, "top_holding_pct": Metric(float(values.max())).as_dict(),
            "hhi": Metric(hhi).as_dict(), "effective_holdings": Metric(1.0 / hhi, note="1 / HHI: the number of equal-weight holdings with the same concentration").as_dict()}


def group_exposure(weights: dict[str, float], labels: dict[str, str | None], unknown: str = "Unclassified") -> list[dict]:
    totals: dict[str, float] = {}
    for symbol, weight in weights.items():
        key = labels.get(symbol) or unknown
        totals[key] = totals.get(key, 0.0) + weight
    return [{"name": k, "weight": v} for k, v in sorted(totals.items(), key=lambda kv: -kv[1])]


def herfindahl(exposures: list[dict]) -> float:
    return float(sum(e["weight"] ** 2 for e in exposures)) if exposures else float("nan")


def liquidity(position_values: dict[str, float], volumes: dict[str, pd.Series | None], prices_base: dict[str, pd.Series], window: int = 60, participation: float = 0.10) -> dict:
    """Days to liquidate each position trading at `participation` of the trailing average daily traded value."""
    rows, missing = [], []
    for symbol, value in position_values.items():
        vol, px = volumes.get(symbol), prices_base.get(symbol)
        if vol is None or px is None or vol.dropna().empty:
            missing.append(symbol)
            continue
        traded_value = (vol * px).dropna().tail(window)
        adv = float(traded_value.mean()) if not traded_value.empty else 0.0
        if adv <= 0:
            missing.append(symbol)
            continue
        rows.append({"symbol": symbol, "days_to_liquidate": value / (adv * participation), "avg_daily_traded_value": adv})
    return {"positions": rows, "missing": missing, "participation": participation, "window_days": window}
