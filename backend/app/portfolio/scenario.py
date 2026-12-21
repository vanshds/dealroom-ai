"""Scenario / Monte Carlo engine. These are MODEL-BASED STATISTICAL ESTIMATES derived from past daily returns -
not forecasts, predictions or guarantees. Results are always ranges (percentile bands), never a single number.

Methods (each is reported separately so they can be compared):
- bootstrap:        block bootstrap (blocks of 5 trading days) of the portfolio's own historical daily returns;
- monte_carlo:      multivariate-normal simulation from the holdings' historical mean vector and covariance matrix,
                    with the current weights held constant (daily rebalanced - a stated simplification);
- rolling_windows:  the empirical distribution of every historical h-day compounded return of the portfolio
                    (overlapping windows, so they are not independent observations).

Bands: bear = 5th-20th percentile, base statistical range = 25th-75th, bull = 80th-95th.
`drift="zero"` removes the historical average return (a conservative variant); "historical" keeps it.
Randomness is seeded from the inputs, so identical inputs always give identical numbers.
"""

from __future__ import annotations

import hashlib
import math
import threading

import numpy as np
import pandas as pd

HORIZONS = {"3M": 63, "6M": 126, "1Y": 252, "3Y": 756, "5Y": 1260}
PERCENTILES = (5, 10, 20, 25, 50, 75, 80, 90, 95)
MIN_OBS = 120
MIN_WINDOWS = 30
BLOCK = 5
DISCLAIMER = (
    "Model-based statistical estimates computed from historical returns. They are not forecasts or predictions, carry no "
    "guarantee, and the probabilities describe the model, not the real world. Past returns do not indicate future results."
)


def seed_for(*parts) -> int:
    return int.from_bytes(hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()[:8], "big")


def _summarize(terminal_values: np.ndarray, current_value: float, horizon_days: int) -> dict:
    pct = {f"p{p}": float(np.percentile(terminal_values, p)) for p in PERCENTILES}
    return {
        "percentiles": pct,
        "bands": {
            "bear": {"low": pct["p5"], "high": pct["p20"], "label": "5th-20th percentile"},
            "base": {"low": pct["p25"], "high": pct["p75"], "label": "25th-75th percentile"},
            "bull": {"low": pct["p80"], "high": pct["p95"], "label": "80th-95th percentile"},
        },
        "return_bands": {k: {"low": v["low"] / current_value - 1, "high": v["high"] / current_value - 1} for k, v in
                         {"bear": {"low": pct["p5"], "high": pct["p20"]}, "base": {"low": pct["p25"], "high": pct["p75"]},
                          "bull": {"low": pct["p80"], "high": pct["p95"]}}.items()},
        "probability_of_loss": float((terminal_values < current_value).mean()),
        "median_return": float(pct["p50"] / current_value - 1),
        "horizon_trading_days": horizon_days,
    }


def _bootstrap(returns: np.ndarray, horizon: int, paths: int, rng: np.random.Generator) -> np.ndarray:
    n = len(returns)
    blocks = math.ceil(horizon / BLOCK)
    out = np.empty(paths)
    chunk = 500
    for lo in range(0, paths, chunk):
        size = min(chunk, paths - lo)
        starts = rng.integers(0, n - BLOCK + 1, size=(size, blocks))
        idx = (starts[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(size, -1)[:, :horizon]
        out[lo:lo + size] = np.prod(1.0 + returns[idx], axis=1)
    return out


def _factor(cov: np.ndarray) -> np.ndarray:
    """A matrix L with L @ L.T == cov (negative eigenvalues from noise are clipped to zero)."""
    values, vectors = np.linalg.eigh(cov)
    return vectors * np.sqrt(np.clip(values, 0.0, None))


def _monte_carlo(mean: np.ndarray, cov: np.ndarray, weights: np.ndarray, horizon: int, paths: int, rng: np.random.Generator) -> np.ndarray:
    # portfolio daily return = w.mean + z . (L^T w) with z ~ N(0, I): one factorisation, then plain elementwise numpy
    # (no per-chunk BLAS/LAPACK calls, which are not safe to run from several server threads at once on Windows builds).
    loading = _factor(cov).T @ weights
    drift = float(mean @ weights)
    out = np.empty(paths)
    chunk = 250
    for lo in range(0, paths, chunk):
        size = min(chunk, paths - lo)
        z = rng.standard_normal((size, horizon, loading.size))
        out[lo:lo + size] = np.prod(1.0 + drift + (z * loading).sum(axis=-1), axis=1)
    return out


_LOCK = threading.Lock()


def run_scenarios(*args, **kwargs) -> dict:
    with _LOCK:
        return _run_scenarios(*args, **kwargs)


def _run_scenarios(
    returns: pd.Series,
    current_value: float,
    holding_returns: pd.DataFrame | None,
    weights: dict[str, float],
    *,
    seed: int,
    horizons: dict[str, int] | None = None,
    paths: int = 4000,
    drift: str = "historical",
) -> dict:
    horizons = horizons or HORIZONS
    base = {"disclaimer": DISCLAIMER, "drift": drift, "paths": paths, "history_days": int(len(returns)),
            "methods": ["bootstrap", "monte_carlo", "rolling_windows"], "horizons": {}}
    if len(returns) < MIN_OBS:
        return {**base, "available": False,
                "reason": f"scenario modelling needs at least {MIN_OBS} daily return observations (have {len(returns)}); a shorter history cannot support a meaningful distribution"}
    if current_value <= 0:
        return {**base, "available": False, "reason": "current portfolio value is zero"}

    r = returns.to_numpy(dtype=float)
    mean_r = float(r.mean())
    adjusted = r - mean_r if drift == "zero" else r

    mc_inputs = None
    if holding_returns is not None and holding_returns.shape[1] >= 2:
        clean = holding_returns.dropna()
        symbols = [s for s in weights if s in clean.columns and weights[s] > 0]
        if len(clean) >= MIN_OBS and len(symbols) >= 2:
            w = np.array([weights[s] for s in symbols], dtype=float)
            w = w / w.sum()
            mu = clean[symbols].mean().to_numpy()
            if drift == "zero":
                mu = np.zeros_like(mu)
            mc_inputs = (mu, clean[symbols].cov().to_numpy(), w, len(clean))
    if mc_inputs is None:  # single holding (or too little overlap): univariate normal from the portfolio's own returns
        mc_inputs = (np.array([0.0 if drift == "zero" else mean_r]), np.array([[float(r.var(ddof=1))]]), np.array([1.0]), len(r))

    for label, h in horizons.items():
        rng = np.random.default_rng(seed + h)
        entry: dict = {"label": label, "trading_days": h, "methods": {}, "notes": []}
        if h > len(r):
            entry["notes"].append(f"The {label} horizon is longer than the {len(r)}-day history; the estimate extrapolates well beyond observed data.")

        entry["methods"]["bootstrap"] = _summarize(current_value * _bootstrap(adjusted, h, paths, rng), current_value, h)
        mu, cov, w, obs = mc_inputs
        entry["methods"]["monte_carlo"] = _summarize(current_value * _monte_carlo(mu, cov, w, h, paths, rng), current_value, h) | {"observations": obs}
        windows = len(r) - h + 1
        if windows >= MIN_WINDOWS:
            comp = np.exp(np.convolve(np.log1p(r), np.ones(h), mode="valid"))
            entry["methods"]["rolling_windows"] = _summarize(current_value * comp, current_value, h) | {"windows": int(len(comp))}
        else:
            entry["methods"]["rolling_windows"] = {"available": False, "reason": f"only {max(windows, 0)} historical {label} windows exist (need {MIN_WINDOWS})"}
        base["horizons"][label] = entry
    return {**base, "available": True, "reason": None}
