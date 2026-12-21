"""Stress Lab engine: historical analogues, custom shocks, market/macro/company scenarios, grounding and gaps."""

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from tests._pf_market import END, build_market, px

from app.portfolio import company_events, historical_scenario_matcher as hsm, scenario_engine as se, service
from app.portfolio.market_data import ProviderUnavailableError
from app.portfolio.numeric import ols
from app.portfolio.risk_advanced import active_stats, risk_contributions, systematic_split
from app.portfolio.schemas import PortfolioCreate

D = dt.date


def make_portfolio(db, holdings=(("AAA", 50), ("BBB", 30), ("ZZZ", 20)), name="Stress P"):
    payload = {"name": name, "market": "US", "base_currency": "USD", "start_date": D(2022, 3, 1), "initial_value": 1_000_000, "mode": "mock",
               "holdings": [{"symbol": s, "mode": "percent", "value": w} for s, w in holdings]}
    portfolio, _ = service.create_portfolio(db, PortfolioCreate(**payload))
    return portfolio


@pytest.fixture
def market(isolated_market_data):
    build_market(isolated_market_data)
    return isolated_market_data


def weights(result):
    return {h["symbol"]: h["weight"] for h in result["holding_impacts"]}


# ───────────────────────── historical analogue (COVID) ─────────────────────────


def test_covid_analogue_uses_actual_prices(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)
    assert r["supported"] and r["scenario"]["kind"] == "historical_event" and r["headline"]["statement"] == "Historical analogue — not a forecast."
    a = r["analogues"][0]
    assert (a["start"], a["end"]) == ("2020-02-19", "2020-03-23") and a["anchor_check"]["ok"]
    sp = next(i for i in a["indices"] if i["symbol"] == "^GSPC")
    assert sp["return"] == pytest.approx(2237.40 / 3386.15 - 1, abs=1e-6)
    rows = {h["symbol"]: h for h in a["holdings"]}
    assert rows["AAA"]["basis"] == "OBSERVED" and rows["AAA"]["return"] == pytest.approx(90 / 150 - 1, abs=1e-6)
    assert rows["BBB"]["return"] == pytest.approx(51 / 60 - 1, abs=1e-6)
    # ZZZ did not trade in 2020: a labelled sector-ETF proxy (XLY), never an invented price
    assert rows["ZZZ"]["basis"] == "PROXY" and rows["ZZZ"]["return"] == pytest.approx(95 / 130 - 1, abs=1e-6) and "XLY" in rows["ZZZ"]["note"]
    w = weights(r)
    expected = w["AAA"] * (90 / 150 - 1) + w["BBB"] * (51 / 60 - 1) + w["ZZZ"] * (95 / 130 - 1)
    pi = r["portfolio_impact"]
    assert pi["change_pct"] == pytest.approx(expected, abs=1e-6)
    assert pi["scenario_value"] == pytest.approx(pi["current_value"] * (1 + expected), rel=1e-9)
    assert pi["coverage"]["weight_covered"] == pytest.approx(1.0)
    sectors = {s["sector"]: s["return"] for s in a["sectors"]}
    assert sectors["Technology"] == pytest.approx(70 / 100 - 1, abs=1e-6) and sectors["Healthcare"] == pytest.approx(84 / 105 - 1, abs=1e-6)
    assert "Technology" in {s["sector"] for s in a["sectors"]} and a["worst_contributors"][0]["symbol"] == "AAA"
    assert r["uncertainty"]["modelled"] and r["why"]["mechanisms"]


def test_other_analogue_events_are_measured_from_data(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if the 2022 rate shock repeats?", use_llm=False)
    a = r["analogues"][0]
    assert a["name"].startswith("2022") and next(i for i in a["indices"] if i["symbol"] == "^GSPC")["return"] == pytest.approx(3577.03 / 4796.56 - 1, abs=1e-6)
    rows = {h["symbol"]: h for h in a["holdings"]}
    assert rows["ZZZ"]["basis"] == "OBSERVED" and rows["ZZZ"]["return"] == pytest.approx(35 / 61 - 1, abs=1e-6)  # ZZZ existed in 2022


def test_recession_returns_multiple_analogues_with_range_and_median(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if the US enters a recession?", use_llm=False)
    names = [a["key"] for a in r["analogues"]]
    assert "covid" in names and len(names) >= 2
    pi = r["portfolio_impact"]
    usable = [a["portfolio"]["return"] for a in r["analogues"] if a["portfolio"]["return"] is not None and a["portfolio"]["covered_weight"] >= 0.5]
    assert pi["analogues_used"] == len(usable)
    if len(usable) > 1:
        assert pi["range"]["low_pct"] == pytest.approx(min(usable)) and pi["range"]["high_pct"] == pytest.approx(max(usable)) and "median" in pi["range"]["statistic"]


def test_anchor_check_flags_a_window_that_did_not_decline(db_session, market):
    p = make_portfolio(db_session)
    state = se.build_state(db_session, p)
    cache = hsm.FrameCache(db_session, None, "USD")
    a = hsm.compute_analogue(cache, state, {"key": "x", "name": "rising window", "start": D(2024, 1, 2), "end": END, "source": "catalogue"})
    assert a["anchor_check"]["ok"] is False and "caution" in a["anchor_check"]["message"]


# ───────────────────────── gaps, no fabrication ─────────────────────────


def test_unavailable_holding_is_excluded_not_invented(db_session, isolated_market_data):
    build_market(isolated_market_data, only={"AAA", "BBB", "ZZZ", "^IXIC"})  # no S&P, no sector ETFs
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)
    rows = {h["symbol"]: h for h in r["analogues"][0]["holdings"]}
    assert rows["ZZZ"]["basis"] == "UNAVAILABLE" and rows["ZZZ"]["return"] is None
    pi = r["portfolio_impact"]
    w = weights(r)
    covered = w["AAA"] + w["BBB"]
    assert pi["coverage"]["weight_covered"] == pytest.approx(covered)
    assert pi["change_pct"] == pytest.approx((w["AAA"] * (90 / 150 - 1) + w["BBB"] * (51 / 60 - 1)) / covered, abs=1e-6)
    assert "excluded rather than assumed" in pi["reason"] and any("ZZZ" in u for u in r["uncertainty"]["unavailable"])


def test_less_than_half_coverage_gives_no_headline_figure(db_session, isolated_market_data):
    build_market(isolated_market_data, only={"AAA", "BBB", "ZZZ", "^IXIC"})
    p = make_portfolio(db_session, (("AAA", 20), ("BBB", 10), ("ZZZ", 70)), name="Mostly ZZZ")
    r = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)
    pi = r["portfolio_impact"]
    assert pi["change_pct"] is None and pi["scenario_value"] is None and "less than" in pi["reason"] or "No analogue" in pi["reason"]


def test_provider_outage_is_reported_not_crashed(db_session, market):
    p = make_portfolio(db_session)
    market.fail_with = ProviderUnavailableError("offline")
    r = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)
    assert r["supported"] and r["portfolio_impact"]["change_pct"] is None and r["portfolio_impact"]["reason"]


def test_unsupported_scenario_has_no_numbers(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "purple monkey dishwasher", use_llm=False)
    assert r["supported"] is False and r["reason"] and "portfolio_impact" not in r


# ───────────────────────── custom shocks ─────────────────────────


def test_custom_direct_shock_is_deterministic(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "", custom_shocks=[{"target": "AAA", "pct": -20}], use_llm=False)
    assert r["scenario"]["kind"] == "custom" and r["headline"]["basis"] == "ASSUMED"
    rows = {h["symbol"]: h for h in r["holding_impacts"]}
    assert rows["AAA"]["impact_pct"] == -0.2 and rows["AAA"]["basis"] == "ASSUMED"
    assert rows["BBB"]["impact_pct"] == 0.0 and "assumed unaffected" in rows["BBB"]["note"]
    w = weights(r)
    pi = r["portfolio_impact"]
    assert pi["change_pct"] == pytest.approx(-0.2 * w["AAA"], abs=1e-9)
    assert pi["change_abs"] == pytest.approx(pi["current_value"] * -0.2 * w["AAA"], rel=1e-9)
    assert rows["AAA"]["impact_value"] == pytest.approx(w["AAA"] * pi["current_value"] * -0.2, rel=1e-9)


def test_custom_natural_language_mixed_shocks_use_beta_for_the_rest(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "Alpha -20%, Beta +10%, S&P 500 -15%", use_llm=False)
    rows = {h["symbol"]: h for h in r["holding_impacts"]}
    assert rows["AAA"]["impact_pct"] == -0.2 and rows["BBB"]["impact_pct"] == 0.1
    # ZZZ is not named: it moves with the S&P through its own historical beta
    spr = pd.Series({b.date: float(b.close) for b in market.histories["^GSPC"].bars})
    zr = pd.Series({b.date: float(b.close) for b in market.histories["ZZZ"].bars})
    fit = ols(zr.pct_change().dropna().iloc[-1260:].rename(lambda d: pd.Timestamp(d)), spr.pct_change().dropna().rename(lambda d: pd.Timestamp(d)))
    assert rows["ZZZ"]["basis"] == "MODELLED" and rows["ZZZ"]["impact_pct"] == pytest.approx(max(fit["beta"] * -0.15, -1.0), abs=1e-9)
    assert rows["ZZZ"]["beta"] == pytest.approx(fit["beta"])


def test_spillover_is_opt_in(db_session, market):
    p = make_portfolio(db_session)
    direct = se.run_stress(db_session, p, "", custom_shocks=[{"target": "AAA", "pct": -20}], use_llm=False)
    assert {h["symbol"]: h["impact_pct"] for h in direct["holding_impacts"]}["BBB"] == 0.0
    spill = se.run_stress(db_session, p, "", custom_shocks=[{"target": "AAA", "pct": -20}], spillover=True, use_llm=False)
    bbb = next(h for h in spill["holding_impacts"] if h["symbol"] == "BBB")
    assert bbb["basis"] in ("MODELLED", "UNAVAILABLE") and "AAA" in bbb["note"]  # either a stated beta or an explicit lack of a meaningful link


def test_shock_on_unheld_stock_has_no_direct_effect(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "", custom_shocks=[{"target": "NVDA", "pct": -30}, {"target": "AAA", "pct": -10}], use_llm=False)
    assert any("not held" in n for n in r["scenario"]["notes"])


# ───────────────────────── market / macro ─────────────────────────


def test_sector_shock_uses_sector_beta_and_finds_sector_analogues(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if technology stocks fall 15%?", use_llm=False)
    assert r["scenario"]["kind"] == "market_shock" and r["headline"]["basis"] == "MODELLED"
    rows = {h["symbol"]: h for h in r["holding_impacts"]}
    xr = pd.Series({pd.Timestamp(b.date): float(b.close) for b in market.histories["XLK"].bars}).pct_change().dropna()
    ar = pd.Series({pd.Timestamp(b.date): float(b.close) for b in market.histories["AAA"].bars}).pct_change().dropna().iloc[-1260:]
    fit = ols(ar, xr)
    assert rows["AAA"]["basis"] == "MODELLED" and rows["AAA"]["impact_pct"] == pytest.approx(max(fit["beta"] * -0.15, -1.0), abs=1e-9)
    assert r["analogues"] and all(a["source"] == "data-derived" and a["anchor_check"]["ok"] for a in r["analogues"])
    assert any("Technology decline" in a["name"] for a in r["analogues"])
    assert any("classified" in n for n in r["scenario"]["notes"])  # states which holdings are in the sector


def test_index_shock_translates_through_beta(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if the S&P 500 falls 20%?", use_llm=False)
    rows = {h["symbol"]: h for h in r["holding_impacts"]}
    assert all(h["basis"] == "MODELLED" for h in rows.values())
    assert all(h["impact_pct"] == pytest.approx(max(h["beta"] * -0.2, -1.0)) for h in rows.values())
    w = weights(r)
    assert r["portfolio_impact"]["change_pct"] == pytest.approx(sum(w[s_] * rows[s_]["impact_pct"] for s_ in rows), abs=1e-9)
    assert any("S&P 500 decline" in a["name"] for a in r["analogues"])


def test_rate_scenario_finds_real_rate_windows_and_reports_sensitivity_honestly(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if US interest rates rise by 2%?", use_llm=False)
    assert r["scenario"]["kind"] == "macro" and r["scenario"]["parsed"]["macro"]["magnitude"] == 2.0
    assert r["analogues"] and any(a["end"].startswith("2022") for a in r["analogues"])
    assert "10Y yield" in r["analogues"][0]["name"] and r["analogues"][0]["source"] == "data-derived"
    fac = r["sensitivity"]["rates"]
    assert "available" in fac and (not fac["available"] or "reliability" in fac)


def test_oil_doubling_finds_oil_rallies(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if oil prices double?", use_llm=False)
    assert r["analogues"] and "WTI crude" in r["analogues"][0]["name"]


# ───────────────────────── company-specific ─────────────────────────


def _earnings_events(n: int, symbol="AAA"):
    out, d = [], D(2019, 9, 4)
    for _ in range(n):
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        out.append(company_events.EarningsEvent(d, dt.datetime(d.year, d.month, d.day, 21, 30, tzinfo=dt.timezone.utc)))  # after the US close in both EST and EDT
        d += dt.timedelta(days=91)
    return out


def _next_bday(d):
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def test_company_scenario_uses_historical_earnings_reactions(db_session, market):
    events = _earnings_events(14)
    src = company_events.MockEarningsSource()
    src.event_map["AAA"] = events
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if Alpha beats revenue expectations by 15%?", use_llm=False, earnings_source=src)
    assert r["scenario"]["kind"] == "company"
    ce = r["company_events"]
    expected = [px(market, "AAA", _next_bday(e.date)) / px(market, "AAA", e.date) - 1 for e in events if _next_bday(e.date) <= END]
    assert ce["available"] and ce["distribution"]["n"] == len(expected)
    assert ce["distribution"]["median"] == pytest.approx(float(np.median(expected)), abs=1e-9)
    assert ce["events"][-1]["reaction"] == pytest.approx(expected[-1], abs=1e-9) and ce["events"][-1]["timing"] == "after_close"
    assert ce["conditioning"]["available"] is False and "unconditional" in ce["conditioning"]["reason"]
    w = weights(r)["AAA"]
    pi = r["portfolio_impact"]
    assert pi["change_pct"] == pytest.approx(w * float(np.median(expected)), abs=1e-9)
    assert pi["range"]["low_pct"] == pytest.approx(w * float(np.percentile(expected, 25)), abs=1e-9)
    assert pi["range"]["statistic"].startswith("interquartile")
    assert any("size of a future surprise" in a for a in r["uncertainty"]["assumed"])


def test_company_with_too_few_events_gives_no_impact(db_session, market):
    src = company_events.MockEarningsSource()
    src.event_map["AAA"] = _earnings_events(3)
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if Alpha misses earnings by 10%?", use_llm=False, earnings_source=src)
    pi = r["portfolio_impact"]
    assert pi["change_pct"] is None and pi["reason"] and r["company_events"]["notes"]


def test_company_not_held_has_zero_direct_effect(db_session, market):
    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if Apple misses earnings by 10%?", use_llm=False)
    assert r["portfolio_impact"]["change_pct"] == 0.0 and "not held" in r["portfolio_impact"]["reason"]


def test_indian_company_without_earnings_dates_says_so(market):
    out = company_events.study("TCS.NS", pd.DataFrame({"close": [1.0]}, index=pd.to_datetime(["2024-01-01"])), None, company_events.MockEarningsSource())
    assert out["available"] is False and "No earnings-release dates" in out["reason"]


def test_eps_surprise_conditioning_needs_a_defensible_sample(market):
    events = _earnings_events(12)
    src = company_events.MockEarningsSource()
    src.event_map["AAA"] = events
    frame = pd.DataFrame({"close": [float(b.close) for b in market.histories["AAA"].bars]}, index=pd.to_datetime([b.date for b in market.histories["AAA"].bars]))
    src.surprise_map["AAA"] = [{"period": (e.date - dt.timedelta(days=40)).isoformat(), "surprise_pct": 5.0, "actual": 1, "estimate": 1} for e in events[-4:]]
    out = company_events.study("AAA", frame, None, src, "beat")
    assert sum(1 for e in out["events"] if e["eps_surprise_pct"] is not None) == 4
    assert out["conditioning"]["available"] is False  # 4 < 8
    src.surprise_map["AAA"] = [{"period": (e.date - dt.timedelta(days=40)).isoformat(), "surprise_pct": 5.0, "actual": 1, "estimate": 1} for e in events]
    assert company_events.study("AAA", frame, None, src, "beat")["conditioning"]["available"] is True


# ───────────────────────── AI grounding ─────────────────────────


class StubLLM:
    def __init__(self, text):
        self.text = text

    def generate(self, **kw):
        return SimpleNamespace(text=self.text, model="stub")


def test_ai_explanation_is_grounded_or_rejected(db_session, market):
    p = make_portfolio(db_session)
    base = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)
    pct = base["portfolio_impact"]["change_pct"]
    good = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", llm=StubLLM(f"Historical evidence suggests a move of {pct * 100:.1f}% in the comparable period."))
    assert good["why"]["ai"]["state"] == "COMPLETED" and "Historical evidence" in good["why"]["ai"]["text"]
    bad = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", llm=StubLLM("The portfolio will fall 87.3% and recover 412% by June."))
    assert bad["why"]["ai"]["state"] == "PARTIAL" and bad["why"]["ai"]["text"] is None
    # the deterministic numbers are untouched by whatever the AI says
    assert bad["portfolio_impact"]["change_pct"] == pytest.approx(pct)
    assert se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", use_llm=False)["why"]["ai"]["state"] == "NOT_REQUESTED"


def test_ai_provider_error_is_visible(db_session, market):
    class Boom:
        def generate(self, **kw):
            raise RuntimeError("quota")

    p = make_portfolio(db_session)
    r = se.run_stress(db_session, p, "What if another COVID-like pandemic happens?", llm=Boom())
    assert r["why"]["ai"]["state"] == "PROVIDER_ERROR" and r["portfolio_impact"]["change_pct"] is not None


# ───────────────────────── CFA-style analytics ─────────────────────────


def test_risk_contributions_sum_to_portfolio_volatility():
    rng = np.random.default_rng(7)
    base = rng.normal(0, 0.01, 400)
    df = pd.DataFrame({"A": base + rng.normal(0, 0.004, 400), "B": 0.5 * base + rng.normal(0, 0.012, 400), "C": rng.normal(0, 0.009, 400)}, index=pd.bdate_range("2023-01-02", periods=400))
    w = {"A": 0.5, "B": 0.3, "C": 0.2}
    out = risk_contributions(df, w)
    assert out["available"]
    assert sum(h["contribution_to_volatility"] for h in out["holdings"]) == pytest.approx(out["portfolio_volatility"], rel=1e-9)
    assert sum(h["pct_of_risk"] for h in out["holdings"]) == pytest.approx(1.0, rel=1e-9)
    pr = (df * pd.Series(w)).sum(axis=1)
    assert out["portfolio_volatility"] == pytest.approx(pr.std(ddof=1) * 252 ** 0.5, rel=1e-6)
    assert out["diversification_ratio"] > 1.0
    assert not risk_contributions(df.iloc[:20], w)["available"]


def test_systematic_and_active_statistics():
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2023-01-02", periods=300)
    bench = pd.Series(rng.normal(0.0004, 0.01, 300), index=idx)
    port = 1.2 * bench + pd.Series(rng.normal(0.0002, 0.004, 300), index=idx)
    s = systematic_split(port, bench)
    assert s["available"] and s["beta"] == pytest.approx(1.2, abs=0.1) and s["systematic_share"] + s["idiosyncratic_share"] == pytest.approx(1.0)
    a = active_stats(port, bench)
    active = port - bench
    assert a["tracking_error"] == pytest.approx(active.std(ddof=1) * 252 ** 0.5, rel=1e-9) and a["information_ratio"] == pytest.approx(a["active_return_annual"] / a["tracking_error"])
    assert active_stats(None, bench, "no flows")["available"] is False and systematic_split(port, None)["available"] is False
