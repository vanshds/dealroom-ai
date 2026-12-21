"""API-level tests for the market data endpoints (Phase A).

The unit/integration tests in test_market_data_phase_a.py cover the FMP
client/adapter/service layer in depth; this file covers the thin HTTP
layer on top of it, in particular the "no data yet" vs "company doesn't
exist" distinction, which is easy to get backwards (a company with no
market data ingested yet is a normal, explicit unavailable state - not an
error - while a nonexistent company_id is a real 404, same as every other
endpoint in this project).
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.schemas.company import CompanyCreate
from app.services import company_service


def _new_company(db_session: Session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def test_market_snapshot_for_company_with_no_data_is_null_not_404(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "Market Snapshot No Data Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/market-snapshot")

    assert response.status_code == 200
    assert response.json() is None


def test_market_snapshot_for_nonexistent_company_is_404(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies/999999999/market-snapshot")
    assert response.status_code == 404


def test_securities_for_company_with_no_data_returns_empty_list(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "Securities No Data Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/securities")

    assert response.status_code == 200
    assert response.json() == []


def test_market_prices_for_company_with_no_data_returns_empty_list(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "Market Prices No Data Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/market-prices")

    assert response.status_code == 200
    assert response.json() == []


def test_shares_history_for_company_with_no_data_returns_empty_list(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "Shares History No Data Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/shares-history")

    assert response.status_code == 200
    assert response.json() == []


def test_corporate_actions_for_company_with_no_data_returns_empty_list(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "Corporate Actions No Data Co.")

    response = api_client.get(f"/api/v1/companies/{company_id}/corporate-actions")

    assert response.status_code == 200
    assert response.json() == []


def test_ingest_for_nonexistent_company_returns_404(api_client: TestClient) -> None:
    response = api_client.post("/api/v1/companies/999999999/market-data/ingest")
    assert response.status_code == 404
