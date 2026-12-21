"""Tests for the deterministic EPS Accretion/Dilution engine (M4.3).

No database needed - this engine composes an already-built DealModelResult
(M4.1) and ProFormaPnLResult (M4.2), both constructed directly here as
fixtures, plus explicit share-count/price assumptions.
"""

from __future__ import annotations

from decimal import Decimal

from app.schemas.accretion_dilution import AccretionDilutionAssumptions
from app.schemas.deal_model import DealModelResult, TransactionAssumptions
from app.schemas.financial_analysis import MetricResult
from app.schemas.pro_forma import ProFormaAssumptions, ProFormaPnLResult, ReconciliationLine
from app.services.accretion_dilution_service import build_accretion_dilution


def _deal(cash_pct: Decimal, stock_pct: Decimal, equity_purchase_price: Decimal = Decimal("5000")) -> DealModelResult:
    assumptions = TransactionAssumptions(
        offer_price_per_share=Decimal("50"),
        target_shares_outstanding=equity_purchase_price / Decimal("50"),
        cash_consideration_percent=cash_pct,
        stock_consideration_percent=stock_pct,
        transaction_fees_percent=Decimal("0"),
    )
    cash_amount = equity_purchase_price * cash_pct
    stock_amount = equity_purchase_price * stock_pct
    return DealModelResult(
        buyer_company_id=1,
        target_company_id=2,
        assumptions=assumptions,
        equity_purchase_price=equity_purchase_price,
        transaction_fees=Decimal("0"),
        transaction_value=equity_purchase_price,
        cash_consideration_amount=cash_amount,
        stock_consideration_amount=stock_amount,
        total_consideration=cash_amount + stock_amount,
        financing_requirement=cash_amount,
    )


def _pro_forma(buyer_net_income: Decimal | None, combined_net_income: Decimal | None) -> ProFormaPnLResult:
    buyer_ni = MetricResult(value=buyer_net_income) if buyer_net_income is not None else MetricResult(value=None, reason="missing concept: buyer net income")
    combined_ni = MetricResult(value=combined_net_income) if combined_net_income is not None else MetricResult(value=None, reason="cannot combine net_income: target figure is unavailable")
    return ProFormaPnLResult(
        buyer_company_id=1,
        target_company_id=2,
        assumptions=ProFormaAssumptions(),
        buyer_net_income=buyer_ni,
        combined_net_income=combined_ni,
        financing_interest_expense=Decimal("0"),
        after_tax_interest_expense=Decimal("0"),
        combined_net_income_before_adjustments=combined_ni,
        reconciliation=[ReconciliationLine(label="net_income", buyer=buyer_net_income, target=None, combined=combined_net_income)],
    )


# --- Accretive transaction ---


def test_accretive_transaction_reports_positive_amount_and_percent() -> None:
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("1000"), combined_net_income=Decimal("1300"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("100"))

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.buyer_eps.value == Decimal("10")  # 1000/100
    assert result.pro_forma_eps.value == Decimal("13")  # 1300/100 (cash-only, no new shares)
    assert result.eps_accretion_dilution_amount.value == Decimal("3")
    assert result.eps_accretion_dilution_percent.value == Decimal("0.3")  # 3/10


# --- Dilutive transaction ---


def test_dilutive_transaction_reports_negative_amount_and_percent() -> None:
    deal = _deal(cash_pct=Decimal("0"), stock_pct=Decimal("1"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("1000"), combined_net_income=Decimal("1100"))
    assumptions = AccretionDilutionAssumptions(
        buyer_shares_outstanding=Decimal("100"), acquirer_share_price=Decimal("25")
    )

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    # 5000 stock consideration / 25 price = 200 new shares -> pro forma shares = 300
    assert result.new_shares_issued.value == Decimal("200")
    assert result.pro_forma_shares_outstanding.value == Decimal("300")
    assert result.buyer_eps.value == Decimal("10")  # 1000/100
    assert result.pro_forma_eps.value == (Decimal("1100") / Decimal("300"))
    assert result.eps_accretion_dilution_amount.value < 0  # diluted


# --- Cash-only ---


def test_cash_only_needs_no_share_price():
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("500"), combined_net_income=Decimal("600"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("50"))  # no acquirer_share_price

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.new_shares_issued.value == Decimal("0")
    assert result.pro_forma_shares_outstanding.value == Decimal("50")
    assert result.pro_forma_eps.value == Decimal("12")  # 600/50


# --- Stock-only ---


def test_stock_only_requires_share_price_or_reports_unavailable() -> None:
    deal = _deal(cash_pct=Decimal("0"), stock_pct=Decimal("1"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("500"), combined_net_income=Decimal("600"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("50"))  # no acquirer_share_price

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.new_shares_issued.value is None
    assert "acquirer_share_price" in result.new_shares_issued.reason
    assert result.pro_forma_shares_outstanding.value is None
    assert result.pro_forma_eps.value is None
    assert result.eps_accretion_dilution_amount.value is None


# --- Mixed consideration ---


def test_mixed_consideration_computes_correctly() -> None:
    deal = _deal(cash_pct=Decimal("0.6"), stock_pct=Decimal("0.4"))  # stock consideration = 2000
    pro_forma = _pro_forma(buyer_net_income=Decimal("1000"), combined_net_income=Decimal("1250"))
    assumptions = AccretionDilutionAssumptions(
        buyer_shares_outstanding=Decimal("100"), acquirer_share_price=Decimal("40")
    )

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.new_shares_issued.value == Decimal("50")  # 2000/40
    assert result.pro_forma_shares_outstanding.value == Decimal("150")
    assert result.pro_forma_eps.value == (Decimal("1250") / Decimal("150"))


# --- Zero / negative earnings ---


def test_zero_buyer_earnings_makes_percent_undefined_but_amount_computable() -> None:
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("0"), combined_net_income=Decimal("200"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("100"))

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.buyer_eps.value == Decimal("0")  # a real, valid zero - not "missing"
    assert result.eps_accretion_dilution_amount.value == Decimal("2")  # 2 - 0
    assert result.eps_accretion_dilution_percent.value is None
    assert "zero" in result.eps_accretion_dilution_percent.reason


def test_negative_buyer_earnings_still_computes_amount_and_percent() -> None:
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("-100"), combined_net_income=Decimal("-50"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("100"))

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.buyer_eps.value == Decimal("-1")
    assert result.pro_forma_eps.value == Decimal("-0.5")
    assert result.eps_accretion_dilution_amount.value == Decimal("0.5")  # -0.5 - (-1) = 0.5, improved
    # percent uses abs(buyer_eps) as denominator: 0.5 / abs(-1) = 0.5
    assert result.eps_accretion_dilution_percent.value == Decimal("0.5")


# --- Missing shares/EPS ---


def test_missing_buyer_net_income_propagates_as_unavailable_not_zero() -> None:
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=None, combined_net_income=Decimal("100"))
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("100"))

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.buyer_eps.value is None
    assert result.eps_accretion_dilution_amount.value is None
    assert result.eps_accretion_dilution_percent.value is None
    # pro forma EPS is still independently computable even without buyer EPS
    assert result.pro_forma_eps.value == Decimal("1")


def test_missing_combined_net_income_propagates_as_unavailable() -> None:
    deal = _deal(cash_pct=Decimal("1"), stock_pct=Decimal("0"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("100"), combined_net_income=None)
    assumptions = AccretionDilutionAssumptions(buyer_shares_outstanding=Decimal("100"))

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    assert result.buyer_eps.value == Decimal("1")  # buyer side unaffected
    assert result.pro_forma_eps.value is None
    assert result.eps_accretion_dilution_amount.value is None


# --- Reconciliation invariant ---


def test_reconciliation_chain_matches_computed_fields() -> None:
    deal = _deal(cash_pct=Decimal("0.5"), stock_pct=Decimal("0.5"))
    pro_forma = _pro_forma(buyer_net_income=Decimal("1000"), combined_net_income=Decimal("1400"))
    assumptions = AccretionDilutionAssumptions(
        buyer_shares_outstanding=Decimal("100"), acquirer_share_price=Decimal("50")
    )

    result = build_accretion_dilution(deal, pro_forma, assumptions)

    labels = [step.label for step in result.reconciliation]
    assert labels == [
        "buyer_net_income",
        "buyer_shares_outstanding",
        "buyer_eps",
        "combined_net_income_pro_forma",
        "new_shares_issued",
        "pro_forma_shares_outstanding",
        "pro_forma_eps",
        "eps_accretion_dilution_amount",
        "eps_accretion_dilution_percent",
    ]
    by_label = {step.label: step.value for step in result.reconciliation}
    assert by_label["buyer_net_income"] == result.buyer_net_income.value
    assert by_label["buyer_eps"] == result.buyer_eps.value
    assert by_label["pro_forma_eps"] == result.pro_forma_eps.value
    assert by_label["eps_accretion_dilution_amount"] == result.eps_accretion_dilution_amount.value
