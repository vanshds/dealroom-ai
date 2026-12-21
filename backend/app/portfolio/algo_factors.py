"""Factor panels (dates x symbols) for the Algorithm Lab.

Every price-based factor uses TRAILING windows only (rolling/ewm/shift with positive lags), so the value at date t depends only on
data up to and including t. Fundamental factors are point-in-time: a statement is usable only from its filing date onward."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from app.portfolio.algo_spec import FACTORS, FUNDAMENTAL_FACTORS, Operand, Rank, StrategyError


class FactorContext:
    def __init__(self, prices: pd.DataFrame, benchmark: pd.Series | None = None, fundamentals: dict[str, pd.DataFrame] | None = None):
        self.prices = prices
        self.benchmark = benchmark
        self.fundamentals = fundamentals or {}
        self._cache: dict[tuple, pd.DataFrame] = {}

    def panel(self, factor: str, params: dict | None = None) -> pd.DataFrame:
        params = {**FACTORS[factor]["params"], **(params or {})}
        key = (factor, tuple(sorted(params.items())))
        if key not in self._cache:
            self._cache[key] = self._compute(factor, params)
        return self._cache[key]

    def operand(self, o: Operand) -> pd.DataFrame | float:
        if o.factor is None:
            return float(o.value)
        return self.panel(o.factor, o.params)

    # ------------------------------------------------------------------------------------------------------------
    def _compute(self, f: str, p: dict) -> pd.DataFrame:
        P = self.prices
        if f in FUNDAMENTAL_FACTORS:
            if f not in self.fundamentals:
                raise StrategyError(f"Factor '{f}' needs point-in-time fundamentals, which are unavailable for this universe (SEC filings cover US-listed companies).")
            return self.fundamentals[f].reindex(index=P.index, columns=P.columns)
        if f == "price":
            return P
        if f == "sma":
            return P.rolling(int(p["window"]), min_periods=int(p["window"])).mean()
        if f == "ema":
            w = int(p["window"])
            return P.ewm(span=w, adjust=False, min_periods=w).mean()
        if f == "momentum":
            w, s = int(p["window"]), int(p.get("skip", 0))
            if s >= w:
                raise StrategyError("momentum skip must be smaller than its window")
            return P.shift(s) / P.shift(w) - 1.0
        if f == "volatility":
            w = int(p["window"])
            return P.pct_change(fill_method=None).rolling(w, min_periods=w).std() * np.sqrt(252)
        if f == "beta":
            if self.benchmark is None:
                raise StrategyError("beta needs a benchmark series")
            w = int(p["window"])
            r = P.pct_change(fill_method=None)
            b = self.benchmark.reindex(P.index).pct_change(fill_method=None)
            return r.rolling(w, min_periods=w).cov(b).div(b.rolling(w, min_periods=w).var(), axis=0)
        if f == "rsi":
            w = int(p["window"])
            d = P.diff()
            up = d.clip(lower=0).ewm(alpha=1.0 / w, adjust=False, min_periods=w).mean()
            dn = (-d.clip(upper=0)).ewm(alpha=1.0 / w, adjust=False, min_periods=w).mean()
            rs = up / dn.replace(0, np.nan)
            out = 100 - 100 / (1 + rs)
            return out.where(dn != 0, 100.0).where(up.notna())
        if f in ("macd", "macd_signal", "macd_hist"):
            fast, slow = int(p["fast"]), int(p["slow"])
            line = P.ewm(span=fast, adjust=False, min_periods=fast).mean() - P.ewm(span=slow, adjust=False, min_periods=slow).mean()
            if f == "macd":
                return line
            sig = line.ewm(span=int(p["signal"]), adjust=False, min_periods=int(p["signal"])).mean()
            return sig if f == "macd_signal" else line - sig
        if f in ("bb_upper", "bb_lower", "bb_pct"):
            w, k = int(p["window"]), float(p["k"])
            m, s = P.rolling(w, min_periods=w).mean(), P.rolling(w, min_periods=w).std()
            up, lo = m + k * s, m - k * s
            return up if f == "bb_upper" else lo if f == "bb_lower" else (P - lo) / (up - lo)
        if f == "atr":
            w = int(p["window"])
            return P.diff().abs().rolling(w, min_periods=w).mean()  # close-to-close approximation: intraday high/low are not stored
        raise StrategyError(f"Factor '{f}' is not implemented")

    def rank_panel(self, r: Rank) -> pd.DataFrame:
        return self.panel(r.factor, r.params)


def rule_panel(ctx: FactorContext, left: Operand, op: str, right: Operand) -> pd.DataFrame:
    L, R = ctx.operand(left), ctx.operand(right)
    P = ctx.prices
    L = L if isinstance(L, pd.DataFrame) else pd.DataFrame(L, index=P.index, columns=P.columns)
    R = R if isinstance(R, pd.DataFrame) else pd.DataFrame(R, index=P.index, columns=P.columns)
    valid = L.notna() & R.notna()
    if op == ">":
        out = L > R
    elif op == "<":
        out = L < R
    elif op == ">=":
        out = L >= R
    elif op == "<=":
        out = L <= R
    elif op == "crossover":
        out = (L > R) & (L.shift(1) <= R.shift(1))
    elif op == "crossunder":
        out = (L < R) & (L.shift(1) >= R.shift(1))
    else:
        raise StrategyError(f"Unknown operator {op}")
    if op in ("crossover", "crossunder"):
        valid = valid & L.shift(1).notna() & R.shift(1).notna()
    return out & valid


def signal_panel(ctx: FactorContext, spec) -> pd.DataFrame:
    """Boolean panel: True where the security passes the strategy's filters on that decision date."""
    P = ctx.prices
    if not spec.filters:
        return P.notna()
    panels = [rule_panel(ctx, r.left, r.op, r.right) for r in spec.filters]
    out = panels[0]
    for nxt in panels[1:]:
        out = (out & nxt) if spec.filter_logic == "AND" else (out | nxt)
    return out & P.notna()


# ───────────────────────────── point-in-time fundamentals ─────────────────────────────

REPORTING_LAG_DAYS = 90  # used only when a source gives no filing date: a statement is assumed public 90 days after its period end


def build_fundamental_panels(statements: dict[str, list], prices: pd.DataFrame, dividends: dict[str, list[tuple[dt.date, float]]] | None = None) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """{factor: DataFrame(dates x symbols)}. A statement affects dates on/after its filing date (SEC) or period end + 90 days (sources without filing dates)."""
    notes: list[str] = []
    idx = prices.index
    cols = list(prices.columns)
    out = {k: pd.DataFrame(np.nan, index=idx, columns=cols) for k in ("pe", "fcf_yield", "roe", "roic", "debt_to_equity", "earnings_growth", "revenue_growth", "market_cap", "dividend_yield")}
    lagged = False
    for sym in cols:
        stmts = statements.get(sym) or []
        if not stmts:
            continue
        events: list[tuple[pd.Timestamp, dict]] = []
        for i, st in enumerate(stmts):
            v = {k: p.value for k, p in st.values.items()}
            filed = [p.filed for p in st.values.values() if p.filed]
            avail = max(filed) if filed else st.period_end + dt.timedelta(days=REPORTING_LAG_DAYS)
            lagged = lagged or not filed
            prev = {k: p.value for k, p in stmts[i - 1].values.items()} if i > 0 and 330 <= (st.period_end - stmts[i - 1].period_end).days <= 400 else {}
            eq, ni, rev, shares = v.get("stockholders_equity"), v.get("net_income"), v.get("revenue"), v.get("diluted_shares")
            ocf, capex, debt, cash, oi, pre = v.get("operating_cash_flow"), v.get("capital_expenditures"), v.get("total_debt"), v.get("cash_and_equivalents"), v.get("operating_income"), v.get("pretax_income")
            tax = min(max(1 - ni / pre, 0.0), 0.4) if ni is not None and pre and pre > 0 else None
            invested = (debt + eq - cash) if None not in (debt, eq, cash) else None
            events.append((pd.Timestamp(avail), {
                "eps": v.get("eps") if v.get("eps") is not None else (ni / shares if ni is not None and shares and shares > 0 else None),
                "roe": ni / eq if ni is not None and eq and eq > 0 else None, "debt_to_equity": debt / eq if debt is not None and eq and eq > 0 else None,
                "roic": oi * (1 - tax) / invested if oi is not None and tax is not None and invested and invested > 0 else None,
                "fcf": (ocf - capex) if ocf is not None and capex is not None else None, "shares": shares,
                "earnings_growth": ni / prev["net_income"] - 1 if ni is not None and prev.get("net_income") and prev["net_income"] > 0 else None,
                "revenue_growth": rev / prev["revenue"] - 1 if rev is not None and prev.get("revenue") and prev["revenue"] > 0 else None}))
        events.sort(key=lambda e: e[0])
        step = pd.DataFrame([e[1] for e in events], index=[e[0] for e in events])
        step = step[~step.index.duplicated(keep="last")].sort_index()
        step = step.reindex(idx.union(step.index)).ffill().reindex(idx)
        px = prices[sym]
        eps = step["eps"]
        out["pe"][sym] = (px / eps).where(eps > 0)
        for k in ("roe", "roic", "debt_to_equity", "earnings_growth", "revenue_growth"):
            out[k][sym] = step[k]
        sh = step["shares"]
        cap = px * sh
        out["market_cap"][sym] = cap.where(sh > 0)
        out["fcf_yield"][sym] = (step["fcf"] / cap).where(sh > 0)
    if lagged:
        notes.append(f"Some fundamentals come from a source without filing dates; they are treated as public {REPORTING_LAG_DAYS} days after the fiscal period end (conservative point-in-time assumption).")
    divs = dividends or {}
    for sym in cols:
        d = divs.get(sym)
        if not d:
            continue
        s = pd.Series({pd.Timestamp(a): b for a, b in d}).sort_index()
        daily = s.reindex(idx.union(s.index)).fillna(0.0)
        ttm = daily.rolling("365D").sum().reindex(idx)
        out["dividend_yield"][sym] = ttm / prices[sym]
    return out, notes
