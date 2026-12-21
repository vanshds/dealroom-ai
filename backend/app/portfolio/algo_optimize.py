"""Portfolio optimisation (long-only, fully invested). Outputs are MODEL RESULTS from historical estimates, not guarantees.
Methods: equal weight, minimum variance, mean-variance, maximum Sharpe, risk parity, hierarchical risk parity, Black-Litterman."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.portfolio.numeric import LOCK
from app.portfolio.risk import TRADING_DAYS

METHODS = ("equal", "min_variance", "mean_variance", "max_sharpe", "risk_parity", "hrp", "black_litterman")
LABELS = {"equal": "Equal weight", "min_variance": "Minimum variance", "mean_variance": "Mean-variance", "max_sharpe": "Maximum Sharpe", "risk_parity": "Risk parity", "hrp": "Hierarchical risk parity", "black_litterman": "Black-Litterman"}
MODEL_NOTE = "MODEL RESULT: derived from historical return estimates, which are noisy and unstable; optimised weights are not guarantees and often overfit the past."


def project_simplex(v: np.ndarray) -> np.ndarray:
    """Euclidean projection onto {w >= 0, sum w = 1}."""
    n = v.size
    u = np.sort(v)[::-1]
    css = np.cumsum(u)
    k = np.nonzero(u * np.arange(1, n + 1) > (css - 1))[0][-1]
    theta = (css[k] - 1) / (k + 1.0)
    return np.maximum(v - theta, 0.0)


def _pg(grad_fn, n: int, iters: int = 3000, step: float = 0.05, start: np.ndarray | None = None) -> np.ndarray:
    w = np.full(n, 1.0 / n) if start is None else start.copy()
    for k in range(iters):
        g = grad_fn(w)
        nw = project_simplex(w - step / (1 + 0.001 * k) * g)
        if np.abs(nw - w).max() < 1e-10:
            w = nw
            break
        w = nw
    return w


def _mv(cov: np.ndarray, w: np.ndarray) -> np.ndarray:
    return (cov * w[None, :]).sum(axis=1)  # elementwise: avoids BLAS in worker threads


def min_variance_weights(cov: np.ndarray) -> np.ndarray:
    scale = float(np.mean(np.diag(cov))) or 1.0
    return _pg(lambda w: 2 * _mv(cov, w) / scale, cov.shape[0], step=0.2)


def mean_variance_weights(mu: np.ndarray, cov: np.ndarray, risk_aversion: float = 3.0) -> np.ndarray:
    scale = max(float(np.mean(np.diag(cov))), 1e-12)
    return _pg(lambda w: (risk_aversion * _mv(cov, w) - mu) / scale, cov.shape[0], step=0.1)


def max_sharpe_weights(mu: np.ndarray, cov: np.ndarray, rf: float = 0.0) -> np.ndarray:
    n = len(mu)
    best, best_s = np.full(n, 1.0 / n), -1e9
    rng = np.random.default_rng(7)
    starts = [np.full(n, 1.0 / n)] + [project_simplex(rng.normal(1.0 / n, 0.2, n)) for _ in range(6)]
    for s0 in starts:
        def grad(w, rf=rf):
            var = float((w * _mv(cov, w)).sum())
            vol = var ** 0.5 + 1e-12
            ex = float(w @ mu if False else (w * mu).sum()) - rf
            # d/dw [ex / vol] = mu/vol - ex * (Cov w)/vol^3 ; ascent -> negate for descent
            return -(mu / vol - ex * _mv(cov, w) / vol ** 3)
        w = _pg(grad, n, iters=2500, step=0.002, start=s0)
        var = float((w * _mv(cov, w)).sum())
        sh = ((w * mu).sum() - rf) / (var ** 0.5 + 1e-12)
        if sh > best_s:
            best, best_s = w, sh
    return best


def risk_parity_weights(cov: np.ndarray, iters: int = 400) -> np.ndarray:
    n = cov.shape[0]
    w = 1.0 / np.sqrt(np.clip(np.diag(cov), 1e-18, None))
    w = w / w.sum()
    for _ in range(iters):
        rc = w * _mv(cov, w)
        nw = w * (rc.mean() / np.clip(rc, 1e-18, None)) ** 0.5
        nw = nw / nw.sum()
        if np.abs(nw - w).max() < 1e-10:
            w = nw
            break
        w = nw
    return w


def hrp_weights(cov: np.ndarray, corr: np.ndarray) -> np.ndarray:
    """Hierarchical risk parity (Lopez de Prado): single-linkage clustering on correlation distance, quasi-diagonalisation, recursive bisection."""
    n = cov.shape[0]
    if n == 1:
        return np.array([1.0])
    dist = np.sqrt(np.clip((1 - corr) / 2, 0, 1))
    clusters: dict[int, list[int]] = {i: [i] for i in range(n)}
    d = {(i, j): dist[i, j] for i in range(n) for j in range(i + 1, n)}
    active = list(range(n))
    nxt = n
    link: list[tuple[int, int]] = []
    cdist = {frozenset((i, j)): dist[i, j] for i in range(n) for j in range(i + 1, n)}
    while len(active) > 1:
        best = min(((cdist[frozenset((a, b))], a, b) for ai, a in enumerate(active) for b in active[ai + 1:]), key=lambda t: t[0])
        _, a, b = best
        clusters[nxt] = clusters[a] + clusters[b]  # ordering keeps merged leaves adjacent => quasi-diagonal
        for c in active:
            if c not in (a, b):
                cdist[frozenset((nxt, c))] = min(cdist[frozenset((a, c))], cdist[frozenset((b, c))])
        active = [c for c in active if c not in (a, b)] + [nxt]
        link.append((a, b))
        nxt += 1
    order = clusters[active[0]]
    w = pd.Series(1.0, index=order)
    items = [order]
    while items:
        items = [i[j:k] for i in items for j, k in ((0, len(i) // 2), (len(i) // 2, len(i))) if len(i) > 1]
        for i in range(0, len(items), 2):
            left, right = items[i], items[i + 1]

            def cluster_var(ix):
                sub = cov[np.ix_(ix, ix)]
                iv = 1.0 / np.diag(sub)
                iv = iv / iv.sum()
                return float((iv * _mv(sub, iv)).sum())
            vl, vr = cluster_var(left), cluster_var(right)
            alpha = 1 - vl / (vl + vr)
            w[left] *= alpha
            w[right] *= 1 - alpha
    out = np.zeros(n)
    for k, v in w.items():
        out[k] = v
    return out / out.sum()


def black_litterman_weights(cov: np.ndarray, market_w: np.ndarray, views: list[dict], symbols: list[str], tau: float = 0.05, risk_aversion: float = 2.5) -> tuple[np.ndarray, dict]:
    """views: [{symbol, return_annual, confidence(0-1)}] absolute views. With no views the posterior equals the equilibrium prior."""
    pi = risk_aversion * _mv(cov, market_w)
    info = {"prior_returns": {s: float(x) for s, x in zip(symbols, pi)}, "views_used": len(views)}
    if not views:
        post = pi
    else:
        idx = {s: i for i, s in enumerate(symbols)}
        rows = [v for v in views if v["symbol"] in idx]
        P = np.zeros((len(rows), len(symbols)))
        Q = np.zeros(len(rows))
        omega = np.zeros((len(rows), len(rows)))
        for r, v in enumerate(rows):
            P[r, idx[v["symbol"]]] = 1.0
            Q[r] = v["return_annual"]
            conf = min(max(float(v.get("confidence", 0.5)), 0.05), 0.99)
            omega[r, r] = (P[r] @ (tau * cov) @ P[r]) * (1 - conf) / conf
        with LOCK:
            inv = np.linalg.inv(np.linalg.inv(tau * cov) + P.T @ np.linalg.inv(omega) @ P)
            post = inv @ (np.linalg.inv(tau * cov) @ pi + P.T @ np.linalg.inv(omega) @ Q)
        info["views_used"] = len(rows)
    info["posterior_returns"] = {s: float(x) for s, x in zip(symbols, post)}
    return mean_variance_weights(post, cov, risk_aversion), info


def stats(returns: pd.DataFrame, w: np.ndarray) -> dict:
    r = (returns.to_numpy() * w[None, :]).sum(axis=1)
    cum = np.cumprod(1 + r)
    peak = np.maximum.accumulate(cum)
    ann, vol = float(r.mean() * TRADING_DAYS), float(r.std(ddof=1) * TRADING_DAYS ** 0.5)
    dn = r[r < 0]
    dd = float(np.sqrt((np.minimum(r, 0) ** 2).mean()) * TRADING_DAYS ** 0.5)
    cov = returns.cov().to_numpy() * TRADING_DAYS
    var = float((w * _mv(cov, w)).sum())
    rc = w * _mv(cov, w) / var if var > 0 else np.zeros_like(w)
    return {"expected_return": ann, "volatility": vol, "sharpe": ann / vol if vol > 0 else None, "sortino": ann / dd if dd > 0 else None, "max_drawdown": float((cum / peak - 1).min()),
            "risk_contribution": {c: float(x) for c, x in zip(returns.columns, rc)}, "effective_holdings": float(1 / (w ** 2).sum())}


def optimise(returns: pd.DataFrame, method: str, *, current: dict[str, float] | None = None, market_caps: dict[str, float] | None = None, views: list[dict] | None = None,
             risk_aversion: float = 3.0, rf: float = 0.0) -> dict:
    cols = list(returns.columns)
    df = returns.dropna()
    if len(df) < 120 or len(cols) < 2:
        raise ValueError(f"Optimisation needs at least two assets and 120 common trading days (found {len(cols)} assets, {len(df)} days).")
    with LOCK:
        cov = df.cov().to_numpy() * TRADING_DAYS
        corr = df.corr().to_numpy()
    mu = df.mean().to_numpy() * TRADING_DAYS
    extra: dict = {}
    if method == "equal":
        w = np.full(len(cols), 1.0 / len(cols))
    elif method == "min_variance":
        w = min_variance_weights(cov)
    elif method == "mean_variance":
        w = mean_variance_weights(mu, cov, risk_aversion)
    elif method == "max_sharpe":
        w = max_sharpe_weights(mu, cov, rf)
    elif method == "risk_parity":
        w = risk_parity_weights(cov)
    elif method == "hrp":
        w = hrp_weights(cov, corr)
    elif method == "black_litterman":
        caps = np.array([(market_caps or {}).get(c, np.nan) for c in cols], dtype=float)
        if np.isnan(caps).any() or (caps <= 0).any():
            mw = np.full(len(cols), 1.0 / len(cols))
            extra["prior_note"] = "Market capitalisations were not available for every asset, so equal weights are used as the equilibrium prior."
        else:
            mw = caps / caps.sum()
        w, bl = black_litterman_weights(cov, mw, views or [], cols, risk_aversion=risk_aversion)
        extra.update(bl)
        if not views:
            extra["views_note"] = "No views were supplied, so the posterior equals the market-implied equilibrium (the result is a mean-variance solution to the prior)."
    else:
        raise ValueError(f"Unknown method {method}")
    w = np.clip(w, 0, None)
    w = w / w.sum()
    cur = np.array([(current or {}).get(c, 0.0) for c in cols])
    cur_stats = stats(df, cur / cur.sum()) if cur.sum() > 0 else None
    new_stats = stats(df, w)
    return {"method": method, "label": LABELS[method], "assets": cols, "weights": {c: float(x) for c, x in zip(cols, w)}, "current_weights": {c: float(x / cur.sum()) for c, x in zip(cols, cur)} if cur.sum() > 0 else None,
            "optimized": new_stats, "current": cur_stats, "turnover_vs_current": float(0.5 * np.abs(w - cur / cur.sum()).sum()) if cur.sum() > 0 else None,
            "window": {"start": df.index[0].date().isoformat(), "end": df.index[-1].date().isoformat(), "days": len(df)}, "label_note": MODEL_NOTE, **extra}
