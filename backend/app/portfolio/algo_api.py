"""Algorithm Lab REST API (mounted under /api/v1/portfolio/algo)."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.portfolio import algo_ai, algo_learn, algo_library, algo_optimize, algo_report, algo_service, service
from app.portfolio.algo_spec import FACTORS, StrategyError, StrategySpec, describe, parse_strategy_text, parse_with_llm
from app.portfolio.analysis import analyze
from app.portfolio.market_data import DataGapError, ProviderUnavailableError
from app.services.llm_provider import get_llm_provider

router = APIRouter()


def _llm():
    try:
        return get_llm_provider()
    except Exception:  # noqa: BLE001
        return None


def _guard(fn):
    try:
        return fn()
    except (algo_service.AlgoNotFound, service.PortfolioNotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except (StrategyError, service.PortfolioValidationError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except DataGapError as exc:
        raise HTTPException(422, {"error": "data_unavailable", "message": str(exc)}) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(503, {"error": "market_data_unavailable", "message": str(exc)}) from exc


class ParseRequest(BaseModel):
    text: str = Field(min_length=3, max_length=1500)
    use_llm: bool = True


class StrategyCreate(BaseModel):
    spec: dict
    name: str | None = Field(default=None, max_length=160)
    thesis: str | None = None


class VersionCreate(BaseModel):
    spec: dict
    note: str | None = Field(default=None, max_length=500)


class RunRequest(BaseModel):
    kind: str
    version: int | None = None
    params: dict = Field(default_factory=dict)
    sync: bool = False


class LibraryCreate(BaseModel):
    universe: str = "sp500"  # sp500 | nasdaq100 | nifty50 | custom
    symbols: list[str] = Field(default_factory=list)
    portfolio_id: int | None = None  # use this saved portfolio's holdings as the universe
    limit: int | None = Field(default=30, ge=5, le=600)
    auto_validate: bool = True  # queue the backtest and walk-forward test straight away


class CompareRequest(BaseModel):
    run_ids: list[int] = Field(min_length=1, max_length=6)
    include_buy_hold: bool = True


class PaperRequest(BaseModel):
    capital: float = Field(gt=0, le=1e12)
    version: int | None = None


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    version: int | None = None
    use_llm: bool = True


class OptimizeRequest(BaseModel):
    methods: list[str] = Field(default_factory=lambda: ["equal", "min_variance", "max_sharpe", "risk_parity", "hrp"])
    views: list[dict] = Field(default_factory=list)


@router.get("/algo/factors")
def factors():
    return {"factors": FACTORS, "operators": [">", "<", ">=", "<=", "crossover", "crossunder"], "weightings": ["equal", "market_cap", "inverse_vol", "risk_parity", "score"],
            "rebalance": ["daily", "weekly", "monthly", "quarterly", "custom"], "universes": ["sp500", "nasdaq100", "nifty50", "nifty500", "custom"],
            "execution": "Signals use closed prices; trades execute at the next trading day's close."}


@router.post("/algo/parse")
def parse(req: ParseRequest):
    """AI Strategy Builder: natural language -> explicit rules. Every rule is returned, defaults are listed separately, and nothing is added silently."""
    parsed = parse_strategy_text(req.text)
    if parsed["unsupported"] and req.use_llm:
        llm = _llm()
        alt = parse_with_llm(req.text, llm) if llm is not None else None
        if alt:
            parsed = alt
    rules, spec_error = [], None
    if not parsed["unsupported"]:
        try:
            rules = describe(StrategySpec(**parsed["spec"]))
        except Exception as exc:  # noqa: BLE001
            spec_error = str(exc)[:300]
    return {**parsed, "rules": rules, "spec_error": spec_error}


@router.post("/algo/describe")
def describe_spec(spec: dict):
    def run():
        s = StrategySpec(**spec)
        s.validate_rules()
        return {"rules": describe(s)}

    return _guard(run)


@router.get("/algo/library")
def library():
    return {"strategies": algo_library.catalogue(), "universes": [{"key": k, "label": v[2]} for k, v in algo_library.UNIVERSE_CHOICES.items()],
            "note": "Classic rules for study. None is a recommendation: the validation tests decide what the data supports."}


@router.post("/algo/library/{key}/create", status_code=201)
def library_create(key: str, req: LibraryCreate, db: Session = Depends(get_db)):
    def run():
        universe, symbols = req.universe, req.symbols
        if req.portfolio_id is not None:
            universe, symbols = "custom", algo_service.portfolio_symbols(db, req.portfolio_id)
        spec = algo_library.instantiate(key, universe, symbols, req.limit)
        st = algo_service.create_strategy(db, spec)
        if req.auto_validate:
            for kind in ("backtest", "walkforward"):
                algo_service.run_in_background(algo_service.create_run(db, st.id, kind, {}, 1).id)
        return algo_service.strategy_view(db, st)

    return _guard(run)


@router.get("/algo/runs/{run_id}/learn")
def run_learn(run_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: algo_learn.explain_run(algo_service.get_run(db, run_id)))


@router.get("/algo/strategies/{strategy_id}/validation")
def validation(strategy_id: int, version: int | None = None, db: Session = Depends(get_db)):
    return _guard(lambda: algo_learn.validation_status(db, algo_service.get_version(db, strategy_id, version)))


@router.get("/algo/strategies")
def list_strategies(db: Session = Depends(get_db)):
    return {"strategies": algo_service.list_strategies(db)}


@router.post("/algo/strategies", status_code=201)
def create_strategy(req: StrategyCreate, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.strategy_view(db, algo_service.create_strategy(db, req.spec, req.name, req.thesis)))


@router.get("/algo/strategies/{strategy_id}")
def get_strategy(strategy_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.strategy_view(db, algo_service.get_strategy(db, strategy_id)))


@router.post("/algo/strategies/{strategy_id}/versions", status_code=201)
def new_version(strategy_id: int, req: VersionCreate, db: Session = Depends(get_db)):
    def run():
        algo_service.new_version(db, strategy_id, req.spec, req.note)
        return algo_service.strategy_view(db, algo_service.get_strategy(db, strategy_id))

    return _guard(run)


@router.post("/algo/strategies/{strategy_id}/runs", status_code=202)
def start_run(strategy_id: int, req: RunRequest, db: Session = Depends(get_db)):
    def run():
        r = algo_service.create_run(db, strategy_id, req.kind, req.params, req.version)
        if req.sync:
            r = algo_service.execute_run(db, r.id)
        else:
            algo_service.run_in_background(r.id)
        return algo_service.run_view(r)

    return _guard(run)


@router.get("/algo/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.run_view(algo_service.get_run(db, run_id)))


@router.post("/algo/compare")
def compare(req: CompareRequest, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.compare(db, req.run_ids, req.include_buy_hold))


@router.post("/algo/strategies/{strategy_id}/paper", status_code=201)
def create_paper(strategy_id: int, req: PaperRequest, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.paper_summary(algo_service.create_paper(db, strategy_id, req.capital, req.version)))


@router.get("/algo/paper")
def list_paper(db: Session = Depends(get_db)):
    return {"accounts": algo_service.list_paper(db), "label": algo_service.PAPER_LABEL}


@router.get("/algo/paper/{paper_id}")
def paper_state(paper_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: algo_service.paper_state(db, paper_id))


@router.post("/algo/strategies/{strategy_id}/chat")
def chat(strategy_id: int, req: ChatRequest, db: Session = Depends(get_db)):
    return _guard(lambda: algo_ai.answer(db, strategy_id, req.question, _llm() if req.use_llm else None, req.version))


@router.get("/algo/strategies/{strategy_id}/report.pdf")
def report_pdf(strategy_id: int, version: int | None = None, include_ai: bool = False, download: bool = True, db: Session = Depends(get_db)):
    def run():
        st = algo_service.get_strategy(db, strategy_id)
        v = algo_service.get_version(db, strategy_id, version)
        ctx = algo_ai.latest_runs(db, strategy_id, v.version)
        runs = {**ctx["runs"], "_generated": dt.datetime.now(dt.timezone.utc).isoformat()}
        text = None
        if include_ai and runs.get("backtest"):
            ai = algo_ai.answer(db, strategy_id, "Summarise this strategy", _llm(), v.version)
            text = (ai.get("ai") or {}).get("text") or ai["answer"]
        pdf = algo_report.build_strategy_pdf({"id": st.id, "name": st.name, "thesis": st.thesis}, {"version": v.version, "spec": v.spec, "created_at": v.created_at.isoformat() if v.created_at else ""}, runs, text)
        name = f"DealRoom_Strategy_Report_{st.id}_v{v.version}.pdf"
        return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'{"attachment" if download else "inline"}; filename="{name}"'})

    return _guard(run)


@router.post("/portfolios/{portfolio_id}/optimize")
def portfolio_optimize(portfolio_id: int, req: OptimizeRequest, db: Session = Depends(get_db)):
    """Optimise the weights of a portfolio's own holdings (model results from historical data, not guarantees)."""
    def run():
        p = service.get_portfolio(db, portfolio_id)
        a = analyze(db, p, include_series=False)
        syms = [h["symbol"] for h in a["holdings"]]
        rets = a["_internal"]["holding_returns"][syms]
        current = {h["symbol"]: h["weight_current"] for h in a["holdings"]}
        results = [algo_optimize.optimise(rets, m, current=current, views=req.views) for m in req.methods]
        return {"portfolio": {"id": p.id, "name": p.name}, "results": results, "label_note": algo_optimize.MODEL_NOTE}

    return _guard(run)
