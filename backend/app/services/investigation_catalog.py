"""Hypothesis catalog for the DD Investigator.

Each hypothesis is a testable question: a retrieval query likely to surface
supporting text, a second query likely to surface CONTRADICTING text, the
information that would be needed to confirm/size it, and the follow-up
request to send if it cannot be resolved. Iteration 2+ uses `DRILL_DOWNS`
to dig deeper into hypotheses that came back supported.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Hypothesis:
    key: str
    category: str
    title: str
    query: str
    contra_query: str
    required_info: tuple[str, ...] = ()
    follow_up: str = ""
    related_metrics: tuple[str, ...] = ()
    parent_key: str | None = None
    extractor: str | None = None  # deterministic extractor name, e.g. "customer_concentration"


def _h(key, category, title, query, contra_query, required, follow_up, metrics=(), extractor=None):
    return Hypothesis(
        key=key, category=category, title=title, query=query, contra_query=contra_query,
        required_info=tuple(required), follow_up=follow_up, related_metrics=tuple(metrics), extractor=extractor,
    )


CATALOG: tuple[Hypothesis, ...] = (
    _h("fin_quality_of_earnings", "financial", "Reported earnings include one-time items or aggressive adjustments",
       "non-recurring one-time items adjusted EBITDA add-backs restructuring charges",
       "no adjustments reported equals adjusted earnings quality of earnings clean",
       ["Quality of earnings report", "EBITDA bridge from reported to adjusted"],
       "Provide an EBITDA bridge reconciling reported to adjusted earnings with support for each add-back.",
       ["ebitda", "ebitda_margin", "net_income"]),
    _h("com_competition", "commercial", "Competitive pressure or pricing erosion threatens revenue",
       "competition market share loss pricing pressure competitors discounting demand decline",
       "market leader pricing power growing demand market share gains",
       ["Market share data by segment", "Pricing history"],
       "Provide market share and price/volume data by segment for the last three years.",
       ["revenue", "revenue_growth"]),
    _h("cus_concentration", "customer", "Revenue is concentrated in a small number of customers",
       "top customers percent of revenue customer concentration largest customer accounts for",
       "diversified customer base no single customer exceeds 10% of revenue",
       ["Revenue by customer for the top 10 customers", "Contract terms and renewal status of top customers"],
       "Provide revenue contribution and renewal status for the top 10 customers.",
       ["customer_concentration", "revenue"], extractor="customer_concentration"),
    _h("cus_retention", "customer", "Customer retention or churn is deteriorating",
       "customer retention churn rate attrition lost customers renewal rate",
       "retention improved stable churn low renewal rate high",
       ["Cohort retention data for the last 3-5 years"],
       "Provide gross and net revenue retention by cohort for the last five years.",
       ["retention", "churn"]),
    _h("sup_dependency", "supplier", "Dependence on single-source or concentrated suppliers",
       "single source supplier dependency sole supplier supply chain disruption supplier concentration",
       "multiple suppliers dual sourced diversified supply base",
       ["Spend by supplier", "Supply agreements and substitutability"],
       "Provide spend by supplier for the top 10 suppliers and identify any single-source inputs.",
       ["revenue"]),
    _h("ops_disruption", "operational", "Operational capacity, quality or restructuring issues",
       "capacity constraints plant closure operational disruption restructuring production outage quality recall",
       "operations running at target capacity no disruption stable operations",
       ["Capacity utilization and capex plans", "Incident / recall history"],
       "Provide capacity utilization, major incident history and planned restructuring actions.",
       ["capex", "operating_margin"]),
    _h("reg_exposure", "regulatory", "Regulatory investigation, compliance gap or approval risk",
       "regulatory investigation compliance violation licence approval required antitrust consent decree fine",
       "in compliance with applicable laws no regulatory proceedings",
       ["Regulatory correspondence", "Required approvals for the transaction"],
       "List all open regulatory matters and the approvals required to close.",
       []),
    _h("leg_litigation", "legal", "Material litigation, claims or contingent liabilities",
       "litigation lawsuit claim settlement damages indemnification contingent liability arbitration",
       "no material litigation no pending legal proceedings",
       ["Litigation schedule with exposure estimates", "Insurance coverage"],
       "Provide a schedule of pending and threatened litigation with amounts claimed, reserves and insurance coverage.",
       ["net_income", "net_debt"]),
    _h("tax_exposure", "tax", "Uncertain tax positions or tax disputes",
       "uncertain tax positions tax audit dispute transfer pricing tax assessment unrecognized tax benefits",
       "no tax disputes tax compliant no pending tax audits",
       ["Tax audit history", "Uncertain tax position reserves"],
       "Provide open tax audits, assessments and the reserve for uncertain tax positions.",
       ["net_income"]),
    _h("tech_debt", "technology", "Legacy systems, technology obsolescence or integration complexity",
       "legacy systems technology obsolescence end of life platform migration integration complexity software licence",
       "modern architecture recently upgraded scalable platform",
       ["IT architecture overview", "Planned technology spend"],
       "Provide the IT systems inventory, end-of-life dates and planned remediation spend.",
       ["capex"]),
    _h("cyber_incident", "cyber", "Cybersecurity incidents or data-privacy exposure",
       "data breach cyber incident ransomware unauthorized access data privacy GDPR security vulnerability",
       "no security incidents penetration tested certified ISO 27001 SOC 2",
       ["Incident log", "Latest penetration test / SOC 2 report"],
       "Provide the security incident log for the last three years and the latest independent security assessment.",
       []),
    _h("hr_retention", "hr", "Key-employee, labor or pension exposure",
       "key employees attrition labor dispute union retention agreements pension deficit headcount reduction",
       "low attrition stable workforce no labor disputes",
       ["Key employee retention arrangements", "Pension funding status"],
       "Provide attrition data, key-employee retention terms and pension funding status.",
       []),
    _h("mgmt_dependency", "management", "Management turnover, key-person dependency or governance concerns",
       "management turnover departure key person dependency related party transaction governance succession",
       "experienced stable management team succession plan independent board",
       ["Management tenure and succession plan", "Related-party transaction schedule"],
       "Provide the management organization chart with tenure, succession plans and all related-party transactions.",
       []),
    _h("syn_assumptions", "synergy", "Synergy case relies on aggressive or unsupported assumptions",
       "synergies cost savings integration costs run-rate synergies dis-synergies one-time costs timing",
       "synergies validated bottom-up conservative integration plan",
       ["Bottom-up synergy build", "Integration cost estimate and timeline"],
       "Provide the bottom-up synergy build by category with timing, one-off costs and owners.",
       ["synergies"]),
    _h("val_forecast", "valuation", "Forecast growth and margin assumptions look aggressive versus history",
       "forecast projections growth assumptions margin expansion management case budget guidance",
       "forecast in line with historical performance conservative assumptions",
       ["Financial model with assumptions", "Bridge from historical to forecast growth"],
       "Provide the financial model and a bridge explaining forecast growth versus historical growth.",
       ["revenue_growth", "ebitda_margin"]),
    _h("txn_conditions", "transaction_structure", "Closing conditions, change-of-control or financing terms create deal risk",
       "change of control termination fee financing condition material adverse effect closing conditions consent required",
       "no change of control provisions no financing condition customary conditions",
       ["Material contracts with change-of-control clauses", "Draft merger agreement conditions"],
       "List all contracts with change-of-control or consent requirements and the draft closing conditions.",
       ["net_debt"]),
)

CATALOG_BY_KEY = {h.key: h for h in CATALOG}

# Iteration 2+: for a hypothesis that came back supported, dig into the specifics.
DRILL_DOWNS: dict[str, tuple[Hypothesis, ...]] = {
    "cus_concentration": (
        Hypothesis("cus_contract_expiry", "customer", "Top customer contracts expire or lack renewal commitments",
                   "customer contract expiry expiration renewal term termination for convenience",
                   "long-term contracts multi-year renewal committed",
                   ("Contract expiry dates for top customers",), "Provide contract expiry and renewal dates for the top 10 customers.",
                   ("customer_concentration",), parent_key="cus_concentration"),
        Hypothesis("cus_dependency_trend", "customer", "Customer concentration is increasing over time",
                   "concentration increased top customers share of revenue year over year trend",
                   "concentration decreased diversification new customers",
                   ("Top-customer revenue share by year",), "Provide top-10 customer revenue share for each of the last five years.",
                   ("customer_concentration",), parent_key="cus_concentration"),
    ),
    "leg_litigation": (
        Hypothesis("leg_exposure_sizing", "legal", "Litigation exposure is large relative to reserves",
                   "amount claimed damages sought reserve accrued insurance coverage settlement amount",
                   "fully insured fully reserved immaterial claim",
                   ("Amounts claimed and reserves by matter",), "Provide amounts claimed, reserves and insurance coverage by matter.",
                   ("net_income",), parent_key="leg_litigation"),
    ),
    "reg_exposure": (
        Hypothesis("reg_approval_timeline", "regulatory", "Regulatory approvals may delay or block closing",
                   "regulatory approval timeline second request antitrust review waiting period conditions divestiture",
                   "approval obtained early termination granted no objection",
                   ("Required approvals and expected timeline",), "Provide the regulatory approval plan and expected timeline to closing.",
                   (), parent_key="reg_exposure"),
    ),
    "syn_assumptions": (
        Hypothesis("syn_integration_cost", "synergy", "One-time integration costs are understated relative to synergies",
                   "one-time integration costs restructuring severance cost to achieve synergies",
                   "costs to achieve included fully funded integration budget",
                   ("Cost to achieve by category",), "Provide the cost-to-achieve for each synergy category with timing.",
                   ("synergies",), parent_key="syn_assumptions"),
    ),
    "val_forecast": (
        Hypothesis("val_growth_drivers", "valuation", "Forecast growth lacks supporting operating drivers",
                   "growth drivers pipeline backlog new products pricing volume growth bridge assumptions",
                   "contracted backlog supports growth identified drivers",
                   ("Operating driver build for forecast growth",), "Provide the volume/price/new-business drivers behind forecast growth.",
                   ("revenue_growth",), parent_key="val_forecast"),
    ),
}
