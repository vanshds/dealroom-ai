"""Equity Research data layer: where each fact comes from.

Sources (all free):
  * SEC EDGAR Company Facts, parsed with DealRoom's existing SEC parser (read-only reuse): up to ~10+ years of annual
    statements with filing dates and accession references for US filers;
  * Finnhub (US): company profile, provider-reported metrics, peers, earnings calendar;
  * Yahoo Finance fundamentals time series: ~4 annual periods for non-US securities (and as a fallback).

Nothing is ever filled with zero: a concept that a source does not report is simply absent, and the dossier says so."""

from __future__ import annotations

import datetime as dt
import html as html_lib
import re
import time as _time
from dataclasses import dataclass, field
from html.parser import HTMLParser

import httpx

from app.portfolio.market_data import _ssl_context

from app.core.config import get_settings
from app.portfolio.india_peers import peers_of

CONCEPTS = ("revenue", "cost_of_revenue", "gross_profit", "operating_income", "pretax_income", "net_income", "eps", "diluted_shares", "operating_cash_flow", "capital_expenditures",
            "cash_and_equivalents", "total_debt", "total_assets", "total_liabilities", "stockholders_equity", "depreciation_and_amortization", "interest_expense", "current_assets", "current_liabilities")


@dataclass
class FinPoint:
    value: float
    source: str                 # e.g. "SEC EDGAR 10-K" | "Yahoo Finance"
    ref: str | None = None      # accession#tag or provider type
    filed: dt.date | None = None


@dataclass
class AnnualStatement:
    period_end: dt.date
    values: dict[str, FinPoint] = field(default_factory=dict)


class ResearchSource:
    """Interface so tests (and future providers) can substitute data without touching the analysis code."""

    def profile(self, symbol: str) -> dict | None:
        raise NotImplementedError

    def provider_metrics(self, symbol: str) -> dict:
        raise NotImplementedError

    def statements(self, symbol: str) -> tuple[list[AnnualStatement], list[str]]:
        raise NotImplementedError

    def provider_series(self, symbol: str) -> dict:
        """Provider-reported annual history of valuation multiples/ratios: {name: [{period, v}]} (may be empty)."""
        raise NotImplementedError

    def peers(self, symbol: str) -> list[str]:
        raise NotImplementedError

    def next_earnings(self, symbol: str) -> dict | None:
        raise NotImplementedError

    def filing_text(self, symbol: str) -> dict:
        raise NotImplementedError


class MockResearchSource(ResearchSource):
    def __init__(self):
        self.profiles: dict[str, dict] = {}
        self.metrics: dict[str, dict] = {}
        self.stmts: dict[str, list[AnnualStatement]] = {}
        self.peer_map: dict[str, list[str]] = {}
        self.series: dict[str, dict] = {}
        self.earnings: dict[str, dict] = {}
        self.texts: dict[str, dict] = {}

    def profile(self, symbol):
        return self.profiles.get(symbol)

    def provider_metrics(self, symbol):
        return dict(self.metrics.get(symbol, {}))

    def statements(self, symbol):
        return list(self.stmts.get(symbol, [])), ([] if symbol in self.stmts else [f"No financial statements available for {symbol}."])

    def provider_series(self, symbol):
        return dict(self.series.get(symbol, {}))

    def peers(self, symbol):
        return list(self.peer_map.get(symbol, []))

    def next_earnings(self, symbol):
        return self.earnings.get(symbol)

    def filing_text(self, symbol):
        return dict(self.texts.get(symbol, {"available": False, "reason": "no filing text in the test source"}))


_source: ResearchSource | None = None


def get_research_source() -> ResearchSource:
    global _source
    if _source is None:
        _source = LiveResearchSource()
    return _source


def set_research_source(source: ResearchSource | None) -> None:
    global _source
    _source = source


# ───────────────────────────── live implementation ─────────────────────────────

YAHOO_TS = "https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}"
YAHOO_TYPES = {
    "annualTotalRevenue": "revenue", "annualCostOfRevenue": "cost_of_revenue", "annualGrossProfit": "gross_profit", "annualOperatingIncome": "operating_income",
    "annualPretaxIncome": "pretax_income", "annualNetIncome": "net_income", "annualDilutedEPS": "eps", "annualDilutedAverageShares": "diluted_shares",
    "annualOperatingCashFlow": "operating_cash_flow", "annualCapitalExpenditure": "capital_expenditures", "annualCashAndCashEquivalents": "cash_and_equivalents",
    "annualTotalDebt": "total_debt", "annualTotalAssets": "total_assets", "annualTotalLiabilitiesNetMinorityInterest": "total_liabilities", "annualStockholdersEquity": "stockholders_equity",
    "annualInterestExpense": "interest_expense", "annualCurrentAssets": "current_assets", "annualCurrentLiabilities": "current_liabilities",
}
# Used only when the main field is empty: Yahoo files many non-US companies (most Indian ones) under these names.
YAHOO_FALLBACKS = {"annualOperatingRevenue": "revenue", "annualOrdinarySharesNumber": "diluted_shares",
                   "annualReconciledDepreciation": "depreciation_and_amortization"}
_TTL = 6 * 3600


def _fx_rate(from_ccy: str, to_ccy: str, day: dt.date) -> float:
    """Exchange rate on or just before `day`."""
    from app.portfolio.market_data import get_market_provider
    from app.portfolio.price_store import fx_symbol

    bars = get_market_provider().history(fx_symbol(from_ccy, to_ccy), day - dt.timedelta(days=15), day).bars
    return float(bars[-1].close)


class _BoldCollector(HTMLParser):
    """Collects text plain and, separately, text inside bold/italic runs (risk-factor headings are bold in 10-Ks)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.bold_runs: list[tuple[int, str]] = []   # (offset in plain text, run)
        self._stack: list[bool] = []
        self._run: list[str] = []
        self._skip = 0
        self._len = 0

    def _is_bold(self, tag, attrs):
        if tag in ("b", "strong", "i", "em"):
            return True
        style = (dict(attrs).get("style") or "").lower().replace(" ", "")
        return "font-weight:bold" in style or "font-weight:700" in style or "font-style:italic" in style

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in ("p", "div", "br", "tr", "li"):
            self._flush()
            self._emit("\n")
        self._stack.append((tag, self._is_bold(tag, attrs)))

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag in ("p", "div", "tr", "li"):
            self._flush()
            self._emit("\n")
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        if not any(b for _t, b in self._stack):
            self._flush()

    def _emit(self, text):
        self.parts.append(text)
        self._len += len(text)

    def _flush(self):
        run = " ".join("".join(self._run).split())
        if run:
            self.bold_runs.append((self._len, run))
        self._run = []

    def handle_data(self, data):
        if self._skip:
            return
        self._emit(data)
        if any(b for _t, b in self._stack):
            self._run.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def extract_filing_sections(html: str) -> dict:
    """Business overview (Item 1) and risk-factor headings (Item 1A) from a 10-K's HTML. Best effort - returns what was found."""
    p = _BoldCollector()
    p.feed(html)
    text = p.text()
    flat = re.sub(r"[ \t\xa0]+", " ", text)
    out: dict = {"available": False}
    heads = [(m.start(), m.group(1).upper()) for m in re.finditer(r"(?im)^\s*item\s+(1a|1b|1c|2|1)\s*[\.\:\-—–]", flat)]
    def span(label, next_labels):
        starts = [pos for pos, lab in heads if lab == label]
        if not starts:
            return None
        best = None
        for s in starts:  # the real section is the one followed by the most text before the next item heading
            nxt = min([pos for pos, lab in heads if lab in next_labels and pos > s] or [len(flat)])
            if best is None or nxt - s > best[1] - best[0]:
                best = (s, nxt)
        return best
    biz = span("1", {"1A", "1B", "1C", "2"})
    if biz and biz[1] - biz[0] > 1500:
        body = flat[biz[0]:biz[1]]
        body = re.sub(r"(?is)^item\s+1\s*[\.\:\-—–]\s*business\s*", "", body.strip(), count=1)
        out["business"] = " ".join(body.split())[:3500]
        out["available"] = True
    risk = span("1A", {"1B", "1C", "2"})
    if risk and risk[1] - risk[0] > 2000:
        rs, re_ = risk
        # map plain-text offsets (after whitespace normalisation) approximately: bold runs carry raw offsets, so match by text
        heading_runs = []
        seen = set()
        for _off, run in p.bold_runs:
            clean = " ".join(run.split())
            if 40 <= len(clean) <= 300 and clean.endswith((".", ":")) is False and clean in flat[rs:re_] and clean not in seen and not clean.lower().startswith("item "):
                heading_runs.append(clean)
                seen.add(clean)
        sentences = [h for h in heading_runs if len(h.split()) >= 6]
        if len(sentences) < 5:  # fallback: a short standalone line followed by a much longer paragraph is a heading
            lines = [ln.strip() for ln in flat[rs:re_].splitlines() if ln.strip()]
            for cur, nxt in zip(lines, lines[1:]):
                words = len(cur.split())
                if 8 <= words <= 40 and len(nxt) > 4 * len(cur) and not cur.lower().startswith(("item ", "the following", "see ")) and cur not in sentences:
                    sentences.append(cur)
        sentences = [h for h in sentences if not re.search(r"form 10-?k|\|\s*\d+\s*$|table of contents|^page \d+", h, re.I)]
        if sentences:
            out["risk_headings"] = sentences[:30]
            out["available"] = True
    if not out["available"]:
        out["reason"] = "Item 1 / Item 1A sections could not be located in the filing HTML."
    return out


class LiveResearchSource(ResearchSource):
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, object]] = {}
        self._tickers: dict[str, int] | None = None

    # -- helpers --------------------------------------------------------------------------------------------------------
    def _cached(self, key: str, loader):
        hit = self._cache.get(key)
        if hit and _time.time() - hit[0] < _TTL:
            return hit[1]
        value = loader()
        self._cache[key] = (_time.time(), value)
        return value

    def _sec_headers(self) -> dict:
        ua = get_settings().sec_user_agent
        return {"User-Agent": ua or "PortfolioAI research (set SEC_USER_AGENT)", "Accept-Encoding": "gzip, deflate"}

    def _finnhub(self, path: str, **params):
        s = get_settings()
        if not s.finnhub_api_key:
            return None
        r = httpx.get(f"{s.finnhub_base_url}{path}", params={**params, "token": s.finnhub_api_key}, verify=_ssl_context(), timeout=20)
        if r.status_code in (401, 403, 429):
            return None
        r.raise_for_status()
        return r.json()

    def _cik(self, symbol: str) -> int | None:
        if symbol.upper().endswith((".NS", ".BO")) or "." in symbol.replace("-", ""):
            return None
        if self._tickers is None:
            r = httpx.get("https://www.sec.gov/files/company_tickers.json", headers=self._sec_headers(), verify=_ssl_context(), timeout=30)
            r.raise_for_status()
            self._tickers = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
        return self._tickers.get(symbol.upper()) or self._tickers.get(symbol.upper().replace(".", "-"))

    # -- interface ------------------------------------------------------------------------------------------------------
    def profile(self, symbol: str) -> dict | None:
        def load():
            data = self._finnhub("/stock/profile2", symbol=symbol)
            info = self._yahoo_info(symbol) if not data else {}
            if info.get("marketCap"):
                return {"name": info.get("longName"), "exchange": info.get("fullExchangeName") or info.get("exchange"), "currency": info.get("currency"), "country": info.get("country"),
                        "industry": info.get("industry"), "ipo": None, "website": info.get("website"), "market_cap_millions": info["marketCap"] / 1e6,
                        "shares_outstanding_millions": info["sharesOutstanding"] / 1e6 if info.get("sharesOutstanding") else None, "source": "Yahoo Finance company profile"}
            if not data:
                return None
            return {"name": data.get("name"), "exchange": data.get("exchange"), "currency": data.get("currency"), "country": data.get("country"), "industry": data.get("finnhubIndustry"),
                    "ipo": data.get("ipo"), "website": data.get("weburl"), "market_cap_millions": data.get("marketCapitalization"), "shares_outstanding_millions": data.get("shareOutstanding"), "source": "Finnhub company profile"}
        return self._cached(f"profile:{symbol}", load)

    def _yahoo_info(self, symbol: str) -> dict:
        """Company profile and estimates from Yahoo via yfinance, for Indian listings the other sources do not cover."""
        if not symbol.upper().endswith((".NS", ".BO")):
            return {}

        def load():
            try:
                import yfinance as yf

                ticker = yf.Ticker(symbol)
                info = dict(ticker.info or {})
                if not info.get("marketCap"):
                    raise ValueError("empty profile")
                try:
                    info["_calendar"] = dict(ticker.calendar or {})
                except Exception:  # noqa: BLE001
                    info["_calendar"] = {}
                return info
            except ImportError:
                return {}
        try:
            return self._cached(f"yinfo:{symbol}", load)
        except Exception:  # noqa: BLE001 - unofficial API: leave the gap now and try again next time (failures are not cached)
            return {}

    def provider_metrics(self, symbol: str) -> dict:
        def load():
            data = self._finnhub("/stock/metric", symbol=symbol, metric="all")
            found = dict((data or {}).get("metric", {}) if data else {})
            info = self._yahoo_info(symbol)
            for key, value in (("peTTM", info.get("trailingPE")), ("forwardPE", info.get("forwardPE")), ("currentDividendYieldTTM", info.get("dividendYield"))):
                if found.get(key) is None and value is not None:
                    found[key] = value
            # The same ratios Finnhub reports for US stocks, in Finnhub's units, so Indian peers can be compared.
            percent = lambda x: None if x is None else x * 100  # noqa: E731
            extra = {"revenueGrowthTTMYoy": percent(info.get("revenueGrowth")), "grossMarginTTM": percent(info.get("grossMargins") or None),
                     "operatingMarginTTM": percent(info.get("operatingMargins") or None), "netProfitMarginTTM": percent(info.get("profitMargins")),
                     "roeTTM": percent(info.get("returnOnEquity")), "totalDebt/totalEquityAnnual": None if info.get("debtToEquity") is None else info["debtToEquity"] / 100,
                     "marketCapitalization": info["marketCap"] / 1e6 if info.get("marketCap") else None}
            quote_ccy, fin_ccy = info.get("currency"), info.get("financialCurrency")
            if quote_ccy == fin_ccy or not fin_ccy:
                extra |= {"evEbitdaTTM": info.get("enterpriseToEbitda"), "evRevenueTTM": info.get("enterpriseToRevenue")}
            else:
                # Share price and enterprise value are in the quote currency but the reported figures are in another
                # (e.g. Infosys: INR price, USD accounts). Convert the reported figures at the latest exchange rate.
                rate = self._fx_rate(fin_ccy, quote_ccy)
                ev = info.get("enterpriseValue")
                if rate and ev:
                    if info.get("ebitda"):
                        extra["evEbitdaTTM"] = ev / (info["ebitda"] * rate)
                    if info.get("totalRevenue"):
                        extra["evRevenueTTM"] = ev / (info["totalRevenue"] * rate)
            for key, value in extra.items():
                if found.get(key) is None and value is not None:
                    found[key] = value
            return found
        return self._cached(f"metric:{symbol}", load)

    def _fx_rate(self, from_ccy: str, to_ccy: str) -> float | None:
        """Latest exchange rate: how many `to_ccy` one `from_ccy` buys (Yahoo, e.g. USDINR=X). None when unavailable."""
        def load():
            try:
                import yfinance as yf

                hist = yf.Ticker(f"{from_ccy}{to_ccy}=X").history(period="5d")
                closes = hist["Close"].dropna()
                return float(closes.iloc[-1]) if len(closes) else None
            except Exception:  # noqa: BLE001
                return None
        rate = self._cached(f"fx:{from_ccy}{to_ccy}", load)
        return rate if rate and rate > 0 else None


    def provider_series(self, symbol: str) -> dict:
        def load():
            data = self._finnhub("/stock/metric", symbol=symbol, metric="all")
            return ((data or {}).get("series", {}) or {}).get("annual", {}) if data else {}
        return self._cached(f"series:{symbol}", load)

    def peers(self, symbol: str) -> list[str]:
        def load():
            if symbol.upper().endswith((".NS", ".BO")):
                return peers_of(symbol, self._yahoo_info(symbol).get("industry"))
            data = self._finnhub("/stock/peers", symbol=symbol)
            return [p for p in (data or []) if p and p.upper() != symbol.upper()]
        return self._cached(f"peers:{symbol}", load)

    def next_earnings(self, symbol: str) -> dict | None:
        def load():
            today = dt.date.today()
            data = self._finnhub("/calendar/earnings", symbol=symbol, **{"from": today.isoformat(), "to": (today + dt.timedelta(days=200)).isoformat()})
            rows = sorted((data or {}).get("earningsCalendar", []), key=lambda r: r["date"]) if data else []
            rows = [r for r in rows if r["date"] >= today.isoformat()]
            if rows:
                return rows[0]
            calendar = self._yahoo_info(symbol).get("_calendar") or {}
            dates = [d for d in calendar.get("Earnings Date") or [] if d >= today]
            return {"date": dates[0].isoformat(), "epsEstimate": calendar.get("Earnings Average"), "source": "Yahoo Finance"} if dates else None
        return self._cached(f"earn:{symbol}", load)

    def statements(self, symbol: str) -> tuple[list[AnnualStatement], list[str]]:
        def load():
            notes: list[str] = []
            cik = None
            try:
                cik = self._cik(symbol)
            except Exception as exc:  # noqa: BLE001
                notes.append(f"SEC ticker lookup failed ({type(exc).__name__}).")
            if cik:
                try:
                    stmts = self._sec_statements(cik)
                    if stmts:
                        return stmts, notes
                    notes.append("SEC returned no annual statements; falling back to Yahoo Finance.")
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"SEC statements unavailable ({type(exc).__name__}: {str(exc)[:80]}); falling back to Yahoo Finance.")
            try:
                stmts = self._yahoo_statements(symbol)
                if stmts:
                    notes.append("Statements come from Yahoo Finance, which provides only the most recent annual periods.")
                    return stmts, notes
            except Exception as exc:  # noqa: BLE001
                notes.append(f"Yahoo Finance statements unavailable ({type(exc).__name__}).")
            return [], notes + [f"No financial statements could be retrieved for {symbol}."]
        return self._cached(f"stmts:{symbol}", load)

    def _sec_statements(self, cik: int) -> list[AnnualStatement]:
        from app.integrations.sec.client import SecEdgarClient
        from app.integrations.sec.parser import parse_company_facts

        client = SecEdgarClient(get_settings().sec_user_agent)
        parsed = parse_company_facts(client.get_company_facts(cik))
        by_end: dict[dt.date, AnnualStatement] = {}
        for v in parsed.values:
            if v.period.period_type != "annual" or v.period.fiscal_period != "FY" or v.concept_code not in CONCEPTS:
                continue
            st = by_end.setdefault(v.period.period_end, AnnualStatement(v.period.period_end))
            prev = st.values.get(v.concept_code)
            if prev is None or (prev.filed and v.sec_filed < prev.filed):  # the period's own (earliest) filing wins, restatements are not silently preferred
                val = float(v.value)
                if v.concept_code == "capital_expenditures":
                    val = abs(val)
                st.values[v.concept_code] = FinPoint(val, "SEC EDGAR (XBRL)", f"{v.sec_accession}#{v.sec_tag}", v.sec_filed)
        return sorted(by_end.values(), key=lambda s: s.period_end)

    def _yahoo_statements(self, symbol: str) -> list[AnnualStatement]:
        r = httpx.get(YAHOO_TS.format(symbol=symbol), params={"type": ",".join([*YAHOO_TYPES, *YAHOO_FALLBACKS]), "period1": 946684800, "period2": int(_time.time())},
                      headers={"User-Agent": "Mozilla/5.0"}, verify=_ssl_context(), timeout=30)
        r.raise_for_status()
        by_end: dict[dt.date, AnnualStatement] = {}
        # Indian listings are priced in rupees, but some companies report in dollars; convert so ratios are not mixed.
        listing = "INR" if symbol.upper().endswith((".NS", ".BO")) else None
        rates: dict[tuple[str, dt.date], float] = {}
        results = r.json().get("timeseries", {}).get("result", [])
        # Main fields first, so a fallback never overwrites one.
        for res in sorted(results, key=lambda x: x["meta"]["type"][0] in YAHOO_FALLBACKS):
            ytype = res["meta"]["type"][0]
            concept = YAHOO_TYPES.get(ytype) or YAHOO_FALLBACKS.get(ytype)
            if not concept or ytype not in res:
                continue
            for pt in res[ytype] or []:
                if not pt or "reportedValue" not in pt:
                    continue
                end = dt.date.fromisoformat(pt["asOfDate"])
                val = float(pt["reportedValue"]["raw"])
                if concept == "capital_expenditures":
                    val = abs(val)
                values = by_end.setdefault(end, AnnualStatement(end)).values
                if concept in values:
                    continue
                source, ccy = "Yahoo Finance", pt.get("currencyCode")
                if listing and ccy and ccy != listing and concept != "diluted_shares":
                    if (ccy, end) not in rates:
                        rates[(ccy, end)] = _fx_rate(ccy, listing, end)
                    val *= rates[(ccy, end)]
                    source = f"Yahoo Finance ({ccy} converted to {listing} at year-end rate)"
                values[concept] = FinPoint(val, source, ytype)
        for st in by_end.values():  # earnings per share from the reported figures when Yahoo gives none
            ni, sh = st.values.get("net_income"), st.values.get("diluted_shares")
            if "eps" not in st.values and ni and sh and sh.value:
                st.values["eps"] = FinPoint(ni.value / sh.value, "Derived: net income / shares outstanding", "derived")
        return sorted(by_end.values(), key=lambda s: s.period_end)

    def filing_text(self, symbol: str) -> dict:
        summary = self._yahoo_info(symbol).get("longBusinessSummary")
        if summary:
            return {"available": True, "business": summary, "risk_factors": [], "form": "Yahoo Finance profile", "filed": None, "period": None,
                    "url": f"https://finance.yahoo.com/quote/{symbol}/profile"}
        def load():
            cik = self._cik(symbol)
            if not cik:
                return {"available": False, "reason": "Filing text is retrieved from SEC 10-K filings, which cover US-listed companies."}
            sub = httpx.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=self._sec_headers(), verify=_ssl_context(), timeout=30).json()
            rec = sub["filings"]["recent"]
            for i, form in enumerate(rec["form"]):
                if form == "10-K":
                    accn, doc, filed = rec["accessionNumber"][i], rec["primaryDocument"][i], rec["filingDate"][i]
                    url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{doc}"
                    page = httpx.get(url, headers=self._sec_headers(), verify=_ssl_context(), timeout=60, follow_redirects=True)
                    page.raise_for_status()
                    out = extract_filing_sections(page.text)
                    out.update(url=url, filed=filed, form="10-K", period=rec["reportDate"][i])
                    return out
            return {"available": False, "reason": "No 10-K filing was found."}
        try:
            return self._cached(f"text:{symbol}", load)
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": f"Filing text could not be retrieved ({type(exc).__name__})."}
