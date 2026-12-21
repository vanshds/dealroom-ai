"""Algorithm Lab: explicit strategy specification, rule parser (natural language -> explicit rules) and validation.

A strategy is NEVER a black box: it is a spec made of visible rules. The natural-language parser only converts what the
user wrote and lists every default it had to fill in (as `defaults`), so nothing is silently added."""

from __future__ import annotations

import copy
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

FACTORS: dict[str, dict] = {
    # price / technical (computed from closed daily prices; trailing windows only)
    "price": {"label": "Price", "group": "Technical", "params": {}},
    "sma": {"label": "Simple moving average", "group": "Technical", "params": {"window": 50}},
    "ema": {"label": "Exponential moving average", "group": "Technical", "params": {"window": 50}},
    "rsi": {"label": "RSI", "group": "Technical", "params": {"window": 14}},
    "macd": {"label": "MACD line", "group": "Technical", "params": {"fast": 12, "slow": 26}},
    "macd_signal": {"label": "MACD signal", "group": "Technical", "params": {"fast": 12, "slow": 26, "signal": 9}},
    "macd_hist": {"label": "MACD histogram", "group": "Technical", "params": {"fast": 12, "slow": 26, "signal": 9}},
    "bb_upper": {"label": "Bollinger upper band", "group": "Technical", "params": {"window": 20, "k": 2}},
    "bb_lower": {"label": "Bollinger lower band", "group": "Technical", "params": {"window": 20, "k": 2}},
    "bb_pct": {"label": "Bollinger %B", "group": "Technical", "params": {"window": 20, "k": 2}},
    "atr": {"label": "ATR (close-to-close approximation)", "group": "Technical", "params": {"window": 14}},
    # price-derived factors
    "momentum": {"label": "Momentum (return over window, optional skip)", "group": "Momentum", "params": {"window": 252, "skip": 0}},
    "volatility": {"label": "Volatility (annualised)", "group": "Volatility", "params": {"window": 252}},
    "beta": {"label": "Beta to benchmark", "group": "Beta", "params": {"window": 252}},
    # fundamentals (point-in-time: only filings available on the decision date)
    "pe": {"label": "P/E", "group": "Value", "params": {}}, "fcf_yield": {"label": "FCF yield", "group": "Value", "params": {}},
    "roe": {"label": "ROE", "group": "Quality", "params": {}}, "roic": {"label": "ROIC", "group": "Quality", "params": {}},
    "debt_to_equity": {"label": "Debt / equity", "group": "Leverage", "params": {}}, "earnings_growth": {"label": "Earnings growth (YoY)", "group": "Growth", "params": {}},
    "revenue_growth": {"label": "Revenue growth (YoY)", "group": "Growth", "params": {}}, "dividend_yield": {"label": "Dividend yield (trailing 12m)", "group": "Dividend", "params": {}},
    "market_cap": {"label": "Market capitalisation", "group": "Size", "params": {}},
}
FUNDAMENTAL_FACTORS = {"pe", "fcf_yield", "roe", "roic", "debt_to_equity", "earnings_growth", "revenue_growth", "dividend_yield", "market_cap"}
OPERATORS = (">", "<", ">=", "<=", "crossover", "crossunder")
WEIGHTINGS = ("equal", "market_cap", "inverse_vol", "risk_parity", "score")
FREQUENCIES = ("daily", "weekly", "monthly", "quarterly", "custom")
UNIVERSES = ("sp500", "nasdaq100", "nifty50", "nifty500", "custom")


class StrategyError(ValueError):
    pass


class Operand(BaseModel):
    factor: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)  # values may be {"$param": "name"} to reference spec.parameters
    value: float | None = None                              # a constant instead of a factor

    @field_validator("factor")
    @classmethod
    def _known(cls, v):
        if v is not None and v not in FACTORS:
            raise ValueError(f"unknown factor '{v}'")
        return v


class Rule(BaseModel):
    left: Operand
    op: Literal[">", "<", ">=", "<=", "crossover", "crossunder"]
    right: Operand


class Rank(BaseModel):
    factor: str
    params: dict[str, Any] = Field(default_factory=dict)
    direction: Literal["desc", "asc"] = "desc"

    @field_validator("factor")
    @classmethod
    def _known(cls, v):
        if v not in FACTORS:
            raise ValueError(f"unknown factor '{v}'")
        return v


class Costs(BaseModel):
    commission_bps: float = Field(default=5.0, ge=0, le=500)
    spread_bps: float = Field(default=5.0, ge=0, le=500)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)
    exchange_fee_bps: float = Field(default=0.0, ge=0, le=500)
    tax_bps: float = Field(default=0.0, ge=0, le=2000)  # charged on the value of sales (e.g. transaction taxes)

    def per_side_bps(self) -> float:
        return self.commission_bps + self.spread_bps / 2.0 + self.slippage_bps + self.exchange_fee_bps


class Universe(BaseModel):
    kind: Literal["sp500", "nasdaq100", "nifty50", "nifty500", "custom"] = "custom"
    symbols: list[str] = Field(default_factory=list)
    limit: int | None = Field(default=None, ge=2, le=600)  # optional cap on the number of constituents loaded (speed)
    membership: dict[str, list[list[str | None]]] | None = None  # point-in-time membership: symbol -> [[from, to|null], ...]


class StrategySpec(BaseModel):
    name: str = "Strategy"
    thesis: str = ""
    universe: Universe
    filters: list[Rule] = Field(default_factory=list)
    filter_logic: Literal["AND", "OR"] = "AND"
    rank: Rank | None = None
    top_n: int | None = Field(default=None, ge=1, le=500)
    weighting: Literal["equal", "market_cap", "inverse_vol", "risk_parity", "score"] = "equal"
    rebalance: Literal["daily", "weekly", "monthly", "quarterly", "custom"] = "monthly"
    custom_days: int | None = Field(default=None, ge=1, le=260)
    costs: Costs = Field(default_factory=Costs)
    benchmark: str | None = None
    parameters: dict[str, float] = Field(default_factory=dict)
    param_grid: dict[str, list[float]] = Field(default_factory=dict)  # for walk-forward / robustness only

    def validate_rules(self) -> None:
        if not self.filters and self.rank is None:
            raise StrategyError("A strategy needs at least one filter rule or a ranking factor.")
        if self.rebalance == "custom" and not self.custom_days:
            raise StrategyError("A custom rebalance needs custom_days.")
        if self.weighting == "score" and self.rank is None:
            raise StrategyError("Score weighting needs a ranking factor.")
        if self.rank is None and self.top_n is not None and not self.filters:
            raise StrategyError("top_n needs a ranking factor.")
        if self.universe.kind == "custom" and len(self.universe.symbols) < 2:
            raise StrategyError("A custom universe needs at least two symbols.")
        for name in self.param_grid:
            if name not in self.parameters:
                raise StrategyError(f"param_grid names '{name}' which is not in parameters.")
        for r in self.filters:
            for side in (r.left, r.right):
                if side.factor is None and side.value is None:
                    raise StrategyError("Every rule operand needs a factor or a constant value.")
            if r.op in ("crossover", "crossunder") and (r.left.factor is None or r.right.factor is None and r.right.value is None):
                raise StrategyError("A crossover compares a factor with a factor or constant.")

    def uses_fundamentals(self) -> bool:
        used = {o.factor for r in self.filters for o in (r.left, r.right) if o.factor}
        if self.rank:
            used.add(self.rank.factor)
        return bool(used & FUNDAMENTAL_FACTORS) or self.weighting == "market_cap"


def resolve_params(spec: StrategySpec, overrides: dict[str, float] | None = None) -> StrategySpec:
    """Replace {"$param": name} references with values from spec.parameters (optionally overridden). Returns a new spec."""
    values = {**spec.parameters, **(overrides or {})}
    out = copy.deepcopy(spec)

    def fix(params: dict) -> dict:
        res = {}
        for k, v in params.items():
            if isinstance(v, dict) and "$param" in v:
                if v["$param"] not in values:
                    raise StrategyError(f"Parameter '{v['$param']}' is referenced but not defined.")
                res[k] = values[v["$param"]]
            else:
                res[k] = v
        return res

    for r in out.filters:
        r.left.params, r.right.params = fix(r.left.params), fix(r.right.params)
    if out.rank:
        out.rank.params = fix(out.rank.params)
    out.parameters = values
    return out


def describe(spec: StrategySpec) -> list[dict]:
    """Every rule in words - shown to the user so nothing is hidden."""
    rows = []

    def op_text(o: Operand) -> str:
        if o.factor is None:
            return f"{o.value:g}"
        merged = {**FACTORS[o.factor]["params"], **{k: (f"${v['$param']}" if isinstance(v, dict) else v) for k, v in o.params.items()}}
        args = ", ".join(f"{k}={v}" for k, v in merged.items())
        return f"{FACTORS[o.factor]['label']}" + (f" ({args})" if args else "")

    u = spec.universe
    rows.append({"rule": "Universe", "text": (f"{u.kind.upper()} ({'current constituents' if u.kind != 'custom' else f'{len(u.symbols)} symbols you supplied'}" + (f", first {u.limit}" if u.limit else "") + ")")})
    for r in spec.filters:
        rows.append({"rule": "Filter", "text": f"{op_text(r.left)} {r.op} {op_text(r.right)}"})
    if len(spec.filters) > 1:
        rows.append({"rule": "Filter logic", "text": spec.filter_logic})
    if spec.rank:
        rows.append({"rule": "Ranking", "text": f"{op_text(Operand(factor=spec.rank.factor, params=spec.rank.params))}, {'highest' if spec.rank.direction == 'desc' else 'lowest'} first"})
    rows.append({"rule": "Selection", "text": f"top {spec.top_n}" if spec.top_n else "all securities passing the filters"})
    rows.append({"rule": "Weighting", "text": spec.weighting.replace("_", " ")})
    rows.append({"rule": "Rebalance", "text": spec.rebalance if spec.rebalance != "custom" else f"every {spec.custom_days} trading days"})
    c = spec.costs
    rows.append({"rule": "Transaction costs", "text": f"commission {c.commission_bps:g} bps, spread {c.spread_bps:g} bps, slippage {c.slippage_bps:g} bps, exchange fees {c.exchange_fee_bps:g} bps, tax on sales {c.tax_bps:g} bps"})
    rows.append({"rule": "Execution", "text": "Signals use the close of the decision day; trades execute at the NEXT trading day's close (no same-bar execution)."})
    if spec.benchmark:
        rows.append({"rule": "Benchmark", "text": spec.benchmark})
    return rows


# ───────────────────────────── natural language -> explicit rules ─────────────────────────────

UNIVERSE_PATTERNS = [("nifty500", r"nifty\s*500"), ("nifty50", r"nifty\s*50\b|indian large[- ]?cap|india large[- ]?cap"), ("nasdaq100", r"nasdaq[- ]?100|nasdaq 100"), ("sp500", r"s&p\s*500|sp500|s&p")]
BENCH_FOR = {"sp500": "^GSPC", "nasdaq100": "^IXIC", "nifty50": "^NSEI", "nifty500": "^NSEI", "custom": None}


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_strategy_text(text: str) -> dict:
    """Rule-based conversion. Returns {spec, rules, defaults, source_map, unsupported}. Every field not stated in the text is listed in `defaults`."""
    low = text.lower()
    defaults: list[dict] = []
    stated: list[dict] = []
    unsupported: list[str] = []
    filters: list[dict] = []
    rank = None
    top_n = None
    weighting = "equal"
    freq = "monthly"

    universe_kind = None
    for kind, pat in UNIVERSE_PATTERNS:
        if re.search(pat, low):
            universe_kind = kind
            if kind == "nifty50" and re.search(r"large[- ]?cap", low):
                defaults.append({"field": "universe", "value": "NIFTY 50", "reason": "'Indian large-cap' was interpreted as the NIFTY 50 constituents; say NIFTY 500 for a broader set."})
            else:
                stated.append({"field": "universe", "value": kind.upper(), "from": text})
            break
    if universe_kind is None:
        universe_kind = "custom"
        defaults.append({"field": "universe", "value": "custom", "reason": "No index universe was named; supply the symbols yourself."})

    m = re.search(r"top\s+(\d+)|(\d+)\s+(?:strongest|best|highest|lowest|weakest|stocks|names|companies)", low)
    if m:
        top_n = int(m.group(1) or m.group(2))
        stated.append({"field": "selection", "value": f"top {top_n}", "from": m.group(0)})

    mm = re.search(r"(\d+)[- ]?(?:month|m)\b[^.]*?momentum|momentum[^.]*?(\d+)[- ]?(?:month|m)\b", low)
    if "momentum" in low:
        months = int(mm.group(1) or mm.group(2)) if mm and (mm.group(1) or mm.group(2)) else None
        if months is None:
            months = 12
            defaults.append({"field": "momentum window", "value": "12 months", "reason": "No momentum horizon was stated; 12 months (252 trading days) is used."})
        else:
            stated.append({"field": "momentum window", "value": f"{months} months", "from": mm.group(0)})
        rank = {"factor": "momentum", "params": {"window": int(round(months * 21)), "skip": 0}, "direction": "desc"}
    elif re.search(r"low[- ]?vol", low):
        rank = {"factor": "volatility", "params": {"window": 252}, "direction": "asc"}
        stated.append({"field": "ranking", "value": "lowest volatility", "from": "low-volatility"})
        defaults.append({"field": "volatility window", "value": "252 trading days", "reason": "The look-back for volatility was not stated."})
    elif re.search(r"high[- ]?quality|quality", low) and not re.search(r"roe|roic", low):
        rank = {"factor": "roe", "params": {}, "direction": "desc"}
        defaults.append({"field": "quality measure", "value": "ROE", "reason": "'Quality' was measured by return on equity; ROIC is available as an alternative."})

    for fac, names in (("pe", r"p/?e(?: ratio)?"), ("roe", r"roe|return on equity"), ("roic", r"roic"), ("fcf_yield", r"fcf yield|free cash flow yield"), ("debt_to_equity", r"debt[- /]?to[- /]?equity|leverage"),
                       ("dividend_yield", r"dividend yield"), ("earnings_growth", r"earnings growth"), ("revenue_growth", r"revenue growth")):
        for mt in re.finditer(rf"(?:{names})\s*(?:is|are)?\s*(below|under|less than|<|above|over|greater than|more than|>|at least|at most)\s*(\d+(?:\.\d+)?)\s*(%|x)?", low):
            op = {"below": "<", "under": "<", "less than": "<", "<": "<", "above": ">", "over": ">", "greater than": ">", "more than": ">", ">": ">", "at least": ">=", "at most": "<="}[mt.group(1)]
            val = _num(mt.group(2))
            if fac in ("roe", "roic", "fcf_yield", "dividend_yield", "earnings_growth", "revenue_growth") and (mt.group(3) == "%" or val > 1):
                val = val / 100.0
            filters.append({"left": {"factor": fac}, "op": op, "right": {"value": val}})
            stated.append({"field": f"filter {fac}", "value": f"{fac} {op} {val:g}", "from": mt.group(0)})

    windows = re.findall(r"(\d+)[- ]?(?:day|d)?\s*(?:sma|simple moving average|moving average)", low)
    if len(windows) < 2:
        m2 = re.search(r"(?:sma|moving average)s?[^.]*?(\d+)[^.]*?(?:and|/|vs|versus)[^.]*?(\d+)", low)
        windows = [m2.group(1), m2.group(2)] if m2 else windows
    m = re.search(r"cross|golden", low)
    if len(windows) >= 2 and m:
        fast, slow = sorted((int(windows[0]), int(windows[1])))
        filters.append({"left": {"factor": "sma", "params": {"window": {"$param": "fast"}}}, "op": "crossover", "right": {"factor": "sma", "params": {"window": {"$param": "slow"}}}})
        stated.append({"field": "filter", "value": f"SMA({fast}) crosses above SMA({slow})", "from": text})
    else:
        fast = slow = None

    for w, pat in (("inverse_vol", r"inverse[- ]vol|inverse volatility"), ("risk_parity", r"risk[- ]parity"), ("market_cap", r"market[- ]cap(?:italisation|italization)?[- ]weight|cap[- ]weighted"), ("equal", r"equal[- ]weight")):
        if re.search(pat, low):
            weighting = w
            stated.append({"field": "weighting", "value": w, "from": re.search(pat, low).group(0)})
            break
    else:
        defaults.append({"field": "weighting", "value": "equal", "reason": "No weighting was stated; equal weight is used."})

    for f_, pat in (("daily", r"daily"), ("weekly", r"weekly"), ("quarterly", r"quarterly"), ("monthly", r"monthly")):
        if re.search(pat, low):
            freq = f_
            stated.append({"field": "rebalance", "value": f_, "from": re.search(pat, low).group(0)})
            break
    else:
        defaults.append({"field": "rebalance", "value": "monthly", "reason": "No rebalance frequency was stated; monthly is used."})

    if not filters and rank is None:
        unsupported.append("No recognisable rule was found. Describe a ranking (e.g. '12-month momentum'), a filter (e.g. 'P/E below 20 and ROE above 15%') or an SMA crossover.")
    if rank and top_n is None and not filters:
        top_n = 10
        defaults.append({"field": "selection", "value": "top 10", "reason": "A ranking was given without a number of holdings; the top 10 is used."})
    defaults.append({"field": "transaction costs", "value": "5 bps commission + 5 bps spread + 5 bps slippage", "reason": "Costs were not stated; these conservative defaults are used. Edit them in the rule list."})
    bench = BENCH_FOR.get(universe_kind)
    if bench:
        defaults.append({"field": "benchmark", "value": bench, "reason": "Benchmark chosen to match the universe."})
    if len(filters) > 1:
        stated.append({"field": "filter logic", "value": "OR" if re.search(r"\bor\b", low) and not re.search(r"\band\b", low) else "AND", "from": "and/or in the text"})

    spec_dict: dict = {"name": text.strip()[:60] or "Strategy", "thesis": text.strip(), "universe": {"kind": universe_kind, "symbols": []}, "filters": filters, "filter_logic": "OR" if re.search(r"\bor\b", low) and not re.search(r"\band\b", low) and len(filters) > 1 else "AND",
                       "rank": rank, "top_n": top_n, "weighting": weighting, "rebalance": freq, "benchmark": bench, "parameters": {}, "param_grid": {}}
    if fast:
        spec_dict["parameters"] = {"fast": float(fast), "slow": float(slow)}
    return {"spec": spec_dict, "stated": stated, "defaults": defaults, "unsupported": unsupported, "method": "rules"}


class _LLMStrategy(BaseModel):
    universe_kind: str = "custom"
    filters: list[dict] = []
    rank_factor: str | None = None
    rank_direction: str = "desc"
    rank_window: int | None = None
    top_n: int | None = None
    weighting: str = "equal"
    rebalance: str = "monthly"


def parse_with_llm(text: str, llm) -> dict | None:
    """Optional fallback for wording the rules did not understand. Output is validated against the same schema; it can only choose among known factors/options."""
    try:
        out = llm.generate_structured(system=("Convert the investment strategy description into explicit rules. Use ONLY these factors: " + ", ".join(FACTORS) + ". weighting in " + ", ".join(WEIGHTINGS) +
                                              "; rebalance in daily, weekly, monthly, quarterly; universe_kind in " + ", ".join(UNIVERSES) + ". Do not add rules the user did not state. filters is a list of {factor, op, value}."),
                                      messages=[{"role": "user", "content": text}], output_schema=_LLMStrategy, temperature=0.0, max_tokens=800)
    except Exception:  # noqa: BLE001
        return None
    try:
        if out.universe_kind not in UNIVERSES or out.weighting not in WEIGHTINGS or out.rebalance not in FREQUENCIES or (out.rank_factor and out.rank_factor not in FACTORS):
            return None
        filters = []
        for f_ in out.filters:
            if f_.get("factor") not in FACTORS or f_.get("op") not in (">", "<", ">=", "<=") or not isinstance(f_.get("value"), (int, float)):
                return None
            filters.append({"left": {"factor": f_["factor"]}, "op": f_["op"], "right": {"value": float(f_["value"])}})
        rank = {"factor": out.rank_factor, "params": ({"window": out.rank_window} if out.rank_window else {}), "direction": out.rank_direction if out.rank_direction in ("asc", "desc") else "desc"} if out.rank_factor else None
        if not filters and rank is None:
            return None
        spec = {"name": text.strip()[:60], "thesis": text.strip(), "universe": {"kind": out.universe_kind, "symbols": []}, "filters": filters, "rank": rank, "top_n": out.top_n, "weighting": out.weighting, "rebalance": out.rebalance,
                "benchmark": BENCH_FOR.get(out.universe_kind), "parameters": {}, "param_grid": {}}
        return {"spec": spec, "stated": [{"field": "all rules", "value": "interpreted by the AI classifier", "from": text}], "defaults": [{"field": "transaction costs", "value": "5/5/5 bps", "reason": "Costs were not stated."}], "unsupported": [], "method": "llm"}
    except Exception:  # noqa: BLE001
        return None
