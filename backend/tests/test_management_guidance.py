"""Tests for management guidance / forward-looking statement extraction (M7.6)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.schemas.management_guidance import LLMExtractedStatement, LLMManagementExtractionOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.llm_provider import MockLLMProvider
from app.services.management_guidance_service import extract_management_statements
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


def test_forward_looking_guidance_is_flagged_and_not_presented_as_fact(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Guidance Co.")
    _upload_and_process(
        db_session, company_id, ["Management expects revenue to grow 15% next fiscal year."], title="Earnings Call"
    )

    provider = MockLLMProvider()
    provider.queue_response(
        LLMManagementExtractionOutput(
            statements=[
                LLMExtractedStatement(
                    statement="Management expects revenue to grow 15% next fiscal year.",
                    statement_type="guidance",
                    is_forward_looking=True,
                    period="next fiscal year",
                    cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = extract_management_statements(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "grounded"
    assert len(result.statements) == 1
    assert result.statements[0].is_forward_looking is True
    assert result.statements[0].statement_type == "guidance"
    assert result.statements[0].period == "next fiscal year"
    assert result.statements[0].source == "Earnings Call"
    assert len(result.statements[0].citations) == 1


def test_completed_action_is_not_forward_looking(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Completed Action Co.")
    _upload_and_process(db_session, company_id, ["The company completed the acquisition of Acme Corp in Q2."], title="10-K")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMManagementExtractionOutput(
            statements=[
                LLMExtractedStatement(
                    statement="The company completed the acquisition of Acme Corp in Q2.",
                    statement_type="other",
                    is_forward_looking=False,
                    period="Q2",
                    cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = extract_management_statements(db_session, company_id=company_id, provider=provider)

    assert result.statements[0].is_forward_looking is False


def test_no_evidence_returns_insufficient_evidence(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Guidance No Evidence Co.")
    provider = MockLLMProvider()

    result = extract_management_statements(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.statements == []
    assert provider.call_log == []


def test_statement_with_no_valid_citation_is_dropped(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Guidance No Citation Co.")
    _upload_and_process(db_session, company_id, ["Some content."], title="Doc")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMManagementExtractionOutput(
            statements=[
                LLMExtractedStatement(
                    statement="Invented statement.",
                    statement_type="guidance",
                    is_forward_looking=True,
                    period="",
                    cited_evidence_indices=[42],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[],
        )
    )

    result = extract_management_statements(db_session, company_id=company_id, provider=provider)

    assert result.statements == []
    assert result.grounding_status == "insufficient_evidence"
