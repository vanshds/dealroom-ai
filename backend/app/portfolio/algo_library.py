"""Strategy library: classic, well-documented quantitative rules a learner can load, read, backtest and break.

Each entry is a plain StrategySpec template plus teaching text: what the rule does, which behavioural or risk effect it tries to
exploit, how it typically fails, and what to look at in the results. Nothing here claims a rule works; the validation suite decides
what the data supports. The universe is chosen when the strategy is created (an index, or the user's own portfolio holdings)."""

from __future__ import annotations

import copy

from app.portfolio.algo_spec import StrategyError, StrategySpec

LIBRARY: list[dict] = [
    {
        "key": "momentum", "name": "12-1 momentum", "family": "Momentum", "difficulty": "Beginner", "needs_fundamentals": False,
        "summary": "Hold the stocks that rose the most over the past year, skipping the most recent month.",
        "explain": "Rank every stock by its return over the last 12 months, leaving out the latest month, and hold the top ones. Re-rank once a month. The skipped month avoids chasing very short-term bounces that tend to reverse.",
        "exploits": "Investors under-react to good news and herd into winners, so strong performers tend to keep outperforming for months. It is one of the most studied effects in finance.",
        "fails": "Momentum crashes. When markets turn sharply (2009, 2020) yesterday's losers rebound hardest and the winners you hold fall hardest. It also trades often, so costs eat part of the edge.",
        "look_for": ["Compare the drawdown with the benchmark's: momentum often has deeper falls.", "Check turnover and the cost drag; momentum is a high-turnover rule.", "Look at walk-forward retention: a good rule keeps most of its Sharpe on unseen data."],
        "spec": {"rank": {"factor": "momentum", "params": {"window": 252, "skip": 21}, "direction": "desc"}, "top_n": 10, "weighting": "equal", "rebalance": "monthly"},
    },
    {
        "key": "trend", "name": "Trend following (price above 200-day average)", "family": "Trend", "difficulty": "Beginner", "needs_fundamentals": False,
        "summary": "Only hold a stock while its price is above its 200-day moving average; otherwise sit in cash.",
        "explain": "Each month, hold every stock trading above its own 200-day average price, equally weighted. Stocks below the line are sold. If nothing qualifies the strategy holds cash.",
        "exploits": "Big trends take time to play out. A long-term average is a simple way to stay with rising stocks and step aside during long declines.",
        "fails": "Sideways, choppy markets. The price keeps crossing the line, so you buy high, sell low and pay costs each time (whipsaws). It also exits after a fall has already happened.",
        "look_for": ["Does it cut the worst drawdown versus buy and hold? That is its main selling point.", "How much of the time was it fully invested?", "Look at the 2022-style regime: trend rules help in slow bears, not in sharp V-shaped drops."],
        "spec": {"filters": [{"left": {"factor": "price", "params": {}}, "op": ">", "right": {"factor": "sma", "params": {"window": 200}}}], "weighting": "equal", "rebalance": "monthly"},
    },
    {
        "key": "dual_momentum", "name": "Momentum with a trend filter", "family": "Momentum", "difficulty": "Intermediate", "needs_fundamentals": False,
        "summary": "Take the 10 strongest 6-month performers, but only those that are also above their 200-day average.",
        "explain": "A two-rule combination: a filter (price above its 200-day average) removes stocks in a downtrend, then the survivors are ranked by 6-month momentum and the top 10 are held.",
        "exploits": "Momentum picks winners; the trend filter tries to avoid the sharp reversals that hurt pure momentum.",
        "fails": "Two rules mean more ways to overfit and a smaller set of eligible stocks. In a falling market very few stocks pass the filter, so you may hold few names or none.",
        "look_for": ["Compare against the plain momentum rule: did the filter improve drawdown, or only reduce returns?", "Check the average number of holdings.", "Look at the robustness map for the lookback window."],
        "spec": {"filters": [{"left": {"factor": "price", "params": {}}, "op": ">", "right": {"factor": "sma", "params": {"window": 200}}}], "rank": {"factor": "momentum", "params": {"window": 126, "skip": 0}, "direction": "desc"},
                 "top_n": 10, "weighting": "equal", "rebalance": "monthly"},
    },
    {
        "key": "mean_reversion", "name": "Buy the dip in an uptrend (RSI)", "family": "Mean reversion", "difficulty": "Intermediate", "needs_fundamentals": False,
        "summary": "Buy stocks that have fallen hard in the short run (RSI below 30) but are still above their 200-day average.",
        "explain": "RSI measures how fast a stock has fallen recently. Below 30 is called oversold. The rule buys oversold stocks only if their long-term trend is still up, and re-checks weekly.",
        "exploits": "Over days to weeks, prices often overreact and bounce back as forced sellers finish and liquidity returns.",
        "fails": "Catching a falling knife: some stocks are falling for a good reason and keep falling. Returns come from many small wins and occasional large losses.",
        "look_for": ["Look at the worst single year and the drawdown, not just the average.", "Weekly rebalancing means high turnover; check costs.", "Try a stricter RSI level in the robustness test and see if the result survives."],
        "spec": {"filters": [{"left": {"factor": "rsi", "params": {"window": 14}}, "op": "<", "right": {"value": 30}}, {"left": {"factor": "price", "params": {}}, "op": ">", "right": {"factor": "sma", "params": {"window": 200}}}],
                 "filter_logic": "AND", "weighting": "equal", "rebalance": "weekly"},
    },
    {
        "key": "value", "name": "Value: cheap on earnings and cash flow", "family": "Value", "difficulty": "Intermediate", "needs_fundamentals": True,
        "summary": "Among profitable companies with a P/E under 25, hold the 10 with the highest free-cash-flow yield.",
        "explain": "Filter out loss-making companies and very expensive ones, then rank the rest by free-cash-flow yield (cash generated relative to price). Hold the top 10 and refresh each quarter when new filings arrive.",
        "exploits": "Investors tend to overpay for exciting stories and underpay for dull, cash-rich businesses, so cheap stocks can earn a premium for bearing that risk.",
        "fails": "Value traps: cheap stocks that are cheap because the business is declining. Value can lag for a decade (2010s growth markets). It needs fundamentals data, which free sources cover only partly.",
        "look_for": ["Check how many years of fundamentals the backtest really covers.", "Compare with the benchmark through a growth-led period.", "Read the data notes for securities skipped for missing statements."],
        "spec": {"filters": [{"left": {"factor": "pe", "params": {}}, "op": ">", "right": {"value": 0}}, {"left": {"factor": "pe", "params": {}}, "op": "<", "right": {"value": 25}}],
                 "filter_logic": "AND", "rank": {"factor": "fcf_yield", "params": {}, "direction": "desc"}, "top_n": 10, "weighting": "equal", "rebalance": "quarterly"},
    },
    {
        "key": "quality", "name": "Quality: high returns on capital, low debt", "family": "Quality", "difficulty": "Intermediate", "needs_fundamentals": True,
        "summary": "Hold the 10 companies with the highest return on invested capital, skipping the heavily indebted.",
        "explain": "Exclude companies with debt above 1.5 times equity, rank the rest by ROIC, and hold the top 10, refreshed quarterly.",
        "exploits": "Businesses that earn high returns on capital and carry modest debt tend to compound steadily and hold up better in downturns, yet the market does not always price that fully.",
        "fails": "Quality stocks are often expensive, so the rule can lag when cheap, low-quality stocks rally. Accounting measures can be distorted by buybacks and one-offs.",
        "look_for": ["Compare drawdowns with the benchmark; quality should cushion falls.", "Notice the sector concentration; quality screens often load on a few sectors.", "Check the fundamentals data coverage."],
        "spec": {"filters": [{"left": {"factor": "debt_to_equity", "params": {}}, "op": "<", "right": {"value": 1.5}}], "rank": {"factor": "roic", "params": {}, "direction": "desc"}, "top_n": 10, "weighting": "equal", "rebalance": "quarterly"},
    },
    {
        "key": "low_vol", "name": "Low volatility", "family": "Low risk", "difficulty": "Beginner", "needs_fundamentals": False,
        "summary": "Hold the 10 calmest stocks (lowest volatility over the past year), weighted so calmer ones count more.",
        "explain": "Measure each stock's annualised volatility over a year, hold the 10 lowest, and weight them by inverse volatility. Rebalance monthly.",
        "exploits": "Investors overpay for risky, lottery-like stocks and leverage-constrained investors avoid low-beta ones, so calm stocks have historically earned similar returns with far less risk.",
        "fails": "It behaves like a bond proxy: it lags in strong bull markets and can fall when interest rates rise. It also tends to end up concentrated in a few defensive sectors.",
        "look_for": ["Judge it on drawdown and volatility, not on total return.", "Compare its Sharpe with the benchmark's.", "Look at the regime analysis: how does it do in rising-rate periods?"],
        "spec": {"rank": {"factor": "volatility", "params": {"window": 252}, "direction": "asc"}, "top_n": 10, "weighting": "inverse_vol", "rebalance": "monthly"},
    },
    {
        "key": "dividend", "name": "Dividend yield with a profitability check", "family": "Income", "difficulty": "Beginner", "needs_fundamentals": True,
        "summary": "Hold the 10 highest dividend yielders among companies with ROE above 10%.",
        "explain": "Require a return on equity above 10% so the payout looks supported by real profits, then hold the 10 highest trailing dividend yields, refreshed quarterly.",
        "exploits": "Cash dividends are a visible sign of earnings that management is willing to return, and high-yield stocks are often out of favour and cheaply priced.",
        "fails": "A very high yield can signal that the market expects a dividend cut. High yielders are often cyclical or heavily indebted, and the rule can miss growth leaders entirely.",
        "look_for": ["Check which sectors dominate the holdings.", "Compare total return, since the price series here is dividend-adjusted.", "Watch the worst drawdown during a recession."],
        "spec": {"filters": [{"left": {"factor": "roe", "params": {}}, "op": ">", "right": {"value": 0.10}}], "rank": {"factor": "dividend_yield", "params": {}, "direction": "desc"}, "top_n": 10, "weighting": "equal", "rebalance": "quarterly"},
    },
]

_BY_KEY = {e["key"]: e for e in LIBRARY}
UNIVERSE_CHOICES = {"sp500": ("sp500", "^GSPC", "S&P 500"), "nasdaq100": ("nasdaq100", "^IXIC", "NASDAQ 100"), "nifty50": ("nifty50", "^NSEI", "NIFTY 50")}


def catalogue() -> list[dict]:
    """What the page lists: everything except the spec internals the learner does not need first."""
    out = []
    for e in LIBRARY:
        s = e["spec"]
        out.append({k: e[k] for k in ("key", "name", "family", "difficulty", "needs_fundamentals", "summary", "explain", "exploits", "fails", "look_for")}
                   | {"rules": _rules_text(s), "rebalance": s["rebalance"]})
    return out


def _rules_text(s: dict) -> list[str]:
    from app.portfolio.algo_spec import FACTORS

    def side(o: dict) -> str:
        if o.get("factor") is None:
            return f"{o['value']:g}"
        params = ", ".join(f"{k}={v}" for k, v in o.get("params", {}).items())
        return FACTORS[o["factor"]]["label"] + (f" ({params})" if params else "")

    rows = [f"Filter: {side(f['left'])} {f['op']} {side(f['right'])}" for f in s.get("filters", [])]
    if s.get("rank"):
        r = s["rank"]
        rows.append(f"Rank by {side({'factor': r['factor'], 'params': r['params']})}, {'highest' if r['direction'] == 'desc' else 'lowest'} first")
    if s.get("top_n"):
        rows.append(f"Hold the top {s['top_n']}")
    rows.append(f"Weighting: {s['weighting'].replace('_', ' ')}; rebalance {s['rebalance']}")
    return rows


def instantiate(key: str, universe: str = "sp500", symbols: list[str] | None = None, limit: int | None = 30) -> dict:
    """A full StrategySpec dict for `key`. universe is an index key, or 'custom' with the user's symbols (e.g. their portfolio holdings)."""
    entry = _BY_KEY.get(key)
    if entry is None:
        raise StrategyError(f"Unknown library strategy '{key}'. Choose one of: {', '.join(_BY_KEY)}.")
    spec = copy.deepcopy(entry["spec"])
    if universe == "custom":
        syms = sorted({s.strip().upper() for s in (symbols or []) if s and s.strip()})
        if len(syms) < 2:
            raise StrategyError("A custom universe needs at least two symbols.")
        spec["universe"] = {"kind": "custom", "symbols": syms}
        spec["benchmark"] = None
        if spec.get("top_n"):
            spec["top_n"] = max(1, min(spec["top_n"], len(syms) - 1 if len(syms) > 2 else 1))
    elif universe in UNIVERSE_CHOICES:
        kind, bench, _label = UNIVERSE_CHOICES[universe]
        spec["universe"] = {"kind": kind, "symbols": [], "limit": limit if limit and 5 <= limit <= 600 else None}
        spec["benchmark"] = bench
    else:
        raise StrategyError(f"Unknown universe '{universe}'. Choose one of: {', '.join(UNIVERSE_CHOICES)}, custom.")
    spec["name"] = entry["name"]
    spec["thesis"] = f"{entry['summary']} Why it might work: {entry['exploits']}"
    spec.setdefault("parameters", {})
    spec.setdefault("param_grid", {})
    StrategySpec(**spec).validate_rules()  # fail here, not on first run
    return spec
