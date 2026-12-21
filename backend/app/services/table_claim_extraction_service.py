"""Claim extraction from TABLES in document page text.

Financial documents state most figures in tables, not sentences:

    ($ in millions)        FY2023    FY2024    FY2025E
    Revenue                 9,000     9,500     10,400
    Adjusted EBITDA margin (%)  18.0   19.0      21.0

A table block is a header row (two or more period labels) followed by rows
of "label  value  value ...". Each cell becomes a normalised claim (metric,
value, unit, period, kind, qualifier) with the header+row text as its quote.

Principles:
- never guess scale: a currency row needs an explicit scale (a "($ in
  millions)"-style caption, or a magnitude suffix like 52.0B on the figure),
  otherwise the row is reported as skipped, not interpreted;
- never guess percent: a ratio row needs a % sign on the figure or in the
  label/caption;
- labels such as "Cost of revenue" or "% of revenue" are not the revenue metric;
- forecast columns (2026E, Projected, Forecast, Budget) become forecast claims.
Supported layouts: pipe-delimited, tab-delimited, and whitespace-aligned rows.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.services.claim_extraction_service import (
    METRIC_RULES,
    ExtractedClaim,
    QUALIFIERS,
)

_NUMBER = re.compile(r"^\(?-?\$?\(?[\d][\d,]*(?:\.\d+)?\)?\s?(?:%|[kKmMbBtT]n?|bn|mm)?\)?$")
_PERIOD = re.compile(
    r"^(?:(?:FY|CY)\s?'?(?P<fy>\d{4}|\d{2})|(?P<year>(?:19|20)\d{2}))\s?(?P<flag>[AEFPBa-z]?)$"
)
_PERIOD_WORD = re.compile(r"(?:FY|CY)\s?'?\d{2,4}|\b(?:19|20)\d{2}\s?[AEFP]?\b", re.I)
_FORECAST_HEADER = re.compile(r"project|forecast|budget|estimate|plan|outlook|guidance|pro forma", re.I)
_SCALE = [
    (re.compile(r"in\s+billions?|\$\s?bn\b|\(\s?bn\s?\)|\$\s?b\b|usd\s+billions?|billions?\s+of", re.I), Decimal(10) ** 9),
    (re.compile(r"in\s+millions?|\$\s?mm?\b|\(\s?mm?\s?\)|usd\s+millions?|millions?\s+of|\$m\b", re.I), Decimal(10) ** 6),
    (re.compile(r"in\s+thousands?|\$\s?000s?|\(\s?000s?\s?\)|in\s+000s?|\$k\b|usd\s+thousands?|thousands?\s+of", re.I), Decimal(10) ** 3),
]
_EXCLUDE_LABEL = re.compile(
    r"cost of|% of|per share|per customer|deferred|unearned|backlog|as a percent|days|\bratio\b|growth in|change in", re.I
)
_SUFFIX = {"k": Decimal(10) ** 3, "m": Decimal(10) ** 6, "mm": Decimal(10) ** 6, "b": Decimal(10) ** 9, "bn": Decimal(10) ** 9, "t": Decimal(10) ** 12}


@dataclass
class TableExtraction:
    claims: list[ExtractedClaim] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)  # rows seen but not interpreted, with the reason
    tables_found: int = 0


def split_cells(line: str) -> list[str]:
    if "|" in line:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
    elif "\t" in line:
        cells = [c.strip() for c in line.split("\t")]
    else:
        cells = [c.strip() for c in re.split(r"\s{2,}", line.strip())]
        if len(cells) < 3:  # single-spaced extraction: label words followed by numeric tokens
            tokens = line.split()
            i = len(tokens)
            while i > 0 and _looks_numeric(tokens[i - 1]):
                i -= 1
            if i < len(tokens):
                cells = [" ".join(tokens[:i])] + tokens[i:]
    return [c for c in cells if c != ""]


def _looks_numeric(token: str) -> bool:
    return bool(_NUMBER.match(token.strip())) or token.strip() in ("-", "—", "n/a", "NA")


def _parse_number(cell: str) -> tuple[Decimal, bool, Decimal | None] | None:
    """(value, had_percent_sign, magnitude_multiplier) or None."""
    text = cell.strip()
    if not _NUMBER.match(text):
        return None
    negative = text.startswith("(") or text.startswith("-") or "(" in text
    percent = text.endswith("%")
    suffix = None
    match = re.search(r"([kKmMbBtT]n?|bn|mm)$", text.replace("%", "").strip(")").strip())
    if match and not percent:
        suffix = _SUFFIX.get(match.group(1).lower())
    digits = re.sub(r"[^\d.]", "", text)
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    return (-value if negative else value), percent, suffix


def _period_of(cell: str) -> tuple[str, int, str] | None:
    """(label, year, flag) for a period header cell like FY2025, 2025E, FY25."""
    match = _PERIOD.match(cell.strip())
    if not match:
        return None
    raw = match.group("fy") or match.group("year")
    year = int(raw) if len(raw) == 4 else 2000 + int(raw)
    if not 1990 <= year <= 2100:
        return None
    return f"FY{year}", year, (match.group("flag") or "").upper()


def _scale_from(context: str) -> Decimal | None:
    for pattern, multiplier in _SCALE:
        if pattern.search(context):
            return multiplier
    return None


def _metric_for(label: str) -> tuple[str, str] | None:
    if _EXCLUDE_LABEL.search(label):
        return None
    for metric, unit, pattern in METRIC_RULES:
        if pattern.search(label):
            return metric, unit
    return None


def extract_table_claims(page_text: str) -> TableExtraction:
    result = TableExtraction()
    lines = page_text.splitlines()
    i = 0
    while i < len(lines):
        header_cells = split_cells(lines[i]) if lines[i].strip() else []
        periods = [(_period_of(c), c) for c in header_cells]
        period_cells = [(p, c) for p, c in periods if p is not None]
        if len(period_cells) < 2 or len(period_cells) < len(header_cells) - 2:
            i += 1
            continue

        # A header row: collect the rows beneath it and the caption above it.
        columns = [p for p, _ in period_cells]
        raw_headers = [c for _, c in period_cells]
        caption = " ".join(lines[max(0, i - 3): i + 1])
        scale = _scale_from(caption)
        percent_caption = "(%)" in caption or "in percent" in caption.lower()
        forecast_caption = bool(_FORECAST_HEADER.search(caption))
        header_text = lines[i].strip()

        j = i + 1
        rows_in_table = 0
        while j < len(lines):
            line = lines[j]
            if not line.strip():
                if rows_in_table:
                    break
                j += 1
                continue
            cells = split_cells(line)
            if len(cells) < 3 or _looks_numeric(cells[0]):
                break
            label, values = cells[0], cells[1:]
            if len(values) < len(columns) or not all(_looks_numeric(v) for v in values[-len(columns):]):
                break
            values = values[-len(columns):]
            rows_in_table += 1
            result_row = _claims_for_row(
                label, values, columns, raw_headers, scale, percent_caption, forecast_caption, header_text, line.strip()
            )
            result.claims.extend(result_row[0])
            if result_row[1]:
                result.skipped.append(result_row[1])
            j += 1
        if rows_in_table:
            result.tables_found += 1
        i = max(j, i + 1)
    return result


def _claims_for_row(label, values, columns, raw_headers, scale, percent_caption, forecast_caption, header_text, row_text):
    mapped = _metric_for(label)
    if mapped is None:
        return [], None
    metric, unit = mapped
    qualifier = next((name for name, pattern in QUALIFIERS if pattern.search(label)), None)
    label_has_percent = "%" in label or "margin" in label.lower() or "growth" in label.lower() or "retention" in label.lower() or "churn" in label.lower()
    claims: list[ExtractedClaim] = []
    for (period_label, year, flag), raw_header, cell in zip(columns, raw_headers, values):
        if cell.strip() in ("-", "—", "n/a", "NA"):
            continue
        parsed = _parse_number(cell)
        if parsed is None:
            continue
        number, had_percent, magnitude = parsed
        if unit == "ratio":
            if not (had_percent or label_has_percent or percent_caption):
                return [], {"label": label, "reason": "ratio row without a % sign or (%) caption - not interpreted", "row": row_text}
            value = number / Decimal(100)
        else:
            multiplier = magnitude or scale
            if multiplier is None:
                return [], {"label": label, "reason": "currency row with no scale caption (e.g. '$ in millions') - not interpreted", "row": row_text}
            if had_percent:
                continue
            value = number * multiplier
        kind = "forecast" if (flag in ("E", "F", "P", "B") or forecast_caption and flag != "A") else "historical"
        claims.append(
            ExtractedClaim(
                metric=metric, value=value, unit=unit, period=period_label, period_end=datetime.date(year, 12, 31),
                claim_kind=kind, qualifier=qualifier, quote=f"{header_text} | {row_text}"[:400], confidence=0.85,
                extra={"source": "table", "column_header": raw_header},
            )
        )
    return claims, None
