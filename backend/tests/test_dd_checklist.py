"""Tests for the due diligence checklist (M7.8)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.services.dd_analysis_service import ALL_CATEGORIES
from app.schemas.due_diligence import LLMQAOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.dd_checklist_service import build_checklist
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


def test_checklist_has_one_item_per_category(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Checklist No Docs Co.")
    provider = MockLLMProvider()

    result = build_checklist(db_session, company_id=company_id, provider=provider)

    assert len(result.items) == len(ALL_CATEGORIES)
    assert {item.category for item in result.items} == set(ALL_CATEGORIES)


def test_checklist_items_with_no_documents_are_insufficient_evidence_not_answered(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Checklist Empty Co.")
    provider = MockLLMProvider()

    result = build_checklist(db_session, company_id=company_id, provider=provider)

    assert all(item.status == "insufficient_evidence" for item in result.items)
    assert all(item.evidence_available is False for item in result.items)
    assert all(item.answer is None for item in result.items)
    assert provider.call_log == []  # no evidence anywhere -> never calls the LLM


def test_checklist_marks_grounded_answers_as_answered_with_evidence(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Checklist Grounded Co.")
    _upload_and_process(db_session, company_id, ["Broad company disclosure covering many topics."], title="Broad Disclosure")

    provider = MockLLMProvider()
    for _ in ALL_CATEGORIES:
        provider.queue_response(
            LLMQAOutput(answer="A grounded answer.", grounding_assessment="grounded", cited_evidence_indices=[0])
        )

    result = build_checklist(db_session, company_id=company_id, provider=provider)

    assert all(item.status == "answered" for item in result.items)
    assert all(item.evidence_available for item in result.items)
    assert all(item.answer == "A grounded answer." for item in result.items)


def test_checklist_never_marks_answered_without_supporting_evidence(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Checklist Unsupported Co.")
    _upload_and_process(db_session, company_id, ["Some content."], title="Doc")

    provider = MockLLMProvider()
    for _ in ALL_CATEGORIES:
        # The model claims "grounded" but cites nothing real - must be downgraded.
        provider.queue_response(
            LLMQAOutput(answer="Unsupported claim.", grounding_assessment="grounded", cited_evidence_indices=[999])
        )

    result = build_checklist(db_session, company_id=company_id, provider=provider)

    assert all(item.status == "insufficient_evidence" for item in result.items)
    assert all(not item.citations for item in result.items)
