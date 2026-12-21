"""Seed SYNTHETIC demo deals + documents so the intelligence features can be explored by hand.

Everything created here is clearly labelled: deal names start with "[DEMO]", document titles start with
"[DEMO] SYNTHETIC", and every document body says it is synthetic. The companies, SEC financials and market
data are real (already in the database); the transaction terms, documents, meeting transcripts, assumptions
and outcomes are invented for demonstration and must not be mistaken for real events.

Idempotent: a deal whose name already exists is skipped. Run with the API on http://127.0.0.1:8000.
    python seed_demo_deals.py            # seed
    python seed_demo_deals.py --clean    # remove everything this script created (and the Abbott validation data)
"""

from __future__ import annotations

import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import httpx
from sqlalchemy import delete, select, text

from app.db.session import SessionLocal
from app.models.deal import Deal
from app.models.deal_document import DealDocument
from app.models.deal_intelligence import (
    Claim, ClaimContradiction, DealKnowledge, DealOutcome, DealStressRun, Investigation, ManagementMeeting, OpenRequest,
)
from app.models.market_data import MarketSnapshot
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_data_access import latest_annual_values

API = "http://127.0.0.1:8000/api/v1"
client = httpx.Client(timeout=300)
SYN = "SYNTHETIC DEMO DOCUMENT - invented for product demonstration; not a real filing, report or statement."

# buyer_id, target_id, name, status, params
DEALS = [
    dict(key="syk_zbh", buyer=265, target=481, name="[DEMO] Stryker x Zimmer Biomet", status="closed", premium=0.28, cash=0.60,
         fin=0.35, rate=0.058, syn_pct=0.040, real=0.80, rev_adj=1.00, cim_g=+0.03, mp_g=+0.01, margin_delta=+0.02, conc=0.31,
         retention=(0.93, 0.92, 0.91), assumptions={"procurement_synergy": "0.12", "cost_synergy_pct_of_target_costs": "0.05"},
         outcome=("Run-rate cost synergy", 0.040, 0.031, "Integration of overlapping distribution centers slipped two quarters"),
         litigation="a product-liability class action over hip implants with an accrued reserve", regulatory="FTC second request resolved with a limited divestiture"),
    dict(key="mdt_bax", buyer=577, target=149, name="[DEMO] Medtronic x Baxter", status="closed", premium=0.22, cash=0.80,
         fin=0.50, rate=0.062, syn_pct=0.030, real=0.85, rev_adj=1.00, cim_g=+0.02, mp_g=+0.02, margin_delta=+0.01, conc=0.22,
         retention=(0.90, 0.89, 0.88), assumptions={"procurement_synergy": "0.10", "cost_synergy_pct_of_target_costs": "0.04"},
         outcome=("Run-rate cost synergy", 0.030, 0.027, "Procurement savings landed ahead of plan; facility consolidation delayed"),
         litigation="infusion-pump recall litigation with an insurance recovery pending", regulatory="EU approval required a commitment to hold separate one product line"),
    dict(key="bsx_ew", buyer=364, target=465, name="[DEMO] Boston Scientific x Edwards Lifesciences", status="closed", premium=0.35, cash=0.40,
         fin=0.25, rate=0.055, syn_pct=0.050, real=0.75, rev_adj=1.00, cim_g=+0.04, mp_g=+0.00, margin_delta=+0.03, conc=0.38,
         retention=(0.95, 0.93, 0.90), assumptions={"procurement_synergy": "0.13", "cost_synergy_pct_of_target_costs": "0.06"},
         outcome=("Run-rate revenue synergy", 0.050, 0.029, "Cross-selling into the installed base was slower than modeled"),
         litigation="a patent dispute over transcatheter valve technology", regulatory="Heightened antitrust scrutiny of overlapping structural-heart products"),
    dict(key="bdx_rvty", buyer=150, target=170, name="[DEMO] Becton Dickinson x Revvity (under diligence)", status="active", premium=0.30, cash=0.70,
         fin=0.45, rate=0.063, syn_pct=0.045, real=0.80, rev_adj=1.18, cim_g=+0.09, mp_g=+0.04, margin_delta=+0.05, conc=0.47,
         retention=(0.91, 0.86, 0.82), assumptions={"procurement_synergy": "0.15", "cost_synergy_pct_of_target_costs": "0.07"},
         outcome=None, litigation="an unresolved supplier contract dispute and a pending class action", regulatory="a possible second request given overlapping diagnostics instruments",
         transcript=True, rich_ai=True),
    dict(key="emr_ndsn", buyer=171, target=213, name="[DEMO] Emerson x Nordson (under diligence)", status="active", premium=0.25, cash=0.55,
         fin=0.30, rate=0.060, syn_pct=0.035, real=0.85, rev_adj=1.06, cim_g=+0.05, mp_g=+0.03, margin_delta=+0.04, conc=0.19,
         retention=(0.89, 0.88, 0.88), assumptions={"procurement_synergy": "0.11", "cost_synergy_pct_of_target_costs": "0.045"},
         outcome=None, litigation="an environmental remediation claim at a former manufacturing site", regulatory="CFIUS review is not expected but foreign antitrust filings are required",
         transcript=True, rich_ai=False),
    dict(key="itw_iex", buyer=192, target=336, name="[DEMO] Illinois Tool Works x IDEX", status="closed", premium=0.24, cash=1.00,
         fin=0.60, rate=0.057, syn_pct=0.028, real=0.90, rev_adj=1.00, cim_g=+0.02, mp_g=+0.015, margin_delta=+0.015, conc=0.15,
         retention=(0.92, 0.92, 0.91), assumptions={"procurement_synergy": "0.11", "cost_synergy_pct_of_target_costs": "0.035"},
         outcome=("Run-rate cost synergy", 0.028, 0.029, "Enterprise-wide lean program exceeded targets"),
         litigation="no material litigation other than routine product claims", regulatory="clearance obtained without conditions"),
]


def money(x: float) -> str:
    return f"${x / 1e9:.2f} billion" if abs(x) >= 1e9 else f"${x / 1e6:.0f} million"


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def clean_abbott_validation_data(db) -> None:
    """Removes what the live validation run added to the Abbott deal (controlled-contradiction doc, audio meeting, runs, memory)."""
    abbott = db.scalars(select(Deal).where(Deal.name == "Acquisition of ABBOTT LABORATORIES")).first()
    if abbott:
        db.execute(delete(DealDocument).where(DealDocument.deal_id == abbott.id, DealDocument.title.like("E2E controlled test%")))
        for model in (ManagementMeeting, Investigation, DealStressRun, DealKnowledge, DealOutcome, Claim, ClaimContradiction, OpenRequest):
            db.execute(delete(model).where(model.deal_id == abbott.id))
    db.commit()


def clean() -> None:
    db = SessionLocal()
    names = [d["name"] for d in DEALS]
    deal_ids = [d.id for d in db.scalars(select(Deal).where(Deal.name.in_(names))).all()]
    clean_abbott_validation_data(db)
    for deal_id in deal_ids:
        db.execute(delete(DealDocument).where(DealDocument.deal_id == deal_id))
        db.execute(delete(Deal).where(Deal.id == deal_id))  # cascades scenarios, runs, meetings, memory, outcomes
    db.commit()
    print(f"cleaned {len(deal_ids)} demo deals and the Abbott validation data")


def target_facts(db, company_id: int) -> dict:
    metrics = compute_company_metrics(db, company_id)
    _p, values = latest_annual_values(db, company_id)
    snap = db.scalars(select(MarketSnapshot).where(MarketSnapshot.company_id == company_id, MarketSnapshot.market_cap.isnot(None))
                      .order_by(MarketSnapshot.as_of_date.desc())).first()
    from app.services.financial_data_access import load_values_by_period

    annual = sorted((p for p in load_values_by_period(db, company_id) if p.period_type == "annual"), key=lambda p: p.period_end, reverse=True)
    prior = load_values_by_period(db, company_id)[annual[1]].get("revenue") if len(annual) > 1 else None
    net_debt = metrics.net_debt.value if metrics.net_debt is not None else None
    return {
        "prior_revenue": float(prior) if prior is not None else float(values["revenue"]) / 1.05,
        "net_debt": float(net_debt) if net_debt is not None else 0.0,
        "revenue": float(values["revenue"]), "growth": float(metrics.revenue_growth.value) if metrics.revenue_growth.value is not None else 0.05,
        "ebitda_margin": float(metrics.ebitda_margin.value) if metrics.ebitda_margin.value is not None else 0.20,
        "price": float(snap.share_price), "shares": float(snap.shares_outstanding),
        "year": metrics.latest_period.fiscal_year if metrics.latest_period else 2025,
    }


def documents_for(d: dict, t: dict, buyer_name: str, target_name: str) -> list[tuple[str, str, str]]:
    r = t["revenue"]
    cim_rev = r * d["rev_adj"]
    fy = f"FY{t['year']}"
    cim_growth, mp_growth = max(t["growth"] + d["cim_g"], 0.0), max(t["growth"] + d["mp_g"], 0.0)
    ebitda_claim = t["ebitda_margin"] + d["margin_delta"]
    syn = r * d["syn_pct"]
    r1, r2, r3 = d["retention"]
    y = t["year"]
    docs = [
        ("[DEMO] SYNTHETIC Confidential Information Memorandum", "other", f"""{SYN}

CONFIDENTIAL INFORMATION MEMORANDUM (excerpt) - {target_name}
Revenue of {money(cim_rev)} in {fy}.
The CIM highlights revenue growth of {pct(cim_growth)} for {fy}, driven by new product launches and pricing.
Adjusted EBITDA margin was {pct(ebitda_claim)} in {fy}.
Our top 3 customers account for {pct(d['conc'])} of revenue, with multi-year agreements in place.
Management targets run-rate synergies of {money(syn)} within three years of closing.
"""),
        ("[DEMO] SYNTHETIC Management Presentation", "management_presentation", f"""{SYN}

MANAGEMENT PRESENTATION (excerpt) - {target_name}
Management expects revenue growth of {pct(mp_growth)} in {fy} and continued margin expansion.
Customer retention was {pct(r1)} in FY{y - 2}.
Customer retention was {pct(r2)} in FY{y - 1}.
Customer retention was {pct(r3)} in FY{y}.
We expect retention to remain stable in the forecast period.
The business plan assumes synergies of {money(syn * 0.9)} supported by procurement savings and facility consolidation.
"""),
        ("[DEMO] SYNTHETIC Legal and Regulatory DD Memo", "due_diligence", f"""{SYN}

LEGAL AND REGULATORY DUE DILIGENCE MEMO - {target_name}
Litigation: the company is a defendant in {d['litigation']}. Plaintiffs seek damages and a settlement is under discussion.
Regulatory: {d['regulatory']}. Antitrust approval is required before closing and the review timeline is uncertain.
Tax: an open tax audit relating to transfer pricing could result in an assessment; unrecognized tax benefits are disclosed.
Compliance: no regulatory investigation has been reported, and the company states it is in compliance with applicable laws.
"""),
        ("[DEMO] SYNTHETIC Commercial and Operational DD Memo", "due_diligence", f"""{SYN}

COMMERCIAL AND OPERATIONAL DUE DILIGENCE MEMO - {target_name}
Customers: concentration is a key risk because the largest customers renew annually and several contracts include termination for convenience.
Suppliers: a single-source supplier provides a critical component, creating supply chain disruption risk; dual sourcing is planned.
Technology: legacy ERP systems require migration and integration complexity is expected to be high.
Cyber: a ransomware incident in the prior year caused a short production outage; data privacy controls have since been strengthened.
People: attrition among key employees increased and retention agreements are being negotiated; management succession is not fully defined.
"""),
        ("[DEMO] SYNTHETIC Financial Model Summary (table)", "other", f"""{SYN}

FINANCIAL MODEL SUMMARY - {target_name}
Selected financial data ($ in millions)
                              FY{y - 1}      FY{y}      FY{y + 1}E
Revenue                       {t['prior_revenue'] / 1e6:,.0f}      {cim_rev / 1e6:,.0f}      {cim_rev * (1 + mp_growth) / 1e6:,.0f}
Cost of revenue               {t['prior_revenue'] * 0.55 / 1e6:,.0f}      {cim_rev * 0.54 / 1e6:,.0f}      {cim_rev * (1 + mp_growth) * 0.53 / 1e6:,.0f}
Adjusted EBITDA margin (%)    {(ebitda_claim - 0.01) * 100:.1f}      {ebitda_claim * 100:.1f}      {(ebitda_claim + 0.01) * 100:.1f}
Net debt                      {t['net_debt'] / 1e6:,.0f}      {t['net_debt'] * 0.95 / 1e6:,.0f}      {t['net_debt'] * 0.85 / 1e6:,.0f}
"""),
        ("[DEMO] SYNTHETIC Draft Merger Agreement Summary", "merger_agreement", f"""{SYN}

DRAFT MERGER AGREEMENT SUMMARY - {buyer_name} / {target_name}
Closing is conditional on regulatory approval, and the agreement includes a termination fee payable by the buyer if approval is not obtained.
A financing condition is excluded; the buyer has committed financing. The target's material contracts contain change of control provisions requiring consent.
A material adverse effect clause applies to the target's business, with carve-outs for general market conditions.
"""),
    ]
    return docs


def transcript_for(d: dict, t: dict) -> str:
    r = t["revenue"]
    stated = r * d["rev_adj"]
    fy = f"FY{t['year']}"
    return f"""Buyer CFO [00:12]: Thanks for joining. Can you confirm last year's revenue and how you expect retention to trend?
Target CFO [00:30]: Revenue was {money(stated)} in {fy}. We expect retention to remain stable next year.
Buyer CFO [01:05]: What is the customer churn rate by cohort?
Target CFO [01:15]: I don't have that number in front of me. We'll get back to you with the cohort schedule.
Buyer CFO [02:10]: And the litigation exposure?
Target CFO [02:20]: We lost a major customer last quarter and a regulatory investigation is open in one jurisdiction. I'll send the legal schedule after the call.
Buyer Corp Dev [03:40]: Do you expect margin expansion to continue?
Target CEO [03:50]: Management expects EBITDA margin of {pct(t['ebitda_margin'] + d['margin_delta'] + 0.01)} in {fy}.
"""


def post(path: str, **kwargs):
    r = client.post(f"{API}{path}", **kwargs)
    r.raise_for_status()
    return r.json()


def seed() -> None:
    db = SessionLocal()
    clean_abbott_validation_data(db)
    existing = {d.name: d.id for d in db.scalars(select(Deal)).all()}
    created = []
    for d in DEALS:
        if d["name"] in existing:
            print("skip (exists):", d["name"])
            continue
        t = target_facts(db, d["target"])
        buyer_t = target_facts(db, d["buyer"])
        buyer_name = db.get(__import__("app.models.company", fromlist=["Company"]).Company, d["buyer"]).legal_name
        target_name = db.get(__import__("app.models.company", fromlist=["Company"]).Company, d["target"]).legal_name

        deal = post("/deals", json={"name": d["name"], "deal_type": "buy_side", "buyer_company_id": d["buyer"], "target_company_id": d["target"],
                                    "status": "draft", "description": "SYNTHETIC DEMO DEAL for product walkthrough - not a real transaction."})
        deal_id = deal["id"]
        offer = t["price"] * (1 + d["premium"])
        equity = offer * t["shares"]
        scenario = post(f"/deals/{deal_id}/scenarios", json={"name": "Base Case", "inputs": {
            "buyer_company_id": d["buyer"], "target_company_id": d["target"], "offer_price_per_share": f"{offer:.2f}",
            "target_shares_outstanding": f"{t['shares']:.0f}", "buyer_shares_outstanding": f"{buyer_t['shares']:.0f}",
            "acquirer_share_price": f"{buyer_t['price']:.2f}", "cash_consideration_percent": f"{d['cash']:.4f}",
            "stock_consideration_percent": f"{1 - d['cash']:.4f}", "transaction_fees_percent": "0.01",
            "financing_amount": f"{equity * d['cash'] * d['fin']:.0f}", "interest_rate": f"{d['rate']}", "tax_rate": "0.21",
            "synergy_amount": f"{t['revenue'] * d['syn_pct']:.0f}", "synergy_realization_percent": f"{d['real']}"}})

        for title, doc_type, body in documents_for(d, t, buyer_name, target_name):
            path = Path(tempfile.gettempdir()) / f"{d['key']}_{abs(hash(title)) % 10**6}.txt"
            path.write_text(body, encoding="utf-8")
            with path.open("rb") as f:
                doc = post("/documents", files={"file": (path.name, f, "text/plain")},
                           data={"company_id": d["target"], "document_type": doc_type, "title": title, "deal_id": deal_id})
            post(f"/documents/{doc['id']}/process")

        post(f"/deals/{deal_id}/truth/run", json={})
        if d.get("transcript"):
            post(f"/deals/{deal_id}/meetings/transcript", json={"title": "[DEMO] Management call (synthetic transcript)",
                                                                  "transcript_text": transcript_for(d, t), "use_llm": False})
        rich = d.get("rich_ai", False)
        post(f"/deals/{deal_id}/investigations", json={"categories": ["customer", "legal", "regulatory", "cyber"] if rich else None,
                                                       "max_iterations": 1 if rich else 2, "use_llm": rich})
        post(f"/deals/{deal_id}/stress/run", json={"scenario_id": scenario["id"], "use_llm": False, "max_runs": 150})
        created.append((deal_id, d))
        print("seeded:", d["name"], "-> deal", deal_id)

    # Memory + outcomes + status, after all deals exist so similarity has something to retrieve.
    for deal_id, d in created:
        post(f"/deals/{deal_id}/memory/capture", json={"share_across_deals": True, "assumptions": [
            {"category": k, "value": v, "unit": "ratio", "basis": "addressable spend" if "procurement" in k else "target cost base"}
            for k, v in d["assumptions"].items()]})
        if d["outcome"]:
            metric, projected, actual, cause = d["outcome"]
            t = target_facts(db, d["target"])
            post(f"/deals/{deal_id}/memory/outcomes", json={
                "category": "synergy", "metric": f"{metric} (demo)", "projected": f"{t['revenue'] * projected:.0f}",
                "actual": f"{t['revenue'] * actual:.0f}", "unit": "usd", "cause": f"{cause} (synthetic demo outcome)", "shareable": True})
            post(f"/deals/{deal_id}/memory/capture", json={"share_across_deals": True, "assumptions": [
                {"category": k, "value": v, "unit": "ratio", "basis": "addressable spend" if "procurement" in k else "target cost base"}
                for k, v in d["assumptions"].items()]})
        if d["status"] != "draft":
            r = client.patch(f"{API}/deals/{deal_id}", json={"status": d["status"]})
            r.raise_for_status()
    print("done:", len(created), "demo deals created")


if __name__ == "__main__":
    if "--clean" in sys.argv:
        clean()
    else:
        seed()
