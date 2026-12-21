"""Deal DD summary (M7.9).

Purely a composition layer: every factual section is built from
dd_analysis_service (already evidence-grounded) and risk_extraction_service
(already evidence-grounded) - this module makes no LLM call of its own and
therefore cannot introduce a new, less-grounded claim. The executive
summary is assembled deterministically from the sections' own grounded
summaries, never freely generated.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.schemas.dd_analysis import CATEGORY_QUESTIONS
from app.schemas.dd_checklist import DDChecklistItem
from app.schemas.dd_summary import DDSummaryResult, DDSummarySection, InformationGap
from app.services.dd_analysis_service import analyze_category
from app.services.dd_followup_service import generate_followups_from_gaps, generate_followups_from_risks
from app.services.llm_provider import LLMProvider, get_llm_provider
from app.services.risk_extraction_service import extract_risks

_SECTION_CATEGORIES: dict[str, list[str]] = {
    "business": ["business_overview"],
    "financial": ["financial_risk"],
    "customers": ["customer_concentration"],
    "suppliers": ["supplier_concentration"],
    "operations": ["operational_risk"],
    "management": ["management"],
    "legal_regulatory": ["litigation", "regulatory_risk"],
    "strategic": ["competitive_position"],
}

_SECTION_TITLES: dict[str, str] = {
    "business": "Business",
    "financial": "Financial",
    "customers": "Customers",
    "suppliers": "Suppliers",
    "operations": "Operations",
    "management": "Management",
    "legal_regulatory": "Legal / Regulatory",
    "strategic": "Strategic",
}


def _build_section(
    db: Session, *, company_id: int, section_key: str, document_type: str | None, provider: LLMProvider
) -> tuple[DDSummarySection, list[InformationGap]]:
    categories = _SECTION_CATEGORIES[section_key]
    summaries: list[str] = []
    key_findings: list[str] = []
    citations = []
    gaps: list[InformationGap] = []
    statuses = []

    for category in categories:
        analysis = analyze_category(db, company_id=company_id, category=category, document_type=document_type, provider=provider)
        statuses.append(analysis.grounding_status)
        if analysis.grounding_status == "insufficient_evidence":
            gaps.append(InformationGap(category=category, question=CATEGORY_QUESTIONS[category]))
            continue
        if analysis.summary:
            summaries.append(analysis.summary)
        key_findings.extend(analysis.key_findings)
        citations.extend(analysis.citations)

    overall_status = "grounded" if any(s != "insufficient_evidence" for s in statuses) else "insufficient_evidence"
    section = DDSummarySection(
        title=_SECTION_TITLES[section_key],
        summary=" ".join(summaries) if summaries else None,
        key_findings=key_findings,
        citations=citations,
        grounding_status=overall_status,
    )
    return section, gaps


def build_summary(
    db: Session,
    *,
    company_id: int,
    document_type: str | None = None,
    provider: LLMProvider | None = None,
) -> DDSummaryResult:
    provider = provider or get_llm_provider()

    sections: dict[str, DDSummarySection] = {}
    all_gaps: list[InformationGap] = []
    for section_key in _SECTION_CATEGORIES:
        section, gaps = _build_section(
            db, company_id=company_id, section_key=section_key, document_type=document_type, provider=provider
        )
        sections[section_key] = section
        all_gaps.extend(gaps)

    risk_result = extract_risks(db, company_id=company_id, document_type=document_type, provider=provider)
    key_risks = [f"{risk.title} ({risk.severity})" for risk in risk_result.risks]

    gap_checklist_items = [
        DDChecklistItem(
            category=gap.category, question=gap.question, status="insufficient_evidence",
            evidence_available=False, answer=None, citations=[],
        )
        for gap in all_gaps
    ]
    follow_up_questions = generate_followups_from_risks(
        risk_result.risks, provider=provider
    ) + generate_followups_from_gaps(gap_checklist_items, provider=provider)

    section_summaries = [s.summary for s in sections.values() if s.summary]
    executive_summary = (
        " ".join(section_summaries)
        if section_summaries
        else "No executive summary could be generated - the available documents did not provide sufficient evidence for any section."
    )

    return DDSummaryResult(
        company_id=company_id,
        executive_summary=executive_summary,
        business=sections["business"],
        financial=sections["financial"],
        customers=sections["customers"],
        suppliers=sections["suppliers"],
        operations=sections["operations"],
        management=sections["management"],
        legal_regulatory=sections["legal_regulatory"],
        strategic=sections["strategic"],
        key_risks=key_risks,
        information_gaps=all_gaps,
        follow_up_questions=follow_up_questions,
    )
