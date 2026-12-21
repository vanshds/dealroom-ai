"""Tests for the structured Deal Memo (M8.3)."""

from __future__ import annotations

from decimal import Decimal

from app.core.exceptions import LLMProviderError
from app.schemas.company import CompanyCreate
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.deal_analyst import DealAnalystRequest
from app.schemas.deal_memo import LLMDealMemoOutput
from app.services import company_service
from app.services.deal_memo_service import generate_deal_memo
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


def _memo_response(**overrides) -> LLMDealMemoOutput:
    base = dict(
        transaction_overview="Transaction overview.", target_overview="Target overview.",
        financial_profile="Financial profile.", valuation="Valuation text.",
        transaction_structure="Transaction structure.", synergies="Synergies text.",
        accretion_dilution="Accretion/dilution text.", dd_findings="",
        grounding_assessment="insufficient_evidence", cited_evidence_indices=[],
    )
    base.update(overrides)
    return LLMDealMemoOutput(**base)


def test_deal_memo_forces_unavailable_sections_with_no_underlying_data(db_session) -> None:
    company_id = _new_company(db_session, "Memo No Data Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_memo_response())

    result = generate_deal_memo(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert "Unavailable" in result.financial_profile
    assert "Unavailable" in result.valuation
    assert "Unavailable" in result.transaction_structure
    assert "Unavailable" in result.synergies
    assert "Unavailable" in result.accretion_dilution
    assert result.target_overview == "Target overview."  # not forced - always allowed to describe the company


def test_deal_memo_carries_risks_gaps_and_questions_from_intelligence(db_session) -> None:
    company_id = _new_company(db_session, "Memo Gaps Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_memo_response())

    result = generate_deal_memo(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert len(result.information_gaps) == _NUM_DD_SUMMARY_CATEGORIES
    assert len(result.key_questions) == _NUM_DD_SUMMARY_CATEGORIES
    assert isinstance(result.key_risks, list)
    assert isinstance(result.methodology_assumptions, list) and result.methodology_assumptions


def test_deal_memo_dd_findings_require_valid_citations(db_session) -> None:
    company_id = _new_company(db_session, "Memo DD Grounding Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_memo_response(dd_findings="Fabricated finding.", grounding_assessment="grounded", cited_evidence_indices=[42]))

    result = generate_deal_memo(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.dd_findings == ""
    assert result.grounding_status == "insufficient_evidence"
    assert result.citations == []


def test_deal_memo_provider_error_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "Memo Provider Error Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(LLMProviderError("simulated outage"))

    result = generate_deal_memo(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None


def test_deal_memo_uses_real_financial_data_when_available(db_session) -> None:
    from datetime import date

    from app.models.financial_line_item import FinancialLineItem
    from app.models.financial_period import FinancialPeriod
    from app.models.financial_statement import FinancialStatement
    from app.models.financial_value import FinancialValue

    company_id = _new_company(db_session, "Memo Real Data Co.")
    period = FinancialPeriod(
        company_id=company_id, fiscal_year=2023, fiscal_period="FY", period_type="annual",
        period_start=date(2023, 1, 1), period_end=date(2023, 12, 31),
    )
    db_session.add(period)
    db_session.flush()
    stmt = FinancialStatement(period_id=period.id, statement_type="income_statement", source="test", source_reference="t")
    db_session.add(stmt)
    db_session.flush()

    def _get_or_create_line_item(code: str) -> FinancialLineItem:
        existing = (
            db_session.query(FinancialLineItem)
            .filter(FinancialLineItem.statement_type == "income_statement", FinancialLineItem.code == code)
            .first()
        )
        if existing is not None:
            return existing
        item = FinancialLineItem(statement_type="income_statement", code=code, name=code.title())
        db_session.add(item)
        db_session.flush()
        return item

    revenue_item = _get_or_create_line_item("revenue")
    db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=revenue_item.id, value=Decimal("500")))
    net_income_item = _get_or_create_line_item("net_income")
    db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=net_income_item.id, value=Decimal("50")))
    db_session.flush()

    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_memo_response())

    result = generate_deal_memo(db_session, request=DealAnalystRequest(company_id=company_id), provider=provider)

    assert result.financial_profile == "Financial profile."  # not forced unavailable - revenue exists
    assert result.intelligence.financial_metrics is not None
