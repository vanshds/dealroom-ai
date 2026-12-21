"""Deterministic synthetic market for Portfolio AI stress / ranking tests. Prices pass EXACTLY through the anchor
points (wiggle is tapered to zero at each anchor) so tests can state precise expected returns."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal

from app.portfolio.market_data import Bar, SecurityInfo


def last_weekday(d: dt.date) -> dt.date:
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


END = last_weekday(dt.date.today() - dt.timedelta(days=1))


def bdays(start: dt.date, end: dt.date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += dt.timedelta(days=1)


def make_bars(anchors: list[tuple[dt.date, float]], wiggle: float = 0.006, phase: float = 0.0, volume: int = 5_000_000) -> list[Bar]:
    pts = anchors + [(END, anchors[-1][1])] if anchors[-1][0] < END else anchors
    bars: list[Bar] = []
    i = 0
    for (d0, p0), (d1, p1) in zip(pts[:-1], pts[1:]):
        days = [d for d in bdays(d0, d1)]
        n = len(days) - 1
        for k, d in enumerate(days):
            if bars and d == bars[-1].date:
                continue
            taper = math.sin(math.pi * k / n) if n else 0.0
            price = p0 * (p1 / p0) ** (k / n) * (1 + wiggle * taper * math.sin(i * 1.7 + phase))
            bars.append(Bar(d, Decimal(str(round(price, 4))), Decimal(str(round(price, 4))), volume))
            i += 1
    return bars


D = dt.date
SP = [(D(2019, 6, 3), 2900), (D(2020, 2, 19), 3386.15), (D(2020, 3, 23), 2237.40), (D(2021, 12, 31), 4766), (D(2022, 1, 3), 4796.56), (D(2022, 10, 12), 3577.03), (D(2024, 1, 2), 4700), (END, 6000)]
IXIC = [(d, p * 2.6) for d, p in SP]
AAA = [(D(2019, 6, 3), 100), (D(2020, 2, 19), 150), (D(2020, 3, 23), 90), (D(2021, 12, 31), 320), (D(2022, 1, 3), 330), (D(2022, 10, 12), 210), (D(2024, 1, 2), 300), (END, 450)]
BBB = [(D(2019, 6, 3), 50), (D(2020, 2, 19), 60), (D(2020, 3, 23), 51), (D(2021, 12, 31), 80), (D(2022, 1, 3), 81), (D(2022, 10, 12), 79), (D(2024, 1, 2), 85), (END, 95)]
ZZZ = [(D(2021, 6, 1), 40), (D(2021, 12, 31), 60), (D(2022, 1, 3), 61), (D(2022, 10, 12), 35), (D(2024, 1, 2), 50), (END, 70)]
XLK = [(D(2019, 6, 3), 70), (D(2020, 2, 19), 100), (D(2020, 3, 23), 70), (D(2021, 12, 31), 160), (D(2022, 1, 3), 162), (D(2022, 10, 12), 110), (D(2024, 1, 2), 190), (END, 260)]
XLV = [(D(2019, 6, 3), 85), (D(2020, 2, 19), 105), (D(2020, 3, 23), 84), (D(2021, 12, 31), 135), (D(2022, 1, 3), 136), (D(2022, 10, 12), 125), (D(2024, 1, 2), 130), (END, 150)]
XLP = [(D(2019, 6, 3), 55), (D(2020, 2, 19), 64), (D(2020, 3, 23), 52.5), (D(2021, 12, 31), 75), (D(2022, 1, 3), 76), (D(2022, 10, 12), 70), (D(2024, 1, 2), 72), (END, 80)]
XLY = [(D(2019, 6, 3), 110), (D(2020, 2, 19), 130), (D(2020, 3, 23), 95), (D(2021, 12, 31), 200), (D(2022, 1, 3), 202), (D(2022, 10, 12), 130), (D(2024, 1, 2), 170), (END, 220)]
TNX = [(D(2019, 6, 3), 2.1), (D(2020, 2, 19), 1.5), (D(2020, 3, 23), 0.8), (D(2021, 12, 31), 1.5), (D(2022, 1, 3), 1.6), (D(2022, 10, 12), 4.0), (D(2024, 1, 2), 4.0), (END, 4.2)]
OIL = [(D(2019, 6, 3), 55), (D(2020, 2, 19), 52), (D(2020, 3, 23), 23), (D(2020, 9, 30), 40), (D(2020, 12, 31), 48), (D(2021, 12, 31), 75), (D(2022, 6, 8), 120), (D(2024, 1, 2), 72), (END, 80)]

SERIES = {
    "^GSPC": (SP, None, 0.5), "^IXIC": (IXIC, None, 0.9), "AAA": (AAA, "Technology", 1.3), "BBB": (BBB, "Healthcare", 2.1), "ZZZ": (ZZZ, "Consumer Cyclical", 3.3),
    "XLK": (XLK, None, 0.7), "XLV": (XLV, None, 1.1), "XLP": (XLP, None, 1.9), "XLY": (XLY, None, 2.7), "^TNX": (TNX, None, 0.3), "CL=F": (OIL, None, 1.5),
}


def build_market(mock, only: set[str] | None = None) -> None:
    for sym, (anchors, sector, phase) in SERIES.items():
        if only is not None and sym not in only:
            continue
        index = sym.startswith("^") or sym.endswith("=F")
        info = SecurityInfo(sym, {"AAA": "Alpha Tech Corp", "BBB": "Beta Health Inc", "ZZZ": "Zeta Retail Inc"}.get(sym, sym), None if index else "NMS", "USD", "US", sector, quote_type="INDEX" if index else "EQUITY")
        mock.add(info, make_bars(anchors, phase=phase))


def px(mock, symbol: str, day: dt.date) -> float:
    bars = mock.histories[symbol].bars
    return float(next(b.close for b in bars if b.date == day))
