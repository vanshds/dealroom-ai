"""Tests for the deal DD summary (M7.9)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.schemas.dd_analysis import LLMCategoryAnalysisOutput
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.risk import LLMExtractedRisk, LLMRiskExtractionOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.dd_summary_service import build_summary
from app.services.document_pipeline_service import process_document
from app.services.llm_provider import MockLLMProvider
from tests.pdf_test_helpers import build_pdf

_NUM_SECTION_CATEGORIES = 9  # business_overview, financial_risk, customer_concentration,
# supplier_concentration, operational_risk, management, litigation, regulatory_risk, competitive_position


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload_and_process(db_session, company_id: int, text_pages: list[str], title: str = "Doc"):
    content = build_pdf(text_pages)
    stored = document_storage.store_file(company_id, content, "application/pdf")
    document, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type="other",
        title=title,
        file_name="doc.pdf",
        file_hash=stored.file_hash,
        mime_type="application/pdf",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    return process_document(db_session, document.id)


def test_summary_with_no_documents_reports_gaps_for_every_section(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Summary No Docs Co.")
    provider = MockLLMProvider()
    for _ in range(_NUM_SECTION_CATEGORIES):
        provider.queue_response(
            LLMFollowUpOutput(question="What evidence exists for this?", grounding_assessment="grounded", cited_evidence_indices=[])
        )

    result = build_summary(db_session, company_id=company_id, provider=provider)

    assert result.business.grounding_status == "insufficient_evidence"
    assert result.business.summary is None
    assert len(result.information_gaps) == _NUM_SECTION_CATEGORIES
    assert result.key_risks == []
    assert len(result.follow_up_questions) == _NUM_SECTION_CATEGORIES
    assert "did not provide sufficient evidence" in result.executive_summary.lower()


def test_summary_with_grounded_evidence_populates_sections_and_risks(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Summary Grounded Co.")
    _upload_and_process(db_session, company_id, ["Comprehensive company disclosure covering all topics."], title="Full Disclosure")

    provider = MockLLMProvider()
    for _ in range(_NUM_SECTION_CATEGORIES):
        provider.queue_response(
            LLMCategoryAnalysisOutput(
                summary="Grounded section summary.",
                key_findings=["A grounded finding"],
                risks=[],
                grounding_assessment="grounded",
                cited_evidence_indices=[0],
            )
        )
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Key risk", category="financial_risk", description="A grounded risk.",
                    source_characterization="", cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )
    provider.queue_response(
        LLMFollowUpOutput(question="Please elaborate on the key risk.", grounding_assessment="grounded", cited_evidence_indices=[])
    )

    result = build_summary(db_session, company_id=company_id, provider=provider)

    assert result.business.grounding_status == "grounded"
    assert result.business.summary == "Grounded section summary."
    assert result.information_gaps == []
    assert result.key_risks == ["Key risk (identified)"]
    assert len(result.follow_up_questions) == 1
    assert "Grounded section summary" in result.executive_summary


def test_every_factual_section_carries_citations_when_grounded(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Summary Citations Co.")
    _upload_and_process(db_session, company_id, ["Broad disclosure."], title="Doc")

    provider = MockLLMProvider()
    for _ in range(_NUM_SECTION_CATEGORIES):
        provider.queue_response(
            LLMCategoryAnalysisOutput(
                summary="Summary.", key_findings=["Finding"], risks=[], grounding_assessment="grounded", cited_evidence_indices=[0]
            )
        )
    provider.queue_response(LLMRiskExtractionOutput(risks=[], grounding_assessment="insufficient_evidence", cited_evidence_indices=[]))

    result = build_summary(db_session, company_id=company_id, provider=provider)

    assert len(result.business.citations) > 0
    assert len(result.financial.citations) > 0
