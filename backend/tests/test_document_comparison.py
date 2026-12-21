"""Tests for document comparison (M7.7)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.schemas.document_comparison import LLMChangeItem, LLMComparisonOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.document_comparison_service import compare_documents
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


def test_comparison_reports_newly_mentioned_topic_with_citations(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Comparison Co.")
    doc_a = _upload_and_process(db_session, company_id, ["FY2022 report: revenue grew steadily."], title="FY2022 Report")
    doc_b = _upload_and_process(
        db_session, company_id, ["FY2023 report: revenue grew steadily. New product line launched in APAC."], title="FY2023 Report"
    )

    provider = MockLLMProvider()
    provider.queue_response(
        LLMComparisonOutput(
            newly_mentioned_topics=[LLMChangeItem(description="New APAC product line launch.", cited_evidence_indices=[1])],
            grounding_assessment="grounded",
            cited_evidence_indices=[1],
        )
    )

    result = compare_documents(db_session, company_id=company_id, document_id_a=doc_a.id, document_id_b=doc_b.id, provider=provider)

    assert result.grounding_status == "grounded"
    assert len(result.newly_mentioned_topics) == 1
    assert "APAC" in result.newly_mentioned_topics[0].description
    assert result.newly_mentioned_topics[0].citations[0].document_id == doc_b.id


def test_comparison_never_claims_removal_without_a_validated_citation(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Comparison No Citation Co.")
    doc_a = _upload_and_process(db_session, company_id, ["Some content in document A."], title="Doc A")
    doc_b = _upload_and_process(db_session, company_id, ["Some content in document B."], title="Doc B")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMComparisonOutput(
            removed_topics=[LLMChangeItem(description="Unsupported removal claim.", cited_evidence_indices=[999])],
            grounding_assessment="grounded",
            cited_evidence_indices=[],
        )
    )

    result = compare_documents(db_session, company_id=company_id, document_id_a=doc_a.id, document_id_b=doc_b.id, provider=provider)

    assert result.removed_topics == []
    assert result.grounding_status == "insufficient_evidence"


def test_comparison_requires_both_documents_to_belong_to_the_company(db_session, document_storage_path) -> None:
    from app.core.exceptions import NotFoundError

    company_a = _new_company(db_session, "Comparison Isolation Co. A")
    company_b = _new_company(db_session, "Comparison Isolation Co. B")
    doc_a = _upload_and_process(db_session, company_a, ["Content A."], title="Doc A")
    doc_b = _upload_and_process(db_session, company_b, ["Content B."], title="Doc B")

    provider = MockLLMProvider()
    try:
        compare_documents(db_session, company_id=company_a, document_id_a=doc_a.id, document_id_b=doc_b.id, provider=provider)
        assert False, "expected NotFoundError"
    except NotFoundError:
        pass


def test_comparison_with_unprocessed_document_returns_insufficient_evidence(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Comparison Unprocessed Co.")
    doc_a = _upload_and_process(db_session, company_id, ["Processed content."], title="Doc A")

    stored = document_storage.store_file(company_id, b"unprocessed content", "text/plain")
    doc_b, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type="other",
        title="Unprocessed Doc B",
        file_name="b.txt",
        file_hash=stored.file_hash,
        mime_type="text/plain",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )

    provider = MockLLMProvider()
    result = compare_documents(db_session, company_id=company_id, document_id_a=doc_a.id, document_id_b=doc_b.id, provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert provider.call_log == []
