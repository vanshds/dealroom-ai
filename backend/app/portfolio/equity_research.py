"""Equity Research dossier: deterministic analysis of one company.

Every number is OBSERVED (reported by a source), DERIVED (arithmetic on observed data, with its formula and inputs) or
UNAVAILABLE (with the reason). Nothing is ever replaced with zero, no target price is produced, and no BUY/SELL view is
given. The AI layer (research_ai) only summarises what is computed here."""

from __future__ import annotations

import datetime as dt
import math
import statistics
import threading
from concurrent.futures import ThreadPoolExecutor
import time as _time

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio import company_events, news as pf_news, risk
from app.portfolio.factor_data import HISTORY_START, try_asset
from app.portfolio.market_data import DataGapError, MarketDataProvider, get_market_provider
from app.portfolio.numeric import ols
from app.portfolio.price_store import ensure_history, load_series, resolve_security
from app.portfolio.research_data import AnnualStatement, ResearchSource, get_research_source

RANGES = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "3Y": 1096, "5Y": 1827, "MAX": None}
MAX_CHART_POINTS = 1200
CACHE_TTL = 15 * 60
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

DISCLOSURE = ("DealRoom equity research is analytical information produced by deterministic software from public data and is not investment advice, a recommendation or an offer. "
              "It deliberately gives no target price and no buy/sell rating. Historical figures do not predict future results.")


def _benchmark_index(bench, index) -> list[float | None] | None:
    """Benchmark rebased to 100 at its own first day on the chart; None before it exists (an older stock than its index is common)."""
    if bench is None:
        return None
    aligned = bench["close"].reindex(index, method="ffill")
    valid = aligned.dropna()
    if valid.empty:
        return None
    base = float(valid.iloc[0])
    return [None if pd.isna(v) else float(v) / base * 100 for v in aligned]


def _f(x) -> float | None:
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def metric(value, basis, *, formula=None, inputs=None, reason=None, unit=None, note=None) -> dict:
    v = _f(value)
    if v is None:
        return {"value": None, "basis": "UNAVAILABLE", "reason": reason or "not available from the data sources", "formula": formula, "inputs": inputs, "unit": unit, "note": note}
    return {"value": v, "basis": basis, "reason": None, "formula": formula, "inputs": inputs, "unit": unit, "note": note}


def unavailable(reason: str, formula: str | None = None, unit: str | None = None) -> dict:
    return metric(None, "UNAVAILABLE", reason=reason, formula=formula, unit=unit)


# ───────────────────────────── statements ─────────────────────────────


def val(st: AnnualStatement | None, concept: str) -> float | None:
    if st is None:
        return None
    p = st.values.get(concept)
    return _f(p.value) if p else None


def _prior(stmts: list[AnnualStatement], i: int) -> AnnualStatement | None:
    """The statement for the previous fiscal year (about 12 months earlier), if present - gaps in history are never bridged."""
    if i == 0:
        return None
    gap = (stmts[i].period_end - stmts[i - 1].period_end).days
    return stmts[i - 1] if 330 <= gap <= 400 else None


def _ratio(a: float | None, b: float | None, minimum: float | None = None) -> float | None:
    if a is None or b is None or b == 0 or (minimum is not None and b < minimum):
        return None
    return a / b


def financial_table(stmts: list[AnnualStatement], years: int = 10) -> dict:
    """Annual table of reported and derived line items with per-cell basis. Missing cells are None (never zero)."""
    s = stmts[-years:]
    n = len(s)
    rows: list[dict] = []

    def add(key, label, unit, fn):
        cells = [fn(i) for i in range(n)]
        rows.append({"key": key, "label": label, "unit": unit, "values": [c[0] for c in cells], "basis": [c[1] for c in cells]})

    base = len(stmts) - n

    def obs(concept):
        return lambda i: (val(s[i], concept), "OBSERVED" if val(s[i], concept) is not None else "UNAVAILABLE")

    def prior(i):
        return _prior(stmts, base + i)

    def growth(concept):
        def fn(i):
            p, c = prior(i), val(s[i], concept)
            pv = val(p, concept)
            if c is None or pv is None or pv <= 0:
                return None, "UNAVAILABLE"
            return c / pv - 1, "DERIVED"
        return fn

    def derived(fn_value):
        def fn(i):
            v = fn_value(s[i])
            return v, ("DERIVED" if v is not None else "UNAVAILABLE")
        return fn

    def gross(st):
        g = val(st, "gross_profit")
        if g is not None:
            return g
        r, c = val(st, "revenue"), val(st, "cost_of_revenue")
        return r - c if r is not None and c is not None else None

    def eps_cell(i):
        st = s[i]
        v = val(st, "eps")
        if v is not None:
            return v, "OBSERVED"
        ni, sh = val(st, "net_income"), val(st, "diluted_shares")
        return (ni / sh, "DERIVED") if ni is not None and sh and sh > 0 else (None, "UNAVAILABLE")

    def gross_cell(i):
        st = s[i]
        if val(st, "gross_profit") is not None:
            return val(st, "gross_profit"), "OBSERVED"
        g = gross(st)
        return (g, "DERIVED") if g is not None else (None, "UNAVAILABLE")

    add("revenue", "Revenue", "currency", obs("revenue"))
    add("revenue_growth", "Revenue growth", "pct", growth("revenue"))
    add("gross_profit", "Gross profit", "currency", gross_cell)
    add("gross_margin", "Gross margin", "pct", derived(lambda st: _ratio(gross(st), val(st, "revenue"), 1e-9)))
    add("operating_income", "Operating income", "currency", obs("operating_income"))
    add("operating_margin", "Operating margin", "pct", derived(lambda st: _ratio(val(st, "operating_income"), val(st, "revenue"), 1e-9)))
    add("net_income", "Net income", "currency", obs("net_income"))
    add("net_margin", "Net margin", "pct", derived(lambda st: _ratio(val(st, "net_income"), val(st, "revenue"), 1e-9)))
    add("eps", "EPS (diluted)", "per_share", eps_cell)
    add("operating_cash_flow", "Operating cash flow", "currency", obs("operating_cash_flow"))
    add("capital_expenditures", "Capital expenditure", "currency", obs("capital_expenditures"))
    add("free_cash_flow", "Free cash flow", "currency", derived(lambda st: (val(st, "operating_cash_flow") - val(st, "capital_expenditures")) if val(st, "operating_cash_flow") is not None and val(st, "capital_expenditures") is not None else None))
    add("fcf_margin", "FCF margin", "pct", derived(lambda st: _ratio((val(st, "operating_cash_flow") - val(st, "capital_expenditures")) if val(st, "operating_cash_flow") is not None and val(st, "capital_expenditures") is not None else None, val(st, "revenue"), 1e-9)))
    add("cash", "Cash & equivalents", "currency", obs("cash_and_equivalents"))
    add("debt", "Total debt", "currency", obs("total_debt"))
    add("net_debt", "Net debt", "currency", derived(lambda st: (val(st, "total_debt") - val(st, "cash_and_equivalents")) if val(st, "total_debt") is not None and val(st, "cash_and_equivalents") is not None else None))
    add("total_assets", "Total assets", "currency", obs("total_assets"))
    add("total_liabilities", "Total liabilities", "currency", obs("total_liabilities"))
    add("equity", "Shareholders' equity", "currency", obs("stockholders_equity"))
    srcs = {sorted(set(p.source for p in st.values.values()))[0] if st.values else "n/a" for st in s}
    return {"periods": [st.period_end.isoformat() for st in s], "rows": rows, "sources": sorted(srcs), "years": n}


def _row(table: dict, key: str) -> list:
    return next((r["values"] for r in table["rows"] if r["key"] == key), [])


def cagr(first: float | None, last: float | None, years: int) -> float | None:
    if first is None or last is None or first <= 0 or last <= 0 or years <= 0:
        return None
    return (last / first) ** (1 / years) - 1


def quality_metrics(stmts: list[AnnualStatement], table: dict) -> dict:
    """ROE, ROA, ROIC, growth, margins, FCF conversion, leverage and coverage on the latest fiscal year, each labelled and traceable."""
    if not stmts:
        return {}
    i = len(stmts) - 1
    cur, prev = stmts[i], _prior(stmts, i)
    fy = cur.period_end.isoformat()
    out: dict = {}

    def avg(concept):
        c, p = val(cur, concept), val(prev, concept)
        if c is not None and p is not None:
            return (c + p) / 2, "average of the opening and closing balance"
        return c, "closing balance (no prior-year balance available)"

    ni = val(cur, "net_income")
    eq, eq_note = avg("stockholders_equity")
    out["roe"] = metric(_ratio(ni, eq, 1e-9) if eq and eq > 0 else None, "DERIVED", formula=f"net income / shareholders' equity ({eq_note})", inputs={"net_income": ni, "equity": eq, "fiscal_year_end": fy},
                        reason="equity is zero, negative or not reported" if eq is not None and eq <= 0 else "net income or equity not reported", unit="pct")
    at, at_note = avg("total_assets")
    out["roa"] = metric(_ratio(ni, at, 1e-9), "DERIVED", formula=f"net income / total assets ({at_note})", inputs={"net_income": ni, "assets": at}, reason="net income or total assets not reported", unit="pct")
    oi, pre = val(cur, "operating_income"), val(cur, "pretax_income")
    tax = None
    if ni is not None and pre is not None and pre > 0:
        tax = min(max(1 - ni / pre, 0.0), 0.40)
    debt, cash = val(cur, "total_debt"), val(cur, "cash_and_equivalents")
    eqe = val(cur, "stockholders_equity")
    invested = (debt + eqe - cash) if None not in (debt, eqe, cash) else None
    if oi is not None and tax is not None and invested and invested > 0:
        out["roic"] = metric(oi * (1 - tax) / invested, "DERIVED", formula="operating income x (1 - effective tax rate) / (total debt + equity - cash)",
                             inputs={"operating_income": oi, "effective_tax_rate": tax, "invested_capital": invested}, unit="pct", note="effective tax rate = 1 - net income / pre-tax income, bounded to 0-40%")
    else:
        missing = [n for n, v in (("operating income", oi), ("pre-tax income / tax rate", tax), ("total debt", debt), ("equity", eqe), ("cash", cash)) if v is None]
        out["roic"] = unavailable("not reported: " + ", ".join(missing) if missing else "invested capital is not positive", "NOPAT / invested capital", "pct")

    rev = _row(table, "revenue")
    vals = [(j, v) for j, v in enumerate(rev) if v is not None]
    gr = _row(table, "revenue_growth")
    out["revenue_growth"] = metric(gr[-1] if gr else None, "DERIVED", formula="revenue / prior-year revenue - 1", inputs={"fiscal_year_end": fy}, reason="prior-year revenue is not available", unit="pct")
    for label, yrs in (("revenue_cagr_3y", 3), ("revenue_cagr_5y", 5)):
        if len(rev) > yrs and rev[-1] is not None and rev[-1 - yrs] is not None:
            out[label] = metric(cagr(rev[-1 - yrs], rev[-1], yrs), "DERIVED", formula=f"({yrs}-year compound annual growth of revenue)", inputs={"from": table["periods"][-1 - yrs], "to": table["periods"][-1]}, unit="pct",
                                reason="revenue is not positive at an endpoint")
        else:
            out[label] = unavailable(f"fewer than {yrs + 1} annual periods of revenue", unit="pct")
    for label, key in (("eps_cagr_3y", "eps"), ("net_income_cagr_3y", "net_income")):
        series = _row(table, key)
        if len(series) > 3 and series[-1] is not None and series[-4] is not None:
            out[label] = metric(cagr(series[-4], series[-1], 3), "DERIVED", formula="3-year compound annual growth", unit="pct", reason="earnings are not positive at an endpoint, so a growth rate is not meaningful")
        else:
            out[label] = unavailable("fewer than 4 annual periods", unit="pct")
    for key, label in (("gross_margin", "gross_margin"), ("operating_margin", "operating_margin"), ("net_margin", "net_margin"), ("fcf_margin", "fcf_margin")):
        v = _row(table, key)[-1]
        out[label] = metric(v, "DERIVED", formula=f"{key.replace('_', ' ')} (latest fiscal year)", unit="pct", reason="inputs not reported")
    fcf = _row(table, "free_cash_flow")[-1]
    out["fcf_conversion"] = metric(_ratio(fcf, ni, 1e-9) if ni and ni > 0 else None, "DERIVED", formula="free cash flow / net income", inputs={"free_cash_flow": fcf, "net_income": ni}, unit="ratio",
                                   reason="net income is not positive or cash flow is not reported")
    out["debt_to_equity"] = metric(_ratio(debt, eqe, 1e-9) if eqe and eqe > 0 else None, "DERIVED", formula="total debt / shareholders' equity", inputs={"debt": debt, "equity": eqe}, unit="ratio", reason="debt not reported or equity not positive")
    da = val(cur, "depreciation_and_amortization")
    ebitda = oi + da if oi is not None and da is not None else None
    nd = (debt - cash) if debt is not None and cash is not None else None
    out["ebitda"] = metric(ebitda, "DERIVED", formula="operating income + depreciation & amortization", inputs={"operating_income": oi, "d_and_a": da}, unit="currency", reason="operating income or D&A not reported")
    out["net_debt_to_ebitda"] = metric(_ratio(nd, ebitda, 1e-9) if ebitda and ebitda > 0 else None, "DERIVED", formula="(total debt - cash) / EBITDA", inputs={"net_debt": nd, "ebitda": ebitda}, unit="ratio", reason="debt, cash or EBITDA not available, or EBITDA not positive")
    ie = val(cur, "interest_expense")
    out["interest_coverage"] = metric(_ratio(oi, ie, 1e-9) if ie and ie > 0 else None, "DERIVED", formula="operating income / interest expense", inputs={"operating_income": oi, "interest_expense": ie}, unit="ratio", reason="interest expense is not reported (or is zero)")
    ca, cl = val(cur, "current_assets"), val(cur, "current_liabilities")
    out["current_ratio"] = metric(_ratio(ca, cl, 1e-9), "DERIVED", formula="current assets / current liabilities", unit="ratio", reason="not reported")
    out["fiscal_year_end"] = fy
    return out


# ───────────────────────────── price / header ─────────────────────────────


def price_block(db: Session, security, provider: MarketDataProvider | None, benchmark: str) -> tuple[dict, pd.DataFrame, pd.DataFrame | None]:
    ensure_history(db, security, HISTORY_START, provider)
    frame = load_series(db, security)
    if frame.empty:
        raise DataGapError(f"No price history is available for {security.symbol}.")
    _bs, bench, why = try_asset(db, benchmark, HISTORY_START, provider, None)
    last_ts = frame.index[-1]
    out: dict = {"last_price": float(frame["close"].iloc[-1]), "as_of": last_ts.date().isoformat(), "benchmark": benchmark, "benchmark_reason": why}
    last252 = frame["close"].iloc[-252:]
    out["high_52w"], out["low_52w"] = float(last252.max()), float(last252.min())
    ranges = {}
    for label, days in RANGES.items():
        start = frame.index[0] if days is None else last_ts - pd.Timedelta(days=days)
        sub = frame.loc[frame.index >= start]
        if len(sub) < 2 or (days and sub.index[0] > start + pd.Timedelta(days=7)):
            ranges[label] = {"available": False, "reason": f"the security has less than {label} of price history" if days else "no data"}
            continue
        entry = {"available": True, "start": sub.index[0].date().isoformat(), "price_return": float(sub["close"].iloc[-1] / sub["close"].iloc[0] - 1), "total_return": float(sub["adj_close"].iloc[-1] / sub["adj_close"].iloc[0] - 1)}
        if bench is not None:
            bsub = bench.loc[bench.index >= sub.index[0]]
            entry["benchmark_return"] = float(bsub["close"].iloc[-1] / bsub["close"].iloc[0] - 1) if len(bsub) > 1 else None
        ranges[label] = entry
    out["ranges"] = ranges
    ret = frame["adj_close"].pct_change().dropna()
    out["volatility_1y"] = risk.volatility(ret.iloc[-252:]).as_dict()
    out["max_drawdown"] = risk.max_drawdown(frame["adj_close"])
    beta = None
    if bench is not None:
        fit = ols(ret.iloc[-756:], bench["adj_close"].pct_change().dropna())
        beta = fit
    out["beta_3y"] = beta
    # downsampled chart series, rebased to 100 for the stock and the benchmark from the same start
    step = max(1, math.ceil(len(frame) / MAX_CHART_POINTS))
    sampled = frame.iloc[::step]
    if sampled.index[-1] != frame.index[-1]:
        sampled = pd.concat([sampled, frame.iloc[[-1]]])
    out["series"] = {"dates": [d.date().isoformat() for d in sampled.index], "price": [float(v) for v in sampled["close"]], "total_return_index": [float(v) for v in sampled["adj_close"] / sampled["adj_close"].iloc[0] * 100],
                     "benchmark_index": _benchmark_index(bench, sampled.index)}
    return out, frame, bench


# ───────────────────────────── valuation ─────────────────────────────


def percentile_of(history: list[float], current: float | None) -> dict | None:
    h = [v for v in history if v is not None and math.isfinite(v)]
    if current is None or len(h) < 4:
        return None
    arr = np.array(h)
    return {"percentile": float((arr < current).mean()), "min": float(arr.min()), "median": float(np.median(arr)), "max": float(arr.max()), "n": len(h)}


def valuation_block(price: float | None, market_cap: float | None, ev: float | None, stmts: list[AnnualStatement], quality: dict, pm: dict, series: dict, peers: list[dict]) -> dict:
    cur = stmts[-1] if stmts else None
    fy = cur.period_end.isoformat() if cur else None
    eps = val(cur, "eps")
    if eps is None and cur and val(cur, "net_income") is not None and val(cur, "diluted_shares"):
        eps = val(cur, "net_income") / val(cur, "diluted_shares")
    rev, equity = val(cur, "revenue"), val(cur, "stockholders_equity")
    ocf, capex = val(cur, "operating_cash_flow"), val(cur, "capital_expenditures")
    fcf = ocf - capex if ocf is not None and capex is not None else None
    ebitda = quality.get("ebitda", {}).get("value") if quality else None
    out: dict = {"as_of_note": f"Derived multiples use the latest annual statements (fiscal year ended {fy}) and the latest price; provider TTM multiples are shown separately." if fy else "No statements available."}
    out["pe"] = metric(price / eps if price and eps and eps > 0 else None, "DERIVED", formula="price / diluted EPS (latest fiscal year)", inputs={"price": price, "eps": eps, "fiscal_year_end": fy}, reason="EPS is not reported, or is not positive (a P/E is not meaningful)")
    out["pe_ttm_provider"] = metric(pm.get("peTTM"), "OBSERVED", formula="provider-reported trailing-twelve-month P/E (Finnhub or Yahoo Finance)", reason="not provided for this security")
    out["forward_pe_provider"] = metric(pm.get("forwardPE"), "OBSERVED", formula="provider-reported forward P/E (consensus-based; not independently verified)", reason="not provided / no reliable consensus", note="Consensus-based and provider-computed: treat as indicative.")
    out["pb"] = metric(market_cap / equity if market_cap and equity and equity > 0 else None, "DERIVED", formula="market capitalisation / shareholders' equity", inputs={"market_cap": market_cap, "equity": equity}, reason="market cap not available, or equity is not positive")
    out["ev_revenue"] = metric(ev / rev if ev and rev and rev > 0 else None, "DERIVED", formula="enterprise value / revenue", inputs={"ev": ev, "revenue": rev}, reason="enterprise value (needs market cap, debt and cash) or revenue not available")
    out["ev_ebitda"] = metric(ev / ebitda if ev and ebitda and ebitda > 0 else None, "DERIVED", formula="enterprise value / EBITDA", inputs={"ev": ev, "ebitda": ebitda}, reason="enterprise value or EBITDA not available (or EBITDA not positive)")
    out["ev_fcf"] = metric(ev / fcf if ev and fcf and fcf > 0 else None, "DERIVED", formula="enterprise value / free cash flow", inputs={"ev": ev, "fcf": fcf}, reason="enterprise value or free cash flow not available (or FCF not positive)")
    out["fcf_yield"] = metric(fcf / market_cap if fcf is not None and market_cap else None, "DERIVED", formula="free cash flow / market capitalisation", inputs={"fcf": fcf, "market_cap": market_cap}, unit="pct", reason="free cash flow or market cap not available")
    g = quality.get("eps_cagr_3y", {}).get("value") if quality else None
    pe = out["pe"]["value"]
    out["peg"] = metric(pe / (g * 100) if pe and g and g > 0.0 else None, "DERIVED", formula="P/E / (3-year EPS CAGR in percent)", inputs={"pe": pe, "eps_cagr_3y": g}, reason="needs a positive P/E and a positive 3-year EPS growth rate; otherwise a PEG is not meaningful")
    out["dividend_yield_provider"] = metric((pm.get("currentDividendYieldTTM") / 100 if pm.get("currentDividendYieldTTM") is not None else None), "OBSERVED", formula="provider-reported dividend yield (TTM)", unit="pct", reason="not provided")
    # own history (provider-reported annual multiples) and peer context
    hist = {}
    for name, label in (("pe", "P/E"), ("pb", "P/B"), ("evEbitda", "EV/EBITDA"), ("evRevenue", "EV/Revenue")):
        pts = [{"period": p["period"], "value": p["v"]} for p in (series.get(name) or []) if p.get("v") is not None]
        pts.sort(key=lambda p: p["period"])
        if pts:
            current = {"pe": pe or out["pe_ttm_provider"]["value"], "pb": out["pb"]["value"], "evEbitda": out["ev_ebitda"]["value"], "evRevenue": out["ev_revenue"]["value"]}[name]
            hist[name] = {"label": label, "points": pts[-12:], "current": current, "context": percentile_of([p["value"] for p in pts[-10:]], current), "basis": "OBSERVED", "source": "Finnhub annual series"}
    out["history"] = hist
    peer_stats = {}
    for key, label in (("pe", "P/E (TTM)"), ("ev_ebitda", "EV/EBITDA"), ("ev_revenue", "EV/Revenue"), ("fcf_margin", "FCF margin"), ("operating_margin", "Operating margin"), ("roe", "ROE")):
        vals = [p[key] for p in peers if p.get(key) is not None]
        if len(vals) >= 3:
            peer_stats[key] = {"label": label, "n": len(vals), "median": float(np.median(vals)), "p25": float(np.percentile(vals, 25)), "p75": float(np.percentile(vals, 75))}
    out["peer_statistics"] = peer_stats
    out["no_target_price"] = "DealRoom does not publish price targets or fair-value estimates."
    return out


# ───────────────────────────── peers ─────────────────────────────

PEER_FIELDS = {"pe": "peTTM", "ev_ebitda": "evEbitdaTTM", "ev_revenue": "evRevenueTTM", "revenue_growth": "revenueGrowthTTMYoy", "gross_margin": "grossMarginTTM", "operating_margin": "operatingMarginTTM",
               "net_margin": "netProfitMarginTTM", "roe": "roeTTM", "roic": "roiTTM", "debt_to_equity": "totalDebt/totalEquityAnnual", "market_cap": "marketCapitalization"}
PCT_FIELDS = {"revenue_growth", "gross_margin", "operating_margin", "net_margin", "roe", "roic"}


def peer_row(symbol: str, name: str | None, m: dict) -> dict:
    row: dict = {"symbol": symbol, "name": name}
    for k, src in PEER_FIELDS.items():
        v = _f(m.get(src))
        row[k] = (v / 100.0 if v is not None and k in PCT_FIELDS else v)
    row["fcf_margin"] = None  # the provider gives per-share operating cash flow, not an FCF margin: left unavailable rather than approximated
    row["ev_fcf"] = _f(m.get("currentEv/freeCashFlowTTM"))
    return row


def peer_block(symbol: str, target_metrics: dict, target_profile: dict | None, source: ResearchSource, limit: int = 6) -> dict:
    cands = []
    try:
        cands = source.peers(symbol)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"Peer list unavailable ({type(exc).__name__}).", "peers": []}
    if not cands:
        return {"available": False, "reason": "No peer list is available for this security from the free data sources (US peers come from Finnhub; Indian peers from a fixed list of major companies).", "peers": []}
    tcap = _f(target_metrics.get("marketCapitalization"))
    def fetch(peer):
        try:
            m = source.provider_metrics(peer)
            if not m:
                return peer, None, None
            return peer, m, source.profile(peer) or {}
        except Exception:  # noqa: BLE001
            return peer, None, None

    # peers are independent web lookups: run a few side by side instead of one after another
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(fetch, cands[:14]))
    rows = []
    for peer, m, prof in fetched:
        if not m:
            continue
        r = peer_row(peer, prof.get("name"), m)
        if r.get("market_cap") is None and prof.get("market_cap_millions"):
            r["market_cap"] = prof["market_cap_millions"]
        if r.get("market_cap") is None or all(r.get(k) is None for k in ("pe", "ev_ebitda", "operating_margin", "roe")):
            continue
        r["distance"] = abs(math.log(r["market_cap"] / tcap)) if tcap and r["market_cap"] and r["market_cap"] > 0 else 99.0
        r["size_vs_target"] = (r["market_cap"] / tcap) if tcap and r["market_cap"] else None
        rows.append(r)
    rows.sort(key=lambda r: r["distance"])
    rows = rows[:limit]
    for r in rows:
        r.pop("distance", None)
    if symbol.upper().endswith((".NS", ".BO")):
        return {"available": bool(rows), "reason": None if rows else "Peers were found but none had usable metrics.", "peers": rows, "basis": "OBSERVED", "source": "Fixed peer list + Yahoo Finance",
                "selection": "A hand-picked list of listed Indian companies in the same industry, nearest by market capitalisation first. Figures are reported by Yahoo Finance and are not recomputed."}
    return {"available": bool(rows), "reason": None if rows else "Peers were found but none had usable metrics.", "peers": rows, "basis": "OBSERVED",
            "selection": "Same industry per the provider's peer list, then nearest by market capitalisation. Peer figures are provider-reported (Finnhub, TTM/annual) and are not recomputed. Check the size column: peers far smaller or larger than the company are weak comparables.", "source": "Finnhub peers + metrics"}


# ───────────────────────────── risks / catalysts / scenarios ─────────────────────────────

RISK_KEYWORDS = [
    ("Competitive", r"competit|market share|pricing pressure|substitut"), ("Regulatory", r"regulat|legal|litigation|antitrust|law|compliance|tax|government|privacy|tariff"),
    ("Supplier", r"supplier|supply chain|component|outsourc|manufactur|sole source|single source"),
    ("Technology",r"technolog|cyber|security|data breach|artificial intelligence|\bai\b|platform|intellectual property|obsole"), ("Macroeconomic", r"economic|inflation|interest rate|currency|foreign exchange|recession|geopolit|international|global"),
    ("Capital Structure", r"indebtedness|debt|credit|liquidity|capital|financing|dividend|repurchase"), ("Customer", r"customer|demand|consumer|client"),
]
TRANSMISSION = {
    "Competitive": "Share loss or price competition lowers revenue growth and gross margin.",
    "Regulatory": "New rules, fines or litigation raise costs, restrict products or change economics.",
    "Supplier": "Supply interruptions or input-cost inflation reduce volumes or squeeze gross margin.",
    "Customer": "Weaker or concentrated demand reduces revenue and pricing power.",
    "Technology": "Disruption, security incidents or obsolescence impair products, trust or margins.",
    "Macroeconomic": "Rates, inflation, FX or growth shocks change demand, costs and discount rates.",
    "Capital Structure": "Leverage and funding needs limit flexibility and raise sensitivity to earnings shortfalls.",
    "Business": "A change in the underlying business trend flows directly into revenue, margins and cash flow.",
    "Financial": "Weaker cash generation or liquidity reduces resilience and the capacity to invest or return capital.",
    "Valuation": "A demanding valuation leaves less room for disappointment; multiples can compress even if the business performs.",
}


def classify_risk(text: str) -> str:
    import re
    for cat, pat in RISK_KEYWORDS:
        if re.search(pat, text, re.I):
            return cat
    return "Business"


def risk_register(table: dict, quality: dict, valuation: dict, price: dict, filing: dict, peer_stats: dict) -> list[dict]:
    risks: list[dict] = []
    periods = table["periods"]

    def pct(x):
        return f"{x * 100:.1f}%"

    def add(cat, risk_, evidence, source, kind):
        risks.append({"category": cat, "risk": risk_, "evidence": evidence, "transmission": TRANSMISSION[cat], "source": source, "kind": kind})

    om = [v for v in _row(table, "operating_margin")]
    if len(om) >= 4 and om[-1] is not None and om[-4] is not None and om[-1] - om[-4] <= -0.02:
        add("Business", "Operating-margin compression", f"Operating margin moved from {pct(om[-4])} ({periods[-4]}) to {pct(om[-1])} ({periods[-1]}): {abs(om[-1] - om[-4]) * 100:.1f} percentage points lower over three years.", "Derived from annual statements", "DERIVED")
    gr = _row(table, "revenue_growth")
    clean = [g for g in gr if g is not None]
    if len(clean) >= 3 and clean[-1] < statistics.mean(clean[-4:-1]) - 0.05:
        add("Business", "Revenue growth is decelerating", f"Latest revenue growth {pct(clean[-1])} versus a prior three-year average of {pct(statistics.mean(clean[-4:-1]))}.", "Derived from annual statements", "DERIVED")
    if clean and clean[-1] < 0:
        add("Business", "Revenue declined", f"Revenue fell {pct(abs(clean[-1]))} in the latest fiscal year ({periods[-1]}).", "Derived from annual statements", "DERIVED")
    if len(clean) >= 3 and clean[-1] < clean[-2] < clean[-3] and clean[-3] > 0:
        add("Business", "Revenue growth has slowed three years in a row", f"Growth was {pct(clean[-3])}, then {pct(clean[-2])}, then {pct(clean[-1])} in the latest fiscal year ({periods[-1]}).", "Derived from annual statements", "DERIVED")
    r1y = (price.get("ranges") or {}).get("1Y") or {}
    if r1y.get("available") and r1y.get("price_return") is not None and r1y["price_return"] <= -0.2:
        bench = r1y.get("benchmark_return")
        add("Business", "Share price fell sharply over the past year", f"Price return of {r1y['price_return'] * 100:.1f}% over one year" + (f", against {bench * 100:+.1f}% for the benchmark." if bench is not None else "."), "Derived from price history", "DERIVED")
    nd = quality.get("net_debt_to_ebitda", {}).get("value")
    if nd is not None and nd > 3:
        add("Capital Structure", "High financial leverage", f"Net debt is {nd:.1f}x EBITDA (above 3x).", "Derived from annual statements", "DERIVED")
    ic = quality.get("interest_coverage", {}).get("value")
    if ic is not None and ic < 3:
        add("Financial", "Thin interest coverage", f"Operating income covers interest expense only {ic:.1f}x (below 3x).", "Derived from annual statements", "DERIVED")
    cr = quality.get("current_ratio", {}).get("value")
    if cr is not None and cr < 1:
        add("Financial", "Current liabilities exceed current assets", f"Current ratio is {cr:.2f} (below 1.0).", "Derived from annual statements", "DERIVED")
    fc = quality.get("fcf_conversion", {}).get("value")
    if fc is not None and fc < 0.7:
        add("Financial", "Weak cash conversion", f"Free cash flow is {fc:.2f}x net income (below 0.7x).", "Derived from annual statements", "DERIVED")
    pe_hist = valuation.get("history", {}).get("pe", {}).get("context")
    cur_pe = valuation.get("history", {}).get("pe", {}).get("current")
    if pe_hist and pe_hist["percentile"] >= 0.8 and cur_pe:
        add("Valuation", "Valuation is high versus its own history", f"P/E of {cur_pe:.1f} is above {pe_hist['percentile'] * 100:.0f}% of the last {pe_hist['n']} annual readings (range {pe_hist['min']:.1f}-{pe_hist['max']:.1f}, median {pe_hist['median']:.1f}).", "Provider annual P/E series (Finnhub)", "OBSERVED")
    ps = peer_stats.get("pe")
    pe_now = valuation.get("pe_ttm_provider", {}).get("value") or valuation.get("pe", {}).get("value")
    if ps and pe_now and pe_now > ps["median"] * 1.5:
        add("Valuation", "Valuation premium to peers", f"P/E of {pe_now:.1f} versus a peer median of {ps['median']:.1f} ({ps['n']} peers).", "Finnhub peer metrics", "OBSERVED")
    beta = (price.get("beta_3y") or {}).get("beta")
    if beta is not None and beta > 1.3:
        add("Macroeconomic", "High market sensitivity", f"Three-year beta of {beta:.2f} to the benchmark: the stock has historically moved more than the market.", "Derived from price history", "DERIVED")
    mdd = price.get("max_drawdown", {}).get("value")
    if mdd is not None and mdd <= -0.5:
        add("Business", "History of deep drawdowns", f"Maximum historical drawdown of {pct(abs(mdd))} (peak {price['max_drawdown'].get('peak_date')}, trough {price['max_drawdown'].get('trough_date')}).", "Derived from price history", "DERIVED")
    if filing.get("available") and filing.get("risk_headings"):
        seen: dict[str, int] = {}
        for h in filing["risk_headings"]:
            cat = classify_risk(h)
            if seen.get(cat, 0) >= 2:
                continue
            seen[cat] = seen.get(cat, 0) + 1
            add(cat, h, f"Stated by the company in its {filing.get('form', '10-K')} (filed {filing.get('filed')}, period {filing.get('period')}).", filing.get("url", "SEC 10-K"), "OBSERVED")
    return risks


def catalyst_block(next_earn: dict | None, table: dict, quality: dict, price: dict) -> dict:
    near, medium = [], []
    if next_earn:
        near.append({"title": f"Next earnings release: {next_earn['date']}" + (f" ({'after' if next_earn.get('hour') == 'amc' else 'before' if next_earn.get('hour') == 'bmo' else 'time n/a'} market)" if next_earn.get("hour") else ""),
                     "evidence": f"Consensus estimates: EPS {next_earn.get('epsEstimate')}, revenue {next_earn.get('revenueEstimate'):,.0f}" if next_earn.get("revenueEstimate") else f"Consensus EPS estimate: {next_earn.get('epsEstimate')}",
                     "source": "Finnhub earnings calendar", "basis": "OBSERVED", "guaranteed": False})
    om = _row(table, "operating_margin")
    if len(om) >= 4 and om[-1] is not None and om[-4] is not None:
        d = (om[-1] - om[-4]) * 100
        medium.append({"title": f"Operating-margin trajectory ({d:+.1f} pp over three years)", "evidence": f"{om[-4] * 100:.1f}% → {om[-1] * 100:.1f}%. A continuation or a reversal of this trend would move earnings.", "source": "Derived from annual statements", "basis": "DERIVED", "guaranteed": False})
    gr = [g for g in _row(table, "revenue_growth") if g is not None]
    if len(gr) >= 3:
        medium.append({"title": "Revenue growth trend", "evidence": f"Growth over the last three years: {', '.join(f'{g * 100:.1f}%' for g in gr[-3:])}. A re-acceleration or slowdown changes the earnings path.", "source": "Derived from annual statements", "basis": "DERIVED", "guaranteed": False})
    fc = quality.get("fcf_conversion", {}).get("value")
    if fc is not None:
        medium.append({"title": "Cash conversion", "evidence": f"Free cash flow was {fc:.2f}x net income in the latest year; changes in capital intensity or working capital would change this.", "source": "Derived from annual statements", "basis": "DERIVED", "guaranteed": False})
    return {"near_term": near, "medium_term": medium,
            "long_term": [], "long_term_note": "Long-term catalysts (new markets, technology shifts, structural share change) require analyst judgement and are not derivable from reported data; see Key debates.",
            "disclaimer": "Catalysts are things to watch, not guaranteed outcomes; items marked DERIVED are extrapolations of measured trends."}


def operating_scenarios(table: dict, horizon: int = 3) -> dict:
    """Bull / base / bear OPERATING scenarios from the company's own historical dispersion. Operating metrics only - no price target."""
    periods = table["periods"]
    gr = [g for g in _row(table, "revenue_growth") if g is not None][-6:]
    om = [m for m in _row(table, "operating_margin") if m is not None][-6:]
    fm = [m for m in _row(table, "fcf_margin") if m is not None][-6:]
    rev = [r for r in _row(table, "revenue") if r is not None]
    if len(gr) < 3 or len(om) < 3 or not rev:
        return {"available": False, "reason": f"Operating scenarios need at least three years of revenue growth and operating margin (found {len(gr)} and {len(om)}); no scenario is shown rather than guessing."}
    def band(vals, which):
        a = np.array(vals)
        return float({"bull": np.percentile(a, 75), "base": np.median(a), "bear": np.percentile(a, 25)}[which])
    def margin(vals, which):
        a = np.array(vals)
        return float({"bull": a.max(), "base": np.median(a[-3:]) if len(a) >= 3 else np.median(a), "bear": a.min()}[which])
    base_year = int(periods[-1][:4])
    out = {"available": True, "base_period": periods[-1], "base_revenue": rev[-1], "horizon_years": horizon, "scenarios": {}, "basis": "MODELLED",
           "method": ("Growth uses the 25th / 50th / 75th percentile of the company's own annual revenue growth over up to the last six years; operating margin uses the historical minimum / median of the last three years / maximum; "
                      "FCF margin uses the same rule. These are operating scenarios built purely from the company's historical dispersion - not forecasts, not guidance, and no price target is derived."),
           "label": "MODELLED / ASSUMED - not a forecast"}
    if len(gr) < 5:
        out["method"] += f" Only {len(gr)} years of growth and {len(om)} years of margin are available from the free data, so the ranges rest on very few observations and should be read as rough."
    for name, w in (("bear", "bear"), ("base", "base"), ("bull", "bull")):
        g, m = band(gr, w), margin(om, w)
        f = margin(fm, w) if len(fm) >= 3 else None
        r = rev[-1]
        years = []
        for k in range(1, horizon + 1):
            r = r * (1 + g)
            years.append({"year": base_year + k, "revenue": r, "operating_margin": m, "operating_income": r * m, "fcf_margin": f, "free_cash_flow": r * f if f is not None else None})
        out["scenarios"][name] = {"assumptions": {"revenue_growth": g, "operating_margin": m, "fcf_margin": f}, "years": years}
    return out


# ───────────────────────────── assembly ─────────────────────────────


def merge_provider_eps(stmts: list[AnnualStatement], series: dict) -> list[AnnualStatement]:
    """Where the filing data has no EPS for a year, use the provider's reported annual EPS for the same fiscal period (labelled as such)."""
    pts = [(dt.date.fromisoformat(p["period"]), p["v"]) for p in (series.get("eps") or []) if p.get("v") is not None and p.get("period")]
    if not pts:
        return stmts
    from app.portfolio.research_data import FinPoint
    for st in stmts:
        if "eps" in st.values:
            continue
        near = [(abs((d - st.period_end).days), v) for d, v in pts if abs((d - st.period_end).days) <= 10]
        if near:
            st.values["eps"] = FinPoint(float(min(near)[1]), "Finnhub annual series", "eps")
    return stmts


def build_dossier(db: Session, symbol: str, *, provider: MarketDataProvider | None = None, source: ResearchSource | None = None, llm=None, fetch_news: bool = True,
                  earnings_source: company_events.EarningsSource | None = None) -> dict:
    provider = provider or get_market_provider()
    source = source or get_research_source()
    security = resolve_security(db, symbol, provider)
    symbol = security.symbol
    gaps: list[str] = []
    sources: list[dict] = []
    now = dt.datetime.now(dt.timezone.utc)
    benchmark = "^NSEI" if security.market == "IN" else "^GSPC"

    price_out, frame, bench = price_block(db, security, provider, benchmark)
    if price_out["benchmark_reason"]:
        gaps.append(f"Benchmark {benchmark} unavailable: {price_out['benchmark_reason']}")
    sources.append({"name": "Yahoo Finance daily prices", "used_for": "price history, 52-week range, returns, beta, benchmark", "retrieved": now.isoformat()})

    profile = None
    try:
        profile = source.profile(symbol)
    except Exception as exc:  # noqa: BLE001
        gaps.append(f"Company profile unavailable ({type(exc).__name__}).")
    pm: dict = {}
    try:
        pm = source.provider_metrics(symbol) or {}
    except Exception:  # noqa: BLE001
        pm = {}
    series: dict = {}
    try:
        series = source.provider_series(symbol) or {}
    except Exception:  # noqa: BLE001
        series = {}
    if profile:
        sources.append({"name": profile.get("source", "Company profile"), "used_for": "name, exchange, industry, market capitalisation, shares", "retrieved": now.isoformat()})
    elif security.market != "US":
        gaps.append("Company profile (market capitalisation, share count) is not available from the free sources for non-US securities; market capitalisation is derived from price x diluted shares where reported.")
    if pm:
        sources.append({"name": "Finnhub provider metrics", "used_for": "beta, TTM multiples, provider ratios, peers", "retrieved": now.isoformat()})

    stmts, stmt_notes = source.statements(symbol)
    gaps += stmt_notes
    stmts = merge_provider_eps(stmts, series)
    if stmts:
        sources.append({"name": "; ".join(sorted({p.source for st in stmts for p in st.values.values()})), "used_for": "annual financial statements", "retrieved": now.isoformat(),
                        "reference": f"{len(stmts)} annual periods, {stmts[0].period_end} to {stmts[-1].period_end}"})
    table = financial_table(stmts) if stmts else {"periods": [], "rows": [], "sources": [], "years": 0}
    quality = quality_metrics(stmts, table) if stmts else {}
    latest = stmts[-1] if stmts else None

    # header
    last = price_out["last_price"]
    mcap = _f(profile.get("market_cap_millions")) * 1e6 if profile and profile.get("market_cap_millions") else None
    mcap_basis = "OBSERVED"
    if mcap is None:
        sh = val(latest, "diluted_shares")
        if sh and sh > 0:
            mcap, mcap_basis = last * sh, "DERIVED"
    debt, cash = val(latest, "total_debt"), val(latest, "cash_and_equivalents")
    ev = mcap + debt - cash if mcap is not None and debt is not None and cash is not None else None
    beta_provider = _f(pm.get("beta"))
    beta_fit = price_out.get("beta_3y") or {}
    header = {
        "company": (profile or {}).get("name") or security.name, "ticker": symbol, "exchange": (profile or {}).get("exchange") or security.exchange, "currency": (profile or {}).get("currency") or security.currency,
        "sector": security.sector, "industry": security.industry or (profile or {}).get("industry"), "country": (profile or {}).get("country"), "website": (profile or {}).get("website"),
        "price": metric(last, "OBSERVED", formula="last close", unit="currency"), "price_date": price_out["as_of"],
        "market_cap": metric(mcap, mcap_basis, formula="Finnhub profile" if mcap_basis == "OBSERVED" else "last close x diluted shares (latest annual statement)", reason="no profile and no share count available", unit="currency"),
        "enterprise_value": metric(ev, "DERIVED", formula="market cap + total debt - cash (latest annual balance sheet)", inputs={"debt": debt, "cash": cash}, reason="needs market cap, total debt and cash", unit="currency"),
        "high_52w": metric(price_out["high_52w"], "OBSERVED", formula="highest close, last 252 trading days", unit="currency"), "low_52w": metric(price_out["low_52w"], "OBSERVED", formula="lowest close, last 252 trading days", unit="currency"),
        "beta": (metric(beta_provider, "OBSERVED", formula="provider-reported beta (Finnhub)") if beta_provider is not None else metric(beta_fit.get("beta"), "DERIVED", formula=f"3-year daily regression vs {benchmark} (R² {beta_fit.get('r2', 0) or 0:.2f})", reason=beta_fit.get("reason") or "insufficient history")),
        "data_as_of": {"price": price_out["as_of"], "financials": quality.get("fiscal_year_end"), "generated": now.isoformat()},
    }
    if header["industry"] is None and header["sector"] is None:
        gaps.append("Sector / industry classification is not available for this security.")

    filing = {"available": False, "reason": "not requested"}
    try:
        filing = source.filing_text(symbol)
    except Exception as exc:  # noqa: BLE001
        filing = {"available": False, "reason": f"{type(exc).__name__}"}
    if filing.get("available"):
        if filing.get("filed"):
            sources.append({"name": f"SEC {filing.get('form', '10-K')}", "used_for": "business overview and risk factors (verbatim headings)", "url": filing.get("url"), "reference": f"filed {filing.get('filed')}, period {filing.get('period')}", "retrieved": now.isoformat()})
        else:
            sources.append({"name": filing.get("form"), "used_for": "business overview", "url": filing.get("url"), "retrieved": now.isoformat()})
    else:
        gaps.append(f"Business description and risk-factor text unavailable: {filing.get('reason')}")

    if "bank" in (header["industry"] or "").lower():  # say why, rather than suggest data is missing
        for block, keys in ((quality, ("gross_margin", "operating_margin", "ebitda", "net_debt_to_ebitda", "current_ratio", "roic", "interest_coverage")),):
            for k in keys:
                if k in block and block[k].get("value") is None:
                    block[k]["reason"] = "not a meaningful measure for a bank"
    peers = peer_block(symbol, {**pm, "marketCapitalization": (mcap / 1e6) if mcap else None}, profile, source)
    if not peers["available"]:
        gaps.append(f"Peer comparison: {peers['reason']}")
    valuation = valuation_block(last, mcap, ev, stmts, quality, pm, series, peers["peers"])
    for k in ("pe", "pb", "ev_revenue", "ev_ebitda", "ev_fcf", "fcf_yield", "peg"):
        if valuation[k]["basis"] == "UNAVAILABLE":
            gaps.append(f"{k.upper().replace('_', '/')} unavailable: {valuation[k]['reason']}")
    if valuation["forward_pe_provider"]["basis"] == "UNAVAILABLE":
        gaps.append("Forward P/E is not shown: no reliable consensus-based figure from the free sources.")

    # earnings / events
    earnings = company_events.study(symbol, frame, bench, earnings_source or company_events.get_earnings_source())
    nxt = None
    try:
        nxt = source.next_earnings(symbol)
    except Exception:  # noqa: BLE001
        nxt = None
    earnings["next"] = nxt
    if not earnings.get("available"):
        gaps.append(f"Earnings history: {earnings.get('reason')}")

    # news
    news_items: list[dict] = []
    news_errors: list[dict] = []
    if fetch_news:
        try:
            news_errors = pf_news.refresh_security_news(db, [security], llm, max_age_minutes=30)["errors"]
        except Exception as exc:  # noqa: BLE001
            news_errors = [{"symbol": symbol, "provider": "all", "reason": type(exc).__name__}]
    news_items = pf_news.recent_news(db, security)
    if not news_items:
        gaps.append("No recent news articles were returned by the news sources.")
    sources.append({"name": "Google News RSS / Finnhub company news", "used_for": "recent headlines and tone", "retrieved": now.isoformat()})

    risks = risk_register(table, quality, valuation, price_out, filing, valuation["peer_statistics"]) if stmts else []
    if not stmts:
        gaps.append("Risk register based on financial evidence is unavailable without financial statements.")
    catalysts = catalyst_block(nxt, table, quality, price_out)
    scenarios = operating_scenarios(table) if stmts else {"available": False, "reason": "no financial statements"}

    industry_note = ("Industry and sector aggregates beyond the peer set are not available from the free data sources; the peer median is used as the industry reference." if peers["available"] else
                     "No industry or sector comparison is available (no peers could be identified).")
    dossier = {
        "symbol": symbol, "generated_at": now.isoformat(), "version": "1.0", "header": header, "business": {"overview": filing.get("business") if filing.get("available") else None, "available": bool(filing.get("business")),
                                                                                                           "source": filing.get("url"), "filed": filing.get("filed"), "reason": None if filing.get("business") else filing.get("reason")},
        "industry": {"sector": security.sector, "industry": header["industry"], "peers": [p["symbol"] for p in peers["peers"]], "note": industry_note},
        "financials": table, "quality": quality, "valuation": valuation, "peers": peers, "price": {k: v for k, v in price_out.items() if k != "benchmark_reason"},
        "risks": risks, "catalysts": catalysts, "news": {"items": news_items, "errors": news_errors}, "earnings": earnings, "scenarios": scenarios,
        "sources": sources, "data_gaps": list(dict.fromkeys(gaps)), "disclosure": DISCLOSURE,
    }
    return dossier


def get_dossier(db: Session, symbol: str, *, refresh: bool = False, **kw) -> dict:
    key = symbol.upper()
    with _lock:
        hit = _cache.get(key)
    if hit and not refresh and _time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    d = build_dossier(db, symbol, **kw)
    with _lock:
        _cache[key] = (_time.time(), d)
    return d


def clear_cache() -> None:
    with _lock:
        _cache.clear()
