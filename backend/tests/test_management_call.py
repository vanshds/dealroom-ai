"""Tests for Management Call Prep (M8.4)."""

from __future__ import annotations

from app.core.exceptions import LLMProviderError
from app.schemas.company import CompanyCreate
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.management_call import LLMManagementCallOutput, LLMManagementQuestion
from app.services import company_service
from app.services.llm_provider import MockLLMProvider
from app.services.management_call_service import generate_management_call_prep

_NUM_DD_SUMMARY_CATEGORIES = 9


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _queue_no_documents_dd_summary_cascade(provider: MockLLMProvider) -> None:
    for _ in range(_NUM_DD_SUMMARY_CATEGORIES):
        provider.queue_response(
            LLMFollowUpOutput(question="Follow-up.", grounding_assessment="grounded", cited_evidence_indices=[])
        )


def test_management_call_generates_grounded_questions(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(
        LLMManagementCallOutput(
            questions=[
                LLMManagementQuestion(
                    question="What drove the margin decline?", rationale="Operating margin fact shows a decline.",
                    category="financial", priority="high", cited_evidence_indices=[],
                )
            ],
            grounding_assessment="grounded", cited_evidence_indices=[],
        )
    )

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.grounding_status == "grounded"
    assert len(result.questions) == 1
    assert result.questions[0].category == "financial"
    assert result.questions[0].priority == "high"
    assert result.questions[0].evidence == []  # fact-based, no document citation needed


def test_management_call_drops_invalid_evidence_index_but_keeps_the_question(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call Invalid Evidence Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(
        LLMManagementCallOutput(
            questions=[
                LLMManagementQuestion(
                    question="Explain the litigation matter.", rationale="Evidence mentions a dispute.",
                    category="legal", priority="high", cited_evidence_indices=[99],
                )
            ],
            grounding_assessment="grounded", cited_evidence_indices=[],
        )
    )

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert len(result.questions) == 1
    assert result.questions[0].evidence == []


def test_management_call_no_questions_when_model_finds_nothing_to_ask(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call None Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(LLMManagementCallOutput(questions=[], grounding_assessment="insufficient_evidence", cited_evidence_indices=[]))

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.questions == []
    assert result.grounding_status == "insufficient_evidence"


def test_management_call_provider_error_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call Error Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(LLMProviderError("simulated outage"))

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None


def test_management_call_malformed_output_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call Malformed Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response("not a valid schema instance")

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.grounding_status == "provider_error"


def test_management_call_covers_multiple_categories(db_session) -> None:
    company_id = _new_company(db_session, "Mgmt Call Multi Category Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(
        LLMManagementCallOutput(
            questions=[
                LLMManagementQuestion(question="Q1", rationale="R1", category="commercial", priority="medium", cited_evidence_indices=[]),
                LLMManagementQuestion(question="Q2", rationale="R2", category="operational", priority="low", cited_evidence_indices=[]),
                LLMManagementQuestion(question="Q3", rationale="R3", category="transaction", priority="high", cited_evidence_indices=[]),
            ],
            grounding_assessment="grounded", cited_evidence_indices=[],
        )
    )

    result = generate_management_call_prep(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    categories = {q.category for q in result.questions}
    assert categories == {"commercial", "operational", "transaction"}
