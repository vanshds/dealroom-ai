"""Tests for structured IC materials (M8.5)."""

from __future__ import annotations

from app.core.exceptions import LLMProviderError
from app.schemas.company import CompanyCreate
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.ic_material import LLMICMaterialOutput
from app.services import company_service
from app.services.ic_material_service import generate_ic_materials
from app.services.llm_provider import MockLLMProvider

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


def _ic_response(**overrides) -> LLMICMaterialOutput:
    base = dict(
        transaction_summary="Summary.", strategic_rationale="Rationale.", financial_profile="Profile.",
        valuation="Valuation.", transaction_economics="Economics.", synergy_case="Synergy case.",
        accretion_dilution="Accretion/dilution.", dd_findings="",
        grounding_assessment="insufficient_evidence", cited_evidence_indices=[],
    )
    base.update(overrides)
    return LLMICMaterialOutput(**base)


def test_ic_materials_forces_unavailable_sections_with_no_underlying_data(db_session) -> None:
    company_id = _new_company(db_session, "IC No Data Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_ic_response())

    result = generate_ic_materials(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert "Unavailable" in result.financial_profile
    assert "Unavailable" in result.valuation
    assert "Unavailable" in result.transaction_economics
    assert "Unavailable" in result.synergy_case
    assert "Unavailable" in result.accretion_dilution
    assert "Unavailable" in result.transaction_summary
    assert result.strategic_rationale == "Rationale."  # never force-overridden


def test_ic_materials_carries_risks_gaps_and_diligence_questions(db_session) -> None:
    company_id = _new_company(db_session, "IC Gaps Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_ic_response())

    result = generate_ic_materials(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert len(result.information_gaps) == _NUM_DD_SUMMARY_CATEGORIES
    assert len(result.diligence_questions) == _NUM_DD_SUMMARY_CATEGORIES
    assert isinstance(result.key_risks, list)
    assert result.assumptions


def test_ic_materials_dd_findings_require_valid_citations(db_session) -> None:
    company_id = _new_company(db_session, "IC DD Grounding Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(
        _ic_response(dd_findings="Fabricated.", grounding_assessment="grounded", cited_evidence_indices=[42])
    )

    result = generate_ic_materials(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.dd_findings == ""
    assert result.grounding_status == "insufficient_evidence"
    assert result.citations == []


def test_ic_materials_provider_error_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "IC Provider Error Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(LLMProviderError("simulated outage"))

    result = generate_ic_materials(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None


def test_ic_materials_company_isolation(db_session) -> None:
    company_a = _new_company(db_session, "IC Isolation Co. A")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_ic_response())

    result = generate_ic_materials(db_session, request=DealAnalystRequest(company_id=company_a), provider=provider)

    assert result.intelligence.company_id == company_a
    assert result.intelligence.company.legal_name == "IC Isolation Co. A"
