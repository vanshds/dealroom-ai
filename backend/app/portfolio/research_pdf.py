"""Equity research PDF (DealRoom design). Pure reportlab: cover, 19 numbered sections, native vector charts, tables,
page numbers, version and timestamps. Missing data is shown as "n/a" and charts omit periods that lack data - nothing is
plotted as zero."""

from __future__ import annotations

import datetime as dt
import io
from xml.sax.saxutils import escape

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

from app.portfolio.research_ai import key_sections, money, mv, pc

NAVY, TEAL, SLATE, LIGHT, RULE = colors.HexColor("#0b1f33"), colors.HexColor("#1c8ea8"), colors.HexColor("#4a5a6a"), colors.HexColor("#eef3f7"), colors.HexColor("#c9d4de")
SERIES_COLORS = [colors.HexColor("#1c8ea8"), colors.HexColor("#d98e04"), colors.HexColor("#3a9d5d"), colors.HexColor("#b4455b")]
REPORT_VERSION = "1.0"

_ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_ss["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, spaceBefore=4, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=_ss["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, textColor=TEAL, spaceBefore=8, spaceAfter=3)
BODY = ParagraphStyle("body", parent=_ss["BodyText"], fontName="Helvetica", fontSize=8.8, leading=12, textColor=colors.HexColor("#1b2733"), alignment=TA_LEFT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.4, leading=9.6, textColor=SLATE)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=7.6, leading=9.4)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=10, bulletIndent=0)


def P(text, style=BODY):
    return Paragraph(escape(str(text)), style)


def bullets(items, style=BULLET):
    return [Paragraph(escape(str(t)), style, bulletText="•") for t in items]


def fm(x, ccy="") -> str:
    return money(x, ccy)


def _where(pctl: float) -> str:
    if pctl >= 0.999:
        return "the current reading is at the top of that range"
    if pctl <= 0.001:
        return "the current reading is at the bottom of that range"
    return f"the current reading is above {pctl * 100:.0f}% of past readings"


def fnum(x, d=2) -> str:
    return "n/a" if x is None else f"{x:,.{d}f}"


def table(data, widths=None, header=True, align_right_from=1, font=7.6, left_cols=()):
    cells = [[Paragraph(escape(str(c)), CELL) if isinstance(c, str) and len(c) > 28 else c for c in row] for row in data]
    t = Table(cells, colWidths=widths, repeatRows=1 if header else 0)
    style = [("FONT", (0, 0), (-1, -1), "Helvetica", font), ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#1b2733")), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
             ("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY), ("LINEBELOW", (0, -1), (-1, -1), 0.4, RULE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
             ("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT")]
    for c in left_cols:
        style.append(("ALIGN", (c, 0), (c, -1), "LEFT"))
    if header:
        style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", font), ("TEXTCOLOR", (0, 0), (-1, 0), NAVY), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dfe8ef"))]
    t.setStyle(TableStyle(style))
    return t


# ───────────────────────────── charts ─────────────────────────────


def line_chart(dates, series, width=480, height=170, title=None, pct=False):
    """series: [(label, values)] aligned to dates; None values are skipped (the line breaks), never plotted as zero."""
    d = Drawing(width, height + 18)
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 38, 22, width - 54, height - 22
    data = []
    for _label, vals in series:
        data.append([(i, v) for i, v in enumerate(vals) if v is not None] or [(0, 0)])
    lp.data = data
    n = max(1, len(dates) - 1)
    lp.xValueAxis.valueMin, lp.xValueAxis.valueMax = 0, n
    ticks = [0, n // 4, n // 2, 3 * n // 4, n]
    lp.xValueAxis.valueSteps = ticks
    lp.xValueAxis.labelTextFormat = lambda i: dates[int(min(max(i, 0), len(dates) - 1))][:7] if dates else ""
    lp.xValueAxis.labels.fontSize = 6.5
    lp.yValueAxis.labels.fontSize = 6.5
    lp.xValueAxis.labels.fontName = lp.yValueAxis.labels.fontName = "Helvetica"
    lp.yValueAxis.labelTextFormat = (lambda v: f"{v * 100:.0f}%") if pct else (lambda v: f"{v:,.0f}")
    lp.joinedLines = 1
    for i in range(len(series)):
        lp.lines[i].strokeColor = SERIES_COLORS[i % len(SERIES_COLORS)]
        lp.lines[i].strokeWidth = 1.2
    d.add(lp)
    if title:
        d.add(String(38, height + 6, title, fontName="Helvetica-Bold", fontSize=8, fillColor=NAVY))
    leg = Legend()
    leg.x, leg.y, leg.fontSize, leg.alignment = width - 150, height + 14, 6.8, "right"
    leg.colorNamePairs = [(SERIES_COLORS[i % len(SERIES_COLORS)], s[0]) for i, s in enumerate(series)]
    leg.columnMaximum, leg.dxTextSpace, leg.deltax = 1, 4, 0
    d.add(leg)
    return d


def bar_chart(periods, series, width=480, height=160, title=None, pct=False, ccy=""):
    """series: [(label, values)]. Periods where any series lacks data are omitted (and listed in the caption by the caller)."""
    keep = [i for i in range(len(periods)) if all(vals[i] is not None for _l, vals in series)]
    d = Drawing(width, height + 16)
    if not keep:
        d.add(String(10, height / 2, "No data available for this chart.", fontSize=8, fillColor=SLATE))
        return d, [p[:4] for p in periods]
    bc = VerticalBarChart()
    bc.x, bc.y, bc.width, bc.height = 44, 22, width - 60, height - 22
    bc.data = [[vals[i] for i in keep] for _l, vals in series]
    bc.categoryAxis.categoryNames = [periods[i][:4] for i in keep]
    bc.categoryAxis.labels.fontSize = 6.5
    bc.categoryAxis.labels.fontName = "Helvetica"
    bc.categoryAxis.labelAxisMode = "low"
    bc.valueAxis.labels.fontSize = 6.5
    bc.valueAxis.labels.fontName = "Helvetica"
    flat = [x for _l, vals in series for x in vals if x is not None]
    if flat and min(flat) >= 0:
        bc.valueAxis.valueMin = 0  # bars of non-negative data start at zero so heights are honest
    bc.valueAxis.labelTextFormat = (lambda v: f"{v * 100:.0f}%") if pct else (lambda v: money(v, "").strip())
    bc.barWidth = 6 if len(series) > 1 else 10
    bc.groupSpacing = 5
    for i in range(len(series)):
        bc.bars[i].fillColor = SERIES_COLORS[i % len(SERIES_COLORS)]
        bc.bars[i].strokeColor = None
    d.add(bc)
    if title:
        d.add(String(44, height + 4, title, fontName="Helvetica-Bold", fontSize=8, fillColor=NAVY))
    if len(series) > 1:
        leg = Legend()
        leg.x, leg.y, leg.fontSize, leg.alignment = width - 150, height + 12, 6.8, "right"
        leg.colorNamePairs = [(SERIES_COLORS[i % len(SERIES_COLORS)], s[0]) for i, s in enumerate(series)]
        leg.columnMaximum, leg.dxTextSpace, leg.deltax = 1, 4, 0
        d.add(leg)
    omitted = [periods[i][:4] for i in range(len(periods)) if i not in keep]
    return d, omitted


# ───────────────────────────── page furniture ─────────────────────────────


class _Numbered(rl_canvas.Canvas):
    meta: dict = {}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pages: list[dict] = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self._furniture(total)
            super().showPage()
        super().save()

    def _furniture(self, total):
        page = self._pageNumber
        w, h = A4
        if page > 1:
            self.setFillColor(NAVY)
            self.rect(0, h - 14 * mm, w, 14 * mm, stroke=0, fill=1)
            self.setFillColor(colors.white)
            self.setFont("Helvetica-Bold", 8.5)
            self.drawString(18 * mm, h - 9 * mm, "DEALROOM  |  EQUITY RESEARCH")
            self.setFont("Helvetica", 8)
            self.drawRightString(w - 18 * mm, h - 9 * mm, f"{self.meta.get('company', '')} ({self.meta.get('ticker', '')})")
        self.setStrokeColor(RULE)
        self.line(18 * mm, 14 * mm, w - 18 * mm, 14 * mm)
        self.setFillColor(SLATE)
        self.setFont("Helvetica", 6.8)
        self.drawString(18 * mm, 9.5 * mm, f"Report v{REPORT_VERSION}  ·  generated {self.meta.get('generated', '')}  ·  data as of {self.meta.get('price_date', '')}  ·  analytical information, not investment advice")
        self.drawRightString(w - 18 * mm, 9.5 * mm, f"Page {page} of {total}")


# ───────────────────────────── builder ─────────────────────────────


def build_pdf(d: dict, ai_text: str | None = None, ai_note: str | None = None) -> bytes:
    h, q, v, ccy = d["header"], d["quality"], d["valuation"], d["header"]["currency"] or ""
    sec = key_sections(d)
    fin = d["financials"]
    periods = fin["periods"]

    def row(key):
        return next((r["values"] for r in fin["rows"] if r["key"] == key), [None] * len(periods))

    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=22 * mm, bottomMargin=20 * mm, title=f"DealRoom Equity Research - {h['company']} ({h['ticker']})",
                          author="DealRoom", subject="Equity research report", creator="DealRoom Portfolio AI")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame])])

    story: list = []

    # cover -------------------------------------------------------------------------------------------------------------
    cover = Drawing(doc.width, 300)
    from reportlab.graphics.shapes import Rect
    cover.add(Rect(0, 90, doc.width, 210, fillColor=NAVY, strokeColor=None))
    cover.add(Rect(0, 84, doc.width, 6, fillColor=TEAL, strokeColor=None))
    cover.add(String(18, 262, "DEALROOM", fontName="Helvetica-Bold", fontSize=30, fillColor=colors.white))
    cover.add(String(18, 236, "EQUITY RESEARCH", fontName="Helvetica", fontSize=15, fillColor=colors.HexColor("#8fd3e4")))
    cover.add(String(18, 170, h["company"][:44], fontName="Helvetica-Bold", fontSize=20, fillColor=colors.white))
    cover.add(String(18, 146, f"{h['ticker']}  ·  {h['exchange'] or 'exchange n/a'}", fontName="Helvetica", fontSize=11, fillColor=colors.HexColor("#c9d4de")))
    story += [cover, Spacer(1, 6)]
    story.append(table([
        ["Company", h["company"], "Research date", dt.date.today().isoformat()],
        ["Ticker", h["ticker"], "Current price", f"{ccy} {fnum(mv(h, 'price'))} ({h['price_date']})"],
        ["Exchange", h["exchange"] or "n/a", "Market cap", fm(mv(h, "market_cap"), ccy)],
        ["Sector", h["sector"] or "n/a", "Industry", h["industry"] or "n/a"],
    ], widths=[28 * mm, 55 * mm, 30 * mm, 55 * mm], header=False, align_right_from=9))
    r1 = d["price"]["ranges"].get("1Y", {})
    snap = [["Investment snapshot", "", "", ""],
            ["Enterprise value", fm(mv(h, "enterprise_value"), ccy), "52-week range", f"{fnum(mv(h, 'low_52w'))} - {fnum(mv(h, 'high_52w'))}"],
            ["P/E (TTM, provider)", fnum(mv(v, "pe_ttm_provider")), "Beta", fnum(mv(h, "beta"))],
            ["EV / EBITDA (derived)", fnum(mv(v, "ev_ebitda")), "1-year price return", pc(r1.get("price_return")) if r1.get("available") else "n/a"],
            ["Operating margin", pc(mv(q, "operating_margin")), "Revenue growth (latest FY)", pc(mv(q, "revenue_growth"))],
            ["Net debt / EBITDA", fnum(mv(q, "net_debt_to_ebitda")), "ROIC (derived)", pc(mv(q, "roic"))]]
    story += [Spacer(1, 14), table(snap, widths=[40 * mm, 43 * mm, 45 * mm, 40 * mm], align_right_from=9), Spacer(1, 10), P("This report was produced by deterministic software from public data (company filings and statements, market data and news). Every figure is labelled observed, derived or unavailable. "
                              "It contains no price target and no buy, sell or hold rating.", SMALL), PageBreak()]

    # 1 executive summary -------------------------------------------------------------------------------------------------
    story.append(P("1. Executive Summary", H1))
    story.append(P("Key facts", H2))
    story += bullets([f["text"] for f in sec["key_facts"]] or ["No financial data was available."])
    story.append(P("Key debates", H2))
    story += bullets([f"{x['question']} {x['evidence']} ({x['gap']})" for x in sec["key_debates"]])
    story.append(P("What would change the view", H2))
    story += bullets(sec["what_would_change_the_view"])

    # 2 overview ---------------------------------------------------------------------------------------------------------
    story += [P("2. Company Overview", H1), table([["Metric", "Value", "Basis"],
                                                 ["Price", f"{ccy} {fnum(mv(h, 'price'))}", "OBSERVED"], ["Market capitalisation", fm(mv(h, "market_cap"), ccy), h["market_cap"]["basis"]],
                                                 ["Enterprise value", fm(mv(h, "enterprise_value"), ccy), h["enterprise_value"]["basis"]], ["52-week high / low", f"{fnum(mv(h, 'high_52w'))} / {fnum(mv(h, 'low_52w'))}", "OBSERVED (closing prices)"],
                                                 ["Beta", fnum(mv(h, "beta")), h["beta"]["basis"]], ["Country", h.get("country") or "n/a", "profile"]], widths=[50 * mm, 60 * mm, 55 * mm], left_cols=(1, 2))]
    if d["business"]["overview"]:
        story += [Spacer(1, 5), P("From the company's latest annual report (Item 1, excerpt):", H2), P(d["business"]["overview"][:2200], BODY)]
    else:
        story += [Spacer(1, 5), P(f"A company-provided business description is unavailable ({d['business'].get('reason')}).", SMALL)]

    # 3 business model ---------------------------------------------------------------------------------------------------
    capex, rev, ocf = row("capital_expenditures"), row("revenue"), row("operating_cash_flow")
    cap_int = (capex[-1] / rev[-1]) if capex and rev and capex[-1] is not None and rev[-1] else None
    story += [P("3. Business Model (economics as measured)", H1), table([["Indicator", "Latest", "Reading"],
              ["Gross margin", pc(mv(q, "gross_margin")), "Pricing power / cost of goods"], ["Operating margin", pc(mv(q, "operating_margin")), "Operating leverage"],
              ["Capex / revenue", pc(cap_int), "Capital intensity"], ["FCF conversion (FCF / net income)", fnum(mv(q, "fcf_conversion")), "Earnings quality"],
              ["ROIC", pc(mv(q, "roic")), "Return on capital employed"]], widths=[60 * mm, 35 * mm, 70 * mm], left_cols=(2,)),
              P("Segment-level economics are not available from the consolidated annual data used in this report.", SMALL)]

    # 4 industry ---------------------------------------------------------------------------------------------------------
    comp = [r for r in d["risks"] if r["category"] == "Competitive"][:3]
    story += [P("4. Industry & Competitive Landscape", H1), P(f"Sector: {h['sector'] or 'n/a'}. Industry: {h['industry'] or 'n/a'}. Peers identified: {', '.join(d['industry']['peers']) or 'none'}.", BODY), P(d["industry"]["note"], SMALL)]
    if comp:
        story += [P("Competition as stated by the company:", H2)] + bullets([c["risk"] for c in comp])

    # 5 financial performance ---------------------------------------------------------------------------------------------
    last = slice(-6, None)
    def ftab(keys, kind="currency"):
        if not fin["rows"]:
            return P("Financial statements are unavailable for this security, so no financial table can be shown (see Data Gaps & Limitations).", BODY)
        pr = periods[last]
        hdr = ["Fiscal year end"] + [p[:7] for p in pr]
        rows = [hdr]
        for k in keys:
            vals = row(k)[last]
            unit = next(r["unit"] for r in fin["rows"] if r["key"] == k)
            label = next(r["label"] for r in fin["rows"] if r["key"] == k)
            rows.append([label] + [(pc(x) if unit == "pct" else fnum(x) if unit == "per_share" else fm(x)) if x is not None else "n/a" for x in vals])
        return table(rows, widths=[38 * mm] + [(doc.width - 38 * mm) / max(1, len(pr))] * len(pr))
    story += [P("5. Financial Performance", H1), ftab(["revenue", "revenue_growth", "gross_profit", "operating_income", "net_income", "eps"])]
    ch, omitted = bar_chart(periods, [("Revenue", row("revenue"))], title=f"Revenue ({ccy})")
    story += [Spacer(1, 4), ch] + ([P(f"Years omitted for lack of data: {', '.join(omitted)}.", SMALL)] if omitted else [])
    g = row("revenue_growth")
    ch2, om2 = bar_chart(periods, [("Revenue growth", g)], title="Revenue growth (YoY)", pct=True)
    story += [ch2]

    # 6 growth & profitability --------------------------------------------------------------------------------------------
    story += [CondPageBreak(95 * mm), P("6. Growth & Profitability", H1)]
    mchart = line_chart([p[:7] for p in periods], [("Gross margin", row("gross_margin")), ("Operating margin", row("operating_margin")), ("Net margin", row("net_margin")), ("FCF margin", row("fcf_margin"))], title="Margins", pct=True)
    story += [mchart, Spacer(1, 4), table([["Quality metric", "Value", "Basis", "Formula"]] + [[k.replace("_", " ").title(), (pc(q[k]["value"]) if q[k].get("unit") == "pct" else fnum(q[k]["value"]) if q[k].get("unit") in ("ratio", None) else fm(q[k]["value"], ccy)) if q[k]["value"] is not None else "n/a",
                                                                          q[k]["basis"], (q[k].get("formula") or q[k].get("reason") or "")] for k in ("roe", "roa", "roic", "revenue_cagr_3y", "revenue_cagr_5y", "eps_cagr_3y", "gross_margin", "operating_margin", "fcf_conversion") if k in q],
                                                                         widths=[36 * mm, 24 * mm, 24 * mm, 81 * mm], left_cols=(2, 3))]

    # 7 cash flow ----------------------------------------------------------------------------------------------------------
    story += [P("7. Cash Flow", H1), ftab(["operating_cash_flow", "capital_expenditures", "free_cash_flow", "fcf_margin"])]
    ch3, om3 = bar_chart(periods, [("Operating cash flow", row("operating_cash_flow")), ("Free cash flow", row("free_cash_flow"))], title=f"Cash generation ({ccy})")
    story += [Spacer(1, 4), ch3]

    # 8 balance sheet --------------------------------------------------------------------------------------------------------
    story += [P("8. Balance Sheet & Capital Structure", H1), ftab(["cash", "debt", "net_debt", "total_assets", "total_liabilities", "equity"])]
    ch4, om4 = bar_chart(periods, [("Cash", row("cash")), ("Debt", row("debt"))], title=f"Cash and debt ({ccy})")
    story += [Spacer(1, 4), ch4, table([["Leverage / coverage", "Value", "Basis"], ["Net debt / EBITDA", fnum(mv(q, "net_debt_to_ebitda")), q.get("net_debt_to_ebitda", {}).get("basis", "UNAVAILABLE")], ["Debt / equity", fnum(mv(q, "debt_to_equity")), q.get("debt_to_equity", {}).get("basis", "UNAVAILABLE")],
                                                    ["Interest coverage", fnum(mv(q, "interest_coverage")), q.get("interest_coverage", {}).get("basis", "UNAVAILABLE")], ["Current ratio", fnum(mv(q, "current_ratio")), q.get("current_ratio", {}).get("basis", "UNAVAILABLE")]], widths=[60 * mm, 35 * mm, 35 * mm], left_cols=(2,))]

    # 9 valuation ------------------------------------------------------------------------------------------------------------
    story += [CondPageBreak(110 * mm), P("9. Valuation", H1), table([["Multiple", "Value", "Basis", "Definition"]] + [[lbl, (fnum(v[k]["value"]) + ("x" if k not in ("fcf_yield",) else "")) if v[k]["value"] is not None and k != "fcf_yield" else (pc(v[k]["value"]) if v[k]["value"] is not None else "n/a"), v[k]["basis"], (v[k].get("formula") or v[k].get("reason") or "")]
                                                                      for k, lbl in (("pe", "P/E (annual EPS)"), ("pe_ttm_provider", "P/E (TTM, provider)"), ("forward_pe_provider", "Forward P/E (provider)"), ("pb", "P/B"), ("ev_revenue", "EV / Revenue"), ("ev_ebitda", "EV / EBITDA"), ("ev_fcf", "EV / FCF"), ("fcf_yield", "FCF yield"), ("peg", "PEG"))],
                                                                     widths=[34 * mm, 22 * mm, 24 * mm, 85 * mm], left_cols=(2, 3)), P(v["no_target_price"], SMALL)]
    for name, item in v["history"].items():
        c = item.get("context")
        if c and item["current"]:
            story.append(P(f"{item['label']}: current {item['current']:.1f}x; own {c['n']}-year range {c['min']:.1f}-{c['max']:.1f}x, median {c['median']:.1f}x; {_where(c['percentile'])}.", BODY))
    if v["history"].get("pe"):
        pts = v["history"]["pe"]["points"]
        hc, _ = bar_chart([p["period"] for p in pts], [("P/E (annual)", [p["value"] for p in pts])], title="Historical P/E (provider annual series)")
        story += [Spacer(1, 4), hc]

    # 10 comps ---------------------------------------------------------------------------------------------------------------
    story += [P("10. Comparable Companies", H1)]
    if d["peers"]["available"]:
        rows = [["Company", "Mkt cap", "P/E", "EV/EBITDA", "Op. margin", "ROE", "Rev. growth"]]
        for p in d["peers"]["peers"]:
            rows.append([f"{p['symbol']}" + (f" ({p['name'][:16]})" if p.get("name") else ""), fm((p.get("market_cap") or 0) * 1e6 if p.get("market_cap") else None, ccy), fnum(p.get("pe"), 1), fnum(p.get("ev_ebitda"), 1), pc(p.get("operating_margin")), pc(p.get("roe")), pc(p.get("revenue_growth"))])
        ps = v["peer_statistics"]
        rows.append(["Peer median", "", fnum(ps.get("pe", {}).get("median"), 1), fnum(ps.get("ev_ebitda", {}).get("median"), 1), pc(ps.get("operating_margin", {}).get("median")), pc(ps.get("roe", {}).get("median")), ""])
        story += [table(rows, widths=[44 * mm, 22 * mm, 16 * mm, 20 * mm, 22 * mm, 18 * mm, 22 * mm]), P(d["peers"]["selection"], SMALL)]
    else:
        story.append(P(f"Peer comparison unavailable: {d['peers']['reason']}", BODY))

    # 11 share performance ---------------------------------------------------------------------------------------------------
    pr = d["price"]
    ser = pr["series"]
    stride = max(1, len(ser["dates"]) // 400)
    dates = ser["dates"][::stride]
    series = [(h["ticker"] + " (total return, rebased 100)", ser["total_return_index"][::stride])]
    if ser.get("benchmark_index"):
        series.append((pr["benchmark"] + " (price, rebased 100)", ser["benchmark_index"][::stride]))
    story += [CondPageBreak(110 * mm), P("11. Historical Share Performance", H1), line_chart(dates, series, title="Share price vs benchmark")]
    rr = [["Range", "Price return", "Total return", "Benchmark"]] + [[k, pc(x["price_return"]) if x.get("available") else "n/a", pc(x["total_return"]) if x.get("available") else "n/a", pc(x.get("benchmark_return")) if x.get("available") else "n/a"] for k, x in pr["ranges"].items()]
    story += [Spacer(1, 4), table(rr, widths=[30 * mm, 35 * mm, 35 * mm, 35 * mm]), P(f"1-year volatility {pc(pr['volatility_1y'].get('value'))}; maximum historical drawdown {pc(pr['max_drawdown'].get('value'))}.", SMALL)]

    # 12 catalysts -------------------------------------------------------------------------------------------------------------
    story += [P("12. Catalysts", H1)]
    for title, key in (("Near term", "near_term"), ("Medium term", "medium_term")):
        story.append(P(title, H2))
        items = d["catalysts"][key]
        story += bullets([f"{c['title']} - {c['evidence']} [{c['basis']}]" for c in items]) if items else [P("Nothing identified from the available data.", SMALL)]
    story += [P("Long term", H2), P(d["catalysts"]["long_term_note"], SMALL), P(d["catalysts"]["disclaimer"], SMALL)]

    # 13 risks ---------------------------------------------------------------------------------------------------------------------
    story += [CondPageBreak(90 * mm), P("13. Key Risks (risk matrix)", H1)]
    if d["risks"]:
        story.append(table([["Category", "Risk", "Evidence", "Basis"]] + [[r["category"], r["risk"][:150], r["evidence"][:170], r["kind"]] for r in d["risks"][:14]], widths=[24 * mm, 56 * mm, 68 * mm, 17 * mm], align_right_from=9))
        story.append(P("Transmission mechanisms (qualitative):", H2))
        story += bullets([f"{c}: {t}" for c, t in dict.fromkeys((r["category"], r["transmission"]) for r in d["risks"])])
    else:
        story.append(P("No risks could be derived from the available data.", BODY))

    # 14 scenarios -------------------------------------------------------------------------------------------------------------------
    story += [P("14. Bull / Base / Bear Operating Scenarios", H1)]
    sc = d["scenarios"]
    if sc["available"]:
        rows = [["Scenario", "Revenue growth", "Operating margin", f"Revenue Y{sc['horizon_years']}", f"Operating income Y{sc['horizon_years']}"]]
        for name in ("bear", "base", "bull"):
            s = sc["scenarios"][name]
            rows.append([name.title(), pc(s["assumptions"]["revenue_growth"]), pc(s["assumptions"]["operating_margin"]), fm(s["years"][-1]["revenue"], ccy), fm(s["years"][-1]["operating_income"], ccy)])
        story += [table(rows, widths=[26 * mm, 32 * mm, 34 * mm, 36 * mm, 38 * mm]), P(sc["method"], SMALL), P(sc["label"], SMALL)]
    else:
        story.append(P(sc["reason"], BODY))

    # 15 AI analysis -------------------------------------------------------------------------------------------------------------------
    story += [P("15. AI Research Analysis", H1)]
    if ai_text:
        story += [P(ai_text, BODY), P("Narrative organised by an AI model strictly from the computed sections of this report; any statement with a figure not in the report is rejected automatically.", SMALL)]
    else:
        story.append(P(f"AI narrative not included ({ai_note or 'not requested'}). The deterministic sections of this report contain the full analysis.", BODY))
    story += [P("Valuation context", H2)] + bullets(sec["valuation_context"])

    # 16 questions ------------------------------------------------------------------------------------------------------------------------
    story += [P("16. Key Investment Questions", H1)]
    story += bullets([f"{x['question']} Evidence: {x['evidence']} Limit: {x['gap']}" for x in sec["key_debates"]])

    # 17 gaps ----------------------------------------------------------------------------------------------------------------------------
    story += [P("17. Data Gaps & Limitations", H1)] + (bullets(d["data_gaps"]) or [P("No data gaps were recorded.", BODY)])

    # 18 sources -------------------------------------------------------------------------------------------------------------------------
    story += [P("18. Sources & References", H1), table([["Source", "Used for", "Retrieved / reference"]] + [[s["name"][:60], s["used_for"][:70], (s.get("reference") or s.get("url") or s["retrieved"])[:60]] for s in d["sources"]], widths=[55 * mm, 60 * mm, 50 * mm], align_right_from=9)]

    # 19 disclosures ---------------------------------------------------------------------------------------------------------------------
    story += [P("19. Disclosures", H1), P(d["disclosure"], BODY), P(f"Report version {REPORT_VERSION}. Generated {d['generated_at']}. DealRoom design; not affiliated with or styled after any financial institution.", SMALL)]

    class Canvas(_Numbered):
        meta = {"company": h["company"], "ticker": h["ticker"], "generated": d["generated_at"][:16].replace("T", " ") + " UTC", "price_date": h["price_date"]}

    doc.build(story, canvasmaker=Canvas)
    return buf.getvalue()
