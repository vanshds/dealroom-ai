"""Portfolio AI service: persistence, mock tracking, timeline, comparison and dashboard.

All numbers come from analysis.analyze (the deterministic engines). Nothing here estimates or invents data; when a
portfolio's prices cannot be obtained the result says so with the exact reason."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Lock

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.portfolio import risk
from app.portfolio.analysis import analyze, default_benchmark, f, resolve_holdings, strip_internal
from app.portfolio.market_data import DataGapError, MarketDataProvider, get_market_provider
from app.portfolio.models import PfNews, PfSecurity, Portfolio,PortfolioEvent, PortfolioHolding, PortfolioSnapshot
from app.portfolio.price_store import ensure_history, resolve_security
from app.portfolio.scenario import run_scenarios, seed_for
from app.portfolio.schemas import AnalysisParams, CompareParams, DuplicateRequest, HoldingInput, PortfolioCreate, PortfolioUpdate, RebalanceRequest, ScenarioParams

TOLERANCE = 0.005  # allocations may differ from the stated initial value by 0.5% (rounding)


def _d(iso: str | None) -> str:
    """ISO date -> '03 Oct 2026' for human-readable titles."""
    try:
        return dt.date.fromisoformat(iso[:10]).strftime("%d %b %Y") if iso else "n/a"
    except ValueError:
        return str(iso)


class PortfolioNotFound(Exception):
    pass


class PortfolioValidationError(Exception):
    pass


def get_portfolio(db: Session, portfolio_id: int) -> Portfolio:
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise PortfolioNotFound(f"Portfolio {portfolio_id} not found.")
    return portfolio


def _event(db: Session, portfolio: Portfolio, kind: str, title: str, detail: dict | None = None, when: dt.date | None = None) -> None:
    db.add(PortfolioEvent(portfolio_id=portfolio.id, event_date=when or dt.date.today(), kind=kind, title=title, detail=detail or {}))


def _validate_inputs(holdings: list[HoldingInput], initial_value: Decimal, start_date: dt.date) -> None:
    for h in holdings:
        if h.purchase_date is not None and h.purchase_date < start_date:
            raise PortfolioValidationError(f"{h.symbol}: the purchase date {h.purchase_date} is before the portfolio's historical start date {start_date}. Move the start date earlier or clear the purchase date.")
        if h.purchase_date is not None and h.purchase_date > dt.date.today():
            raise PortfolioValidationError(f"{h.symbol}: the purchase date cannot be in the future.")
    symbols = [h.symbol.upper() for h in holdings]
    if len(set(symbols)) != len(symbols):
        raise PortfolioValidationError("Each security can appear only once in a portfolio; combine duplicate rows into one holding.")
    percents = [h for h in holdings if h.mode == "percent"]
    if percents and len(percents) == len(holdings) and abs(sum(h.value for h in percents) - 100) > Decimal("0.01"):
        raise PortfolioValidationError(f"Allocation percentages total {sum(h.value for h in percents)}%, but they must total 100%.")
    if percents and any(h.value > 100 for h in percents):
        raise PortfolioValidationError("A holding's percentage cannot exceed 100%.")


def _attach_holdings(db: Session, portfolio: Portfolio, holdings: list[HoldingInput], provider: MarketDataProvider | None) -> None:
    portfolio.holdings.clear()
    db.flush()
    for item in holdings:
        security = resolve_security(db, item.symbol, provider)
        portfolio.holdings.append(PortfolioHolding(security_id=security.id, security=security, input_mode=item.mode, input_value=item.value,
                                                   purchase_price=item.purchase_price, purchase_date=item.purchase_date))
    db.flush()


def _check_totals(db: Session, portfolio: Portfolio, provider: MarketDataProvider | None) -> list[dict]:
    """Validate against REAL prices (fails with the exact data gap) and reconcile allocations with the initial value."""
    prepared, warnings = resolve_holdings(db, portfolio, portfolio.start_date, provider=provider)
    total = sum(h.amount for h in prepared)
    modes = {h.input_mode for h in portfolio.holdings}
    if "quantity" in modes:
        portfolio.initial_value = Decimal(str(round(total, 4)))  # quantities define the invested total
    elif abs(total - float(portfolio.initial_value)) > float(portfolio.initial_value) * TOLERANCE:
        raise PortfolioValidationError(f"Allocations total {total:,.2f} but the initial portfolio value is {float(portfolio.initial_value):,.2f}. Adjust the allocations or the initial value so they match.")
    return warnings


def create_portfolio(db: Session, payload: PortfolioCreate, provider: MarketDataProvider | None = None) -> tuple[Portfolio, list[dict]]:
    provider = provider or get_market_provider()
    if payload.start_date > dt.date.today():
        raise PortfolioValidationError("The historical start date cannot be in the future.")
    _validate_inputs(payload.holdings, payload.initial_value, payload.start_date)
    portfolio = Portfolio(name=payload.name, market=payload.market, base_currency=payload.base_currency, start_date=payload.start_date,
                          initial_value=payload.initial_value, mode=payload.mode, benchmark_symbol=payload.benchmark_symbol, notes=payload.notes)
    db.add(portfolio)
    db.flush()
    _attach_holdings(db, portfolio, payload.holdings, provider)
    warnings = _check_totals(db, portfolio, provider)
    _event(db, portfolio, "created", "Portfolio created" + (" (mock - no real money)" if portfolio.mode == "mock" else ""),
           {"start_date": portfolio.start_date.isoformat(), "initial_value": float(portfolio.initial_value),
            "holdings": [{"symbol": h.security.symbol, "mode": h.input_mode, "value": float(h.input_value)} for h in portfolio.holdings]})
    db.commit()
    return portfolio, warnings


def update_portfolio(db: Session, portfolio_id: int, payload: PortfolioUpdate, provider: MarketDataProvider | None = None) -> tuple[Portfolio, list[dict]]:
    provider = provider or get_market_provider()
    portfolio = get_portfolio(db, portfolio_id)
    before = {"start_date": portfolio.start_date.isoformat(), "initial_value": float(portfolio.initial_value), "holdings": [h.security.symbol for h in portfolio.holdings]}
    for field in ("name", "notes", "benchmark_symbol", "start_date", "initial_value"):
        value = getattr(payload, field)
        if value is not None:
            setattr(portfolio, field, value)
    if payload.start_date and payload.start_date > dt.date.today():
        raise PortfolioValidationError("The historical start date cannot be in the future.")
    warnings: list[dict] = []
    if payload.holdings is not None:
        _validate_inputs(payload.holdings, portfolio.initial_value, portfolio.start_date)
        _attach_holdings(db, portfolio, payload.holdings, provider)
    if payload.holdings is not None or payload.start_date is not None or payload.initial_value is not None:
        warnings = _check_totals(db, portfolio, provider)
        # a changed composition/start makes earlier visit values incomparable: restart the since-last-visit baseline
        portfolio.last_viewed_at = None
        portfolio.last_viewed_value = None
        db.query(PortfolioSnapshot).filter(PortfolioSnapshot.portfolio_id == portfolio.id).delete()
        _event(db, portfolio, "edit", "Portfolio edited", {"before": before, "after": {"start_date": portfolio.start_date.isoformat(), "initial_value": float(portfolio.initial_value), "holdings": [h.security.symbol for h in portfolio.holdings]}})
    db.commit()
    return portfolio, warnings


def delete_portfolio(db: Session, portfolio_id: int) -> None:
    db.delete(get_portfolio(db, portfolio_id))
    db.commit()


def duplicate_portfolio(db: Session, portfolio_id: int, req: DuplicateRequest) -> Portfolio:
    source = get_portfolio(db, portfolio_id)
    copy = Portfolio(name=req.name or f"{source.name} (copy)", market=source.market, base_currency=source.base_currency, start_date=source.start_date,
                     initial_value=source.initial_value, mode=req.mode or source.mode, benchmark_symbol=source.benchmark_symbol, notes=source.notes)
    db.add(copy)
    db.flush()
    for h in source.holdings:
        copy.holdings.append(PortfolioHolding(security_id=h.security_id, security=h.security, input_mode=h.input_mode, input_value=h.input_value,
                                              purchase_price=h.purchase_price, purchase_date=h.purchase_date))
    _event(db, copy, "created", f"Duplicated from '{source.name}'", {"source_portfolio_id": source.id})
    db.commit()
    return copy


def rebalance(db: Session, portfolio_id: int, req: RebalanceRequest, provider: MarketDataProvider | None = None) -> dict:
    portfolio = get_portfolio(db, portfolio_id)
    symbols = [h.security.symbol for h in portfolio.holdings]
    if req.mode == "equal":
        weights = {s: 100.0 / len(symbols) for s in symbols}
    else:
        weights = {k: float(v) for k, v in (req.weights or {}).items()}
        unknown = [k for k in weights if k not in symbols]
        if unknown:
            raise PortfolioValidationError(f"Rebalance weights reference securities not in this portfolio: {', '.join(unknown)}.")
        if abs(sum(weights.values()) - 100) > 0.01:
            raise PortfolioValidationError(f"Rebalance weights total {sum(weights.values()):.2f}% but must total 100%.")
    when = req.date or dt.date.today()
    if when < portfolio.start_date:
        raise PortfolioValidationError("A rebalance cannot be dated before the portfolio start date.")
    _event(db, portfolio, "rebalance", "Rebalanced to " + ("equal weights" if req.mode == "equal" else "custom weights"), {"weights": weights}, when)
    db.commit()
    return {"portfolio_id": portfolio.id, "date": when.isoformat(), "weights": weights}


# ───────────────────────────── analysis with mock tracking ─────────────────────────────


def get_analysis(db: Session, portfolio_id: int, params: AnalysisParams | None = None, provider: MarketDataProvider | None = None, *, touch: bool = True) -> dict:
    params = params or AnalysisParams()
    portfolio = get_portfolio(db, portfolio_id)
    raw = analyze(db, portfolio, risk_free=params.risk_free_rate, start_override=params.start_date, provider=provider)
    result = strip_internal(raw)
    current, as_of = result["summary"]["current_value"], dt.date.fromisoformat(result["as_of"])

    tracking = {
        "created_at": portfolio.created_at.isoformat() if portfolio.created_at else None,
        "days_since_creation": (dt.datetime.now(dt.timezone.utc) - portfolio.created_at).days if portfolio.created_at else None,
        "value_at_creation": result["summary"]["invested"], "current_value": current, "change_since_creation": f(current - result["summary"]["invested"]),
        "change_since_creation_pct": result["summary"]["total_return"]["value"], "daily_change": result["summary"]["daily_change"], "since_last_visit": None,
    }
    if portfolio.last_viewed_value is not None and portfolio.last_viewed_at is not None and not params.start_date:
        prev = float(portfolio.last_viewed_value)
        tracking["since_last_visit"] = {"previous_viewed_at": portfolio.last_viewed_at.isoformat(), "previous_value": prev, "change": f(current - prev),
                                        "change_pct": f(current / prev - 1) if prev else None}
    if touch and not params.start_date:
        stmt = pg_insert(PortfolioSnapshot).values(portfolio_id=portfolio.id, as_of=as_of, value=Decimal(str(round(current, 4))))
        db.execute(stmt.on_conflict_do_update(constraint="uq_portfolio_snapshot_day", set_={"value": stmt.excluded.value}))  # atomic: concurrent page loads must not collide
        portfolio.last_viewed_at = dt.datetime.now(dt.timezone.utc)
        portfolio.last_viewed_value = Decimal(str(round(current, 4)))
        db.commit()
    result["tracking"] = tracking
    result["events"] = [{"date": e.event_date.isoformat(), "kind": e.kind, "title": e.title} for e in
                        db.scalars(select(PortfolioEvent).where(PortfolioEvent.portfolio_id == portfolio.id).order_by(PortfolioEvent.event_date, PortfolioEvent.id))]
    return result


def get_scenarios(db: Session, portfolio_id: int, params: ScenarioParams, provider: MarketDataProvider | None = None) -> dict:
    portfolio = get_portfolio(db, portfolio_id)
    raw = analyze(db, portfolio, risk_free=params.risk_free_rate, provider=provider, include_series=False)
    internal = raw["_internal"]
    current = raw["summary"]["current_value"]
    last_date = raw["as_of"]
    out = run_scenarios(internal["returns"], current, internal["holding_returns"], internal["weights"], seed=seed_for(portfolio.id, len(internal["returns"]), last_date, params.drift),
                        paths=params.paths, drift=params.drift)
    out["portfolio"] = {"id": portfolio.id, "name": portfolio.name, "current_value": current, "base_currency": portfolio.base_currency, "as_of": last_date}
    return out


# ───────────────────────────── timeline ─────────────────────────────


def timeline(db: Session, portfolio_id: int, provider: MarketDataProvider | None = None) -> dict:
    portfolio = get_portfolio(db, portfolio_id)
    raw = analyze(db, portfolio, provider=provider, include_series=True)
    created_at = portfolio.created_at
    created_date = created_at.date() if created_at else dt.date.today()
    items: list[dict] = []
    for e in db.scalars(select(PortfolioEvent).where(PortfolioEvent.portfolio_id == portfolio.id).order_by(PortfolioEvent.event_date, PortfolioEvent.id)):
        phase = "tracking" if e.kind in ("created", "edit", "note") or e.event_date >= created_date else "simulation"
        items.append({"date": e.event_date.isoformat(), "kind": e.kind, "title": e.title, "detail": e.detail, "phase": phase})
    first_row = f"Initial allocation executed {_d(raw['execution_start'])}"
    items.append({"date": raw["execution_start"], "kind": "allocation", "title": first_row,
                  "phase": "simulation", "detail": {"invested": raw["summary"]["invested"], "holdings": [{"symbol": h["symbol"], "weight": h["weight_initial"], "amount": h["initial_amount"], "execution_date": h["execution_date"]} for h in raw["holdings"]]}})

    series = raw["series"]
    values = pd.Series(series["portfolio"], index=pd.to_datetime(series["dates"]), dtype=float)
    invested = raw["summary"]["invested"]
    for threshold in (0.10, 0.25, 0.50, 1.00, -0.10, -0.20):
        ratio = values / invested - 1
        hit = ratio[ratio >= threshold] if threshold > 0 else ratio[ratio <= threshold]
        if not hit.empty:
            items.append({"date": hit.index[0].date().isoformat(), "kind": "milestone", "title": f"Portfolio first {'reached' if threshold > 0 else 'fell to'} {threshold:+.0%} versus invested capital",
                          "phase": "simulation", "detail": {"value": f(values.loc[hit.index[0]])}})
    mdd = raw["metrics"]["risk"]["max_drawdown"]
    if mdd.get("trough_date"):
        items.append({"date": mdd["trough_date"], "kind": "milestone", "title": f"Maximum drawdown trough ({mdd['value']:.1%} from the {_d(mdd['peak_date'])} peak)" if mdd["value"] is not None else "Drawdown trough",
                      "phase": "simulation", "detail": mdd})
        if mdd.get("recovery_date"):
            items.append({"date": mdd["recovery_date"], "kind": "milestone", "title": "Recovered to the pre-drawdown peak", "phase": "simulation", "detail": {}})
    bench = series.get("benchmark")
    if bench:
        b = pd.Series(bench, index=values.index, dtype=float)
        price_values = pd.Series(series["price_basis"], index=values.index, dtype=float)  # like-for-like with a price-index benchmark
        ahead = (price_values > b)
        if ahead.any() and not ahead.all():
            flips = ahead.ne(ahead.shift()).iloc[1:]
            last_flip = flips[flips].index[-1] if flips.any() else None
            if last_flip is not None:
                items.append({"date": last_flip.date().isoformat(), "kind": "benchmark", "title": f"Portfolio price return moved {'ahead of' if ahead.loc[last_flip] else 'behind'} the {raw['metrics']['benchmark']['price_label']} (most recent crossover)", "phase": "simulation", "detail": {}})
    ex = raw["metrics"]["benchmark"].get("excess_price_return")
    if ex is not None:
        items.append({"date": raw["as_of"], "kind": "benchmark", "title": f"As of {_d(raw['as_of'])}: portfolio price return is {abs(ex):.1%} {'ahead of' if ex >= 0 else 'behind'} the {raw['metrics']['benchmark']['price_label']} over the simulation", "phase": "simulation", "detail": {"excess_price_return": ex}})
    securities = [h.security_id for h in portfolio.holdings]
    for n in db.scalars(select(PfNews).where(PfNews.security_id.in_(securities)).order_by(PfNews.published_at.desc()).limit(8)):
        items.append({"date": n.published_at.date().isoformat(), "kind": "news", "title": n.headline,
                      "phase": "news", "detail": {"source": n.source, "url": n.url, "sentiment": n.sentiment, "symbol": next((h.security.symbol for h in portfolio.holdings if h.security_id == n.security_id), None)}})
    order = {"created": 0, "allocation": 1}
    items.sort(key=lambda i: (i["date"], order.get(i["kind"], 5)))
    return {"portfolio_id": portfolio.id, "name": portfolio.name,
            "dates": {"created": created_date.isoformat(), "simulation_start": raw["execution_start"], "requested_start": portfolio.start_date.isoformat(),
                      "tracking_start": created_date.isoformat(), "as_of": raw["as_of"]},
            "mode": portfolio.mode, "items": items}


# ───────────────────────────── compare ─────────────────────────────

HIGHER_BETTER = {"total_return", "price_return", "annualized_return", "sharpe", "sortino", "diversification", "excess_return", "overall_score"}
LOWER_BETTER = {"volatility", "max_drawdown_abs", "beta", "top_holding", "concentration_hhi", "avg_correlation"}


def compare(db: Session, params: CompareParams, provider: MarketDataProvider | None = None) -> dict:
    analyses = []
    for pid in params.portfolio_ids:
        portfolio = get_portfolio(db, pid)
        analyses.append((portfolio, analyze(db, portfolio, risk_free=params.risk_free_rate, start_override=params.same_start_date, provider=provider)))

    def metric(a: dict, path: list[str]):
        cur = a
        for key in path:
            cur = cur.get(key) if isinstance(cur, dict) else None
        return cur.get("value") if isinstance(cur, dict) and "value" in cur else cur

    rows = [
        ("Initial value", "initial_value", lambda a: a["summary"]["invested"], "money"),
        ("Current value", "current_value", lambda a: a["summary"]["current_value"], "money"),
        ("Total return", "total_return", lambda a: a["summary"]["total_return"]["value"], "pct"),
        ("CAGR", "annualized_return", lambda a: a["summary"]["annualized_return"]["value"], "pct"),
        ("Volatility", "volatility", lambda a: metric(a, ["metrics", "risk", "volatility"]), "pct"),
        ("Beta", "beta", lambda a: metric(a, ["metrics", "risk", "beta"]), "num"),
        ("Sharpe", "sharpe", lambda a: metric(a, ["metrics", "risk", "sharpe"]), "num"),
        ("Sortino", "sortino", lambda a: metric(a, ["metrics", "risk", "sortino"]), "num"),
        ("Max drawdown", "max_drawdown", lambda a: metric(a, ["metrics", "risk", "max_drawdown"]), "pct"),
        ("Top holding", "top_holding", lambda a: a["construction"]["concentration"]["top_holding_pct"]["value"], "pct"),
        ("Top holding name", "top_holding_name", lambda a: a["construction"]["concentration"]["top_holding"], "text"),
        ("Largest sector", "largest_sector", lambda a: (a["construction"]["sector_exposure"][0]["name"] + f" {a['construction']['sector_exposure'][0]['weight']:.0%}") if a["construction"]["sector_exposure"] else None, "text"),
        ("Diversification score", "diversification", lambda a: a["scorecard"]["dimensions"]["diversification"]["score"], "num"),
        ("Average correlation", "avg_correlation", lambda a: a["construction"]["average_correlation"]["value"], "num"),
        ("Price return (no dividends)", "price_return", lambda a: a["summary"]["price_only_return"], "pct"),
        ("Benchmark", "benchmark_label", lambda a: a["metrics"]["benchmark"].get("price_label") if a["metrics"]["benchmark"]["available"] else "unavailable", "text"),
        ("Benchmark price return", "benchmark_price_return", lambda a: a["metrics"]["benchmark"].get("price_return") if a["metrics"]["benchmark"].get("price_return") is not None else a["metrics"]["benchmark"].get("total_return"), "pct"),
        ("Excess price return vs benchmark", "excess_return", lambda a: a["metrics"]["benchmark"].get("excess_price_return"), "pct"),
        ("Overall health score", "overall_score", lambda a: a["scorecard"]["overall_score"], "num"),
    ]
    table = []
    for label, key, getter, fmt in rows:
        values = [getter(a) for _p, a in analyses]
        leader = None
        numeric = [(i, v) for i, v in enumerate(values) if isinstance(v, (int, float)) and v is not None]
        lookup = "max_drawdown_abs" if key == "max_drawdown" else key
        if len(numeric) >= 2 and (lookup in HIGHER_BETTER or lookup in LOWER_BETTER or key == "max_drawdown"):
            if key == "max_drawdown":  # drawdowns are negative: the smaller magnitude (closer to 0) is better
                leader = max(numeric, key=lambda t: t[1])[0]
            elif lookup in HIGHER_BETTER:
                leader = max(numeric, key=lambda t: t[1])[0]
            else:
                leader = min(numeric, key=lambda t: t[1])[0]
        table.append({"label": label, "key": key, "format": fmt, "values": values, "leader_index": leader})

    # growth of 100 from the common start, aligned on the overlap
    names = [p.name for p, _a in analyses]
    series_frames = {}
    for p, a in analyses:
        s = a["series"]
        series_frames[p.id] = pd.DataFrame({"portfolio": s["portfolio"], "drawdown": s["drawdown"]}, index=pd.to_datetime(s["dates"]))
    common_start = max(fr.index.min() for fr in series_frames.values())
    common_end = min(fr.index.max() for fr in series_frames.values())
    index = sorted(set().union(*[set(fr.loc[common_start:common_end].index) for fr in series_frames.values()]))
    growth, drawdown = {}, {}
    for p, a in analyses:
        fr = series_frames[p.id].reindex(index).ffill()
        base_value = fr["portfolio"].iloc[0]
        growth[p.id] = [f(v / base_value * 100) for v in fr["portfolio"]]
        peak = fr["portfolio"].cummax()
        drawdown[p.id] = [f(v) for v in (fr["portfolio"] / peak - 1)]
    benchmark_growth = None
    first_bench = analyses[0][1]["series"].get("benchmark")
    if first_bench:
        b = pd.Series(first_bench, index=pd.to_datetime(analyses[0][1]["series"]["dates"])).reindex(index).ffill()
        benchmark_growth = {"label": analyses[0][1]["metrics"]["benchmark"]["label"], "values": [f(v / b.iloc[0] * 100) for v in b]}

    rolling = {}
    for p, a in analyses:
        r = a["series"]["rolling_volatility"]
        rolling[p.id] = {"dates": r["dates"], "values": r["values"]}

    # correlation between portfolios' daily returns, over their overlap
    return_frame = pd.DataFrame({p.name: a["_internal"]["returns"] for p, a in analyses}).dropna()
    corr = return_frame.corr() if len(return_frame) >= 30 and return_frame.shape[1] >= 2 else None

    currencies = {p.base_currency for p, _a in analyses}
    return {
        "portfolios": [{"id": p.id, "name": p.name, "base_currency": p.base_currency, "market": p.market, "mode": p.mode, "start_date": a["execution_start"]} for p, a in analyses],
        "same_start_date": params.same_start_date.isoformat() if params.same_start_date else None, "table": table,
        "common_window": {"start": common_start.date().isoformat(), "end": common_end.date().isoformat()},
        "growth_of_100": {"dates": [d.date().isoformat() for d in index], "series": growth, "benchmark": benchmark_growth},
        "drawdown": {"dates": [d.date().isoformat() for d in index], "series": drawdown}, "rolling_volatility": rolling,
        "risk_return": [{"id": p.id, "name": p.name, "volatility": metric(a, ["metrics", "risk", "volatility"]), "return": a["summary"]["annualized_return"]["value"] if a["summary"]["annualized_return"]["value"] is not None else a["summary"]["total_return"]["value"],
                         "return_basis": "annualized" if a["summary"]["annualized_return"]["value"] is not None else "total"} for p, a in analyses],
        "allocations": {p.id: [{"symbol": h["symbol"], "name": h["name"], "weight": h["weight_current"]} for h in a["holdings"]] for p, a in analyses},
        "sector_exposure": {p.id: a["construction"]["sector_exposure"] for p, a in analyses},
        "contributions": {p.id: [{"symbol": h["symbol"], "contribution": h["contribution_pct"]} for h in a["holdings"]] for p, a in analyses},
        "portfolio_correlation": None if corr is None else {"names": list(corr.columns), "matrix": [[f(v) for v in row] for row in corr.to_numpy()]},
        "notes": (["Portfolios use different base currencies: percentages and growth-of-100 are comparable, absolute values are not."] if len(currencies) > 1 else [])
                 + ([f"Rebuilt from {params.same_start_date} using each portfolio's initial weights; rebalances are ignored."] if params.same_start_date else [])
                 + ["Growth and drawdown charts use the window both portfolios share."],
        "analyses": {p.id: strip_internal(a) | {"series": None} for p, a in analyses},
    }


# ───────────────────────────── dashboard ─────────────────────────────


_PREFETCH_LOCK = Lock()


def _prefetch_prices(db: Session, provider: MarketDataProvider | None = None) -> None:
    """Download the out-of-date price histories side by side, before the analyses read them one at a time."""
    engine = db.get_bind()
    if not isinstance(engine, Engine):  # a session tied to one connection (tests) cannot be shared between threads
        return
    wanted: dict[int, dt.date] = {}

    def want(security_id: int, start: dt.date) -> None:
        wanted[security_id] = min(start, wanted.get(security_id, start))

    for portfolio in db.scalars(select(Portfolio)):
        for h in portfolio.holdings:
            want(h.security.id, h.purchase_date or portfolio.start_date)
        benchmark = db.scalars(select(PfSecurity).where(PfSecurity.symbol == portfolio.benchmark_symbol)).first()
        if benchmark is not None:
            want(benchmark.id, portfolio.start_date)

    def fetch(item: tuple[int, dt.date]) -> None:
        with Session(bind=engine) as own:
            try:
                ensure_history(own, own.get(PfSecurity, item[0]), item[1], provider)
                own.commit()
            except Exception:  # noqa: BLE001 - the analysis that needs this symbol retries it and reports the gap
                own.rollback()

    # One download round at a time, so requests arriving together wait and then find the prices fresh. Each worker needs
    # two database connections while saving, so the number of workers stays well inside the connection pool.
    with _PREFETCH_LOCK, ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, wanted.items()))


def list_portfolios(db: Session, provider: MarketDataProvider | None = None) -> list[dict]:
    _prefetch_prices(db, provider)
    rows = []
    for portfolio in db.scalars(select(Portfolio).order_by(Portfolio.created_at.desc(), Portfolio.id.desc())):
        base = {"id": portfolio.id, "name": portfolio.name, "market": portfolio.market, "base_currency": portfolio.base_currency, "mode": portfolio.mode,
                "start_date": portfolio.start_date.isoformat(), "initial_value": f(portfolio.initial_value), "holdings": len(portfolio.holdings),
                "symbols": [h.security.symbol for h in portfolio.holdings]}
        try:
            a = analyze(db, portfolio, provider=provider, include_series=False)
            rows.append({**base, "status": "ok", "current_value": a["summary"]["current_value"], "total_return": a["summary"]["total_return"]["value"], "as_of": a["as_of"],
                         "daily_change": a["summary"]["daily_change"], "overall_score": a["scorecard"]["overall_score"], "profile": a["scorecard"]["profile"]})
        except DataGapError as exc:
            rows.append({**base, "status": "unavailable", "reason": str(exc)})
    return rows


def dashboard(db: Session, provider: MarketDataProvider | None = None) -> dict:
    _prefetch_prices(db, provider)
    items, performers, risks, insights, exposure = [], [], [], [], {}
    holdings_flat = []
    for portfolio in db.scalars(select(Portfolio).order_by(Portfolio.created_at.desc(), Portfolio.id.desc())):
        try:
            a = analyze(db, portfolio, provider=provider, include_series=False)
        except DataGapError as exc:
            items.append({"id": portfolio.id, "name": portfolio.name, "status": "unavailable", "reason": str(exc), "base_currency": portfolio.base_currency, "mode": portfolio.mode})
            continue
        items.append({"id": portfolio.id, "name": portfolio.name, "status": "ok", "base_currency": portfolio.base_currency, "mode": portfolio.mode, "market": portfolio.market,
                      "current_value": a["summary"]["current_value"], "total_return": a["summary"]["total_return"]["value"], "overall_score": a["scorecard"]["overall_score"],
                      "profile": a["scorecard"]["profile"]})
        for e in a["construction"]["geographic_exposure"]:
            bucket = exposure.setdefault(portfolio.base_currency, {})
            bucket[e["name"]] = bucket.get(e["name"], 0.0) + e["weight"] * a["summary"]["current_value"]
        for h in a["holdings"]:
            holdings_flat.append({"portfolio": portfolio.name, "portfolio_id": portfolio.id, "symbol": h["symbol"], "name": h["name"], "return_pct": h["return_pct"]})
        for dim, d in a["scorecard"]["dimensions"].items():
            if d["score"] is not None and d["score"] < 50:
                risks.append({"portfolio": portfolio.name, "portfolio_id": portfolio.id, "dimension": dim, "score": d["score"], "inputs": d["inputs"]})
        top = a["construction"]["concentration"]
        if top["top_holding_pct"]["value"] and top["top_holding_pct"]["value"] > 0.4:
            insights.append(f"{portfolio.name}: {top['top_holding']} is {top['top_holding_pct']['value']:.0%} of the portfolio.")
        ex = a["metrics"]["benchmark"].get("excess_price_return")
        if ex is not None:
            insights.append(f"{portfolio.name}: price return {abs(ex):.1%} {'ahead of' if ex >= 0 else 'behind'} the {a['metrics']['benchmark']['price_label']} since its start.")
        mdd = a["metrics"]["risk"]["max_drawdown"]["value"]
        if mdd is not None and mdd < -0.25:
            insights.append(f"{portfolio.name}: maximum drawdown of {mdd:.1%} (peak {a['metrics']['risk']['max_drawdown']['peak_date']}).")
    holdings_flat.sort(key=lambda h: (h["return_pct"] is None, -(h["return_pct"] or 0)))
    news = [{"symbol": s.symbol, "headline": n.headline, "source": n.source, "url": n.url, "published_at": n.published_at.isoformat(), "sentiment": n.sentiment}
            for n, s in db.execute(select(PfNews, PfSecurity).join(PfSecurity, PfSecurity.id == PfNews.security_id).order_by(PfNews.published_at.desc()).limit(8))]
    return {
        "portfolios": items, "market_exposure": {ccy: [{"name": k, "value": v, "weight": v / sum(buckets.values())} for k, v in sorted(buckets.items(), key=lambda kv: -kv[1])] for ccy, buckets in exposure.items()},
        "top_performers": holdings_flat[:5], "bottom_performers": [h for h in holdings_flat[::-1] if h["return_pct"] is not None][:3],
        "top_risks": sorted(risks, key=lambda r: r["score"])[:6], "insights": insights[:8], "insights_note": "Rule-based observations computed from the deterministic engines (not AI-generated).",
        "news": news,
    }
