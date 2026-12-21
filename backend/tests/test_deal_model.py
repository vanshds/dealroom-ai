"""Tests for the deterministic M&A Deal Model Foundation (M4.1)."""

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
from app.schemas.deal_model import TransactionAssumptions
from app.services import company_service
from app.services.deal_model_service import build_deal_model

STATEMENT_TYPE_BY_CODE = {
    "total_debt": "balance_sheet",
    "cash_and_equivalents": "balance_sheet",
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

    statements: dict[str, FinancialStatement] = {}
    for code in values:
        stmt_type = STATEMENT_TYPE_BY_CODE[code]
        if stmt_type not in statements:
            stmt = FinancialStatement(
                period_id=period.id, statement_type=stmt_type, source="test", source_reference=f"test-{company_id}-{fiscal_year}"
            )
            db_session.add(stmt)
            db_session.flush()
            statements[stmt_type] = stmt

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, STATEMENT_TYPE_BY_CODE[code], code)
        db_session.add(
            FinancialValue(statement_id=statements[STATEMENT_TYPE_BY_CODE[code]].id, line_item_id=line_item.id, value=value)
        )
    db_session.flush()


def _assumptions(**overrides) -> TransactionAssumptions:
    base = dict(
        offer_price_per_share=Decimal("50"),
        target_shares_outstanding=Decimal("100"),
        cash_consideration_percent=Decimal("0.6"),
        stock_consideration_percent=Decimal("0.4"),
        transaction_fees_percent=Decimal("0.02"),
    )
    base.update(overrides)
    return TransactionAssumptions(**base)


# --- Normal / mixed consideration ---


def test_normal_mixed_consideration_computes_all_fields(db_session) -> None:
    buyer_id = _new_company(db_session, "Deal Buyer Co.")
    target_id = _new_company(db_session, "Deal Target Co.")
    _build_annual_period(db_session, target_id, 2023, {"total_debt": Decimal("2000"), "cash_and_equivalents": Decimal("500")})
    _build_annual_period(db_session, buyer_id, 2023, {"cash_and_equivalents": Decimal("1000")})

    result = build_deal_model(db_session, buyer_id, target_id, _assumptions())

    assert result.equity_purchase_price == Decimal("5000")  # 50 * 100
    assert result.target_net_debt.value == Decimal("1500")  # 2000 - 500
    assert result.implied_enterprise_value.value == Decimal("6500")  # 5000 + 1500
    assert result.transaction_fees == Decimal("100")  # 5000 * 0.02
    assert result.transaction_value == Decimal("5100")  # 5000 + 100
    assert result.cash_consideration_amount == Decimal("3000")  # 5000 * 0.6
    assert result.stock_consideration_amount == Decimal("2000")  # 5000 * 0.4
    assert result.total_consideration == Decimal("5000")  # reconciles to equity purchase price
    assert result.financing_requirement == Decimal("3100")  # 3000 cash consideration + 100 fees
    assert result.buyer_available_cash.value == Decimal("1000")
    assert result.additional_financing_needed.value == Decimal("2100")  # 3100 - 1000


# --- Cash-only ---


def test_cash_only_consideration(db_session) -> None:
    buyer_id = _new_company(db_session, "Cash Buyer Co.")
    target_id = _new_company(db_session, "Cash Target Co.")

    result = build_deal_model(
        db_session,
        buyer_id,
        target_id,
        _assumptions(cash_consideration_percent=Decimal("1"), stock_consideration_percent=Decimal("0")),
    )

    assert result.cash_consideration_amount == Decimal("5000")
    assert result.stock_consideration_amount == Decimal("0")
    assert result.total_consideration == Decimal("5000")
    assert result.financing_requirement == result.cash_consideration_amount + result.transaction_fees


# --- Stock-only ---


def test_stock_only_consideration(db_session) -> None:
    buyer_id = _new_company(db_session, "Stock Buyer Co.")
    target_id = _new_company(db_session, "Stock Target Co.")

    result = build_deal_model(
        db_session,
        buyer_id,
        target_id,
        _assumptions(cash_consideration_percent=Decimal("0"), stock_consideration_percent=Decimal("1")),
    )

    assert result.cash_consideration_amount == Decimal("0")
    assert result.stock_consideration_amount == Decimal("5000")
    assert result.total_consideration == Decimal("5000")
    # No cash consideration - financing requirement is just the fees.
    assert result.financing_requirement == result.transaction_fees


# --- Missing inputs ---


def test_missing_target_debt_data_returns_unavailable_ev_not_error(db_session) -> None:
    buyer_id = _new_company(db_session, "EV Missing Buyer Co.")
    target_id = _new_company(db_session, "EV Missing Target Co.")
    # target has no financial data at all

    result = build_deal_model(db_session, buyer_id, target_id, _assumptions())

    assert result.equity_purchase_price == Decimal("5000")  # still computable - deal terms only
    assert result.target_net_debt.value is None
    assert "no annual financial period on file" in result.target_net_debt.reason  # the exact reason: no data at all
    assert "tracked concept" not in result.target_net_debt.reason
    assert result.implied_enterprise_value.value is None
    assert result.implied_enterprise_value.reason == result.target_net_debt.reason
    # Fields independent of target debt still compute normally.
    assert result.transaction_fees == Decimal("100")
    assert result.total_consideration == Decimal("5000")


def test_missing_buyer_cash_returns_unavailable_financing_check_not_error(db_session) -> None:
    buyer_id = _new_company(db_session, "No Cash Buyer Co.")
    target_id = _new_company(db_session, "No Cash Target Co.")
    # buyer has no financial data at all

    result = build_deal_model(db_session, buyer_id, target_id, _assumptions())

    assert result.financing_requirement == Decimal("3100")  # still computable - deal terms only
    assert result.buyer_available_cash.value is None
    assert result.additional_financing_needed.value is None
    assert result.additional_financing_needed.reason is not None


def test_buyer_cash_exceeds_financing_requirement_yields_zero_additional_financing(db_session) -> None:
    buyer_id = _new_company(db_session, "Rich Buyer Co.")
    target_id = _new_company(db_session, "Small Target Co.")
    _build_annual_period(db_session, buyer_id, 2023, {"cash_and_equivalents": Decimal("100000")})

    result = build_deal_model(db_session, buyer_id, target_id, _assumptions())

    assert result.buyer_available_cash.value == Decimal("100000")
    assert result.additional_financing_needed.value == Decimal("0")


# --- Invalid percentages / assumptions ---


def test_consideration_percentages_not_summing_to_100_rejected() -> None:
    with pytest.raises(ValidationError, match="100"):
        TransactionAssumptions(
            offer_price_per_share=Decimal("50"),
            target_shares_outstanding=Decimal("100"),
            cash_consideration_percent=Decimal("0.5"),
            stock_consideration_percent=Decimal("0.6"),
            transaction_fees_percent=Decimal("0.02"),
        )


def test_negative_offer_price_rejected() -> None:
    with pytest.raises(ValidationError):
        _assumptions(offer_price_per_share=Decimal("-10"))


def test_zero_shares_outstanding_rejected() -> None:
    with pytest.raises(ValidationError):
        _assumptions(target_shares_outstanding=Decimal("0"))


def test_negative_transaction_fees_percent_rejected() -> None:
    with pytest.raises(ValidationError):
        _assumptions(transaction_fees_percent=Decimal("-0.01"))


def test_consideration_percent_outside_zero_to_one_rejected() -> None:
    with pytest.raises(ValidationError):
        _assumptions(cash_consideration_percent=Decimal("1.5"), stock_consideration_percent=Decimal("-0.5"))


def test_target_with_debt_but_no_cash_has_unavailable_net_debt_not_assumed_zero_cash(db_session) -> None:
    buyer_id = _new_company(db_session, "Cash Missing Buyer Co.")
    target_id = _new_company(db_session, "Cash Missing Target Co.")
    _build_annual_period(db_session, target_id, 2023, {"total_debt": Decimal("2000")})  # no cash reported

    result = build_deal_model(db_session, buyer_id, target_id, _assumptions())

    assert result.target_net_debt.value is None and result.implied_enterprise_value.value is None
    assert "Cash and cash equivalents is not reported for FY2023" in result.target_net_debt.reason
