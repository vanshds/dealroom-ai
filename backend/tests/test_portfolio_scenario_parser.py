"""Scenario parser: natural language -> structured variables. No market data involved."""

from app.portfolio import scenario_parser as sp
from app.portfolio.scenario_parser import parse_scenario

HOLDINGS = [{"symbol": "AMZN", "name": "Amazon.com, Inc."}, {"symbol": "GOOGL", "name": "Alphabet Inc."}, {"symbol": "MSFT", "name": "Microsoft Corporation"}, {"symbol": "ABT", "name": "Abbott Laboratories"}]


def test_covid_is_a_historical_event():
    p = parse_scenario("What if another COVID-like pandemic happens?", HOLDINGS)
    assert p.kind == sp.HISTORICAL_EVENT and p.event_keys == ["covid"] and p.mechanisms and not p.shocks
    assert p.as_dict()["mechanisms_note"].startswith("Qualitative")


def test_other_historical_events():
    assert parse_scenario("What if the 2008 financial crisis repeats?", HOLDINGS).event_keys == ["gfc_2008"]
    assert parse_scenario("another dot-com crash", HOLDINGS).event_keys == ["dotcom"]
    assert parse_scenario("a repeat of the 2022 rate shock", HOLDINGS).event_keys == ["rate_shock_2022"]
    assert parse_scenario("what if there is a stock market crash?", HOLDINGS).event_keys == ["generic_crash"]


def test_sector_and_index_are_market_shocks():
    p = parse_scenario("What if technology stocks fall 15%?", HOLDINGS)
    assert p.kind == sp.MARKET_SHOCK and (p.shocks[0].target_type, p.shocks[0].target, p.shocks[0].magnitude) == ("sector", "Technology", -0.15)
    q = parse_scenario("What if the S&P 500 falls 20%?", HOLDINGS)
    assert q.kind == sp.MARKET_SHOCK and (q.shocks[0].target, q.shocks[0].magnitude) == ("^GSPC", -0.20)


def test_single_stock_and_custom_assumptions():
    p = parse_scenario("What if NVIDIA falls 30%?", HOLDINGS)
    assert p.kind == sp.CUSTOM and (p.shocks[0].target, p.shocks[0].magnitude) == ("NVDA", -0.30)
    c = parse_scenario("Amazon -20%, Google +10%, S&P 500 -15%", HOLDINGS)
    assert c.kind == sp.CUSTOM
    assert {(s.target, s.magnitude) for s in c.shocks} == {("AMZN", -0.20), ("GOOGL", 0.10), ("^GSPC", -0.15)}


def test_two_companies_share_a_magnitude():
    p = parse_scenario("What if Amazon and Google fall 10%?", HOLDINGS)
    assert {(s.target, s.magnitude) for s in p.shocks} == {("AMZN", -0.10), ("GOOGL", -0.10)}


def test_macro_scenarios():
    r = parse_scenario("What if US interest rates rise by 2%?", HOLDINGS)
    assert r.kind == sp.MACRO and r.macro == {"variable": "rates", "magnitude": 2.0, "unit": "pp"}  # 2% on rates means 2 percentage points
    assert parse_scenario("rates go up 200bp", HOLDINGS).macro["magnitude"] == 2.0
    assert parse_scenario("What if oil prices double?", HOLDINGS).macro == {"variable": "oil", "magnitude": 1.0, "unit": "pct"}
    rec = parse_scenario("What if India enters a recession?", HOLDINGS)
    assert rec.kind == sp.MACRO and rec.region == "IN" and set(rec.event_keys) >= {"covid", "gfc_2008"}
    assert parse_scenario("inflation rises sharply", HOLDINGS).macro["variable"] == "inflation"


def test_government_policy_for_ev_is_recognised():
    p = parse_scenario("What if gov releases scheme for ev", HOLDINGS)
    assert p.kind == sp.MACRO and p.macro["variable"] == "ev_policy"
    assert p.mechanisms and any("government" in m.lower() or "subsidy" in m.lower() or "policy" in m.lower() for m in p.mechanisms)
    assert parse_scenario("government EV subsidy program", HOLDINGS).macro["variable"] == "ev_policy"


def test_company_scenarios():
    a = parse_scenario("What if Amazon records its highest-ever revenue next quarter?", HOLDINGS)
    assert a.kind == sp.COMPANY and a.company["symbol"] == "AMZN" and a.company["metric"] == "revenue" and a.company["direction"] == "beat" and a.company["magnitude_pct"] is None
    b = parse_scenario("What if Amazon beats revenue expectations by 15%?", HOLDINGS)
    assert b.kind == sp.COMPANY and b.company["magnitude_pct"] == 0.15 and b.company["direction"] == "beat"
    m = parse_scenario("What if Microsoft misses earnings by 10%?", HOLDINGS)
    assert m.company["symbol"] == "MSFT" and m.company["direction"] == "miss" and m.company["magnitude_pct"] == 0.10


def test_unparseable_is_unsupported_and_invents_nothing():
    p = parse_scenario("hello there nothing", HOLDINGS)
    assert p.kind == sp.UNSUPPORTED and p.unsupported and not p.shocks and not p.event_keys
    assert parse_scenario("", HOLDINGS).kind == sp.UNSUPPORTED


def test_missing_direction_is_flagged_not_hidden():
    p = parse_scenario("Amazon 20%", HOLDINGS)
    assert p.shocks[0].magnitude == -0.20 and p.shocks[0].direction_assumed and any("No direction" in n for n in p.notes)


class _FakeLLM:
    def __init__(self, out):
        self.out = out

    def generate_structured(self, **kw):
        return self.out


def test_llm_fallback_is_validated():
    ok = sp._LLMScenario(kind="historical_event", event_keys=["covid"])
    p = parse_scenario("a global health emergency like the one in 2020s", HOLDINGS, llm=_FakeLLM(ok))
    assert p.kind == sp.HISTORICAL_EVENT and p.method == "llm" and p.event_keys == ["covid"]
    bad = sp._LLMScenario(kind="historical_event", event_keys=["atlantis_sinks"])
    assert parse_scenario("zorblax event", HOLDINGS, llm=_FakeLLM(bad)).kind == sp.UNSUPPORTED
    wild = sp._LLMScenario(kind="custom", shocks=[sp._LLMShock(target_type="index", target="^GSPC", magnitude_pct=-5000)])
    assert parse_scenario("zorblax event", HOLDINGS, llm=_FakeLLM(wild)).kind == sp.UNSUPPORTED
