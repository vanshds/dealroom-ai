"""Tests for the AI Deal Analyst (M8.1, M8.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import LLMProviderError
from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.dcf import DCFAssumptions
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.deal_analyst import LLMDealAnalystOutput
from app.schemas.deal_scenario import DealScenarioInputs
from app.schemas.synergy import SynergyItem
from app.services import company_service
from app.services.deal_analyst_service import build_deal_intelligence, generate_deal_analysis
from app.services.llm_provider import MockLLMProvider

# dd_summary_service (reused by build_deal_intelligence for DD findings/
# risks/gaps/follow-ups) maps 8 sections to 9 underlying categories and
# calls the LLM once per category (only if that category's retrieval finds
# evidence), once for risk extraction (same condition), then once per
# resulting gap/risk for follow-up questions (unconditionally, since a
# follow-up about missing evidence doesn't need evidence itself). These
# helpers pre-queue the exact cascade for each scenario so
# generate_deal_analysis's own final call gets the response the test
# actually wants to assert on.
_NUM_DD_SUMMARY_CATEGORIES = 9


def _queue_no_documents_dd_summary_cascade(provider: MockLLMProvider) -> None:
    """With zero documents, every category/risk retrieval is empty (no LLM
    call), but every resulting gap still gets one follow-up LLM call."""
    for _ in range(_NUM_DD_SUMMARY_CATEGORIES):
        provider.queue_response(
            LLMFollowUpOutput(question="Follow-up.", grounding_assessment="grounded", cited_evidence_indices=[])
        )




def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _get_or_create_line_item(db_session, statement_type: str, code: str) -> FinancialLineItem:
    existing = (
        db_session.query(FinancialLineItem)
        .filter(FinancialLineItem.statement_type == statement_type, FinancialLineItem.code == code)
        .first()
    )
    if existing is not None:
        return existing
    item = FinancialLineItem(statement_type=statement_type, code=code, name=code.replace("_", " ").title())
    db_session.add(item)
    db_session.flush()
    return item


def _build_annual_period(db_session, company_id: int, fiscal_year: int, values: dict[str, Decimal]) -> None:
    period = FinancialPeriod(
        company_id=company_id, fiscal_year=fiscal_year, fiscal_period="FY", period_type="annual",
        period_start=date(fiscal_year, 1, 1), period_end=date(fiscal_year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()
    stmt = FinancialStatement(
        period_id=period.id, statement_type="income_statement", source="test", source_reference=f"test-{company_id}-{fiscal_year}"
    )
    db_session.add(stmt)
    db_session.flush()
    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, "income_statement", code)
        db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=line_item.id, value=value))
    db_session.flush()


def _grounded_response() -> LLMDealAnalystOutput:
    return LLMDealAnalystOutput(
        key_observations="Key observation.",
        financial_observations="Financial observation.",
        valuation_observations="Valuation observation.",
        transaction_observations="Transaction observation.",
        synergy_observations="Synergy observation.",
        dd_observations="",
        grounding_assessment="insufficient_evidence",
        cited_evidence_indices=[],
    )


# --- M8.1 Deal Intelligence: composition ---


def test_intelligence_includes_financial_metrics_computed_from_real_data(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Financials Co.")
    _build_annual_period(db_session, company_id, 2022, {"revenue": Decimal("1000"), "net_income": Decimal("100")})
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1200"), "net_income": Decimal("150")})

    intelligence = build_deal_intelligence(db_session, company_id=company_id)

    assert intelligence.financial_metrics.revenue_growth.value == Decimal("0.2")
    assert intelligence.dcf is None  # no assumptions provided
    assert intelligence.deal_scenario is None  # no transaction scenario provided
    assert intelligence.synergies is None  # no synergy items provided


def test_intelligence_computes_dcf_when_assumptions_provided(db_session) -> None:
    company_id = _new_company(db_session, "Analyst DCF Co.")
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    assumptions = DCFAssumptions(
        revenue_growth=Decimal("0.1"), operating_margin=Decimal("0.2"), tax_rate=Decimal("0.25"),
        da_percent_of_revenue=Decimal("0.05"), capex_percent_of_revenue=Decimal("0.05"),
        wc_change_percent_of_revenue=Decimal("0"), terminal_growth=Decimal("0.02"), wacc=Decimal("0.1"),
    )
    intelligence = build_deal_intelligence(db_session, company_id=company_id, dcf_assumptions=assumptions)

    assert intelligence.dcf is not None
    assert intelligence.dcf.valid is True
    assert intelligence.dcf.enterprise_value is not None


def test_intelligence_computes_deal_scenario_when_provided(db_session) -> None:
    buyer_id = _new_company(db_session, "Analyst Buyer Co.")
    target_id = _new_company(db_session, "Analyst Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("5000"), "net_income": Decimal("800")})
    _build_annual_period(db_session, target_id, 2023, {"revenue": Decimal("1000"), "net_income": Decimal("150")})

    scenario_inputs = DealScenarioInputs(
        buyer_company_id=buyer_id, target_company_id=target_id, offer_price_per_share=Decimal("50"),
        target_shares_outstanding=Decimal("100"), buyer_shares_outstanding=Decimal("400"),
        cash_consideration_percent=Decimal("1"), stock_consideration_percent=Decimal("0"),
    )
    intelligence = build_deal_intelligence(db_session, company_id=target_id, transaction_scenario=scenario_inputs)

    assert intelligence.deal_scenario is not None
    assert intelligence.deal_scenario.deal.equity_purchase_price == Decimal("5000")


def test_intelligence_computes_synergies_when_items_provided(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Synergy Co.")
    items = [
        SynergyItem(
            category="cost", name="Facilities", annual_run_rate_amount=Decimal("1000"),
            realization_percent=Decimal("1"), realization_year=1, tax_rate=Decimal("0.25"),
        )
    ]
    intelligence = build_deal_intelligence(db_session, company_id=company_id, synergy_items=items)

    assert intelligence.synergies is not None
    assert intelligence.synergies.total_tax_effected_synergy_by_year[0].value == Decimal("750")


def test_intelligence_includes_document_counts_and_dd_summary(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Docs Co.")
    provider = MockLLMProvider()

    intelligence = build_deal_intelligence(db_session, company_id=company_id, provider=provider)

    assert intelligence.total_documents == 0
    assert intelligence.processed_documents == 0
    assert intelligence.dd_summary is not None


# --- M8.2 AI Deal Analyst ---


def test_deal_analyst_forces_unavailable_when_no_financial_data_exists(db_session) -> None:
    company_id = _new_company(db_session, "Analyst No Data Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_grounded_response())

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert "Unavailable" in result.financial_observations
    assert "Unavailable" in result.valuation_observations
    assert "Unavailable" in result.transaction_observations
    assert "Unavailable" in result.synergy_observations


def test_deal_analyst_never_converts_none_into_zero(db_session) -> None:
    company_id = _new_company(db_session, "Analyst None Not Zero Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_grounded_response())

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert result.intelligence.financial_metrics.revenue_growth.value is None
    assert "0" not in result.financial_observations or "Unavailable" in result.financial_observations


def test_deal_analyst_populates_observations_when_data_is_available(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Populated Co.")
    _build_annual_period(db_session, company_id, 2022, {"revenue": Decimal("1000")})
    _build_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1200")})

    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(_grounded_response())

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert result.financial_observations == "Financial observation."
    assert result.key_observations == "Key observation."


def test_deal_analyst_dd_observations_require_valid_citations(db_session) -> None:
    company_id = _new_company(db_session, "Analyst DD Grounding Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(
        LLMDealAnalystOutput(
            key_observations="K", financial_observations="", valuation_observations="",
            transaction_observations="", synergy_observations="",
            dd_observations="A fabricated claim (Evidence 5).",
            grounding_assessment="grounded", cited_evidence_indices=[5],
        )
    )

    result = generate_deal_analysis(db_session, company_id=company_id, dd_question="What are the risks?", provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.dd_observations == ""
    assert result.citations == []


def test_deal_analyst_provider_error_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Provider Error Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response(LLMProviderError("simulated outage"))

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "provider_error"
    assert result.error is not None


def test_deal_analyst_malformed_output_is_reported_not_a_crash(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Malformed Co.")
    provider = MockLLMProvider()
    _queue_no_documents_dd_summary_cascade(provider)
    provider.queue_response("not a valid schema instance")

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "provider_error"


def test_deal_analyst_carries_risks_information_gaps_and_followups_from_dd_summary(db_session) -> None:
    company_id = _new_company(db_session, "Analyst Gaps Co.")
    provider = MockLLMProvider()
    provider.queue_response(_grounded_response())

    result = generate_deal_analysis(db_session, company_id=company_id, provider=provider)

    assert isinstance(result.information_gaps, list)
    assert isinstance(result.follow_up_questions, list)
    assert isinstance(result.risks, list)


def test_deal_analyst_company_isolation(db_session) -> None:
    company_a = _new_company(db_session, "Analyst Isolation Co. A")
    company_b = _new_company(db_session, "Analyst Isolation Co. B")
    _build_annual_period(db_session, company_a, 2023, {"revenue": Decimal("999")})
    _build_annual_period(db_session, company_b, 2023, {"revenue": Decimal("111")})

    provider = MockLLMProvider()
    intelligence_a = build_deal_intelligence(db_session, company_id=company_a, provider=provider)

    assert intelligence_a.company_id == company_a
    assert intelligence_a.company.legal_name == "Analyst Isolation Co. A"


def test_reasoning_chain_drops_unsupported_steps_and_unknown_facts() -> None:
    from app.schemas.deal_analyst import LLMReasoningStep
    from app.services.deal_analyst_service import available_fact_labels, validate_reasoning_chain

    facts = "- gross_profit_margin: 0.4\n- roe: unavailable (no equity)\n  - target ev_to_ebitda: 12 (percentile 50)"
    assert available_fact_labels(facts) == {"gross_profit_margin", "target ev_to_ebitda"}

    steps = [
        LLMReasoningStep(step="a", conclusion="c", based_on_facts=["gross_profit_margin", "made_up"]),
        LLMReasoningStep(step="b", conclusion="c", based_on_facts=["roe"]),  # unavailable fact only -> dropped
        LLMReasoningStep(step="c", conclusion="c", evidence_indices=[7]),  # no such evidence -> dropped
    ]
    out = validate_reasoning_chain(steps, facts, [])
    assert [s.step for s in out] == ["a"]
    assert out[0].based_on_facts == ["gross_profit_margin"]
