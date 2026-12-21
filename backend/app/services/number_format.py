"""One place that turns raw Decimal figures into the strings users read.

usd   -> $44.33B / $329.26M / $12.5K / $950
ratio -> 18.2%
other -> plain decimal without trailing zeros
Used by every service that puts a figure into human-readable text (exposure
descriptions, meeting summaries, memory lessons, contradiction comparisons).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

_STEPS = ((Decimal(10) ** 12, "T"), (Decimal(10) ** 9, "B"), (Decimal(10) ** 6, "M"), (Decimal(10) ** 3, "K"))


def format_amount(value: Decimal | str | float | int | None, unit: str = "usd") -> str:
    if value is None:
        return "n/a"
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        return str(value)
    if unit == "ratio":
        return f"{(number * 100).quantize(Decimal('0.1'))}%"
    if unit == "usd":
        sign = "-" if number < 0 else ""
        absolute = abs(number)
        for threshold, suffix in _STEPS:
            if absolute >= threshold:
                return f"{sign}${(absolute / threshold).quantize(Decimal('0.01'))}{suffix}"
        return f"{sign}${absolute.quantize(Decimal('1'))}"
    return f"{number.normalize():f}"
