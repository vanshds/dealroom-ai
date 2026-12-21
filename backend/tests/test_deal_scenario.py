"""Tests for the Deal Scenario & Sensitivity Engine (M4.4)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.deal_scenario import DealScenarioInputs
from app.services import company_service
from app.services.deal_scenario_service import build_deal_scenario, build_scenario_sensitivity

STATEMENT_TYPE_BY_CODE = {
    "revenue": "income_statement",
    "operating_income": "income_statement",
    "net_income": "income_statement",
}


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
        company_id=company_id,
        fiscal_year=fiscal_year,
        fiscal_period="FY",
        period_type="annual",
        period_start=date(fiscal_year, 1, 1),
        period_end=date(fiscal_year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()

    stmt = FinancialStatement(
        period_id=period.id, statement_type="income_statement", source="test", source_reference=f"test-{company_id}-{fiscal_year}"
    )
    db_session.add(stmt)
    db_session.flush()

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, STATEMENT_TYPE_BY_CODE[code], code)
        db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=line_item.id, value=value))
    db_session.flush()


def _set_up_buyer_and_target(db_session) -> tuple[int, int]:
    buyer_id = _new_company(db_session, "Scenario Buyer Co.")
    target_id = _new_company(db_session, "Scenario Target Co.")
    _build_annual_period(
        db_session, buyer_id, 2023, {"revenue": Decimal("5000"), "operating_income": Decimal("1000"), "net_income": Decimal("800")}
    )
    _build_annual_period(
        db_session, target_id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")}
    )
    return buyer_id, target_id


def _base_inputs(buyer_id: int, target_id: int, **overrides) -> DealScenarioInputs:
    base = dict(
        buyer_company_id=buyer_id,
        target_company_id=target_id,
        offer_price_per_share=Decimal("50"),
        target_shares_outstanding=Decimal("100"),  # equity purchase price = 5000
        buyer_shares_outstanding=Decimal("400"),
        acquirer_share_price=Decimal("25"),
        cash_consideration_percent=Decimal("0.5"),
        stock_consideration_percent=Decimal("0.5"),
        transaction_fees_percent=Decimal("0.02"),
        financing_amount=Decimal("2000"),
        interest_rate=Decimal("0.06"),
        tax_rate=Decimal("0.25"),
        synergy_amount=Decimal("100"),
        synergy_realization_percent=Decimal("0.5"),
    )
    base.update(overrides)
    return DealScenarioInputs(**base)


# --- Base case ---


def test_base_case_scenario_computes_all_headline_figures(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    inputs = _base_inputs(buyer_id, target_id)

    result = build_deal_scenario(db_session, inputs)

    # equity_purchase_price = 50*100 = 5000; fees = 5000*0.02 = 100
    assert result.deal.equity_purchase_price == Decimal("5000")
    assert result.deal.transaction_fees == Decimal("100")
    assert result.transaction_value == Decimal("5100")

    # synergies: 100 * 0.5 * (1-0.25) = 37.5
    assert result.realized_synergies_after_tax == Decimal("37.5")

    # financing interest: 2000 * 0.06 = 120; after-tax: 120*(1-0.25) = 90
    assert result.financing_interest_expense_after_tax == Decimal("90")

    # combined_net_income_before_adjustments = 800+150 = 950
    # combined_net_income = 950 - 90 (interest) + 37.5 (synergies) = 897.5
    assert result.pro_forma_net_income.value == Decimal("897.5")

    # buyer EPS = 800/400 = 2
    assert result.accretion_dilution.buyer_eps.value == Decimal("2")
    # new shares = stock consideration (2500) / 25 = 100 -> pro forma shares = 500
    assert result.accretion_dilution.pro_forma_shares_outstanding.value == Decimal("500")
    # pro forma EPS = 897.5 / 500 = 1.795
    assert result.pro_forma_eps.value == Decimal("1.795")
    assert result.eps_accretion_dilution_percent.value is not None


# --- Cash deal ---


def test_cash_only_deal_needs_no_share_price_and_has_no_new_shares(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    inputs = _base_inputs(
        buyer_id, target_id,
        cash_consideration_percent=Decimal("1"), stock_consideration_percent=Decimal("0"),
        acquirer_share_price=None,
    )

    result = build_deal_scenario(db_session, inputs)

    assert result.deal.stock_consideration_amount == Decimal("0")
    assert result.accretion_dilution.new_shares_issued.value == Decimal("0")
    assert result.accretion_dilution.pro_forma_shares_outstanding.value == Decimal("400")  # unchanged
    assert result.pro_forma_eps.value is not None


# --- Stock deal ---


def test_stock_only_deal_dilutes_shares_and_requires_share_price(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    inputs = _base_inputs(
        buyer_id, target_id,
        cash_consideration_percent=Decimal("0"), stock_consideration_percent=Decimal("1"),
        acquirer_share_price=Decimal("20"),
    )

    result = build_deal_scenario(db_session, inputs)

    # stock consideration = 5000 (full equity purchase price); new shares = 5000/20 = 250
    assert result.deal.stock_consideration_amount == Decimal("5000")
    assert result.accretion_dilution.new_shares_issued.value == Decimal("250")
    assert result.accretion_dilution.pro_forma_shares_outstanding.value == Decimal("650")  # 400+250


def test_stock_only_deal_without_share_price_reports_unavailable(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    inputs = _base_inputs(
        buyer_id, target_id,
        cash_consideration_percent=Decimal("0"), stock_consideration_percent=Decimal("1"),
        acquirer_share_price=None,
    )

    result = build_deal_scenario(db_session, inputs)

    assert result.accretion_dilution.new_shares_issued.value is None
    assert result.pro_forma_eps.value is None
    assert result.eps_accretion_dilution_percent.value is None


# --- Mixed deal ---


def test_mixed_consideration_deal_computes_correctly(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    inputs = _base_inputs(
        buyer_id, target_id, cash_consideration_percent=Decimal("0.7"), stock_consideration_percent=Decimal("0.3")
    )

    result = build_deal_scenario(db_session, inputs)

    assert result.deal.cash_consideration_amount == Decimal("3500")
    assert result.deal.stock_consideration_amount == Decimal("1500")
    # new shares = 1500/25 = 60
    assert result.accretion_dilution.new_shares_issued.value == Decimal("60")


def test_invalid_consideration_mix_rejected() -> None:
    with pytest.raises(ValidationError, match="100"):
        DealScenarioInputs(
            buyer_company_id=1, target_company_id=2,
            offer_price_per_share=Decimal("50"), target_shares_outstanding=Decimal("100"),
            buyer_shares_outstanding=Decimal("400"),
            cash_consideration_percent=Decimal("0.6"), stock_consideration_percent=Decimal("0.6"),
        )


# --- Missing data preserved as unavailable, not fabricated ---


def test_missing_target_data_propagates_as_unavailable(db_session) -> None:
    buyer_id = _new_company(db_session, "Scenario Buyer Missing Co.")
    target_id = _new_company(db_session, "Scenario Target Missing Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"revenue": Decimal("5000"), "net_income": Decimal("800")})
    # target has no financial data

    inputs = _base_inputs(buyer_id, target_id)
    result = build_deal_scenario(db_session, inputs)

    # Deal-terms-only figures are unaffected by missing target accounting data.
    assert result.deal.equity_purchase_price == Decimal("5000")
    # But combined net income (needs target) is unavailable, not zero.
    assert result.pro_forma_net_income.value is None
    assert result.pro_forma_eps.value is None


# --- Sensitivity ---


def test_sensitivity_grid_varies_offer_price_and_synergy_realization(db_session) -> None:
    buyer_id, target_id = _set_up_buyer_and_target(db_session)
    base_inputs = _base_inputs(buyer_id, target_id)

    result = build_scenario_sensitivity(
        db_session,
        base_inputs,
        offer_prices=[Decimal("40"), Decimal("60")],
        synergy_realization_percents=[Decimal("0"), Decimal("1")],
    )

    assert len(result.cells) == 4
    assert all(c.valid for c in result.cells)

    # Higher synergy realization at the same offer price -> higher (less diluted / more accretive) pro forma EPS.
    low_synergy = next(c for c in result.cells if c.offer_price_per_share == Decimal("40") and c.synergy_realization_percent == Decimal("0"))
    high_synergy = next(c for c in result.cells if c.offer_price_per_share == Decimal("40") and c.synergy_realization_percent == Decimal("1"))
    assert high_synergy.pro_forma_eps > low_synergy.pro_forma_eps

    # Higher offer price -> more shares issued (since stock is 50% of consideration) -> more dilution, all else equal.
    low_price = next(c for c in result.cells if c.offer_price_per_share == Decimal("40") and c.synergy_realization_percent == Decimal("0"))
    high_price = next(c for c in result.cells if c.offer_price_per_share == Decimal("60") and c.synergy_realization_percent == Decimal("0"))
    assert high_price.pro_forma_eps < low_price.pro_forma_eps


def test_sensitivity_grid_reports_missing_data_per_cell_not_as_grid_failure(db_session) -> None:
    buyer_id = _new_company(db_session, "Sensitivity No Data Buyer Co.")
    target_id = _new_company(db_session, "Sensitivity No Data Target Co.")
    base_inputs = _base_inputs(buyer_id, target_id)

    result = build_scenario_sensitivity(
        db_session, base_inputs, offer_prices=[Decimal("50")], synergy_realization_percents=[Decimal("1")]
    )

    assert len(result.cells) == 1
    assert result.cells[0].valid  # assumptions were valid - it's the data that's missing
    assert result.cells[0].pro_forma_eps is None
