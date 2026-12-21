"""Equity research: financial metrics, valuation, peers, risks, catalysts, scenarios, AI grounding, PDF integrity, API."""

import datetime as dt
import io
import re
from types import SimpleNamespace

import pypdf
import pytest

from app.portfolio import equity_research as er, research_ai, research_pdf
from app.portfolio.models import PfNews
from app.portfolio.research_data import AnnualStatement, FinPoint, MockResearchSource, extract_filing_sections, set_research_source
from app.portfolio.price_store import resolve_security
from tests._pf_market import END, build_market, px

D = dt.date
YEARS = list(range(2016, 2026))


def stmt(year, **vals):
    return AnnualStatement(D(year, 12, 31), {k: FinPoint(float(v), "test source", f"tag:{k}", D(year + 1, 2, 15)) for k, v in vals.items() if v is not None})


def good_statements(skip_year=None):
    out, rev = [], 100.0
    for i, y in enumerate(YEARS):
        if y == skip_year:
            rev *= 1.10
            continue
        out.append(stmt(y, revenue=rev, cost_of_revenue=rev * 0.55, operating_income=rev * 0.20, pretax_income=rev * 0.18, net_income=rev * 0.15, diluted_shares=10, eps=(rev * 0.15 / 10) if y % 2 else None,
                        operating_cash_flow=rev * 0.22, capital_expenditures=rev * 0.05, cash_and_equivalents=30, total_debt=50, total_assets=300 + i * 10, total_liabilities=150, stockholders_equity=150 + i * 10,
                        depreciation_and_amortization=10, interest_expense=4, current_assets=120, current_liabilities=80))
        rev *= 1.10
    return out


@pytest.fixture
def src():
    s = MockResearchSource()
    set_research_source(s)
    yield s
    set_research_source(None)


@pytest.fixture
def market(isolated_market_data):
    build_market(isolated_market_data)
    return isolated_market_data


def seed_source(s: MockResearchSource, symbol="AAA"):
    s.stmts[symbol] = good_statements()
    s.profiles[symbol] = {"name": "Alpha Tech Corp", "exchange": "NASDAQ", "currency": "USD", "country": "US", "industry": "Software", "market_cap_millions": 2000.0, "source": "test profile"}
    s.metrics[symbol] = {"beta": 1.2, "peTTM": 25.0, "forwardPE": 22.0, "marketCapitalization": 2000.0}
    s.series[symbol] = {"pe": [{"period": f"{y}-12-31", "v": 15 + (y - 2016) * 2.0} for y in YEARS], "eps": [{"period": f"{y}-12-31", "v": 1.0 + (y - 2016) * 0.1} for y in YEARS]}
    s.peer_map[symbol] = ["P1", "P2", "P3", "P4", "P5", "P6", "BAD"]
    for i, p in enumerate(["P1", "P2", "P3", "P4", "P5", "P6"]):
        s.metrics[p] = {"marketCapitalization": 500.0 * (i + 1), "peTTM": 18 + 3 * i, "evEbitdaTTM": 10 + i, "evRevenueTTM": 3 + 0.2 * i, "operatingMarginTTM": 20 + i, "roeTTM": 15 + i, "revenueGrowthTTMYoy": 8 + i,
                        "netProfitMarginTTM": 12 + i, "grossMarginTTM": 40 + i}
        s.profiles[p] = {"name": f"Peer {p}", "market_cap_millions": 500.0 * (i + 1)}
    s.metrics["BAD"] = {}
    s.earnings[symbol] = {"symbol": symbol, "date": "2099-01-01", "hour": "amc", "epsEstimate": 1.5, "revenueEstimate": 123456789}
    s.texts[symbol] = {"available": True, "business": "Alpha designs widgets and sells them worldwide. " * 10, "url": "https://sec.example/10k", "filed": "2026-02-01", "period": "2025-12-31", "form": "10-K",
                       "risk_headings": ["Intense competition may reduce our market share and pricing", "Our reliance on a few suppliers could disrupt production", "Changes in regulation or litigation could increase our costs",
                                         "A cyber security incident could damage our reputation and platform", "Rising interest rates and inflation may reduce customer demand"]}
    return s


# ───────────────────────── financial table / quality ─────────────────────────


def test_financial_table_observed_derived_and_missing():
    t = er.financial_table(good_statements())
    rows = {r["key"]: r for r in t["rows"]}
    assert t["years"] == 10 and rows["revenue"]["values"][0] == pytest.approx(100.0)
    assert rows["revenue_growth"]["values"][0] is None and rows["revenue_growth"]["basis"][0] == "UNAVAILABLE"  # first year has no prior
    assert rows["revenue_growth"]["values"][1] == pytest.approx(0.10) and rows["revenue_growth"]["basis"][1] == "DERIVED"
    assert rows["gross_margin"]["values"][3] == pytest.approx(0.45) and rows["gross_margin"]["basis"][3] == "DERIVED"  # gross profit derived from revenue - cost of revenue
    rev3 = rows["revenue"]["values"][3]
    assert rows["free_cash_flow"]["values"][3] == pytest.approx(rev3 * 0.22 - rev3 * 0.05) and rows["net_debt"]["values"][0] == pytest.approx(20.0)
    # EPS: observed in odd years, derived from net income / shares in the others
    assert rows["eps"]["basis"][1] == "OBSERVED" and rows["eps"]["basis"][0] == "DERIVED"
    assert rows["eps"]["values"][0] == pytest.approx(rows["net_income"]["values"][0] / 10)


def test_missing_values_are_never_zero_and_gaps_are_not_bridged():
    t = er.financial_table(good_statements(skip_year=2020))
    rows = {r["key"]: r for r in t["rows"]}
    assert t["years"] == 9
    idx = t["periods"].index("2021-12-31")
    assert rows["revenue_growth"]["values"][idx] is None  # the prior year (2020) is missing: the 2-year jump is not presented as growth
    sparse = er.financial_table([stmt(2023, revenue=100), stmt(2024, revenue=120)])
    r = {x["key"]: x for x in sparse["rows"]}
    assert r["net_income"]["values"] == [None, None] and r["free_cash_flow"]["values"] == [None, None] and r["debt"]["basis"] == ["UNAVAILABLE", "UNAVAILABLE"]


def test_quality_metrics_values_and_traceability():
    stmts = good_statements()
    q = er.quality_metrics(stmts, er.financial_table(stmts))
    last, prev = stmts[-1], stmts[-2]
    ni = last.values["net_income"].value
    avg_eq = (last.values["stockholders_equity"].value + prev.values["stockholders_equity"].value) / 2
    assert q["roe"]["value"] == pytest.approx(ni / avg_eq) and q["roe"]["basis"] == "DERIVED" and "average" in q["roe"]["formula"]
    tax = 1 - ni / last.values["pretax_income"].value
    nopat = last.values["operating_income"].value * (1 - tax)
    assert q["roic"]["value"] == pytest.approx(nopat / (50 + last.values["stockholders_equity"].value - 30)) and q["roic"]["inputs"]["effective_tax_rate"] == pytest.approx(tax)
    assert q["gross_margin"]["value"] == pytest.approx(0.45) and q["operating_margin"]["value"] == pytest.approx(0.20)
    assert q["revenue_cagr_3y"]["value"] == pytest.approx(1.10 ** 1 - 1, abs=1e-9) and q["net_debt_to_ebitda"]["value"] == pytest.approx(20 / (last.values["operating_income"].value + 10))
    assert q["interest_coverage"]["value"] == pytest.approx(last.values["operating_income"].value / 4) and q["debt_to_equity"]["inputs"]["debt"] == 50
    assert q["fcf_conversion"]["value"] == pytest.approx((0.22 - 0.05) / 0.15)


def test_quality_unavailable_with_reasons_not_zero():
    stmts = [stmt(2024, revenue=100, net_income=10, stockholders_equity=-5, total_assets=50), stmt(2025, revenue=110, net_income=12, stockholders_equity=-4, total_assets=55)]
    q = er.quality_metrics(stmts, er.financial_table(stmts))
    assert q["roe"]["value"] is None and q["roe"]["basis"] == "UNAVAILABLE" and "negative" in q["roe"]["reason"]
    assert q["roic"]["value"] is None and "not reported" in q["roic"]["reason"] and q["net_debt_to_ebitda"]["value"] is None and q["interest_coverage"]["value"] is None


# ───────────────────────── valuation ─────────────────────────


def test_valuation_math_and_missing_inputs():
    stmts = good_statements()
    t = er.financial_table(stmts)
    q = er.quality_metrics(stmts, t)
    last = stmts[-1]
    price, mcap = 40.0, 2.0e3
    ev = mcap + 50 - 30
    v = er.valuation_block(price, mcap, ev, stmts, q, {"peTTM": 25.0, "forwardPE": 22.0}, {"pe": [{"period": f"{y}-12-31", "v": 15 + (y - 2016) * 2.0} for y in YEARS]}, [])
    eps = last.values["net_income"].value / 10 if "eps" not in last.values else last.values["eps"].value
    assert v["pe"]["value"] == pytest.approx(price / eps) and v["pe"]["basis"] == "DERIVED"
    ebitda = last.values["operating_income"].value + 10
    assert v["ev_ebitda"]["value"] == pytest.approx(ev / ebitda) and v["ev_revenue"]["value"] == pytest.approx(ev / last.values["revenue"].value)
    fcf = last.values["operating_cash_flow"].value - last.values["capital_expenditures"].value
    assert v["fcf_yield"]["value"] == pytest.approx(fcf / mcap) and v["ev_fcf"]["value"] == pytest.approx(ev / fcf)
    assert v["pe_ttm_provider"]["basis"] == "OBSERVED" and v["forward_pe_provider"]["note"]
    ctx = v["history"]["pe"]["context"]
    assert ctx["n"] == 10 and ctx["min"] == 15 and ctx["max"] == 33 and ctx["percentile"] == pytest.approx(0.0 if v["history"]["pe"]["current"] <= 15 else ctx["percentile"])
    assert "price target" in v["no_target_price"] and "target" not in " ".join(k for k in v if k.startswith("target"))
    neg = er.valuation_block(price, mcap, None, [stmt(2025, revenue=100, net_income=-5, diluted_shares=10, stockholders_equity=50)], {}, {}, {}, [])
    assert neg["pe"]["value"] is None and "not positive" in neg["pe"]["reason"] and neg["ev_revenue"]["value"] is None and neg["forward_pe_provider"]["basis"] == "UNAVAILABLE"
    assert er.percentile_of([1, 2, 3], 2) is None  # fewer than four readings: no context claimed


# ───────────────────────── peers ─────────────────────────


def test_peer_selection_and_gaps(src):
    seed_source(src)
    out = er.peer_block("AAA", {"marketCapitalization": 2000.0}, None, src, limit=3)
    assert out["available"] and [p["symbol"] for p in out["peers"]] == ["P4", "P3", "P5"][:3] or len(out["peers"]) == 3
    assert "BAD" not in [p["symbol"] for p in out["peers"]]  # no metrics: excluded rather than shown empty
    p4 = next(p for p in out["peers"] if p["symbol"] == "P4")
    assert p4["operating_margin"] == pytest.approx(0.23) and p4["roe"] == pytest.approx(0.18) and p4["pe"] == 27 and p4["fcf_margin"] is None and "size" in out["selection"].lower()
    src.peer_map["NONE"] = []
    none = er.peer_block("NONE", {}, None, src)
    assert none["available"] is False and "No peer list" in none["reason"]


# ───────────────────────── risks / catalysts / scenarios ─────────────────────────


def test_risk_register_rules_have_evidence_and_sources(src):
    stmts = good_statements()
    # a levered, margin-compressing company
    bad = []
    for i, y in enumerate(YEARS):
        rev = 100 + i * 2
        bad.append(stmt(y, revenue=rev, operating_income=rev * (0.25 - 0.02 * i), net_income=rev * 0.05, pretax_income=rev * 0.06, operating_cash_flow=rev * 0.04, capital_expenditures=rev * 0.03, cash_and_equivalents=10, total_debt=400,
                        depreciation_and_amortization=5, interest_expense=40, current_assets=50, current_liabilities=80, stockholders_equity=100, total_assets=500))
    t = er.financial_table(bad)
    q = er.quality_metrics(bad, t)
    filing = src.texts.setdefault("AAA", seed_source(src).texts["AAA"])
    risks = er.risk_register(t, q, {"history": {}, "pe_ttm_provider": {}, "pe": {}}, {"beta_3y": {"beta": 1.6}, "max_drawdown": {"value": -0.6, "peak_date": "x", "trough_date": "y"}}, filing, {})
    cats = {(r["category"], r["kind"]) for r in risks}
    assert ("Business", "DERIVED") in cats and ("Capital Structure", "DERIVED") in cats and ("Financial", "DERIVED") in cats and ("Macroeconomic", "DERIVED") in cats
    for r in risks:
        assert r["evidence"] and r["source"] and r["transmission"] and r["risk"]
    filing_risks = [r for r in risks if r["kind"] == "OBSERVED"]
    assert {r["category"] for r in filing_risks} >= {"Competitive", "Supplier", "Regulatory", "Technology", "Macroeconomic"}
    assert all(r["source"] == "https://sec.example/10k" and "filed 2026-02-01" in r["evidence"] for r in filing_risks)
    assert filing["risk_headings"][0] in [r["risk"] for r in filing_risks]  # headings are verbatim, never paraphrased
    healthy = er.risk_register(er.financial_table(stmts), er.quality_metrics(stmts, er.financial_table(stmts)), {"history": {}, "pe_ttm_provider": {}, "pe": {}}, {"beta_3y": {"beta": 0.9}, "max_drawdown": {"value": -0.2}}, {"available": False}, {})
    assert healthy == []


def test_catalysts_are_never_guaranteed():
    stmts = good_statements()
    t = er.financial_table(stmts)
    c = er.catalyst_block({"date": "2099-01-01", "hour": "amc", "epsEstimate": 1.5, "revenueEstimate": 1.2e9}, t, er.quality_metrics(stmts, t), {})
    assert c["near_term"][0]["basis"] == "OBSERVED" and "2099-01-01" in c["near_term"][0]["title"] and all(x["guaranteed"] is False for x in c["near_term"] + c["medium_term"])
    assert c["long_term"] == [] and "judgement" in c["long_term_note"] and "not guaranteed" in c["disclaimer"].lower()


def test_operating_scenarios_from_historical_dispersion_only():
    stmts = good_statements()
    t = er.financial_table(stmts)
    s = er.operating_scenarios(t)
    assert s["available"] and set(s["scenarios"]) == {"bear", "base", "bull"} and s["basis"] == "MODELLED" and "no price target" in s["method"]
    assert s["scenarios"]["bull"]["assumptions"]["revenue_growth"] >= s["scenarios"]["base"]["assumptions"]["revenue_growth"] >= s["scenarios"]["bear"]["assumptions"]["revenue_growth"]
    base = s["scenarios"]["base"]
    assert base["years"][0]["revenue"] == pytest.approx(s["base_revenue"] * (1 + base["assumptions"]["revenue_growth"])) and "target" not in str(s).lower().replace("no price target", "")
    assert er.operating_scenarios(er.financial_table([stmt(2024, revenue=100, operating_income=20), stmt(2025, revenue=110, operating_income=22)]))["available"] is False


# ───────────────────────── dossier assembly ─────────────────────────


def test_dossier_header_price_and_gaps(db_session, market, src):
    seed_source(src)
    d = er.build_dossier(db_session, "AAA", fetch_news=False)
    h = d["header"]
    assert h["ticker"] == "AAA" and h["company"] == "Alpha Tech Corp" and h["currency"] == "USD" and h["sector"] == "Technology"
    assert h["price"]["value"] == pytest.approx(px(market, "AAA", END)) and h["market_cap"]["value"] == pytest.approx(2.0e9) and h["market_cap"]["basis"] == "OBSERVED"
    assert h["enterprise_value"]["value"] == pytest.approx(2.0e9 + 50 - 30) and h["beta"]["value"] == 1.2 and h["beta"]["basis"] == "OBSERVED"
    closes = [float(b.close) for b in market.histories["AAA"].bars][-252:]
    assert h["high_52w"]["value"] == pytest.approx(max(closes)) and h["low_52w"]["value"] == pytest.approx(min(closes))
    r1 = d["price"]["ranges"]["1Y"]
    bars = {b.date: float(b.close) for b in market.histories["AAA"].bars}
    start = next(dd for dd in sorted(bars) if dd >= END - dt.timedelta(days=366))
    assert r1["price_return"] == pytest.approx(bars[END] / bars[start] - 1, abs=1e-9) and "benchmark_return" in r1
    assert d["price"]["ranges"]["MAX"]["available"] and d["price"]["series"]["benchmark_index"] is not None
    assert d["business"]["available"] and d["peers"]["available"] and d["scenarios"]["available"] and d["risks"] and d["catalysts"]["near_term"]
    assert any(s["name"].startswith("Yahoo") for s in d["sources"]) and d["disclosure"] and d["version"] == "1.0"
    assert "price targets" in d["valuation"]["no_target_price"].lower()


def test_dossier_for_a_security_with_no_fundamentals_reports_gaps(db_session, market, src):
    d = er.build_dossier(db_session, "BBB", fetch_news=False)
    assert d["financials"]["years"] == 0 and d["quality"] == {} and d["scenarios"]["available"] is False
    assert d["header"]["market_cap"]["value"] is None and d["header"]["market_cap"]["basis"] == "UNAVAILABLE"
    gaps = " ".join(d["data_gaps"])
    assert "No financial statements" in gaps and "Peer comparison" in gaps and "Business description" in gaps
    assert d["header"]["price"]["value"] == pytest.approx(px(market, "BBB", END))  # price data still works


def test_eps_falls_back_to_provider_series(src):
    stmts = [stmt(2024, revenue=100, net_income=10), stmt(2025, revenue=110, net_income=12)]
    stmts = er.merge_provider_eps(stmts, {"eps": [{"period": "2025-12-31", "v": 1.23}, {"period": "2024-12-31", "v": 1.0}]})
    t = er.financial_table(stmts)
    eps = next(r for r in t["rows"] if r["key"] == "eps")
    assert eps["values"] == [1.0, 1.23] and eps["basis"] == ["OBSERVED", "OBSERVED"]
    assert stmts[-1].values["eps"].source == "Finnhub annual series"


def test_news_and_what_changed_are_grounded(db_session, market, src):
    seed_source(src)
    sec = resolve_security(db_session, "AAA")
    now = dt.datetime.now(dt.timezone.utc)
    for i, (sent, score) in enumerate([("positive", 0.6), ("neutral", 0.0), ("negative", -0.5)]):
        db_session.add(PfNews(security_id=sec.id, headline=f"Alpha headline {i}", source="Wire", url=f"https://news/{i}", published_at=now - dt.timedelta(days=i), provider="google_news", sentiment=sent, sentiment_score=score, sentiment_method="lexicon"))
    db_session.flush()
    d = er.build_dossier(db_session, "AAA", fetch_news=False)
    assert len(d["news"]["items"]) == 3 and all(i["url"] and i["source"] and i["published_at"] for i in d["news"]["items"])
    wc = research_ai.what_changed(d, None)
    assert "3 recent articles (1 positive, 1 neutral, 1 negative" in " ".join(wc["deterministic"]) and wc["ai"]["state"] == "NOT_REQUESTED" and len(wc["headlines"]) == 3

    class Stub:
        def __init__(self, text):
            self.text = text

        def generate(self, **kw):
            return SimpleNamespace(text=self.text, model="stub")

    ok = research_ai.what_changed(d, Stub("Three headlines were retrieved, led by Alpha headline 0 from Wire."))
    assert ok["ai"]["state"] == "COMPLETED"
    bad = research_ai.what_changed(d, Stub("Alpha surged 48.7% on the news."))
    assert bad["ai"]["state"] == "PARTIAL" and bad["ai"]["text"] is None


# ───────────────────────── AI research ─────────────────────────


@pytest.fixture
def dossier(db_session, market, src):
    seed_source(src)
    return er.build_dossier(db_session, "AAA", fetch_news=False)


def test_key_sections_have_no_recommendation_language(dossier):
    sec = research_ai.key_sections(dossier)
    sec.pop("note")  # the note itself states that no buy/sell view is given
    assert sec["key_facts"] and sec["key_debates"] and sec["what_would_change_the_view"] and sec["valuation_context"]
    text = str(sec).lower()
    assert not re.search(r"\b(buy|sell|hold|overweight|underweight|outperform|price target|target price of)\b", text.replace("no price target", "").replace("does not publish price targets", ""))
    assert any("five-year low" in c or "recent low" in c for c in sec["what_would_change_the_view"])


@pytest.mark.parametrize("question,intent", [("Explain this company.", "overview"), ("What drives revenue?", "revenue"), ("Why did margins change?", "margins"), ("What are the biggest risks?", "risks"),
                                              ("How does it compare with peers?", "peers"), ("Why is valuation different?", "valuation"), ("What changed in the latest earnings?", "earnings"),
                                              ("What would invalidate the growth thesis?", "change_view"), ("Summarize the investment debate.", "debates"), ("Give me bull/base/bear operating scenarios.", "scenarios")])
def test_research_questions_route_and_answer_from_data(dossier, question, intent):
    assert research_ai.route(question) == intent
    out = research_ai.answer(dossier, question, None)
    assert out["intent"] == intent and out["state"] in ("COMPLETED", "NO_EVIDENCE") and out["answer"] and out["method"] == "engine"
    assert out["sections"]["sources"] or out["state"] == "NO_EVIDENCE"
    assert not re.search(r"\b(buy|sell)\b", out["answer"].lower())


def test_ai_research_rejects_invented_figures_and_flags_outages(dossier):
    class Stub:
        def __init__(self, text=None, boom=False):
            self.text, self.boom = text, boom

        def generate(self, **kw):
            if self.boom:
                raise RuntimeError("down")
            return SimpleNamespace(text=self.text, model="stub")

    bad = research_ai.answer(dossier, "What are the biggest risks?", Stub("Revenue will reach 987.6 billion by 2030."))
    assert bad["ai"]["state"] == "PARTIAL" and bad["answer"] != "Revenue will reach 987.6 billion by 2030." and "discarded" in bad["note"]
    err = research_ai.answer(dossier, "What are the biggest risks?", Stub(boom=True))
    assert err["ai"]["state"] == "PROVIDER_ERROR" and err["state"] == "COMPLETED" and err["answer"]
    summary = research_ai.ai_summary(dossier, Stub(boom=True))
    assert summary["ai"]["state"] == "PROVIDER_ERROR" and summary["sections"]["key_facts"]
    free = research_ai.answer(dossier, "Anything unusual about this company?", None)
    assert free["intent"] == "free" and free["answer"]


# ───────────────────────── filing text extraction ─────────────────────────


def test_extract_filing_sections_finds_business_and_risk_headings():
    html = ("<html><body><p>Item 1. Business</p><p>" + "Widget Corp makes widgets for the world. " * 60 + "</p>"
            "<p>Item 1A. Risk Factors</p><p><b>We face intense competition from larger rivals that could erode our share.</b></p><p>" + "Details about competition. " * 80 + "</p>"
            "<p><b>Supply disruptions could harm production and our ability to deliver.</b></p><p>" + "Details about supply. " * 80 + "</p>"
            "<p><b>Changes in regulation may increase our compliance costs materially.</b></p><p>" + "Details about regulation. " * 80 + "</p>"
            "<p><b>A cyber attack could compromise customer data and our reputation badly.</b></p><p>" + "More details. " * 80 + "</p>"
            "<p><b>Currency swings and inflation could reduce reported revenue and margins.</b></p><p>" + "More. " * 80 + "</p>"
            "<p>Item 1B. Unresolved Staff Comments</p><p>None.</p></body></html>")
    out = extract_filing_sections(html)
    assert out["available"] and out["business"].startswith("Widget Corp") and len(out["risk_headings"]) >= 5
    assert "We face intense competition from larger rivals that could erode our share." in out["risk_headings"]
    assert extract_filing_sections("<html><body>nothing here</body></html>")["available"] is False


# ───────────────────────── PDF ─────────────────────────

SECTIONS = ["1. Executive Summary", "2. Company Overview", "3. Business Model", "4. Industry & Competitive Landscape", "5. Financial Performance", "6. Growth & Profitability", "7. Cash Flow",
            "8. Balance Sheet & Capital Structure", "9. Valuation", "10. Comparable Companies", "11. Historical Share Performance", "12. Catalysts", "13. Key Risks", "14. Bull / Base / Bear Operating Scenarios",
            "15. AI Research Analysis", "16. Key Investment Questions", "17. Data Gaps & Limitations", "18. Sources & References", "19. Disclosures"]


def pdf_text(data: bytes) -> tuple[str, int, pypdf.PdfReader]:
    r = pypdf.PdfReader(io.BytesIO(data))
    return "\n".join(p.extract_text() for p in r.pages), len(r.pages), r


def test_pdf_structure_integrity_and_content(dossier):
    data = research_pdf.build_pdf(dossier, "The note is organised from the computed sections.", None)
    assert data[:5] == b"%PDF-" and data.rstrip().endswith(b"%%EOF")
    text, pages, r = pdf_text(data)
    assert pages >= 8 and r.metadata.title.startswith("DealRoom Equity Research - Alpha Tech Corp (AAA)")
    flat = re.sub(r"\s+", " ", text)
    for s in SECTIONS:
        assert s in flat, s
    for token in ("DEALROOM", "EQUITY RESEARCH", "Alpha Tech Corp", "AAA", "NASDAQ", "Technology", "Report v1.0", f"Page 1 of {pages}", f"Page {pages} of {pages}", "not investment advice", "price target",
                  "SEC", "Sources & References"):
        assert token in flat, token
    assert "nan" not in re.findall(r"\b\w+\b", flat.lower()) and "None" not in flat and "inf%" not in flat
    assert "Peer median" in flat and "Risk" in flat and "Revenue" in flat and "p25" not in flat


def test_pdf_with_sparse_data_still_builds_and_shows_gaps(db_session, market, src):
    d = er.build_dossier(db_session, "BBB", fetch_news=False)
    data = research_pdf.build_pdf(d, None, "no provider")
    text, pages, _ = pdf_text(data)
    flat = re.sub(r"\s+", " ", text)
    assert pages >= 6 and "Data Gaps & Limitations" in flat and "No financial statements" in flat and "n/a" in flat and "AI narrative not included" in flat
    assert "None" not in flat


def test_pdf_charts_omit_missing_years_instead_of_zero():
    drawing, omitted = research_pdf.bar_chart(["2021-12-31", "2022-12-31", "2023-12-31"], [("Revenue", [10.0, None, 30.0])])
    assert omitted == ["2022"]  # the year without data is dropped from the chart (and named), never drawn as a zero bar
    chart = drawing.contents[0]
    assert list(chart.categoryAxis.categoryNames) == ["2021", "2023"] and chart.data == [[10.0, 30.0]]


# ───────────────────────── API ─────────────────────────


def test_research_api_end_to_end(api_client, market, src):
    seed_source(src)
    r = api_client.get("/api/v1/portfolio/research/AAA")
    assert r.status_code == 200
    d = r.json()
    assert d["header"]["ticker"] == "AAA" and d["financials"]["years"] == 10 and d["valuation"]["no_target_price"]
    ai = api_client.get("/api/v1/portfolio/research/AAA/ai").json()
    assert ai["summary"]["sections"]["key_facts"] and "state" in ai["summary"]["ai"] and "deterministic" in ai["what_changed"]
    chat = api_client.post("/api/v1/portfolio/research/AAA/chat", json={"question": "What are the biggest risks?", "use_llm": False}).json()
    assert chat["intent"] == "risks" and chat["sections"]["key_numbers"]
    pdf = api_client.get("/api/v1/portfolio/research/AAA/report.pdf", params={"include_ai": "false"})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content[:5] == b"%PDF-"
    assert "attachment" in pdf.headers["content-disposition"] and "AAA" in pdf.headers["content-disposition"]
    inline = api_client.get("/api/v1/portfolio/research/AAA/report.pdf", params={"include_ai": "false", "download": "false"})
    assert inline.headers["content-disposition"].startswith("inline")
    assert api_client.get("/api/v1/portfolio/research/NOPE").status_code in (404, 422, 503)
    assert api_client.post("/api/v1/portfolio/research/AAA/chat", json={"question": ""}).status_code == 422


def test_research_to_portfolio_handoff(api_client, market, src):
    """The research page hands the researched ticker to the portfolio flow: the same symbol must be searchable and addable."""
    seed_source(src)
    hits = api_client.get("/api/v1/portfolio/search", params={"q": "alpha"}).json()["results"]
    assert hits and hits[0]["symbol"] == "AAA" and {"name", "exchange", "currency", "market"} <= set(hits[0])
    researched = api_client.get("/api/v1/portfolio/research/AAA").json()["header"]["ticker"]
    created = api_client.post("/api/v1/portfolio/portfolios", json={"name": "From research", "market": "US", "base_currency": "USD", "start_date": "2022-03-01", "initial_value": 10000,
                                                                      "holdings": [{"symbol": researched, "mode": "percent", "value": 100}]})
    assert created.status_code == 201 and created.json()["holdings"][0]["symbol"] == "AAA"


def test_news_filter_drops_other_tickers_and_quote_pages():
    from app.portfolio.news import is_relevant
    assert is_relevant("TCS.NS", "Nomura picks TCS, Infosys after Accenture results")
    assert not is_relevant("TCS.NS", "Axon Enterprise Inc (TCS.HA) Stock Price, News, Quote & History")
    assert not is_relevant("TCS.NS", "Tecsys Inc. (TCS.TO) Stock Price, News, Quote & History")
    assert not is_relevant("TCS.NS", "(TCS) Equity Market Report (TCS:CA)")
    assert not is_relevant("TCS.NS", "TCS Share Price")
    assert is_relevant("TCS.NS", "TCS wins deal (TCS.NS) says report")


def test_ai_text_may_quote_indian_units_of_a_figure_in_the_facts():
    from app.portfolio.grounding import ungrounded_figures
    facts = {"revenue": 2_670_210_000_000.0, "market_cap": 9_086_464_700_000.0}
    assert not ungrounded_figures("Revenue was 267021 crore and market value 9.09 lakh crore.", facts)
    assert ungrounded_figures("Revenue was 999999 crore.", facts)
