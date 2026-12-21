"""Tests for evidence-grounded Q&A (M7.2) and citations (M7.3)."""

from __future__ import annotations

from app.core.exceptions import LLMProviderError
from app.schemas.company import CompanyCreate
from app.schemas.due_diligence import LLMQAOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.due_diligence_service import answer_question
from app.services.llm_provider import MockLLMProvider
from tests.pdf_test_helpers import build_pdf


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload_and_process(db_session, company_id: int, text_pages: list[str], document_type: str = "other", title: str = "Doc"):
    content = build_pdf(text_pages)
    stored = document_storage.store_file(company_id, content, "application/pdf")
    document, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type=document_type,
        title=title,
        file_name="doc.pdf",
        file_hash=stored.file_hash,
        mime_type="application/pdf",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    return process_document(db_session, document.id)


# --- Grounded answer ---


def test_grounded_answer_returns_answer_and_valid_citations(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA Grounded Co.")
    document = _upload_and_process(
        db_session, company_id, ["The company's largest customer accounts for 40% of revenue."], title="Customer Memo"
    )

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(
            answer="The largest customer accounts for 40% of revenue (Evidence 0).",
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = answer_question(
        db_session, company_id=company_id, question="What is customer concentration?", provider=provider
    )

    assert result.grounding_status == "grounded"
    assert result.answer is not None
    assert len(result.citations) == 1
    assert result.citations[0].document_id == document.id
    assert result.citations[0].document_title == "Customer Memo"
    assert result.model_name == provider.model_name


# --- Insufficient evidence: no retrieval at all ---


def test_no_evidence_returns_insufficient_evidence_without_calling_provider(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA No Docs Co.")
    provider = MockLLMProvider()

    result = answer_question(db_session, company_id=company_id, question="Anything?", provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.answer is None
    assert result.citations == []
    assert provider.call_log == []  # never called the LLM when there's nothing to ground on


# --- Insufficient evidence: LLM itself says so ---


def test_llm_reports_insufficient_evidence_is_preserved(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA LLM Says No Co.")
    _upload_and_process(db_session, company_id, ["Unrelated content about office locations."], title="Offices")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(answer="The evidence does not address this question.", grounding_assessment="insufficient_evidence", cited_evidence_indices=[])
    )

    result = answer_question(
        db_session, company_id=company_id, question="What is the litigation exposure?", provider=provider
    )

    assert result.grounding_status == "insufficient_evidence"
    assert result.citations == []


# --- Partial grounding ---


def test_partially_grounded_answer_keeps_only_valid_citations(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA Partial Co.")
    _upload_and_process(db_session, company_id, ["Revenue grew 10% year over year."], title="Revenue Memo")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(
            answer="Revenue grew 10% (Evidence 0), though margin trends are unclear.",
            grounding_assessment="partially_grounded",
            cited_evidence_indices=[0],
        )
    )

    result = answer_question(
        db_session, company_id=company_id, question="How did revenue and margin trend?", provider=provider
    )

    assert result.grounding_status == "partially_grounded"
    assert len(result.citations) == 1


# --- Fake citation index is dropped, never fabricated ---


def test_citation_index_outside_evidence_range_is_dropped(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA Fake Citation Co.")
    _upload_and_process(db_session, company_id, ["Some real evidence text."], title="Real Doc")

    provider = MockLLMProvider()
    # The model hallucinates a citation to evidence index 5, which does not exist (only index 0 was given).
    provider.queue_response(
        LLMQAOutput(answer="A fabricated claim.", grounding_assessment="grounded", cited_evidence_indices=[5])
    )

    result = answer_question(db_session, company_id=company_id, question="What does it say?", provider=provider)

    # The claimed "grounded" status cannot survive with zero real citations.
    assert result.grounding_status == "insufficient_evidence"
    assert result.citations == []


def test_grounded_claim_with_no_citations_at_all_is_downgraded(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA No Citation Co.")
    _upload_and_process(db_session, company_id, ["Some evidence text."], title="Doc")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(answer="An ungrounded claim.", grounding_assessment="grounded", cited_evidence_indices=[])
    )

    result = answer_question(db_session, company_id=company_id, question="Question?", provider=provider)

    assert result.grounding_status == "insufficient_evidence"


# --- Provider error ---


def test_provider_error_is_reported_as_provider_error_not_a_crash(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA Provider Error Co.")
    _upload_and_process(db_session, company_id, ["Evidence text."], title="Doc")

    provider = MockLLMProvider()
    provider.queue_response(LLMProviderError("simulated timeout"))

    result = answer_question(db_session, company_id=company_id, question="Question?", provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None
    assert result.answer is None
    assert result.evidence  # retrieval itself succeeded before the LLM call failed


# --- Malformed output ---


def test_malformed_provider_output_is_reported_as_provider_error(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "QA Malformed Co.")
    _upload_and_process(db_session, company_id, ["Evidence text."], title="Doc")

    provider = MockLLMProvider()
    provider.queue_response("not a valid LLMQAOutput instance")

    result = answer_question(db_session, company_id=company_id, question="Question?", provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None


# --- Document filtering & isolation ---


def test_document_id_must_belong_to_requested_company(db_session, document_storage_path) -> None:
    from app.core.exceptions import NotFoundError

    company_a = _new_company(db_session, "QA Isolation Co. A")
    company_b = _new_company(db_session, "QA Isolation Co. B")
    doc_b = _upload_and_process(db_session, company_b, ["Company B content."], title="B Doc")

    provider = MockLLMProvider()
    try:
        answer_question(
            db_session, company_id=company_a, question="Question?", document_id=doc_b.id, provider=provider
        )
        assert False, "expected NotFoundError"
    except NotFoundError:
        pass


def test_company_isolation_never_surfaces_another_companys_evidence(db_session, document_storage_path) -> None:
    company_a = _new_company(db_session, "QA Cross Co. A")
    company_b = _new_company(db_session, "QA Cross Co. B")
    _upload_and_process(db_session, company_a, ["Company A confidential financials."], title="A Doc")
    _upload_and_process(db_session, company_b, ["Company B confidential financials."], title="B Doc")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(answer="Some answer.", grounding_assessment="grounded", cited_evidence_indices=[0])
    )

    result = answer_question(
        db_session, company_id=company_a, question="confidential financials", provider=provider
    )

    assert all(c.document_title == "A Doc" for c in result.citations)
    assert all(e.document_title == "A Doc" for e in result.evidence)
