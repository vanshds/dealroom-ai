"""Structured claim extraction from free text.

Extraction is deterministic: a claim is a (metric, normalized value, unit,
period, kind, qualifier) tuple parsed from an actual sentence with a regex
pipeline, and it always carries the verbatim sentence as its quote. The LLM
may only SUGGEST which sentences contain claims (see
`validate_llm_claim_suggestions`); every number still comes from this
parser run over a quote that must literally appear in the source text, so a
model can never inject a figure that is not in the document.

Normalization makes "$10 billion", "10B", "10bn" and "10,000 million"
resolve to the same value (absolute dollars), and "18%", "18 percent" and
"0.18" style percentages to the same ratio (0.18).
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# Metric vocabulary
# ---------------------------------------------------------------------------

USD, RATIO = "usd", "ratio"

# (metric, unit, keyword regex). Order = specificity: a more specific rule
# claims its keyword span first so "revenue growth" is never also read as
# the plain "revenue" metric.
_METRIC_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (m, u, re.compile(p, re.I))
    for m, u, p in [
        ("customer_concentration", RATIO, r"(?:top|largest)\s+(?:\w+\s+)?customers?|customer concentration|(?:single|largest) customer"),
        ("revenue_growth", RATIO, r"(?:revenue|sales|top[- ]line)\s+(?:growth|cagr)|(?:revenue|sales)\b[^.%]{0,25}?\b(?:grew|growing|to grow|increased|increase)|\bcagr\b|growth rate"),
        ("ebitda_margin", RATIO, r"ebitda margins?"),
        ("operating_margin", RATIO, r"(?:operating|ebit) margins?"),
        ("gross_margin", RATIO, r"gross (?:profit )?margins?"),
        ("net_margin", RATIO, r"net (?:profit |income )?margins?"),
        ("retention", RATIO, r"(?:net |gross )?(?:revenue |customer |dollar )?retention(?: rate)?"),
        ("churn", RATIO, r"churn(?: rate)?"),
        ("synergies", USD, r"(?:cost |revenue |run-rate )?synerg(?:y|ies)"),
        ("free_cash_flow", USD, r"free cash flow|\bfcf\b"),
        ("capex", USD, r"capex|capital expenditures?"),
        ("net_debt", USD, r"net debt"),
        ("total_debt", USD, r"total debt|gross debt"),
        ("net_income", USD, r"net income|net profit|net earnings"),
        ("ebitda", USD, r"\b(?:adjusted )?ebitda\b"),
        ("revenue", USD, r"\b(?:total |net )?(?:revenues?|sales)\b"),
    ]
]

METRIC_LABELS: dict[str, str] = {
    "customer_concentration": "Customer concentration",
    "revenue_growth": "Revenue growth",
    "ebitda_margin": "EBITDA margin",
    "operating_margin": "Operating margin",
    "gross_margin": "Gross margin",
    "net_margin": "Net margin",
    "retention": "Retention",
    "churn": "Churn",
    "synergies": "Synergies",
    "free_cash_flow": "Free cash flow",
    "capex": "Capital expenditures",
    "net_debt": "Net debt",
    "total_debt": "Total debt",
    "net_income": "Net income",
    "ebitda": "EBITDA",
    "revenue": "Revenue",
}

METRIC_RULES = _METRIC_RULES
METRIC_UNITS: dict[str, str] = {m: u for m, u, _ in _METRIC_RULES}

_MULTIPLIERS = {
    "trillion": Decimal(10) ** 12, "tn": Decimal(10) ** 12, "t": Decimal(10) ** 12,
    "billion": Decimal(10) ** 9, "bn": Decimal(10) ** 9, "b": Decimal(10) ** 9,
    "million": Decimal(10) ** 6, "mm": Decimal(10) ** 6, "mn": Decimal(10) ** 6, "m": Decimal(10) ** 6,
    "thousand": Decimal(10) ** 3, "k": Decimal(10) ** 3,
}

_AMOUNT = re.compile(
    r"(?P<cur>\$|usd\s?)?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?"
    r"(?P<mult>trillion|billion|million|thousand|tn|bn|mm|mn|[tbmk])?(?![a-z0-9%])",
    re.I,
)
_PERCENT = re.compile(r"(?P<num>\d+(?:\.\d+)?)\s?(?:%|percent\b|per cent\b|pct\b)", re.I)

_FORECAST_WORDS = re.compile(
    r"\b(?:expect(?:s|ed)?|project(?:s|ed|ion)?|forecast(?:s|ed)?|guidance|guide[sd]?|target(?:s|ed)?|anticipat\w+|will\b|plan(?:s|ned)? to|outlook|budget(?:ed)?|run-rate)\b",
    re.I,
)
_TARGET_WORDS = re.compile(r"\b(?:target(?:s|ed)?|goal|aim(?:s|ed)? to|aspiration)\b", re.I)
_QUALIFIERS = [
    ("pro_forma", re.compile(r"pro[- ]forma", re.I)),
    ("adjusted", re.compile(r"\badjusted\b|non-gaap", re.I)),
    ("organic", re.compile(r"\borganic\b", re.I)),
    ("constant_currency", re.compile(r"constant[- ]currency", re.I)),
    ("run_rate", re.compile(r"run[- ]rate", re.I)),
    ("normalized", re.compile(r"\bnormali[sz]ed\b|underlying", re.I)),
    ("gaap", re.compile(r"\bgaap\b", re.I)),
]
QUALIFIERS = _QUALIFIERS
_PERIOD_PATTERNS = [
    re.compile(r"\bFY\s?'?(?P<y>\d{4}|\d{2})\b", re.I),
    re.compile(r"\bfiscal(?: year)?\s+(?P<y>\d{4})\b", re.I),
    re.compile(r"\b(?:in|for|during|of)\s+(?P<y>20\d{2})\b", re.I),
    re.compile(r"\b(?P<y>20\d{2})\b"),
]
_LTM = re.compile(r"\b(?:ltm|ttm|last twelve months|trailing twelve months)\b", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass
class ExtractedClaim:
    metric: str
    value: Decimal
    unit: str
    period: str | None
    period_end: datetime.date | None
    claim_kind: str
    qualifier: str | None
    quote: str
    confidence: float
    entity: str | None = None
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Normalization helpers (also used directly by tests and other services)
# ---------------------------------------------------------------------------


def parse_amount(text: str) -> Decimal | None:
    """First currency amount in `text` as absolute dollars, or None. A bare
    number with neither a currency sign nor a magnitude word is NOT an
    amount (avoids reading "3 customers" or "2025" as money)."""
    for match in _AMOUNT.finditer(text):
        value = _amount_from_match(match)
        if value is not None:
            return value
    return None


def _amount_from_match(match: re.Match[str]) -> Decimal | None:
    cur, mult = match.group("cur"), match.group("mult")
    if not cur and not mult:
        return None
    try:
        number = Decimal(match.group("num").replace(",", ""))
    except InvalidOperation:
        return None
    multiplier = _MULTIPLIERS.get(mult.lower(), Decimal(1)) if mult else Decimal(1)
    return number * multiplier


def parse_percent(text: str) -> Decimal | None:
    """First percentage in `text` as a ratio (18% -> 0.18)."""
    match = _PERCENT.search(text)
    if not match:
        return None
    return Decimal(match.group("num")) / Decimal(100)


def normalize_period(sentence: str) -> tuple[str | None, datetime.date | None]:
    if _LTM.search(sentence):
        return "LTM", None
    for pattern in _PERIOD_PATTERNS:
        match = pattern.search(sentence)
        if match:
            raw = match.group("y")
            year = int(raw) if len(raw) == 4 else 2000 + int(raw)
            if 1990 <= year <= 2100:
                return f"FY{year}", datetime.date(year, 12, 31)
    return None, None


# ---------------------------------------------------------------------------
# Sentence-level extraction
# ---------------------------------------------------------------------------


def _numbers(sentence: str) -> list[tuple[int, int, str, Decimal]]:
    """(start, end, unit, value) for every percentage and currency amount."""
    found: list[tuple[int, int, str, Decimal]] = []
    percent_spans: list[tuple[int, int]] = []
    for match in _PERCENT.finditer(sentence):
        found.append((match.start(), match.end(), RATIO, Decimal(match.group("num")) / Decimal(100)))
        percent_spans.append((match.start(), match.end()))
    for match in _AMOUNT.finditer(sentence):
        if any(s <= match.start() < e for s, e in percent_spans):
            continue
        value = _amount_from_match(match)
        if value is not None:
            found.append((match.start(), match.end(), USD, value))
    return sorted(found)


def extract_claims_from_sentence(sentence: str) -> list[ExtractedClaim]:
    sentence = " ".join(sentence.split())
    if not sentence:
        return []
    numbers = _numbers(sentence)
    if not numbers:
        return []

    period, period_end = normalize_period(sentence)
    qualifier = next((name for name, pattern in _QUALIFIERS if pattern.search(sentence)), None)

    claims: list[ExtractedClaim] = []
    used_numbers: set[int] = set()
    claimed_spans: list[tuple[int, int]] = []

    for metric, unit, pattern in _METRIC_RULES:
        for keyword in pattern.finditer(sentence):
            if any(s <= keyword.start() < e for s, e in claimed_spans):
                continue  # a more specific rule already owns this keyword
            best: tuple[int, int] | None = None  # (distance, number index)
            for i, (start, end, number_unit, _value) in enumerate(numbers):
                if i in used_numbers or number_unit != unit:
                    continue
                distance = (
                    start - keyword.end() if start >= keyword.end() else keyword.start() - end
                )
                if distance < 0:
                    distance = 0
                if distance <= 80 and (best is None or distance < best[0]):
                    best = (distance, i)
            if best is None:
                continue
            distance, index = best
            used_numbers.add(index)
            claimed_spans.append((keyword.start(), keyword.end()))
            lo = max(0, min(keyword.start(), numbers[index][0]) - 30)
            hi = max(keyword.end(), numbers[index][1]) + 30
            window = sentence[lo:hi]
            kind = "forecast" if _FORECAST_WORDS.search(window) else "historical"
            if _TARGET_WORDS.search(window):
                kind = "target"
            confidence = 0.6 + (0.15 if period else 0.0) + (0.1 if distance <= 30 else 0.0)
            claims.append(
                ExtractedClaim(
                    metric=metric,
                    value=numbers[index][3],
                    unit=unit,
                    period=period,
                    period_end=period_end,
                    claim_kind=kind,
                    qualifier=qualifier,
                    quote=sentence,
                    confidence=min(confidence, 0.95),
                )
            )
    return claims


def extract_claims_from_text(text: str) -> list[ExtractedClaim]:
    claims: list[ExtractedClaim] = []
    for sentence in _SENTENCE_SPLIT.split(text):
        claims.extend(extract_claims_from_sentence(sentence))
    return claims


# ---------------------------------------------------------------------------
# LLM-assisted extraction guard
# ---------------------------------------------------------------------------


def _squash(text: str) -> str:
    return " ".join(text.split()).lower()


def validate_llm_claim_suggestions(source_text: str, suggested_quotes: list[str]) -> list[ExtractedClaim]:
    """Accepts model-suggested quotes only if they literally occur in the
    source text, then extracts figures from the quote with the deterministic
    parser. A suggestion that is not verbatim, or contains no parseable
    figure, yields nothing - the model cannot introduce numbers."""
    haystack = _squash(source_text)
    accepted: list[ExtractedClaim] = []
    for quote in suggested_quotes:
        if not quote or _squash(quote) not in haystack:
            continue
        accepted.extend(extract_claims_from_sentence(quote))
    return accepted


def values_equivalent(metric: str, a: Decimal, b: Decimal) -> bool:
    """Within the engine's tolerance (ratio: 1 percentage point; amounts:
    5% relative). Single definition shared with contradiction detection."""
    if METRIC_UNITS.get(metric) == RATIO:
        return abs(a - b) <= Decimal("0.01")
    base = max(abs(a), abs(b))
    return base == 0 or abs(a - b) / base <= Decimal("0.05")
