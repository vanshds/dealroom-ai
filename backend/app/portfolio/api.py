"""Portfolio AI REST API (mounted at /api/v1/portfolio). Standalone from the DealRoom endpoints."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.portfolio import chat as pf_chat
from app.portfolio import news as pf_news
from app.portfolio import daily_moves, fincrux, news_impact, portfolio_planner, portfolio_ranking, scenario_engine, service
from app.portfolio.analysis import analyze, strip_internal
from app.portfolio.market_data import DataGapError, ProviderUnavailableError, get_market_provider
from app.portfolio.models import Portfolio
from app.portfolio.schemas import AnalysisParams, ChatRequest, CompareParams, DuplicateRequest, PortfolioCreate, PortfolioUpdate, RebalanceRequest, ScenarioParams, StressRequest
from app.services.llm_provider import get_llm_provider
from app.services.speech_provider import get_speech_provider

router = APIRouter()


def _guard(fn):
    try:
        return fn()
    except service.PortfolioNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.PortfolioValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    except DataGapError as exc:
        raise HTTPException(422, {"error": "data_unavailable", "message": str(exc)}) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(503, {"error": "market_data_unavailable", "message": str(exc)}) from exc


def _summary(p: Portfolio) -> dict:
    return {"id": p.id, "name": p.name, "market": p.market, "base_currency": p.base_currency, "mode": p.mode, "start_date": p.start_date.isoformat(),
            "initial_value": float(p.initial_value), "benchmark_symbol": p.benchmark_symbol, "notes": p.notes,
            "label": "MOCK PORTFOLIO — no real money" if p.mode == "mock" else None,
            "holdings": [{"symbol": h.security.symbol, "name": h.security.name, "mode": h.input_mode, "value": float(h.input_value),
                          "purchase_price": float(h.purchase_price) if h.purchase_price else None,
                          "purchase_date": h.purchase_date.isoformat() if h.purchase_date else None} for h in p.holdings]}


@router.get("/search")
def search(q: str = Query(min_length=1), market: str | None = Query(default=None, pattern="^(US|IN)$")):
    try:
        results = get_market_provider().search(q, market)
    except ProviderUnavailableError as exc:
        raise HTTPException(503, {"error": "market_data_unavailable", "message": str(exc)}) from exc
    return {"results": [vars(r) if hasattr(r, "__dict__") else r for r in results]}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    return service.dashboard(db)


@router.get("/portfolios")
def list_portfolios(db: Session = Depends(get_db)):
    return {"portfolios": service.list_portfolios(db)}


@router.post("/portfolios", status_code=201)
def create(payload: PortfolioCreate, db: Session = Depends(get_db)):
    portfolio, warnings = _guard(lambda: service.create_portfolio(db, payload))
    return {**_summary(portfolio), "warnings": warnings}


@router.get("/portfolios/{portfolio_id}")
def get_one(portfolio_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: _summary(service.get_portfolio(db, portfolio_id)))


@router.put("/portfolios/{portfolio_id}")
def update(portfolio_id: int, payload: PortfolioUpdate, db: Session = Depends(get_db)):
    portfolio, warnings = _guard(lambda: service.update_portfolio(db, portfolio_id, payload))
    return {**_summary(portfolio), "warnings": warnings}


@router.delete("/portfolios/{portfolio_id}", status_code=204)
def remove(portfolio_id: int, db: Session = Depends(get_db)):
    _guard(lambda: service.delete_portfolio(db, portfolio_id))


@router.post("/portfolios/{portfolio_id}/duplicate", status_code=201)
def duplicate(portfolio_id: int, payload: DuplicateRequest, db: Session = Depends(get_db)):
    return _guard(lambda: _summary(service.duplicate_portfolio(db, portfolio_id, payload)))


@router.post("/portfolios/{portfolio_id}/rebalance")
def rebalance(portfolio_id: int, payload: RebalanceRequest, db: Session = Depends(get_db)):
    return _guard(lambda: service.rebalance(db, portfolio_id, payload))


@router.post("/portfolios/{portfolio_id}/analysis")
def analysis(portfolio_id: int, params: AnalysisParams | None = None, db: Session = Depends(get_db)):
    return _guard(lambda: service.get_analysis(db, portfolio_id, params))


@router.post("/portfolios/{portfolio_id}/scenarios")
def scenarios(portfolio_id: int, params: ScenarioParams | None = None, db: Session = Depends(get_db)):
    return _guard(lambda: service.get_scenarios(db, portfolio_id, params or ScenarioParams()))


@router.get("/portfolios/{portfolio_id}/timeline")
def timeline(portfolio_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: service.timeline(db, portfolio_id))


@router.get("/portfolios/{portfolio_id}/news")
def news(portfolio_id: int, refresh: bool = True, db: Session = Depends(get_db)):
    def run():
        portfolio = service.get_portfolio(db, portfolio_id)
        errors: list[dict] = []
        if refresh:
            try:
                llm = get_llm_provider()
            except Exception:  # noqa: BLE001
                llm = None
            errors = pf_news.refresh_news(db, portfolio, llm)["errors"]
        weights: dict[str, float] = {}
        try:
            analysed = service.get_analysis(db, portfolio_id, touch=False)
            weights = {h["symbol"]: h["weight_current"] for h in analysed["holdings"]}
        except DataGapError:
            pass
        return {**pf_news.portfolio_news(db, portfolio, weights), "fetch_errors": errors}

    return _guard(run)


@router.post("/compare")
def compare(params: CompareParams, db: Session = Depends(get_db)):
    return _guard(lambda: service.compare(db, params))


def _llm():
    try:
        return get_llm_provider()
    except Exception:  # noqa: BLE001
        return None


@router.post("/chat")
def chat(req: ChatRequest, db: Session = Depends(get_db)):
    return pf_chat.answer(db, req, _llm())


@router.get("/chat/examples")
def chat_examples():
    return {"examples": pf_chat.EXAMPLES}


@router.post("/chat/voice")
async def chat_voice(audio: UploadFile = File(...), portfolio_ids: str = "", db: Session = Depends(get_db)):
    data = await audio.read()
    if not data:
        raise HTTPException(422, "The audio recording was empty.")
    try:
        transcript = get_speech_provider().transcribe(data, audio.filename or "voice.webm", audio.content_type)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, {"error": "speech_unavailable", "message": f"Speech-to-text failed: {exc}"}) from exc
    text = " ".join(s.text for s in transcript.segments).strip()
    if not text:
        raise HTTPException(422, "No speech was detected in the recording.")
    ids = [int(x) for x in portfolio_ids.split(",") if x.strip().isdigit()]
    reply = pf_chat.answer(db, ChatRequest(question=text[:2000], portfolio_ids=ids), _llm())
    return {"transcript": text, "provider": transcript.provider, **reply}


# ───────────────────────── Stress Lab, ranking, planner ─────────────────────────

STRESS_EXAMPLES = [
    "What if another COVID-like pandemic happens?", "What if the 2008 financial crisis repeats?", "What if technology stocks fall 15%?", "What if the S&P 500 falls 20%?",
    "What if US interest rates rise by 2%?", "What if oil prices double?", "What if India enters a recession?", "What if NVIDIA falls 30%?",
    "What if Amazon records its highest-ever revenue next quarter?", "What if Microsoft misses earnings by 10%?", "Amazon -20%, Google +10%, S&P 500 -15%",
]


@router.post("/portfolios/{portfolio_id}/news-impact")
def news_impact_endpoint(portfolio_id: int, text: str = Form(default=""), symbols: str = Form(default=""), image: UploadFile | None = File(default=None), db: Session = Depends(get_db)):
    picture = None
    if image is not None:
        data = image.file.read(4_000_001)
        if len(data) > 4_000_000 or (image.content_type or "") not in ("image/png", "image/jpeg", "image/webp"):
            raise HTTPException(422, "Use a PNG, JPG or WebP picture under 4 MB.")
        picture = (data, image.content_type)
    return _guard(lambda: news_impact.analyse_impact(db, portfolio_id, text, [x for x in symbols.split(",") if x], picture))


@router.get("/portfolios/{portfolio_id}/big-moves")
def big_moves(portfolio_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: daily_moves.big_moves(db, portfolio_id))


@router.get("/portfolios/{portfolio_id}/big-moves/compare")
def big_move_compare(portfolio_id: int, symbol: str, db: Session = Depends(get_db)):
    return _guard(lambda: daily_moves.compare(db, portfolio_id, symbol))


@router.get("/portfolios/{portfolio_id}/big-moves/reason")
def big_move_reason(portfolio_id: int, symbol: str, day: dt.date, db: Session = Depends(get_db)):
    return _guard(lambda: daily_moves.move_reason(db, portfolio_id, symbol, day))


@router.get("/portfolios/{portfolio_id}/period")
def period(portfolio_id: int, start: dt.date, end: dt.date, db: Session = Depends(get_db)):
    """Each holding's actual return if the same split had been bought on `start` and valued on `end`."""

    def run():
        if start >= end:
            raise service.PortfolioValidationError("The buy date must be before the end date.")
        a = analyze(db, service.get_portfolio(db, portfolio_id), start_override=start)
        series = a["series"]
        at = max((i for i, d in enumerate(series["dates"]) if str(d)[:10] <= end.isoformat()), default=None)
        if not at:
            raise service.PortfolioValidationError("Pick an end date at least one trading day after the buy date.")
        return {"dates": [str(d)[:10] for d in series["dates"][: at + 1]], "values": {s: v[: at + 1] for s, v in series["holdings"].items()},
                "start": str(series["dates"][0])[:10], "end": str(series["dates"][at])[:10], "invested": a["summary"]["invested"],
                "holdings": [{"symbol": h["symbol"], "initial_amount": h["initial_amount"],
                              "return_pct": series["holdings"][h["symbol"]][at] / h["initial_amount"] - 1} for h in a["holdings"]]}

    return _guard(run)


@router.get("/stress/examples")
def stress_examples():
    return {"examples": STRESS_EXAMPLES}


@router.post("/portfolios/{portfolio_id}/stress")
def stress(portfolio_id: int, req: StressRequest, db: Session = Depends(get_db)):
    if not req.scenario.strip() and not req.custom_shocks:
        raise HTTPException(422, "Describe a scenario or provide custom shocks.")

    def run():
        portfolio = service.get_portfolio(db, portfolio_id)
        return scenario_engine.run_stress(db, portfolio, req.scenario, custom_shocks=[s.model_dump() for s in req.custom_shocks] if req.custom_shocks else None,
                                          spillover=req.spillover, llm=_llm() if req.use_llm else None, use_llm=req.use_llm)

    return _guard(run)


@router.get("/ranking")
def ranking(sort: str = Query(default="since_creation", pattern="^(since_creation|daily|annualized|volatility|sharpe|max_drawdown)$"), refresh: bool = True, db: Session = Depends(get_db)):
    return _guard(lambda: portfolio_ranking.rank(db, sort, refresh))


@router.get("/planner")
def planner(db: Session = Depends(get_db)):
    return _guard(lambda: portfolio_planner.watch(db))


@router.get("/alerts")
def alerts(db: Session = Depends(get_db)):
    w = _guard(lambda: portfolio_planner.watch(db))
    return {"generated_at": w["generated_at"], "alerts": w["alerts"], "materiality_note": w["materiality_note"], "thresholds": w["thresholds"]}


@router.get("/portfolios/{portfolio_id}/planner")
def portfolio_planner_one(portfolio_id: int, db: Session = Depends(get_db)):
    def run():
        service.get_portfolio(db, portfolio_id)
        return portfolio_planner.watch(db, portfolio_id=portfolio_id)

    return _guard(run)


@router.get("/portfolios/{portfolio_id}/alternatives")
def alternatives(portfolio_id: int, db: Session = Depends(get_db)):
    return _guard(lambda: portfolio_planner.alternatives(db, service.get_portfolio(db, portfolio_id)))


# ───────────────────────── Equity Research ─────────────────────────

from fastapi import Response  # noqa: E402

from app.portfolio import equity_research, research_ai, research_pdf  # noqa: E402
from app.portfolio.schemas import ResearchChatRequest  # noqa: E402


def _research(db: Session, symbol: str, refresh: bool = False, fetch_news: bool = True) -> dict:
    # Headline tone uses the built-in word list here, not the AI: the AI is rate-limited and slow, and the page must not wait for it.
    return equity_research.get_dossier(db, symbol, refresh=refresh, llm=None, fetch_news=fetch_news)


@router.get("/research/{symbol}")
def research(symbol: str, refresh: bool = False, db: Session = Depends(get_db)):
    """Full equity-research dossier (deterministic). The first request downloads and caches market and filing data and can take up to a minute."""
    return _guard(lambda: _research(db, symbol, refresh))


@router.get("/research/{symbol}/fincrux")
def fincrux_status(symbol: str):
    return _guard(lambda: fincrux.status(symbol))


@router.post("/research/{symbol}/fincrux")
def fincrux_fetch(symbol: str):
    return _guard(lambda: fincrux.fetch(symbol))


@router.get("/research/{symbol}/ai")
def research_summary(symbol: str, with_changed: bool = True, db: Session = Depends(get_db)):
    def run():
        d = _research(db, symbol)
        llm = _llm()
        out = {"summary": research_ai.ai_summary(d, llm)}
        if with_changed:
            out["what_changed"] = research_ai.what_changed(d, llm)
        return out

    return _guard(run)


@router.get("/research/{symbol}/changed")
def research_changed(symbol: str, db: Session = Depends(get_db)):
    """The "What changed?" note on its own, so the page need not wait for two AI calls in a row."""
    return _guard(lambda: {"what_changed": research_ai.what_changed(_research(db, symbol), _llm())})


@router.post("/research/{symbol}/chat")
def research_chat(symbol: str, req: ResearchChatRequest, db: Session = Depends(get_db)):
    return _guard(lambda: research_ai.answer(_research(db, symbol), req.question, _llm() if req.use_llm else None))


@router.post("/research/{symbol}/document")
def research_document(symbol: str, file: UploadFile = File(...), company: str = Form(""), focus: str = Form("")):
    """Analyse an attached earnings-call transcript, filing, note or audio recording in a CFA-style structure. Nothing is stored."""
    from app.portfolio import research_documents as rd

    try:
        content = file.file.read(rd.MAX_BYTES + 1)
        text, kind, warnings = rd.extract_text(file.filename or "", content, file.content_type)
        return rd.analyze_document(_llm(), text, file.filename or "document", kind, company.strip() or symbol, symbol, focus, warnings)
    except rd.DocumentError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/research/{symbol}/report.pdf")
def research_report(symbol: str, include_ai: bool = True, download: bool = True, db: Session = Depends(get_db)):
    def run():
        d = _research(db, symbol)
        text, note = None, None
        if include_ai:
            ai = research_ai.ai_summary(d, _llm())["ai"]
            text, note = ai.get("text"), ai.get("note") or ai.get("state")
        pdf = research_pdf.build_pdf(d, text, note)
        name = f"DealRoom_Equity_Research_{d['symbol'].replace('^', '').replace('.', '_')}_{d['generated_at'][:10]}.pdf"
        return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'{"attachment" if download else "inline"}; filename="{name}"'})

    return _guard(run)
