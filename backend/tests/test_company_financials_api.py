"""API tests for the financials/analysis/comps endpoints added for M9
(M9.5, M9.6, M9.7) - thin wrappers over already-tested M2.1/M3.1/M3.2
services."""

from __future__ import annotations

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


def _new_company(db_session: Session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _get_or_create_line_item(db_session: Session, code: str) -> FinancialLineItem:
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


def _add_annual_period(db_session: Session, company_id: int, fiscal_year: int, values: dict) -> None:
    period = FinancialPeriod(
        company_id=company_id, fiscal_year=fiscal_year, fiscal_period="FY", period_type="annual",
        period_start=date(fiscal_year, 1, 1), period_end=date(fiscal_year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()
    stmt = FinancialStatement(period_id=period.id, statement_type="income_statement", source="test", source_reference="t")
    db_session.add(stmt)
    db_session.flush()
    for code, value in values.items():
        line_item = _get_or_create_line_item(db_session, code)
        db_session.add(FinancialValue(statement_id=stmt.id, line_item_id=line_item.id, value=value))
    db_session.flush()


def test_get_financials_returns_periods_with_provenance(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Financials Co.")
    _add_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    response = api_client.get(f"/api/v1/companies/{company_id}/financials")

    assert response.status_code == 200
    body = response.json()
    assert len(body["periods"]) == 1
    assert body["periods"][0]["statements"][0]["line_items"][0]["code"] == "revenue"
    assert body["periods"][0]["statements"][0]["source"] == "test"


def test_get_financials_filters_by_period_type(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Financials Filter Co.")
    _add_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    response = api_client.get(f"/api/v1/companies/{company_id}/financials?period_type=quarterly")

    assert response.status_code == 200
    assert response.json()["periods"] == []


def test_get_financials_for_nonexistent_company_returns_404(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies/999999999/financials")
    assert response.status_code == 404


def test_get_analysis_returns_metrics_with_unavailable_reasons(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Analysis Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/analysis")

    assert response.status_code == 200
    body = response.json()
    assert body["revenue_growth"]["value"] is None
    assert body["revenue_growth"]["reason"] is not None


def test_get_comps_returns_result_with_default_filters(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Comps Co.")

    response = api_client.post(f"/api/v1/companies/{company_id}/comps", json=None)

    assert response.status_code == 200
    body = response.json()
    assert body["target_company_id"] == company_id


def test_dcf_endpoint_computes_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API DCF Co.")
    _add_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    response = api_client.post(
        "/api/v1/valuation/dcf",
        json={
            "company_id": company_id,
            "assumptions": {
                "revenue_growth": "0.1", "operating_margin": "0.2", "tax_rate": "0.25",
                "da_percent_of_revenue": "0.05", "capex_percent_of_revenue": "0.05",
                "wc_change_percent_of_revenue": "0", "terminal_growth": "0.02", "wacc": "0.1",
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["enterprise_value"] is not None


def test_dcf_endpoint_for_nonexistent_company_returns_404(api_client: TestClient) -> None:
    response = api_client.post(
        "/api/v1/valuation/dcf",
        json={
            "company_id": 999999999,
            "assumptions": {
                "revenue_growth": "0.1", "operating_margin": "0.2", "tax_rate": "0.25",
                "da_percent_of_revenue": "0.05", "capex_percent_of_revenue": "0.05",
                "wc_change_percent_of_revenue": "0", "terminal_growth": "0.02", "wacc": "0.1",
            },
        },
    )
    assert response.status_code == 404


def test_workbench_endpoint_computes_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Workbench Co.")
    _add_annual_period(db_session, company_id, 2023, {"revenue": Decimal("1000")})

    response = api_client.post(
        "/api/v1/valuation/workbench",
        json={
            "company_id": company_id,
            "dcf_assumptions": {
                "revenue_growth": "0.1", "operating_margin": "0.2", "tax_rate": "0.25",
                "da_percent_of_revenue": "0.05", "capex_percent_of_revenue": "0.05",
                "wc_change_percent_of_revenue": "0", "terminal_growth": "0.02", "wacc": "0.1",
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == company_id
