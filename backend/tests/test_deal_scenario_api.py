"""API tests for the Deal Scenario endpoint."""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.services import company_service


def _get_or_create_line_item(db_session: Session, statement_type: str, code: str) -> FinancialLineItem:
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


def _build_annual_period(db_session: Session, company_id: int, fiscal_year: int, values: dict[str, Decimal]) -> None:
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
        period_id=period.id, statement_type="income_statement", source="test", source_reference=f"test-api-{company_id}-{fiscal_year}"
    )
    db_session.add(stmt)
    db_session.flush()

    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, "income_statement", code)
        db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=line_item.id, value=value))
    db_session.flush()


def test_create_deal_scenario_returns_headline_figures(api_client: TestClient, db_session: Session) -> None:
    buyer = company_service.create_company(
        db_session, CompanyCreate(legal_name="API Scenario Buyer Co.", country="US", currency="USD")
    )
    target = company_service.create_company(
        db_session, CompanyCreate(legal_name="API Scenario Target Co.", country="US", currency="USD")
    )
    _build_annual_period(
        db_session, buyer.id, 2023, {"revenue": Decimal("5000"), "operating_income": Decimal("1000"), "net_income": Decimal("800")}
    )
    _build_annual_period(
        db_session, target.id, 2023, {"revenue": Decimal("1000"), "operating_income": Decimal("200"), "net_income": Decimal("150")}
    )

    response = api_client.post(
        "/api/v1/deal-scenario",
        json={
            "buyer_company_id": buyer.id,
            "target_company_id": target.id,
            "offer_price_per_share": "50",
            "target_shares_outstanding": "100",
            "buyer_shares_outstanding": "400",
            "acquirer_share_price": "25",
            "cash_consideration_percent": "0.5",
            "stock_consideration_percent": "0.5",
            "transaction_fees_percent": "0.02",
            "financing_amount": "2000",
            "interest_rate": "0.06",
            "tax_rate": "0.25",
            "synergy_amount": "100",
            "synergy_realization_percent": "0.5",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["deal"]["equity_purchase_price"] == "5000.00" or body["deal"]["equity_purchase_price"] == "5000"
    assert body["transaction_value"] is not None
    assert body["pro_forma_eps"]["value"] is not None


def test_create_deal_scenario_rejects_invalid_consideration_mix(client: TestClient) -> None:
    response = client.post(
        "/api/v1/deal-scenario",
        json={
            "buyer_company_id": 1,
            "target_company_id": 2,
            "offer_price_per_share": "50",
            "target_shares_outstanding": "100",
            "buyer_shares_outstanding": "400",
            "cash_consideration_percent": "0.6",
            "stock_consideration_percent": "0.6",
        },
    )
    assert response.status_code == 422
