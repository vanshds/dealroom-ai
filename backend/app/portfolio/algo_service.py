"""Algorithm Lab service: strategies and immutable versions, runs of every kind, comparison, paper trading."""

from __future__ import annotations

import datetime as dt
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.portfolio import algo_backtest as bt, algo_data as ad, algo_optimize as aopt, algo_validation as av
from app.portfolio.algo_factors import FactorContext
from app.portfolio import algo_learn, algo_portfolio
from app.portfolio.algo_models import AlgoPaper, AlgoRun, AlgoStrategy, AlgoVersion
from app.portfolio.algo_spec import StrategyError, StrategySpec, describe
from app.portfolio.factor_data import RATE_SYMBOL, try_asset
from app.portfolio.market_data import MarketDataProvider

KINDS = ("backtest", "walkforward", "robustness", "montecarlo", "regime", "optimization", "portfolio_test")
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="algo")
_PREP_LOCK = threading.Lock()


class AlgoNotFound(Exception):
    pass


def jsonable(o):
    """Recursively make a result JSON/JSONB-safe: numpy -> python, NaN/inf -> None, dates -> ISO strings, private keys dropped."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (dt.date, dt.datetime, pd.Timestamp)):
        return o.isoformat()
    return o


# ───────────────────────────── strategies & versions ─────────────────────────────


def _validate(spec_dict: dict) -> StrategySpec:
    spec = StrategySpec(**spec_dict)
    spec.validate_rules()
    return spec


def create_strategy(db: Session, spec_dict: dict, name: str | None = None, thesis: str | None = None) -> AlgoStrategy:
    spec = _validate(spec_dict)
    st = AlgoStrategy(name=(name or spec.name)[:160], thesis=thesis if thesis is not None else spec.thesis)
    db.add(st)
    db.flush()
    db.add(AlgoVersion(strategy_id=st.id, version=1, spec=jsonable(spec.model_dump()), note="Initial version"))
    db.commit()
    return st


def get_strategy(db: Session, strategy_id: int) -> AlgoStrategy:
    st = db.get(AlgoStrategy, strategy_id)
    if st is None:
        raise AlgoNotFound(f"Strategy {strategy_id} not found.")
    return st


def get_version(db: Session, strategy_id: int, version: int | None = None) -> AlgoVersion:
    st = get_strategy(db, strategy_id)
    if not st.versions:
        raise AlgoNotFound("The strategy has no versions.")
    if version is None:
        return st.versions[-1]
    for v in st.versions:
        if v.version == version:
            return v
    raise AlgoNotFound(f"Strategy {strategy_id} has no version {version}.")


def new_version(db: Session, strategy_id: int, spec_dict: dict, note: str | None = None) -> AlgoVersion:
    """A change always creates a new version; earlier versions and their results are never modified."""
    st = get_strategy(db, strategy_id)
    spec = _validate(spec_dict)
    payload = jsonable(spec.model_dump())
    latest = st.versions[-1]
    if payload == latest.spec:
        raise StrategyError("The rules and parameters are identical to the latest version; nothing to save.")
    v = AlgoVersion(strategy_id=st.id, version=latest.version + 1, spec=payload, note=note or "Edited rules/parameters")
    db.add(v)
    db.commit()
    return v


def spec_of(version: AlgoVersion) -> StrategySpec:
    return StrategySpec(**version.spec)


def summarize_run(r: AlgoRun) -> dict:
    out = {"id": r.id, "strategy_id": r.strategy_id, "version_id": r.version_id, "kind": r.kind, "status": r.status, "progress": r.progress, "error": r.error, "created_at": r.created_at.isoformat() if r.created_at else None,
           "finished_at": r.finished_at.isoformat() if r.finished_at else None, "params": r.params}
    if r.status == "completed" and r.kind == "backtest" and r.result:
        m = r.result["metrics"]
        out["headline"] = {"total_return": m["total_return"], "cagr": m["cagr"]["value"], "sharpe": m["sharpe"]["value"], "max_drawdown": m["max_drawdown"]["value"], "final_value": m["final_value"], "run_id": r.id}
    return out


def strategy_view(db: Session, st: AlgoStrategy) -> dict:
    fail_unfinished(db, strategy_id=st.id)
    runs = list(db.scalars(select(AlgoRun).where(AlgoRun.strategy_id == st.id).order_by(AlgoRun.id.desc())))
    versions = []
    for v in st.versions:
        mine = [r for r in runs if r.version_id == v.id]
        versions.append({"id": v.id, "version": v.version, "note": v.note, "created_at": v.created_at.isoformat() if v.created_at else None, "spec": v.spec, "rules": describe(spec_of(v)),
                         "runs": [summarize_run(r) for r in mine], "validation": algo_learn.validation_status(db, v)})
    latest = st.versions[-1]
    return {"id": st.id, "name": st.name, "thesis": st.thesis, "created_at": st.created_at.isoformat() if st.created_at else None, "latest_version": latest.version, "versions": versions,
            "paper": [paper_summary(p) for p in db.scalars(select(AlgoPaper).where(AlgoPaper.strategy_id == st.id))]}


def list_strategies(db: Session) -> list[dict]:
    out = []
    for st in db.scalars(select(AlgoStrategy).order_by(AlgoStrategy.created_at.desc(), AlgoStrategy.id.desc())):
        latest = st.versions[-1]
        bt_run = db.scalars(select(AlgoRun).where(AlgoRun.version_id == latest.id, AlgoRun.kind == "backtest", AlgoRun.status == "completed").order_by(AlgoRun.id.desc())).first()
        out.append({"id": st.id, "name": st.name, "thesis": st.thesis, "latest_version": latest.version, "versions": len(st.versions), "universe": latest.spec["universe"]["kind"], "rebalance": latest.spec["rebalance"],
                    "created_at": st.created_at.isoformat() if st.created_at else None, "backtest": summarize_run(bt_run).get("headline") if bt_run else None,
                    "validation": (lambda v_: {"status": v_["status"], "validated": v_["validated"]})(algo_learn.validation_status(db, latest))})
    return out


# ───────────────────────────── data preparation ─────────────────────────────


def prepare(db: Session, spec: StrategySpec, start: dt.date | None, end: dt.date | None, provider: MarketDataProvider | None = None, fetcher=None, default_years: int = 5) -> dict:
    today = dt.date.today()
    s0 = start or (today - dt.timedelta(days=default_years * 365))
    symbols = ad.universe_symbols(spec, fetcher or ad.index_constituents)
    ccy_base = None
    panel, skipped, sectors, ccys = ad.load_panel(db, symbols, s0, provider, ccy_base)
    panel = panel.loc[panel.index >= pd.Timestamp(s0 - dt.timedelta(days=500))]  # the price cache may hold decades of history; use the requested window plus factor warm-up
    notes: list[str] = []
    if len(set(ccys.values())) > 1:
        raise StrategyError(f"The universe mixes currencies ({', '.join(sorted(set(ccys.values())))}); use a single-currency universe.")
    if skipped:
        notes.append(f"{len(skipped)} security(ies) skipped for lack of price data: " + "; ".join(f"{k} ({v[:60]})" for k, v in list(skipped.items())[:6]) + ("…" if len(skipped) > 6 else ""))
    bench, bench_reason = ad.load_benchmark(db, spec.benchmark, s0, provider)
    if bench is not None:
        bench = bench.loc[bench.index >= pd.Timestamp(s0 - dt.timedelta(days=500))]
    if spec.benchmark and bench is None:
        notes.append(f"Benchmark {spec.benchmark} unavailable: {bench_reason}")
    fundamentals = None
    if spec.uses_fundamentals():
        fundamentals, fn = ad.load_fundamentals(db, panel, provider)
        notes += fn
    ctx = FactorContext(panel, bench, fundamentals)
    return {"panel": panel, "benchmark": bench, "sectors": sectors, "ctx": ctx, "notes": notes, "skipped": skipped, "symbols": list(panel.columns), "start": s0, "end": end}


def _bt(prep, spec, params, **kw):
    return bt.run_backtest(prep["panel"], spec, start=params.get("start") and dt.date.fromisoformat(params["start"]), end=params.get("end") and dt.date.fromisoformat(params["end"]),
                           capital=float(params.get("capital", 100_000)), ctx=prep["ctx"], benchmark=prep["benchmark"], sectors=prep["sectors"], **kw)


def portfolio_symbols(db: Session, portfolio_id: int) -> list[str]:
    from app.portfolio import service

    service.get_portfolio(db, portfolio_id)
    return [h["symbol"] for h in service.get_analysis(db, portfolio_id, touch=False)["holdings"] if h.get("symbol")]


def _portfolio_test(db: Session, spec: StrategySpec, params: dict, provider, fetcher) -> dict:
    """Apply the strategy to a saved portfolio's holdings and compare it with holding that portfolio unchanged."""
    from app.portfolio import service

    if not params.get("portfolio_id"):
        raise StrategyError("Choose a portfolio to test the rule on.")
    pid = int(params["portfolio_id"])
    portfolio = service.get_portfolio(db, pid)
    holdings = service.get_analysis(db, pid, touch=False, provider=provider)["holdings"]
    weights = {h["symbol"]: float(h.get("weight_current") or 0.0) for h in holdings if h.get("symbol")}
    if len(weights) < 2:
        raise StrategyError("The portfolio needs at least two holdings for a rule to choose between.")
    start = dt.date.fromisoformat(params["start"]) if params.get("start") else dt.date.today() - dt.timedelta(days=5 * 365)
    bench = params.get("benchmark") or portfolio.benchmark_symbol or spec.benchmark
    hspec, notes = algo_portfolio.holdings_spec(spec, list(weights), bench)
    prep = prepare(db, hspec, start, None, provider, fetcher)
    hspec, notes2 = algo_portfolio.holdings_spec(hspec, prep["symbols"], None)
    res = algo_portfolio.compare_on_holdings(prep["panel"], hspec, weights, capital=float(params.get("capital", 100_000)), start=start, ctx=prep["ctx"], benchmark=prep["benchmark"], sectors=prep["sectors"])
    res["notes"] = res["notes"] + notes + [n for n in notes2 if n not in notes] + prep["notes"] + ["A recently listed holding shortens the usable price history, and so the test window."]
    res["portfolio"] = {"id": portfolio.id, "name": portfolio.name, "holdings": len(weights), "weights": weights}
    res["data"] = {"symbols_used": len(prep["symbols"]), "symbols_skipped": prep["skipped"]}
    return res


def execute_run(db: Session, run_id: int, provider: MarketDataProvider | None = None, fetcher=None) -> AlgoRun:
    run = db.get(AlgoRun, run_id)
    if run is None:
        raise AlgoNotFound(f"Run {run_id} not found.")
    version = db.get(AlgoVersion, run.version_id)
    run.status, run.progress = "running", 0.05
    db.commit()
    try:
        spec = spec_of(version)
        spec.validate_rules()
        params = run.params or {}
        if run.kind == "portfolio_test":
            with _PREP_LOCK:
                run.result = jsonable(_portfolio_test(db, spec, params, provider, fetcher))
                db.commit()
            run.status, run.progress, run.error = "completed", 1.0, None
            run.finished_at = dt.datetime.now(dt.timezone.utc)
            db.commit()
            return run
        # Runs started together want the same stocks: load and commit them one run at a time, then compute in parallel.
        with _PREP_LOCK:
            prep = prepare(db, spec, dt.date.fromisoformat(params["start"]) if params.get("start") else None, None, provider, fetcher, default_years=10 if run.kind == "walkforward" else 5)
            run.progress = 0.4
            db.commit()
        kind = run.kind
        if kind == "backtest":
            res = bt.public_result(_bt(prep, spec, params))
        elif kind == "walkforward":
            res = av.walk_forward(prep["panel"], spec, train_years=int(params.get("train_years", 3)), test_years=int(params.get("test_years", 1)), step_years=int(params.get("step_years", 1)),
                                  capital=float(params.get("capital", 100_000)), benchmark=prep["benchmark"], sectors=prep["sectors"])
        elif kind == "robustness":
            grid = list(spec.param_grid)
            if not grid:
                raise StrategyError("This strategy has no param_grid, so there is nothing to test for robustness. Add ranges for at least one parameter.")
            res = av.robustness(prep["panel"], spec, x_param=params.get("x_param") or grid[-1], y_param=params.get("y_param") or (grid[0] if len(grid) > 1 else None), capital=float(params.get("capital", 100_000)),
                                benchmark=prep["benchmark"], sectors=prep["sectors"], metric=params.get("metric", "sharpe"))
        elif kind in ("montecarlo", "regime"):
            base = _bt(prep, spec, params, detail=True)
            if kind == "montecarlo":
                res = av.monte_carlo(base["_returns"], horizon_days=int(params.get("horizon_days", 252)), paths=int(params.get("paths", 2000)), capital=float(params.get("capital", 100_000)))
            else:
                if prep["benchmark"] is None:
                    raise StrategyError("Regime analysis compares the strategy with a benchmark: choose one in the strategy rules.")
                _s, rates, _r = try_asset(db, RATE_SYMBOL, prep["start"], provider, None)
                res = av.regimes(base["_returns"], prep["benchmark"], rates["close"] if rates is not None else None)
        elif kind == "optimization":
            symbols = params.get("symbols")
            if not symbols:
                last = db.scalars(select(AlgoRun).where(AlgoRun.version_id == version.id, AlgoRun.kind == "backtest", AlgoRun.status == "completed").order_by(AlgoRun.id.desc())).first()
                symbols = list(last.result["rebalances"][-1]["weights"]) if last and last.result["rebalances"] else prep["symbols"][:15]
            symbols = [s for s in symbols if s in prep["panel"].columns]
            rets = prep["panel"][symbols].pct_change(fill_method=None).dropna(how="all")
            current = params.get("current")
            methods = params.get("methods") or ["equal", "min_variance", "max_sharpe", "risk_parity", "hrp"]
            res = {"assets": symbols, "results": [aopt.optimise(rets, m, current=current, views=params.get("views")) for m in methods], "label_note": aopt.MODEL_NOTE}
        else:
            raise StrategyError(f"Unknown run kind {kind}")
        res["data_notes"] = prep["notes"]
        res["data"] = {"symbols_used": len(prep["symbols"]), "symbols_skipped": prep["skipped"], "window": [prep["panel"].index[0].date().isoformat(), prep["panel"].index[-1].date().isoformat()]}
        run.result = jsonable(res)
        run.status, run.progress, run.error = "completed", 1.0, None
    except Exception as exc:  # noqa: BLE001 - failures are stored and shown, never swallowed
        db.rollback()
        run = db.get(AlgoRun, run_id)
        run.status, run.progress, run.error, run.result = "failed", 1.0, f"{type(exc).__name__}: {exc}"[:900], None
    run.finished_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    return run


def create_run(db: Session, strategy_id: int, kind: str, params: dict | None = None, version: int | None = None) -> AlgoRun:
    if kind not in KINDS:
        raise StrategyError(f"Unknown run kind '{kind}'. Choose one of: {', '.join(KINDS)}.")
    v = get_version(db, strategy_id, version)
    run = AlgoRun(strategy_id=strategy_id, version_id=v.id, kind=kind, params=params or {}, status="queued")
    db.add(run)
    db.commit()
    return run


def run_in_background(run_id: int) -> None:
    from app.db.session import SessionLocal

    def work():
        with SessionLocal() as db:
            execute_run(db, run_id)

    _executor.submit(work)


STALE_AFTER = dt.timedelta(minutes=60)
INTERRUPTED = "Interrupted before it finished (the server restarted or the run stalled). Start it again."


def fail_unfinished(db: Session, older_than: dt.timedelta | None = STALE_AFTER, strategy_id: int | None = None) -> int:
    """Background runs live in the server process, so a restart orphans them. Mark unfinished ones failed: all of them at
    start-up (older_than=None), and only long-overdue ones while serving."""
    q = select(AlgoRun).where(AlgoRun.status.in_(("queued", "running")))
    if older_than is not None:
        q = q.where(AlgoRun.created_at < dt.datetime.now(dt.timezone.utc) - older_than)
    if strategy_id is not None:
        q = q.where(AlgoRun.strategy_id == strategy_id)
    stale = list(db.scalars(q))
    for r in stale:
        r.status, r.progress, r.error, r.finished_at = "failed", 1.0, INTERRUPTED, dt.datetime.now(dt.timezone.utc)
    if stale:
        db.commit()
    return len(stale)


def get_run(db: Session, run_id: int) -> AlgoRun:
    r = db.get(AlgoRun, run_id)
    if r is not None and r.status in ("queued", "running"):
        fail_unfinished(db, strategy_id=r.strategy_id)
    if r is None:
        raise AlgoNotFound(f"Run {run_id} not found.")
    return r


def run_view(r: AlgoRun) -> dict:
    return {**summarize_run(r), "result": r.result}


# ───────────────────────────── comparison ─────────────────────────────


def buy_and_hold_curve(panel: pd.DataFrame, start: pd.Timestamp, capital: float) -> pd.Series:
    sub = panel.loc[panel.index >= start]
    first = sub.iloc[0]
    ok = first.dropna().index
    return (sub[ok] / first[ok]).mean(axis=1) * capital


def compare(db: Session, run_ids: list[int], include_buy_hold: bool = True, provider: MarketDataProvider | None = None) -> dict:
    runs = [get_run(db, i) for i in run_ids]
    bad = [r.id for r in runs if r.kind != "backtest" or r.status != "completed"]
    if bad:
        raise StrategyError(f"Runs {bad} are not completed backtests; only completed backtests can be compared.")
    items = []
    for r in runs:
        st = db.get(AlgoStrategy, r.strategy_id)
        v = db.get(AlgoVersion, r.version_id)
        items.append({"run": r, "label": f"{st.name} v{v.version}", "res": r.result})
    common_start = max(pd.Timestamp(i["res"]["effective_start"]) for i in items)
    common_end = min(pd.Timestamp(i["res"]["end"]) for i in items)
    if common_end <= common_start:
        raise StrategyError("The selected backtests do not overlap in time, so they cannot be compared on a common window.")
    curves, rows = {}, []
    for it in items:
        s = it["res"]["series"]
        e = pd.Series(s["equity"], index=pd.to_datetime(s["dates"]))
        e = e.loc[(e.index >= common_start) & (e.index <= common_end)]
        curves[it["label"]] = e / e.iloc[0] * 100
        m = it["res"]["metrics"]
        rows.append({"label": it["label"], "run_id": it["run"].id, "cagr": m["cagr"]["value"], "volatility": m["volatility"]["value"], "sharpe": m["sharpe"]["value"], "max_drawdown": m["max_drawdown"]["value"], "total_return": m["total_return"],
                     "turnover": m["turnover_annualized"], "costs_pct": m["costs_pct_of_capital"], "survivorship_bias": it["res"].get("survivorship_bias")})
    extra = []
    if include_buy_hold:
        first = items[0]
        spec = StrategySpec(**first["res"]["spec"])
        try:
            prep = prepare(db, spec, common_start.date(), None, provider)
            bh = buy_and_hold_curve(prep["panel"], common_start, 100.0)
            bh = bh.loc[(bh.index >= common_start) & (bh.index <= common_end)]
            curves["Buy & hold (equal-weight universe)"] = bh / bh.iloc[0] * 100
            if prep["benchmark"] is not None:
                b = prep["benchmark"].reindex(bh.index, method="ffill")
                curves[f"Benchmark ({spec.benchmark})"] = b / b.iloc[0] * 100
        except Exception as exc:  # noqa: BLE001
            extra.append(f"Buy & hold / benchmark could not be added: {type(exc).__name__}: {str(exc)[:100]}")
    idx = sorted(set().union(*[set(c.index) for c in curves.values()]))
    frame = pd.DataFrame({k: v.reindex(idx).ffill() for k, v in curves.items()}).dropna()
    step = max(1, math.ceil(len(frame) / 800))
    frame = frame.iloc[::step]
    dd = frame / frame.cummax() - 1
    roll = {}
    for it in items:
        s = it["res"]["series"]
        roll[it["label"]] = pd.Series(s["rolling_sharpe"], index=pd.to_datetime(s["dates"])).reindex(frame.index, method="ffill")
    annual = {it["label"]: it["res"]["annual_returns"] for it in items}
    for r_ in rows:
        for c in ("Buy & hold (equal-weight universe)",):
            pass
    for name in frame.columns:
        if name not in {r_["label"] for r_ in rows}:
            ser = frame[name]
            ret = ser.pct_change().dropna()
            rows.append({"label": name, "run_id": None, "cagr": float((ser.iloc[-1] / ser.iloc[0]) ** (365.25 / max((ser.index[-1] - ser.index[0]).days, 1)) - 1), "volatility": float(ret.std() * math.sqrt(252 / step)) if len(ret) > 2 else None,
                         "sharpe": None, "max_drawdown": float(dd[name].min()), "total_return": float(ser.iloc[-1] / ser.iloc[0] - 1), "turnover": None, "costs_pct": None, "survivorship_bias": None})
    return jsonable({"window": [common_start.date().isoformat(), common_end.date().isoformat()], "dates": [d.date().isoformat() for d in frame.index], "equity": {k: frame[k].tolist() for k in frame.columns},
                     "drawdown": {k: dd[k].tolist() for k in dd.columns}, "rolling_sharpe": {k: v.tolist() for k, v in roll.items()}, "annual_returns": annual, "table": rows, "notes": extra,
                     "note": "All curves are rebased to 100 on the common window. Strategy figures are net of costs. Buy & hold and the benchmark are shown gross (no costs)."})


# ───────────────────────────── paper trading ─────────────────────────────

PAPER_LABEL = "PAPER TRADING — NOT REAL MONEY"


def paper_summary(p: AlgoPaper) -> dict:
    return {"id": p.id, "strategy_id": p.strategy_id, "version_id": p.version_id, "capital": float(p.capital), "start_date": p.start_date.isoformat(), "status": p.status, "label": PAPER_LABEL,
            "created_at": p.created_at.isoformat() if p.created_at else None}


def create_paper(db: Session, strategy_id: int, capital: float, version: int | None = None, start: dt.date | None = None) -> AlgoPaper:
    v = get_version(db, strategy_id, version)
    val = algo_learn.validation_status(db, v)
    if not val["validated"]:
        detail = " ".join(f"[{c['label']}: {c['detail']}]" for c in val["checks"] if c["required"] and c["state"] != "pass")
        raise StrategyError(f"Paper trading needs a validated strategy (completed backtest and a walk-forward test with no overfitting red flag). {val['headline']} {detail}")
    if capital <= 0:
        raise StrategyError("Virtual capital must be positive.")
    p = AlgoPaper(strategy_id=strategy_id, version_id=v.id, capital=Decimal(str(capital)), start_date=start or dt.date.today(), status="active")
    db.add(p)
    db.commit()
    return p


def paper_state(db: Session, paper_id: int, provider: MarketDataProvider | None = None, fetcher=None) -> dict:
    p = db.get(AlgoPaper, paper_id)
    if p is None:
        raise AlgoNotFound(f"Paper account {paper_id} not found.")
    v = db.get(AlgoVersion, p.version_id)
    spec = spec_of(v)
    base = {**paper_summary(p), "strategy": db.get(AlgoStrategy, p.strategy_id).name, "version": v.version, "rules": describe(spec),
            "disclaimer": "Virtual capital only. No orders are ever sent to a broker. Execution is simulated at the next close after each rebalance decision with the configured costs."}
    wf = db.scalars(select(AlgoRun).where(AlgoRun.version_id == v.id, AlgoRun.kind == "walkforward", AlgoRun.status == "completed").order_by(AlgoRun.id.desc())).first()
    base["validation"] = {"walk_forward_done": wf is not None, "overfitting_flag": (wf.result["summary"].get("flag") if wf else None), "validated": algo_learn.validation_status(db, v)["validated"]}
    prep = prepare(db, spec, p.start_date - dt.timedelta(days=0), None, provider, fetcher)
    panel = prep["panel"]
    last_ts = panel.index[-1]
    float_cap = float(p.capital)
    try:
        res = bt.run_backtest(panel, spec, start=p.start_date, capital=float_cap, ctx=prep["ctx"], benchmark=prep["benchmark"], sectors=prep["sectors"])
    except StrategyError as exc:
        # nothing to execute yet (the decision is made at the latest close and executes on the next session)
        decisions = bt.rebalance_dates(panel.index, spec.rebalance, spec.custom_days)
        signal = None
        try:
            from app.portfolio.algo_factors import signal_panel
            sig = signal_panel(prep["ctx"], spec)
            rank = prep["ctx"].rank_panel(spec.rank) if spec.rank else None
            w, _n = bt.select(spec, prep["ctx"], sig, rank, len(panel) - 1, prep["symbols"])
            signal = {s: round(x, 6) for s, x in w.items()}
        except Exception:  # noqa: BLE001
            signal = None
        fresh = p.start_date >= last_ts.date() - dt.timedelta(days=3)
        return {**base, "state": "PENDING", "message": ("The account starts at the latest close: the first rebalance decision is taken from today's closed prices and its orders are simulated at the next session's close." if fresh else f"No trade has executed yet: {exc}"), "current_value": float_cap, "daily_pnl": 0.0, "total_pnl": 0.0, "positions": [], "target_weights": signal, "as_of": last_ts.date().isoformat(),
                "pending_note": "Signals are computed on closed prices; the first orders would execute at the next session's close.", "series": None, "rebalances": [], "notes": prep["notes"]}
    eq = res["_equity"]
    last_reb = res["rebalances"][-1]
    shares_value = {s: w * float(eq.loc[pd.Timestamp(last_reb["execution_date"])]) for s, w in last_reb["weights"].items()}
    positions = []
    for s, w in last_reb["weights"].items():
        px_exec = float(panel[s].loc[pd.Timestamp(last_reb["execution_date"])])
        qty = shares_value[s] / px_exec * (1 - 0)  # target quantity at execution (before later drift)
        px_now = float(panel[s].iloc[-1])
        positions.append({"symbol": s, "target_weight": w, "quantity": qty, "price_at_execution": px_exec, "last_price": px_now, "market_value": qty * px_now, "unrealised_pnl": qty * (px_now - px_exec)})
    cur = float(eq.iloc[-1])
    prev = float(eq.iloc[-2]) if len(eq) > 1 else cur
    dd = float((eq / eq.cummax() - 1).min())
    return jsonable({**base, "state": "ACTIVE", "as_of": last_ts.date().isoformat(), "current_value": cur, "daily_pnl": cur - prev, "daily_pnl_pct": cur / prev - 1, "total_pnl": cur - float_cap, "total_return": cur / float_cap - 1,
                     "positions": positions, "target_weights": last_reb["weights"], "rebalances": res["rebalances"], "turnover_annualized": res["metrics"]["turnover_annualized"], "max_drawdown": dd, "metrics": res["metrics"],
                     "series": res["series"], "notes": prep["notes"], "signals": {"last_decision": last_reb["decision_date"], "executed": last_reb["execution_date"]}})


def list_paper(db: Session) -> list[dict]:
    return [paper_summary(p) for p in db.scalars(select(AlgoPaper).order_by(AlgoPaper.id.desc()))]
