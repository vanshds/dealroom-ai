"""Tests for due diligence category analysis (M7.4)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.schemas.dd_analysis import LLMCategoryAnalysisOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.dd_analysis_service import ALL_CATEGORIES, analyze_category
from app.services.document_pipeline_service import process_document
from app.services.llm_provider import MockLLMProvider
from tests.pdf_test_helpers import build_pdf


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


def test_all_20_categories_are_registered() -> None:
    assert len(ALL_CATEGORIES) == 20
    assert "business_overview" in ALL_CATEGORIES
    assert "other" in ALL_CATEGORIES


def test_grounded_category_analysis_returns_findings_and_citations(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Analysis Grounded Co.")
    _upload_and_process(db_session, company_id, ["Top 3 customers represent 60% of total revenue."], title="Customers Memo")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMCategoryAnalysisOutput(
            summary="Customer base is concentrated.",
            key_findings=["Top 3 customers = 60% of revenue"],
            risks=["High customer concentration risk"],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = analyze_category(db_session, company_id=company_id, category="customer_concentration", provider=provider)

    assert result.grounding_status == "grounded"
    assert result.summary == "Customer base is concentrated."
    assert len(result.key_findings) == 1
    assert len(result.citations) == 1


def test_no_evidence_returns_insufficient_evidence_without_forcing_a_conclusion(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Analysis No Evidence Co.")
    provider = MockLLMProvider()

    result = analyze_category(db_session, company_id=company_id, category="litigation", provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.summary is None
    assert result.key_findings == []
    assert result.risks == []
    assert provider.call_log == []


def test_insufficient_evidence_from_model_clears_any_findings_it_still_wrote(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Analysis Weak Evidence Co.")
    _upload_and_process(db_session, company_id, ["Unrelated content."], title="Unrelated Doc")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMCategoryAnalysisOutput(
            summary="Should not appear.",
            key_findings=["Should not appear either"],
            risks=[],
            grounding_assessment="insufficient_evidence",
            cited_evidence_indices=[],
        )
    )

    result = analyze_category(db_session, company_id=company_id, category="litigation", provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.summary is None
    assert result.key_findings == []


def test_document_type_and_document_id_filters_are_applied(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Analysis Filter Co.")
    doc = _upload_and_process(db_session, company_id, ["Segment performance details."], title="Segment Report")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMCategoryAnalysisOutput(
            summary="Segment info found.",
            key_findings=["Found it"],
            risks=[],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = analyze_category(
        db_session, company_id=company_id, category="segment_performance", document_id=doc.id, provider=provider
    )

    assert result.grounding_status == "grounded"
    assert result.citations[0].document_id == doc.id
