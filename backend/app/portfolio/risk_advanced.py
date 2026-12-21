"""Institutional (CFA-style) risk analytics. Only quantities that can be computed correctly from the available return
series are produced; anything else returns an explicit reason. Constant current weights are applied to holding returns
(a standard risk-decomposition convention, stated in the output)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.portfolio.numeric import LOCK, MIN_OBS_BETA, ols
from app.portfolio.risk import TRADING_DAYS


def _gap(reason: str) -> dict:
    return {"available": False, "reason": reason}


def risk_contributions(holding_returns: pd.DataFrame, weights: dict[str, float]) -> dict:
    cols = [c for c in holding_returns.columns if c in weights and weights[c] > 0]
    if len(cols) < 2:
        return _gap("risk decomposition needs at least two holdings with price history")
    df = holding_returns[cols].dropna()
    if len(df) < MIN_OBS_BETA:
        return _gap(f"only {len(df)} trading days overlap across all holdings (need {MIN_OBS_BETA})")
    w = np.array([weights[c] for c in cols], dtype=float)
    w = w / w.sum()
    with LOCK:
        cov = df.cov().to_numpy() * TRADING_DAYS
    sigma_w = (cov * w[None, :]).sum(axis=1)  # elementwise: (Sigma w)_i
    var_p = float((w * sigma_w).sum())
    if var_p <= 0:
        return _gap("portfolio variance is zero over the overlap")
    vol_p = var_p ** 0.5
    standalone = np.sqrt(np.clip(np.diag(cov), 0, None))
    mcr = sigma_w / vol_p
    ccr = w * mcr
    rows = [{"symbol": c, "weight": float(w[i]), "standalone_volatility": float(standalone[i]), "marginal_contribution": float(mcr[i]),
             "contribution_to_volatility": float(ccr[i]), "pct_of_risk": float(ccr[i] / vol_p)} for i, c in enumerate(cols)]
    rows.sort(key=lambda r: -r["pct_of_risk"])
    return {
        "available": True, "observations": int(len(df)), "window": [df.index[0].date().isoformat(), df.index[-1].date().isoformat()],
        "portfolio_volatility": vol_p, "diversification_ratio": float((w * standalone).sum() / vol_p), "holdings": rows,
        "covariance_annualized": {"symbols": cols, "matrix": [[float(v) for v in row] for row in cov]},
        "note": "Computed with the current weights applied to each holding's own daily returns over the common history; contributions sum to the portfolio volatility.",
    }


def systematic_split(portfolio_returns: pd.Series, benchmark_returns: pd.Series | None) -> dict:
    if benchmark_returns is None:
        return _gap("no benchmark return series")
    fit = ols(portfolio_returns, benchmark_returns)
    if fit["beta"] is None:
        return _gap(fit["reason"])
    vol = float(portfolio_returns.dropna().std(ddof=1) * TRADING_DAYS ** 0.5)
    r2 = float(fit["r2"])
    return {"available": True, "beta": fit["beta"], "r_squared": r2, "systematic_share": r2, "idiosyncratic_share": 1 - r2, "total_volatility": vol,
            "systematic_volatility": vol * r2 ** 0.5, "idiosyncratic_volatility": vol * (1 - r2) ** 0.5, "observations": fit["n"],
            "note": "Variance explained by the benchmark (systematic) versus the remainder (idiosyncratic) from a daily regression of portfolio returns on benchmark returns."}


def active_stats(portfolio_price_returns: pd.Series | None, benchmark_returns: pd.Series | None, reason_if_missing: str | None = None) -> dict:
    if portfolio_price_returns is None:
        return _gap(reason_if_missing or "price-basis portfolio returns are unavailable")
    if benchmark_returns is None:
        return _gap("no benchmark return series")
    joined = pd.concat([portfolio_price_returns.rename("p"), benchmark_returns.rename("b")], axis=1).dropna()
    if len(joined) < MIN_OBS_BETA:
        return _gap(f"only {len(joined)} overlapping days (need {MIN_OBS_BETA})")
    active = joined["p"] - joined["b"]
    te = float(active.std(ddof=1) * TRADING_DAYS ** 0.5)
    ar = float(active.mean() * TRADING_DAYS)
    return {"available": True, "active_return_annual": ar, "tracking_error": te, "information_ratio": (ar / te) if te > 0 else None, "observations": int(len(joined)),
            "note": "Price-basis portfolio returns versus the price-index benchmark (like-for-like, no dividends). Active return is the annualised mean daily difference."}


def advanced_risk(holding_returns: pd.DataFrame, weights: dict[str, float], portfolio_returns: pd.Series, benchmark_returns: pd.Series | None,
                  portfolio_price_returns: pd.Series | None, price_returns_reason: str | None = None) -> dict:
    return {
        "risk_contribution": risk_contributions(holding_returns, weights),
        "systematic_vs_idiosyncratic": systematic_split(portfolio_returns, benchmark_returns),
        "active": active_stats(portfolio_price_returns, benchmark_returns, price_returns_reason),
    }
