"""Scenario parser: natural language -> structured scenario variables.

Rules come first (deterministic, testable). An optional LLM is consulted only when no rule matches, and its output is
validated against the same schema. The parser never produces market impacts - only *what is being asked*: the scenario
class, the shocked variables and their user-stated magnitudes, and qualitative transmission mechanisms (clearly labelled
as qualitative, never quantified here)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from pydantic import BaseModel, Field

from app.portfolio.factor_data import INDEX_ALIASES, INDEX_LABEL, SECTOR_SYNONYMS

HISTORICAL_EVENT = "historical_event"
MARKET_SHOCK = "market_shock"
MACRO = "macro"
COMPANY = "company"
CUSTOM = "custom"
UNSUPPORTED = "unsupported"

KIND_LABELS = {HISTORICAL_EVENT: "Historical event", MARKET_SHOCK: "Market shock", MACRO: "Macro scenario", COMPANY: "Company-specific scenario",
               CUSTOM: "Custom user shock", UNSUPPORTED: "Unsupported"}

EVENT_PATTERNS = {
    "covid": r"covid|pandemic|coronavirus|lockdown",
    "gfc_2008": r"\b2008\b|financial crisis|lehman|subprime|great recession|credit crunch|banking crisis",
    "dotcom": r"dot[- ]?com|tech bubble|internet bubble|\b2000 crash",
    "rate_shock_2022": r"\b2022\b|rate shock|rate hike cycle|fed tightening|inflation shock",
    "selloff_2018": r"\b2018\b|christmas eve|q4 2018",
    "euro_2011": r"\b2011\b|euro(?:zone)? (?:debt )?crisis|us (?:credit )?downgrade|debt ceiling",
    "china_2015": r"\b2015\b|china (?:deval|crash|slowdown)|yuan devaluation",
}
GENERIC_CRASH = r"market crash|stock market crash|bear market|market meltdown|sell-?off|crash\b|black swan|financial panic"
RECESSION = r"recession|economic downturn|gdp contraction|hard landing"
MACRO_PATTERNS = {
    "rates": r"interest rates?|\brates?\b|fed funds|\byields?\b|treasur(?:y|ies)|fed (?:hikes?|raises?|cuts?)|10[- ]?year|rate (?:hike|cut)s?",
    "oil": r"\boil\b|crude|\bbrent\b|\bwti\b",
    "inflation": r"inflation|\bcpi\b|stagflation|price pressures",
    "recession": RECESSION,
    "ev_policy": r"(?:\bgov(?:ernment)?\b|\bstate\b|\bpolicy\b|\bsubsid(?:y|ies)\b|\bscheme\b|\bincentiv(?:e|es)\b).*?(?:\bev\b|\bevs?\b|electric[- ]?vehicle(?:s)?|battery[- ]?electric\b)|(?:\bev\b|\bevs?\b|electric[- ]?vehicle(?:s)?|battery[- ]?electric\b).*?(?:\bgov(?:ernment)?\b|\bstate\b|\bpolicy\b|\bsubsid(?:y|ies)\b|\bscheme\b|\bincentiv(?:e|es)\b)",
}
EARNINGS_WORDS = r"revenue|earnings|\beps\b|margins?|profit|guidance|\bsales\b|quarter|beats?\b|misses?\b|record|all[- ]time high|highest[- ]ever|expectations"
DOWN_WORDS = r"fall|falls|fell|drop|drops|dropped|decline|declines|declined|crash|crashes|plunge|plunges|tumble|tumbles|lose|loses|sink|sinks|slump|slumps|slide|slides|down|decrease|decreases|shrink|shrinks|miss|misses|missed|cut|cuts|dive|dives|collapse|collapses|lower|worse"
UP_WORDS = r"rise|rises|rose|rally|rallies|surge|surges|jump|jumps|gain|gains|up|increase|increases|climb|climbs|soar|soars|beat|beats|exceed|exceeds|raise|raises|hike|hikes|higher|improve|improves|grow|grows|spike|spikes|expand|expands|record|records"

ALIASES = {
    "apple": "AAPL", "microsoft": "MSFT", "google": "GOOGL", "alphabet": "GOOGL", "amazon": "AMZN", "meta": "META", "facebook": "META", "nvidia": "NVDA",
    "tesla": "TSLA", "netflix": "NFLX", "intel": "INTC", "amd": "AMD", "oracle": "ORCL", "salesforce": "CRM", "adobe": "ADBE", "broadcom": "AVGO",
    "jpmorgan": "JPM", "jp morgan": "JPM", "goldman sachs": "GS", "bank of america": "BAC", "visa": "V", "mastercard": "MA", "berkshire": "BRK-B",
    "exxon": "XOM", "chevron": "CVX", "walmart": "WMT", "costco": "COST", "coca-cola": "KO", "coca cola": "KO", "pepsi": "PEP", "pfizer": "PFE",
    "johnson & johnson": "JNJ", "abbott": "ABT", "eli lilly": "LLY", "lilly": "LLY", "unitedhealth": "UNH", "disney": "DIS", "boeing": "BA", "nike": "NKE",
    "reliance": "RELIANCE.NS", "tcs": "TCS.NS", "infosys": "INFY.NS", "hdfc bank": "HDFCBANK.NS", "icici bank": "ICICIBANK.NS", "wipro": "WIPRO.NS",
}
_NAME_NOISE = {"inc", "inc.", "corp", "corp.", "corporation", "limited", "ltd", "ltd.", "company", "co", "co.", "holdings", "plc", "group", "the", "class", "ordinary", "shares", "com,"}

MECHANISMS = {
    "covid": ["Broad equity sell-off as growth and earnings expectations were repriced", "Sharp rise in volatility (risk-off)", "Business disruption concentrated in travel, leisure and cyclical sectors",
              "Rotation toward defensive sectors (healthcare, staples) and some technology", "Short-lived liquidity shock before policy support"],
    "gfc_2008": ["Credit and funding stress transmitted through banks and financials", "Broad de-risking and forced deleveraging", "Earnings downgrades from recession", "Correlations across equities rose toward one"],
    "dotcom": ["Valuation compression in high-multiple technology and internet shares", "Earnings disappointment versus extreme growth expectations", "Sector-specific drawdown with a slower spill-over to the broad market"],
    "rate_shock_2022": ["Rapid policy-rate and yield increases lifted discount rates", "Long-duration growth/technology equities de-rated the most", "Inflation squeezed margins and consumer demand"],
    "selloff_2018": ["Tightening financial conditions and rate-path uncertainty", "Late-cycle growth concerns and trade-policy risk", "Fast drawdown led by technology and cyclicals"],
    "euro_2011": ["Sovereign-debt stress and a US credit downgrade raised risk premia", "Bank and cyclical sectors sold off", "Volatility spike with rotation to defensives"],
    "china_2015": ["Currency devaluation and growth fears hit global cyclical demand", "Commodity and emerging-market linked sectors weakest", "Short, sharp volatility spike"],
    "generic_crash": ["Broad equity sell-off with correlations rising", "Higher volatility and wider risk premia", "Defensive sectors typically fall less than cyclicals"],
    "market_shock": ["A fall in the index or sector reprices every holding in proportion to its historical sensitivity (beta)", "Holdings with high beta and sector overlap are hit hardest", "Diversifying holdings with low beta or low correlation cushion the portfolio"],
    "rates": ["Higher yields raise the discount rate applied to future cash flows (long-duration growth stocks are most exposed)", "Higher funding costs affect leveraged companies", "Financials can benefit from wider margins while rate-sensitive sectors suffer"],
    "oil": ["Energy producers' earnings move directly with the oil price", "Airlines, transport and consumer-facing companies face higher input costs when oil rises", "Inflation and rate expectations can follow large oil moves"],
    "inflation": ["Higher inflation raises expected policy rates and discount rates", "Margins are squeezed where costs cannot be passed on", "Real-asset and pricing-power businesses hold up better"],
    "recession": ["Falling demand cuts revenue and earnings, hitting cyclicals hardest", "Credit conditions tighten", "Defensive sectors historically fall less"],
    "ev_policy": ["Government support or subsidy policy can lift EV demand, charging infrastructure and related supply chains", "The impact is not uniform across automakers, battery suppliers and upstream component makers", "Policy timing, fiscal limits and implementation details matter, so the transmission is qualitative rather than quantified"],
    "company": ["Earnings and revenue surprises reprice the stock at the announcement", "The size of the move depends on how the result compares with expectations, which this analysis does not have for the future quarter", "Other holdings react only to the extent they are correlated with the stock"],
    "custom": ["The shocks you specified are applied directly to the named holdings", "Index or sector shocks flow to other holdings through their historical sensitivity (beta)"],
}


@dataclass
class Shock:
    target_type: str           # holding | sector | index | rates | oil | inflation | recession
    target: str                # symbol / Yahoo sector name / index symbol / macro key
    label: str
    magnitude: float | None    # fraction for price shocks (-0.15 = -15%); percentage points for rates
    unit: str = "pct"          # pct | pp
    direction_assumed: bool = False


@dataclass
class ParsedScenario:
    raw: str
    kind: str = UNSUPPORTED
    event_keys: list[str] = field(default_factory=list)
    shocks: list[Shock] = field(default_factory=list)
    macro: dict | None = None
    company: dict | None = None
    mechanisms: list[str] = field(default_factory=list)
    region: str | None = None
    notes: list[str] = field(default_factory=list)
    method: str = "rules"
    unsupported: str | None = None

    def as_dict(self) -> dict:
        d = asdict(self)
        d["kind_label"] = KIND_LABELS.get(self.kind, self.kind)
        d["mechanisms_note"] = "Qualitative transmission channels - descriptive only; they are not quantified."
        return d


# ───────────────────────────── entity recognition ─────────────────────────────


def _protect(text: str) -> str:
    return re.sub(r"s&p", "s_and_p", text, flags=re.I)


def _restore(text: str) -> str:
    return text.replace("s_and_p", "s&p")


def _holding_names(holdings: list[dict]) -> dict[str, str]:
    """lower-case name fragment -> symbol, from the portfolio's own holdings."""
    out: dict[str, str] = {}
    for h in holdings:
        sym = h["symbol"]
        out[sym.lower()] = sym
        out[sym.split(".")[0].lower()] = sym
        words = [re.sub(r"\.com$", "", w) for w in re.split(r"[\s,]+", (h.get("name") or "").lower()) if w and w not in _NAME_NOISE]
        if words:
            out[words[0]] = sym
            if len(words) > 1:
                out[" ".join(words[:2])] = sym
    return out


@dataclass
class _Mention:
    start: int
    end: int
    target_type: str
    target: str
    label: str


def find_entities(text: str, holdings: list[dict]) -> list[_Mention]:
    low = _protect(text.lower())
    found: list[_Mention] = []
    taken: list[tuple[int, int]] = []

    def add(pattern: str, ttype: str, target: str, label: str):
        for m in re.finditer(r"(?<![\w&.])" + re.escape(pattern) + r"(?![\w])", low):
            if any(not (m.end() <= a or m.start() >= b) for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append(_Mention(m.start(), m.end(), ttype, target, label))

    for name in sorted(INDEX_ALIASES, key=len, reverse=True):
        add(_protect(name), "index", INDEX_ALIASES[name], INDEX_LABEL.get(INDEX_ALIASES[name], name.upper()))
    names = _holding_names(holdings)
    for name in sorted(names, key=len, reverse=True):
        add(name, "holding", names[name], names[name])
    for name in sorted(ALIASES, key=len, reverse=True):
        add(name, "holding", ALIASES[name], ALIASES[name])
    for name in sorted(SECTOR_SYNONYMS, key=len, reverse=True):
        add(name, "sector", SECTOR_SYNONYMS[name], SECTOR_SYNONYMS[name])
    return sorted(found, key=lambda m: m.start)


# ───────────────────────────── magnitudes ─────────────────────────────

_NUM = re.compile(r"(?P<sign>[+\-−–])?\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>%|percent|pp|percentage points?|bps?|basis points?)?", re.I)


def find_magnitude(clause: str) -> tuple[float | None, str, bool]:
    """(value, unit, direction_assumed). value is a fraction for pct, percentage points for pp. None if no magnitude."""
    low = _restore(clause.lower())
    down = re.search(rf"\b({DOWN_WORDS})\b", low)
    up = re.search(rf"\b({UP_WORDS})\b", low)
    if re.search(r"\bdoubles?\b|\bdoubled\b", low):
        return 1.0, "pct", False
    if re.search(r"\btriples?\b|\btripled\b", low):
        return 2.0, "pct", False
    if re.search(r"\bhalves\b|\bhalve\b|\bhalved\b", low):
        return -0.5, "pct", False
    for m in _NUM.finditer(low):
        unit = (m.group("unit") or "").lower()
        if not unit:
            continue  # bare numbers (years, "S&P 500") are not magnitudes
        value = float(m.group("num"))
        u = "pct"
        if unit.startswith("b"):
            value, u = value / 100.0, "pp"      # basis points -> percentage points
        elif unit.startswith("pp") or unit.startswith("percentage"):
            u = "pp"
        elif unit in ("%", "percent"):
            value = value / 100.0
        sign = m.group("sign")
        assumed = False
        if sign in ("-", "−", "–"):
            direction = -1
        elif sign == "+":
            direction = 1
        else:
            # nearest direction verb decides; if both exist take the one closest before the number
            cands = [(m.start() - x.end(), -1) for x in re.finditer(rf"\b({DOWN_WORDS})\b", low) if x.end() <= m.start()]
            cands += [(m.start() - x.end(), 1) for x in re.finditer(rf"\b({UP_WORDS})\b", low) if x.end() <= m.start()]
            if cands:
                direction = min(cands)[1]
            elif down or up:
                direction = -1 if down and not up else 1 if up and not down else -1
            else:
                direction, assumed = -1, True
        if u == "pp":
            return direction * value, "pp", assumed
        return direction * value, "pct", assumed
    return None, "pct", False


# ───────────────────────────── main parse ─────────────────────────────


def _clauses(text: str) -> list[str]:
    safe = _protect(text)
    parts = re.split(r"[;,\n]|\band\b|\bwhile\b|\bbut\b|\bplus\b", safe, flags=re.I)
    return [_restore(p).strip() for p in parts if p and p.strip()]


def _event_keys(low: str) -> list[str]:
    return [k for k, pat in EVENT_PATTERNS.items() if re.search(pat, low)]


def _shock_label(s: Shock) -> str:
    if s.target_type == "rates":
        return f"10Y yield {s.magnitude:+.2f} pp" if s.magnitude is not None else "interest rates"
    return f"{s.label} {s.magnitude:+.0%}" if s.magnitude is not None else s.label


def parse_scenario(text: str, holdings: list[dict] | None = None, llm=None) -> ParsedScenario:
    holdings = holdings or []
    raw = (text or "").strip()
    p = ParsedScenario(raw=raw)
    if len(raw) < 4:
        p.unsupported = "Describe a scenario, for example 'What if technology stocks fall 15%?'."
        return p
    low = _restore(_protect(raw.lower()))
    p.region = "IN" if re.search(r"\bindia|indian|nifty|sensex|rupee\b", low) else None

    entities = find_entities(raw, holdings)
    clauses = _clauses(raw)
    events = _event_keys(low)
    has_earnings = bool(re.search(EARNINGS_WORDS, low))
    companies = [e for e in entities if e.target_type == "holding"]

    # --- company-specific (earnings / revenue / margin words + a company) --------------------------------------------
    if has_earnings and companies and not events:
        company = companies[0]
        metric = ("revenue" if re.search(r"revenue|sales", low) else "margin" if re.search(r"margin", low) else "earnings" if re.search(r"earnings|eps|profit", low) else "results")
        miss = bool(re.search(r"\bmiss|\bfall short|disappoint|below expectations|lower than expected|\bcut\b|\bdecline", low))
        beat = bool(re.search(r"\bbeat|record|all[- ]time high|highest[- ]ever|exceed|above expectations|increase|rise|improve|raise|surge|\bgrow", low))
        mag, unit, _ = find_magnitude(raw)
        p.kind = COMPANY
        p.company = {"symbol": company.target, "metric": metric, "direction": "miss" if miss and not beat else "beat" if beat else "unspecified",
                     "magnitude_pct": abs(mag) if mag is not None and unit == "pct" else None, "horizon": "next quarter" if "next quarter" in low else None}
        p.mechanisms = MECHANISMS["company"]
        return p

    # --- historical event --------------------------------------------------------------------------------------------
    pct_shocks = [find_magnitude(c)[0] is not None for c in clauses]
    macro_hit = {k: bool(re.search(pat, low)) for k, pat in MACRO_PATTERNS.items()}
    if events and not any(pct_shocks):
        p.kind, p.event_keys = HISTORICAL_EVENT, events
        p.mechanisms = [m for k in events for m in MECHANISMS[k]]
        return p

    # --- explicit shocks (market / custom / macro with magnitudes) ---------------------------------------------------
    shocks: list[Shock] = []
    pending: list[_Mention] = []
    for clause in clauses:
        cl_entities = [e for e in find_entities(clause, holdings)]
        mag, unit, assumed = find_magnitude(clause)
        if mag is None:
            pending = cl_entities or pending
            continue
        carried = [e for e in pending if all(e.target != c.target for c in cl_entities)]
        targets = (carried + cl_entities) if cl_entities else pending
        if carried and cl_entities:
            p.notes.append('Entities named together (' + ', '.join(e.label for e in carried + cl_entities) + ') share the stated magnitude.')
        pending = []
        if targets:
            for e in targets:
                shocks.append(Shock(e.target_type, e.target, e.label, mag, "pct", assumed))
        else:
            for key in ("rates", "oil", "inflation"):
                if re.search(MACRO_PATTERNS[key], clause.lower()):
                    if key == "rates" and unit == "pct":  # "rates rise 2%" means 2 percentage points, not 2% of the yield
                        mag, unit = mag * 100.0, "pp"
                    shocks.append(Shock(key, key, {"rates": "10Y Treasury yield", "oil": "Crude oil (WTI)", "inflation": "Inflation"}[key], mag, unit, assumed))
                    break
    if shocks:
        macro_shocks = [s for s in shocks if s.target_type in ("rates", "oil", "inflation")]
        if macro_shocks and len(macro_shocks) == len(shocks):
            p.kind, p.shocks = MACRO, shocks
            p.macro = {"variable": macro_shocks[0].target, "magnitude": macro_shocks[0].magnitude, "unit": macro_shocks[0].unit}
            p.mechanisms = MECHANISMS[macro_shocks[0].target]
        elif len(shocks) == 1 and shocks[0].target_type in ("sector", "index"):
            p.kind, p.shocks = MARKET_SHOCK, shocks
            p.mechanisms = MECHANISMS["market_shock"]
        else:
            p.kind, p.shocks = CUSTOM, shocks
            p.mechanisms = MECHANISMS["custom"]
        for s in shocks:
            if s.direction_assumed:
                p.notes.append(f"No direction (rise/fall) was given for {s.label}; a decline was assumed.")
        return p

    # --- macro / generic scenarios without a magnitude --------------------------------------------------------------
    if macro_hit["recession"]:
        p.kind, p.macro = MACRO, {"variable": "recession", "magnitude": None, "unit": "pct"}
        p.event_keys = ["covid", "gfc_2008", "dotcom"]
        p.mechanisms = MECHANISMS["recession"]
        return p
    if macro_hit["ev_policy"]:
        p.kind, p.macro = MACRO, {"variable": "ev_policy", "magnitude": None, "unit": "pct"}
        p.mechanisms = MECHANISMS["ev_policy"]
        p.notes.append("Government EV policy or subsidy language was detected, but no country, implementation detail or size was specified. This is treated as a qualitative policy scenario rather than a quantified shock.")
        return p
    for key in ("rates", "oil", "inflation"):
        if macro_hit[key]:
            p.kind, p.macro = MACRO, {"variable": key, "magnitude": None, "unit": "pct"}
            if key == "inflation":
                p.event_keys = ["rate_shock_2022"]
            p.mechanisms = MECHANISMS[key]
            p.notes.append("No size was given for the move, so historical periods with the largest moves in that direction are shown.")
            return p
    if events:
        p.kind, p.event_keys, p.mechanisms = HISTORICAL_EVENT, events, [m for k in events for m in MECHANISMS[k]]
        return p
    if re.search(GENERIC_CRASH, low):
        p.kind, p.event_keys, p.mechanisms = HISTORICAL_EVENT, ["generic_crash"], MECHANISMS["generic_crash"]
        return p

    # --- optional LLM classification (validated) ----------------------------------------------------------------------
    if llm is not None:
        parsed = _parse_with_llm(raw, holdings, llm)
        if parsed is not None:
            return parsed
    p.unsupported = ("I could not map that to a scenario this engine can quantify. Try a historical event (e.g. 'another COVID-like pandemic'), a market or sector move "
                     "('technology falls 15%'), a macro move ('US interest rates rise 2%'), a company event ('Amazon reports record revenue') or explicit assumptions ('Amazon -20%, S&P 500 -15%').")
    return p


# ───────────────────────────── optional LLM fallback ─────────────────────────────


class _LLMShock(BaseModel):
    target_type: str
    target: str
    magnitude_pct: float | None = None


class _LLMScenario(BaseModel):
    kind: str = Field(description="historical_event | market_shock | macro | company | custom | unsupported")
    event_keys: list[str] = []
    shocks: list[_LLMShock] = []


def _parse_with_llm(raw: str, holdings: list[dict], llm) -> ParsedScenario | None:
    try:
        out = llm.generate_structured(
            system=("Classify a portfolio what-if scenario into the schema. kind is one of historical_event, market_shock, macro, company, custom, unsupported. "
                    f"event_keys may only use: {', '.join(list(EVENT_PATTERNS) + ['generic_crash'])}. Shock target_type is holding, sector or index; magnitude_pct is the stated percentage move (negative for falls) or null. "
                    "Never invent numbers that the user did not state."),
            messages=[{"role": "user", "content": raw}], output_schema=_LLMScenario, temperature=0.0, max_tokens=800)
    except Exception:  # noqa: BLE001
        return None
    known_events = set(EVENT_PATTERNS) | {"generic_crash"}
    if out.kind not in (HISTORICAL_EVENT, MARKET_SHOCK, MACRO, CUSTOM) or any(k not in known_events for k in out.event_keys):
        return None
    p = ParsedScenario(raw=raw, kind=out.kind, event_keys=list(out.event_keys), method="llm")
    for s in out.shocks:
        if s.magnitude_pct is None or not -95 <= s.magnitude_pct <= 300 or s.target_type not in ("holding", "sector", "index"):
            return None
        if s.target_type == "sector" and s.target not in set(SECTOR_SYNONYMS.values()):
            return None
        if s.target_type == "index" and s.target not in INDEX_LABEL:
            return None
        p.shocks.append(Shock(s.target_type, s.target, INDEX_LABEL.get(s.target, s.target), s.magnitude_pct / 100.0))
    if p.kind == HISTORICAL_EVENT and not p.event_keys:
        return None
    if p.kind != HISTORICAL_EVENT and not p.shocks:
        return None
    p.mechanisms = [m for k in p.event_keys for m in MECHANISMS.get(k, [])] or MECHANISMS["custom"]
    p.notes.append("Interpreted by the AI classifier and validated against the supported scenario schema.")
    return p
