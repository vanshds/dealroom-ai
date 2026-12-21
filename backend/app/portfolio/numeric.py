"""Small numeric helpers shared by the scenario / monitor / planner modules.

Everything here is elementwise numpy/pandas arithmetic (no BLAS/LAPACK per call) and matrix work is serialised with
LOCK: concurrent LAPACK calls were observed to hang the server on Windows builds of numpy."""

from __future__ import annotations

import threading

import numpy as np
import pandas as pd

LOCK = threading.RLock()
MIN_OBS_BETA = 60


def ols(y: pd.Series, x: pd.Series, min_obs: int = MIN_OBS_BETA) -> dict:
    """Univariate OLS of y on x over their common dates. Returns beta / alpha_daily / r2 / n or the exact reason it is unavailable."""
    joined = pd.concat([y.rename("y"), x.rename("x")], axis=1).dropna()
    n = len(joined)
    if n < min_obs:
        return {"beta": None, "r2": None, "n": n, "reason": f"only {n} overlapping daily observations (need {min_obs})"}
    xv, yv = joined["x"].to_numpy(), joined["y"].to_numpy()
    xc, yc = xv - xv.mean(), yv - yv.mean()
    sxx = float((xc * xc).sum())
    if sxx <= 0:
        return {"beta": None, "r2": None, "n": n, "reason": "the factor series has no variance over the overlap"}
    beta = float((xc * yc).sum() / sxx)
    alpha = float(yv.mean() - beta * xv.mean())
    resid = yv - (alpha + beta * xv)
    sst = float((yc * yc).sum())
    r2 = 1.0 - float((resid * resid).sum()) / sst if sst > 0 else 0.0
    return {"beta": beta, "alpha_daily": alpha, "r2": r2, "n": n, "reason": None,
            "start": joined.index[0].date().isoformat(), "end": joined.index[-1].date().isoformat()}


def window_return(series: pd.Series, start, end, tolerance_days: int = 5) -> tuple[float | None, str | None]:
    """Return of `series` between two dates (last observation on/before each date). None + reason when the asset
    had no data at the start of the window - a return is never invented for a period the asset did not trade."""
    s = series.dropna()
    if s.empty:
        return None, "no price history"
    t0, t1 = pd.Timestamp(start), pd.Timestamp(end)
    if s.index[0] > t0 + pd.Timedelta(days=tolerance_days):
        return None, f"data begins {s.index[0].date()}, after the window start {t0.date()}"
    before_start = s.loc[:t0]
    first = before_start.iloc[-1] if not before_start.empty else s.iloc[0]
    upto_end = s.loc[:t1]
    if upto_end.empty or (t1 - upto_end.index[-1]).days > tolerance_days + 5:
        return None, f"data ends {s.index[-1].date()}, before the window end {t1.date()}"
    if first <= 0:
        return None, "non-positive starting price"
    return float(upto_end.iloc[-1] / first - 1), None
