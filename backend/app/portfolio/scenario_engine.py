"""Scenario engine: the quantitative core of the Stress Lab.

    USER SCENARIO -> parser -> historical retrieval -> quantitative engine -> portfolio impact -> AI explanation

Every number is computed here from cached market data. The AI step (grounded, optional) only *explains* the result and
is rejected if it states any figure that is not in it. Each figure carries one of five labels:
OBSERVED (actual market data), CALCULATED (arithmetic on observed data), ASSUMED (user input or a stated modelling
assumption), MODELLED (statistical estimate, e.g. a historical beta) or HISTORICAL_ANALOGUE (what happened in a
comparable past period - never a forecast)."""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass

import pandas as pd
from sqlalchemy.orm import Session

from app.portfolio import company_events, historical_scenario_matcher as hsm
from app.portfolio import scenario_parser as sp
from app.portfolio.analysis import analyze
from app.portfolio.factor_data import INDEX_ALIASES, INDEX_LABEL, OIL_SYMBOL, RATE_SYMBOL, SECTOR_ETF, SECTOR_SYNONYMS
from app.portfolio.grounding import explain_with_llm
from app.portfolio.market_data import MarketDataProvider, get_market_provider
from app.portfolio.models import Portfolio
from app.portfolio.numeric import ols

DISCLAIMER = ("Scenario analysis is informational only. Historical analogues describe what happened in comparable past periods and are not forecasts; "
              "modelled figures rest on historical relationships that may not hold. This is not investment advice.")
LABELS = {"OBSERVED": "Actual market data", "CALCULATED": "Arithmetic on observed data", "ASSUMED": "User input or stated modelling assumption",
          "MODELLED": "Statistical estimate from historical relationships", "HISTORICAL_ANALOGUE": "What happened in a comparable past period - not a forecast"}
MIN_COVERAGE = 0.5
MIN_SPILLOVER_R2 = 0.05
MIN_FACTOR_R2 = 0.02


@dataclass
class HoldingState:
    symbol: str
    name: str
    sector: str | None
    market: str
    currency: str
    weight: float
    value: float


@dataclass
class PortfolioState:
    portfolio_id: int
    name: str
    base_ccy: str
    market: str
    current_value: float
    as_of: str
    holdings: list[HoldingState]
    portfolio_returns: pd.Series | None = None


def build_state(db: Session, portfolio: Portfolio, provider: MarketDataProvider | None = None) -> PortfolioState:
    a = analyze(db, portfolio, provider=provider, include_series=False)
    holdings = [HoldingState(h["symbol"], h["name"], h["sector"], h["market"], h["currency"], h["weight_current"], h["current_value"]) for h in a["holdings"]]
    return PortfolioState(portfolio.id, portfolio.name, portfolio.base_currency, portfolio.market, a["summary"]["current_value"], a["as_of"], holdings, a["_internal"]["returns"])


# ───────────────────────────── custom shocks ─────────────────────────────


def shocks_from_custom(items: list[dict], state: PortfolioState) -> list[sp.Shock]:
    """[{target, pct}] -> Shock list. target = held symbol / ticker, sector name, or index name; pct in percent (-20 = -20%)."""
    held = {h.symbol.upper(): h.symbol for h in state.holdings}
    out: list[sp.Shock] = []
    for it in items:
        raw = str(it["target"]).strip()
        low = raw.lower()
        frac = float(it["pct"]) / 100.0
        if raw.upper() in held:
            out.append(sp.Shock("holding", held[raw.upper()], held[raw.upper()], frac))
        elif low in INDEX_ALIASES:
            sym = INDEX_ALIASES[low]
            out.append(sp.Shock("index", sym, INDEX_LABEL.get(sym, raw), frac))
        elif raw in INDEX_LABEL:
            out.append(sp.Shock("index", raw, INDEX_LABEL[raw], frac))
        elif low in SECTOR_SYNONYMS:
            out.append(sp.Shock("sector", SECTOR_SYNONYMS[low], SECTOR_SYNONYMS[low], frac))
        elif raw in SECTOR_ETF:
            out.append(sp.Shock("sector", raw, raw, frac))
        else:
            out.append(sp.Shock("holding", raw.upper(), raw.upper(), frac))
    return out


# ───────────────────────────── modelled / direct impact ─────────────────────────────


def _row(h: HoldingState, impact: float | None, basis: str, note: str, **extra) -> dict:
    if impact is not None:
        impact = max(impact, -1.0)
    return {"symbol": h.symbol, "name": h.name, "sector": h.sector, "weight": h.weight, "impact_pct": impact,
            "impact_value": None if impact is None else h.value * impact, "basis": basis, "note": note, **extra}


def modelled_impact(cache: hsm.FrameCache, state: PortfolioState, shocks: list[sp.Shock], spillover: bool) -> list[dict]:
    """Per-holding impact of explicit shocks. Precedence: holding shock > sector shock (via sector beta) > index shock (via
    beta) > spillover from a single shock (only where statistically meaningful) > not shocked (assumed unaffected)."""
    rows = []
    holding_shocks = {s.target: s for s in shocks if s.target_type == "holding"}
    sector_shocks = {s.target: s for s in shocks if s.target_type == "sector"}
    index_shocks = [s for s in shocks if s.target_type == "index"]
    for h in state.holdings:
        if h.symbol in holding_shocks:
            s = holding_shocks[h.symbol]
            rows.append(_row(h, s.magnitude, "ASSUMED", f"direct shock you specified for {h.symbol}"))
            continue
        if h.sector in sector_shocks:
            s = sector_shocks[h.sector]
            etf = SECTOR_ETF[h.sector]
            b = hsm.beta_vs(cache, h.symbol, etf)
            if b["beta"] is not None:
                rows.append(_row(h, b["beta"] * s.magnitude, "MODELLED", f"{h.sector} sector shock x beta {b['beta']:.2f} to {etf} (R² {b['r2']:.2f}, {b['n']} days)", beta=b["beta"], r2=b["r2"]))
            else:
                rows.append(_row(h, s.magnitude, "ASSUMED", f"beta to {etf} unavailable ({b['reason']}); beta of 1.0 assumed, i.e. the holding moves with its sector", beta=1.0))
            continue
        if index_shocks:
            ref = hsm.reference_for(h.market)
            s = next((x for x in index_shocks if x.target == ref), index_shocks[0])
            b = hsm.beta_vs(cache, h.symbol, s.target)
            if b["beta"] is not None:
                rows.append(_row(h, b["beta"] * s.magnitude, "MODELLED", f"{s.label} shock x beta {b['beta']:.2f} (R² {b['r2']:.2f}, {b['n']} days)", beta=b["beta"], r2=b["r2"]))
            else:
                rows.append(_row(h, None, "UNAVAILABLE", f"beta to {s.label} could not be estimated: {b['reason']}"))
            continue
        if spillover and len(shocks) == 1:
            s = shocks[0]
            factor = SECTOR_ETF.get(s.target) if s.target_type == "sector" else s.target
            b = hsm.beta_vs(cache, h.symbol, factor) if factor else {"beta": None, "reason": "no factor series"}
            if b["beta"] is not None and b["r2"] >= MIN_SPILLOVER_R2:
                rows.append(_row(h, b["beta"] * s.magnitude, "MODELLED", f"spill-over: beta {b['beta']:.2f} to {factor} (R² {b['r2']:.2f}); linkage through historical co-movement, not a direct effect", beta=b["beta"], r2=b["r2"]))
            elif b["beta"] is not None:
                rows.append(_row(h, None, "UNAVAILABLE", f"no statistically meaningful link to {factor} (R² {b['r2']:.3f} is below {MIN_SPILLOVER_R2})"))
            else:
                rows.append(_row(h, None, "UNAVAILABLE", f"spill-over from {factor} could not be estimated: {b['reason']}"))
            continue
        rows.append(_row(h, 0.0, "ASSUMED", "not named in the scenario: assumed unaffected"))
    return rows


def aggregate(rows: list[dict], current_value: float) -> dict:
    """Portfolio-level impact from holding rows: sum of weight x impact over holdings that have an estimate."""
    have = [r for r in rows if r["impact_pct"] is not None]
    covered = sum(r["weight"] for r in rows if r["impact_pct"] is not None)
    by_basis = {k: sum(r["weight"] for r in rows if r["basis"] == k) for k in ("OBSERVED", "PROXY", "MODELLED", "ASSUMED", "UNAVAILABLE")}
    total = sum(r["weight"] * r["impact_pct"] for r in have)
    out = {"current_value": current_value, "coverage": {"weight_covered": covered, "weight_by_basis": by_basis}}
    if covered < MIN_COVERAGE:
        out.update(change_pct=None, change_abs=None, scenario_value=None, reason=f"Only {covered:.0%} of the portfolio has a usable estimate (less than {MIN_COVERAGE:.0%}), so no portfolio-level figure is shown.")
        return out
    pct = total / covered
    out.update(change_pct=pct, change_abs=current_value * pct, scenario_value=current_value * (1 + pct), reason=None if covered > 0.999 else
               f"Covers {covered:.0%} of the portfolio; the other {1 - covered:.0%} had no usable estimate and is excluded rather than assumed.")
    return out


def _holding_table(rows: list[dict]) -> list[dict]:
    return [{"symbol": r["symbol"], "name": r.get("name"), "weight": r["weight"], "impact_pct": r["impact_pct"], "impact_value": r["impact_value"], "basis": r["basis"], "note": r["note"],
             **({"beta": r["beta"]} if r.get("beta") is not None else {}), **({"r2": r["r2"]} if r.get("r2") is not None else {})} for r in rows]


# ───────────────────────────── factor sensitivities ─────────────────────────────


def factor_exposures(cache: hsm.FrameCache, state: PortfolioState) -> dict:
    """Univariate sensitivities of the portfolio's own daily returns to the market, the 10Y yield and crude oil."""
    pr = state.portfolio_returns
    out: dict = {}
    if pr is None or len(pr) < 60:
        reason = "the portfolio has fewer than 60 trading days of return history"
        return {k: {"available": False, "reason": reason} for k in ("market", "rates", "oil")} | {"market_index": None}
    markets = [("^GSPC", "S&P 500")] + ([("^NSEI", "NIFTY 50")] if state.market in ("IN", "MIXED") or any(h.market == "IN" for h in state.holdings) else [])
    out["markets"] = []
    for sym, label in markets:
        r = cache.returns(sym)
        fit = ols(pr, r) if r is not None else {"beta": None, "reason": "no data"}
        out["markets"].append({"symbol": sym, "label": label, "available": fit["beta"] is not None, "beta": fit["beta"], "r2": fit["r2"], "n": fit["n"], "reason": fit.get("reason"),
                               "meaningful": fit["beta"] is not None and fit["r2"] >= MIN_FACTOR_R2})
    frame, why = cache.get(RATE_SYMBOL)
    if frame is not None:
        dy = frame["close"].diff().dropna()
        fit = ols(pr, dy)
        out["rates"] = {"available": fit["beta"] is not None, "beta_per_pp": fit["beta"], "r2": fit["r2"], "n": fit["n"], "reason": fit.get("reason"), "meaningful": fit["beta"] is not None and fit["r2"] >= MIN_FACTOR_R2,
                        "unit": "portfolio return per +1 percentage-point change in the 10Y yield (daily regression)"}
    else:
        out["rates"] = {"available": False, "reason": why}
    frame, why = cache.get(OIL_SYMBOL)
    if frame is not None:
        px = frame["close"][frame["close"] > 0]
        fit = ols(pr, px.pct_change().dropna())
        out["oil"] = {"available": fit["beta"] is not None, "beta": fit["beta"], "r2": fit["r2"], "n": fit["n"], "reason": fit.get("reason"), "meaningful": fit["beta"] is not None and fit["r2"] >= MIN_FACTOR_R2,
                      "unit": "portfolio return per +100% move in WTI crude (daily regression)"}
    else:
        out["oil"] = {"available": False, "reason": why}
    return out


# ───────────────────────────── analogue aggregation ─────────────────────────────


def _analogue_headline(analogues: list[dict], current_value: float) -> dict:
    usable = [a for a in analogues if a["portfolio"]["return"] is not None and a["portfolio"]["covered_weight"] >= MIN_COVERAGE]
    out: dict = {"current_value": current_value, "range": None, "analogues_used": len(usable), "analogues_total": len(analogues)}
    if not usable:
        out.update(change_pct=None, change_abs=None, scenario_value=None, reason="No analogue period had usable data for at least half of the portfolio.",
                   coverage={"weight_covered": max((a["portfolio"]["covered_weight"] for a in analogues), default=0.0), "weight_by_basis": {}})
        return out
    returns = sorted(a["portfolio"]["return"] for a in usable)
    med = statistics.median(returns)
    primary = usable[0] if len(usable) == 1 else None
    pct = primary["portfolio"]["return"] if primary else med
    cov = (primary or min(usable, key=lambda a: a["portfolio"]["covered_weight"]))["portfolio"]
    out.update(change_pct=pct, change_abs=current_value * pct, scenario_value=current_value * (1 + pct), reason=None if cov["covered_weight"] > 0.999 else
               f"Covers {cov['covered_weight']:.0%} of the portfolio in this period; the rest had no usable estimate and is excluded rather than assumed.",
               coverage={"weight_covered": cov["covered_weight"], "weight_by_basis": cov["weight_by_basis"]})
    if len(usable) > 1 and returns[0] < 0 < returns[-1]:
        out["dispersion_warning"] = (f"The comparable periods disagree: outcomes ranged from {returns[0]:+.1%} to {returns[-1]:+.1%}. The median is shown for reference only - "
                                     "it is not a reliable central estimate, and what mattered in each period was driven by more than this one variable.")
    if len(usable) > 1:
        out["range"] = {"low_pct": returns[0], "high_pct": returns[-1], "low_value": current_value * (1 + returns[0]), "high_value": current_value * (1 + returns[-1]), "n": len(usable),
                        "statistic": f"median across {len(usable)} analogue periods; range shows the best and worst of them"}
    return out


def _holdings_from_analogues(analogues: list[dict], state: PortfolioState) -> list[dict]:
    """Holding table for the representative analogue (single event) or the median across analogues."""
    usable = [a for a in analogues if a["portfolio"]["return"] is not None]
    rows = []
    for h in state.holdings:
        vals = []
        basis = "UNAVAILABLE"
        note = "no usable data in any analogue period"
        for a in usable:
            r = next((x for x in a["holdings"] if x["symbol"] == h.symbol), None)
            if r and r["return"] is not None:
                vals.append(r["return"])
                basis = r["basis"] if basis in ("UNAVAILABLE", r["basis"]) else "MIXED"
                note = r["note"] if len(usable) == 1 else f"median of {len(vals)} analogue period(s) with data"
        rows.append(_row(h, statistics.median(vals) if vals else None, basis, note))
    return rows


# ───────────────────────────── orchestration ─────────────────────────────

SYSTEM = ("You are a portfolio risk analyst. Explain the scenario result in plain language using ONLY the numbers in the FACTS JSON. "
          "Explain the transmission mechanism and how to read the evidence. Never state a figure that is not in the facts, never predict that anything will happen, "
          "never recommend buying or selling. Use phrases such as 'historical evidence suggests', 'under this assumption', 'in the comparable period'. Under 180 words.")


def run_stress(db: Session, portfolio: Portfolio, text: str = "", *, custom_shocks: list[dict] | None = None, spillover: bool | None = None,
               provider: MarketDataProvider | None = None, llm=None, use_llm: bool = True, earnings_source: company_events.EarningsSource | None = None) -> dict:
    provider = provider or get_market_provider()
    state = build_state(db, portfolio, provider)
    holding_dicts = [{"symbol": h.symbol, "name": h.name, "sector": h.sector} for h in state.holdings]
    if custom_shocks:
        shocks = shocks_from_custom(custom_shocks, state)
        parsed = sp.ParsedScenario(raw=text or "Custom assumptions: " + ", ".join(f"{s.label} {s.magnitude:+.0%}" for s in shocks), kind=sp.CUSTOM, shocks=shocks, mechanisms=sp.MECHANISMS["custom"], method="structured")
    else:
        parsed = sp.parse_scenario(text, holding_dicts, llm if use_llm else None)
    result: dict = {"scenario": {"text": parsed.raw, "kind": parsed.kind, "kind_label": sp.KIND_LABELS.get(parsed.kind), "method": parsed.method, "parsed": parsed.as_dict(), "notes": list(parsed.notes)},
                    "labels": LABELS, "disclaimer": DISCLAIMER, "portfolio": {"id": state.portfolio_id, "name": state.name, "currency": state.base_ccy, "as_of": state.as_of}}
    if parsed.kind == sp.UNSUPPORTED:
        result.update(supported=False, reason=parsed.unsupported)
        return result
    result["supported"] = True
    cache = hsm.FrameCache(db, provider, state.base_ccy)
    analogues: list[dict] = []
    evidence: list[str] = []
    assumed: list[str] = []
    modelled: list[str] = []
    unavailable: list[str] = []
    sensitivity = None
    company = None
    gaps: list[str] = []

    def add_analogues(events: list[dict]):
        for ev in events:
            analogues.append(hsm.compute_analogue(cache, state, ev))

    kind = parsed.kind
    shocks = parsed.shocks
    # Explicit custom assumptions are applied DIRECTLY by default; co-movement spill-over is an opt-in (spillover=True).
    use_spill = bool(spillover)

    if kind == sp.HISTORICAL_EVENT or (kind == sp.MACRO and parsed.event_keys and not parsed.shocks):
        keys = parsed.event_keys
        events = hsm.generic_crash_events() if "generic_crash" in keys else hsm.catalogue_events(keys)
        if kind == sp.MACRO and parsed.region == "IN":
            events = [e for e in events if e["key"] in ("covid", "gfc_2008")]
            result["scenario"]["notes"].append("India scenario: NIFTY 50 history in the data begins in September 2007, so only the 2008 crisis and COVID are measurable.")
        add_analogues(events)
        headline = _analogue_headline(analogues, state.current_value)
        rows = _holdings_from_analogues(analogues, state)
        basis = "HISTORICAL_ANALOGUE"
    elif kind == sp.MARKET_SHOCK:
        s = shocks[0]
        rows = modelled_impact(cache, state, shocks, True)
        headline = aggregate(rows, state.current_value)
        ref = s.target if s.target_type == "index" else SECTOR_ETF.get(s.target)
        wins, why = hsm.index_shock_windows(cache, ref, s.magnitude, s.label) if ref else ([], "no reference series")
        if why:
            gaps.append(f"Historical analogues unavailable: {why}")
        add_analogues(wins)
        if not wins and not why:
            gaps.append(f"No historical period with a move comparable to {s.magnitude:+.0%} in {s.label} was found in the available history.")
        basis = "MODELLED"
        if s.target_type == "sector":
            members = [h.symbol for h in state.holdings if h.sector == s.target]
            others = [h.symbol for h in state.holdings if h.sector != s.target]
            result["scenario"]["notes"].append(f"Sector classification comes from the data provider. In this portfolio {', '.join(members) or 'no holding'} is classified {s.target}; {', '.join(others) or 'none'} {'are' if len(others) != 1 else 'is'} not and is affected only through historical co-movement.")
    elif kind == sp.MACRO:
        m = parsed.macro or {}
        var = m.get("variable")
        magnitude = m.get("magnitude")
        sensitivity = factor_exposures(cache, state)
        wins: list[dict] = []
        why = None
        if var == "rates" and magnitude is not None:
            wins, why = hsm.rate_windows(cache, magnitude, "up" if magnitude >= 0 else "down")
        elif var == "oil" and magnitude is not None:
            wins, why = hsm.oil_windows(cache, magnitude, "up" if magnitude >= 0 else "down")
        elif var == "inflation":
            wins = hsm.catalogue_events(["rate_shock_2022"])
            result["scenario"]["notes"].append("No inflation series is available, so the 2022 inflation-and-rate shock is shown as the comparable period.")
        elif magnitude is None and var in ("rates", "oil"):
            direction_wins = hsm.rate_windows(cache, 1.0, "up") if var == "rates" else hsm.oil_windows(cache, 0.3, "up")
            wins, why = direction_wins
        if why:
            gaps.append(f"Historical analogues unavailable: {why}")
        add_analogues(wins)
        rows = _holdings_from_analogues(analogues, state)
        headline = _analogue_headline(analogues, state.current_value)
        basis = "HISTORICAL_ANALOGUE"
        if not analogues:
            gaps.append("No comparable historical period was found for this macro move.")
        fac = sensitivity["rates"] if var == "rates" else sensitivity["oil"] if var == "oil" else None
        if fac and fac.get("available") and magnitude is not None:
            per = fac.get("beta_per_pp") if var == "rates" else fac.get("beta")
            est = per * magnitude
            fac["scenario_estimate_pct"] = est
            fac["scenario_estimate_value"] = state.current_value * est
            fac["reliability"] = ("not statistically meaningful (R² below %.2f) - do not rely on it" % MIN_FACTOR_R2) if not fac["meaningful"] else (
                "linear extrapolation of a daily relationship to a large move - low reliability" if (var == "oil" and abs(magnitude) > 0.3) or (var == "rates" and abs(magnitude) > 1.0) else "modelled, with the R² shown")
            modelled.append(f"Portfolio sensitivity to {'the 10Y yield' if var == 'rates' else 'crude oil'}: beta {per:.3f}, R² {fac['r2']:.3f} over {fac['n']} days -> {est:+.1%} under the stated move ({fac['reliability']}).")
        if headline["change_pct"] is None and fac and fac.get("available") and fac.get("meaningful"):
            headline = {"current_value": state.current_value, "change_pct": fac["scenario_estimate_pct"], "change_abs": fac["scenario_estimate_value"], "scenario_value": state.current_value * (1 + fac["scenario_estimate_pct"]),
                        "range": None, "reason": "No analogue period had usable data; the figure is the modelled factor sensitivity.", "coverage": {"weight_covered": 1.0, "weight_by_basis": {"MODELLED": 1.0}}}
            basis = "MODELLED"
    elif kind == sp.CUSTOM:
        rows = modelled_impact(cache, state, shocks, use_spill)
        headline = aggregate(rows, state.current_value)
        basis = "ASSUMED"
        for s in shocks:
            if s.target_type == "holding" and s.target not in {h.symbol for h in state.holdings}:
                result["scenario"]["notes"].append(f"{s.target} is not held in this portfolio, so it has no direct effect{'; other holdings are affected only through historical co-movement' if use_spill else ''}.")
        assumed.append("Explicit shocks are applied as stated: " + "; ".join(f"{s.label} {s.magnitude:+.1%}" for s in shocks) + ".")
    elif kind == sp.COMPANY:
        c = parsed.company or {}
        symbol = c["symbol"]
        _sec, frame, reason = (None, None, None)
        from app.portfolio.factor_data import try_asset
        _sec, frame, reason = try_asset(db, symbol, hsm.HISTORY_START, provider, None)
        mkt_frame, _ = cache.get(hsm.REFERENCE_INDEX)
        source = earnings_source or company_events.get_earnings_source()
        company = company_events.study(symbol, frame, mkt_frame, source, c.get("direction", "unspecified")) if frame is not None else {"symbol": symbol, "available": False, "reason": f"Price history unavailable: {reason}", "events": [], "distribution": {"n": 0}}
        company["scenario"] = c
        held = next((h for h in state.holdings if h.symbol == symbol), None)
        rows = [_row(h, None, "UNAVAILABLE", "") for h in state.holdings]
        basis = "MODELLED"
        headline: dict = {"current_value": state.current_value, "range": None, "change_pct": None, "change_abs": None, "scenario_value": None,
                          "coverage": {"weight_covered": 0.0, "weight_by_basis": {}}, "reason": None}
        dist = (company.get("conditioning", {}).get("distribution") if company.get("conditioning", {}).get("available") else company.get("distribution")) or {"n": 0}
        if not held:
            headline.update(reason=f"{symbol} is not held in this portfolio, so a {symbol} earnings event has no direct effect on its value. (Other holdings would only be affected through co-movement, which is not estimated for company events.)",
                            change_pct=0.0, change_abs=0.0, scenario_value=state.current_value)
            for r in rows:
                r.update(impact_pct=0.0, impact_value=0.0, basis="ASSUMED", note="not the company in the scenario")
        elif dist.get("n", 0) >= company_events.MIN_DISTRIBUTION_N:
            for r in rows:
                if r["symbol"] == symbol:
                    r.update(impact_pct=dist["median"], impact_value=held.value * dist["median"], basis="HISTORICAL_ANALOGUE",
                             note=f"median of {dist['n']} historical earnings reactions (unconditional on surprise size)" if not company["conditioning"]["available"] else f"median of {dist['n']} reactions conditioned on {c['direction']}")
                else:
                    r.update(impact_pct=0.0, impact_value=0.0, basis="ASSUMED", note="other holdings are assumed unaffected by a single company's earnings reaction")
            w = held.weight
            headline.update(change_pct=w * dist["median"], change_abs=state.current_value * w * dist["median"], scenario_value=state.current_value * (1 + w * dist["median"]),
                            range={"low_pct": w * dist["p25"], "high_pct": w * dist["p75"], "low_value": state.current_value * (1 + w * dist["p25"]), "high_value": state.current_value * (1 + w * dist["p75"]), "n": dist["n"],
                                   "statistic": f"interquartile range (25th-75th percentile) of {dist['n']} historical {symbol} earnings reactions"},
                            coverage={"weight_covered": 1.0, "weight_by_basis": {"HISTORICAL_ANALOGUE": w, "ASSUMED": 1 - w}}, reason=None)
        else:
            headline.update(reason=company.get("reason") or f"Only {dist.get('n', 0)} historical earnings reactions are available - not enough for a defensible estimate. No impact is shown rather than guessing.")
        if company.get("available"):
            cond = company["conditioning"]
            if not cond["available"]:
                unavailable.append(cond["reason"])
            assumed.append(f"The scenario ({c.get('metric')} {c.get('direction')}{'' if c.get('magnitude_pct') is None else f' by {c['magnitude_pct']:.0%}'}) is used only to choose which historical reactions are relevant; the size of a future surprise versus expectations is unknown.")
    else:  # pragma: no cover - defensive
        result.update(supported=False, reason="Unsupported scenario class.")
        return result

    # ---------- evidence / uncertainty ----------
    for a in analogues:
        idx = next((i for i in a["indices"] if i["symbol"] == hsm.REFERENCE_INDEX), None)
        if idx and idx["return"] is not None:
            evidence.append(f"{a['name']} ({a['start']} to {a['end']}): the S&P 500 moved {idx['return']:+.1%} (observed)" + (f"; this portfolio's holdings would have moved {a['portfolio']['return']:+.1%} (current weights, {a['portfolio']['covered_weight']:.0%} of the portfolio covered)." if a["portfolio"]["return"] is not None else "; the portfolio could not be measured."))
        if not a["anchor_check"]["ok"] and a["anchor_check"]["message"]:
            gaps.append(f"{a['name']}: {a['anchor_check']['message']}")
        for fx in a.get("fx_notes", []):
            if fx not in gaps:
                gaps.append(fx)
    if company and company.get("available"):
        d = company["distribution"]
        evidence.append(f"{company['symbol']} reacted between {d['worst']:+.1%} and {d['best']:+.1%} across {d['n']} earnings announcements since {company['first_event']} (median {d['median']:+.1%}, {d['positive_share']:.0%} positive)." if d["n"] else "")
    for r in rows:
        if r["basis"] == "UNAVAILABLE" and r["note"]:
            unavailable.append(f"{r['symbol']}: {r['note']}")
        elif r["basis"] in ("MODELLED", "PROXY") and r["note"] not in modelled:
            modelled.append(f"{r['symbol']}: {r['note']}")
        elif r["basis"] == "ASSUMED" and "not named" not in r["note"] and "other holdings" not in r["note"] and "not the company" not in r["note"]:
            assumed.append(f"{r['symbol']}: {r['note']}")
    for a in analogues:
        for r in a["holdings"]:
            if r["basis"] in ("PROXY", "MODELLED") and r["note"]:
                text_ = f"{r['symbol']} in {a['name']}: {r['note']}"
                if text_ not in modelled:
                    modelled.append(text_)
            if r["basis"] == "UNAVAILABLE" and r["note"]:
                text_ = f"{r['symbol']} in {a['name']}: {r['note']}"
                if text_ not in unavailable:
                    unavailable.append(text_)
    evidence = [e for e in evidence if e]
    uncertainty = {
        "observed": ["Prices, index returns and sector-ETF returns over the analogue windows are actual market data."] if analogues or company else [],
        "calculated": ["Portfolio figures are weight x holding return arithmetic on current weights applied to the historical window; scenario values apply that percentage to today's value."],
        "assumed": list(dict.fromkeys(assumed)),
        "modelled": list(dict.fromkeys(modelled)),
        "unavailable": list(dict.fromkeys(unavailable + gaps)),
        "statements": ["Historical analogue is not a forecast: a similar event would not necessarily produce a similar outcome.",
                       "Holdings, correlations and valuations today differ from those in any past period.",
                       "Results use today's portfolio weights as if held at the start of each window; dividends are included for observed returns."],
    }
    if kind == sp.MARKET_SHOCK:
        uncertainty["statements"].append("The modelled figure assumes each holding's historical beta persists; betas rise in sell-offs, so true drawdowns can be larger.")

    result.update({
        "headline": {"basis": basis, "basis_label": LABELS.get(basis, basis), "statement": hsm.HISTORICAL_LABEL if basis == "HISTORICAL_ANALOGUE" else
                     "Modelled scenario — not a forecast." if basis == "MODELLED" else "Under your stated assumptions — not a forecast."},
        "portfolio_impact": {**headline, "currency": state.base_ccy, "basis": basis},
        "holding_impacts": _holding_table(rows), "analogues": analogues, "company_events": company, "sensitivity": sensitivity,
        "why": {"mechanisms": parsed.mechanisms, "mechanisms_label": "Qualitative transmission channels (not quantified)"},
        "evidence": evidence, "uncertainty": uncertainty, "data_gaps": gaps,
    })
    if use_llm and llm is not None:
        facts = {"scenario": result["scenario"]["text"], "class": parsed.kind_label if hasattr(parsed, "kind_label") else parsed.kind, "basis": basis, "portfolio_impact": result["portfolio_impact"],
                 "holding_impacts": [{k: h[k] for k in ("symbol", "weight", "impact_pct", "basis")} for h in result["holding_impacts"]],
                 "evidence": evidence, "mechanisms": parsed.mechanisms, "unavailable": uncertainty["unavailable"][:5]}
        result["why"]["ai"] = explain_with_llm(llm, SYSTEM, facts, f"Explain this scenario for the portfolio: {result['scenario']['text']}")
    else:
        result["why"]["ai"] = {"state": "NOT_REQUESTED", "text": None, "note": None}
    return result
