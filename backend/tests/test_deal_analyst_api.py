"""API tests for the AI Deal Analyst endpoints (M8.6).

Like the M7 API tests, these exercise real HTTP requests against the
default mock provider (no per-request injection point) and check response
shape/status/company-isolation rather than forcing specific "grounded"
outcomes - service-level tests already cover grounding behavior in depth
with an injected, queued MockLLMProvider."""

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


def test_analyze_endpoint_returns_well_formed_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Deal Analyst Co.")

    response = api_client.post("/api/v1/deal-analyst/analyze", json={"company_id": company_id})

    assert response.status_code == 200
    body = response.json()
    assert body["company_id"] == company_id
    assert "Unavailable" in body["financial_observations"]
    assert "Unavailable" in body["valuation_observations"]
    assert "intelligence" in body


def test_memo_endpoint_returns_well_formed_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Deal Memo Co.")

    response = api_client.post("/api/v1/deal-analyst/memo", json={"company_id": company_id})

    assert response.status_code == 200
    body = response.json()
    assert "Unavailable" in body["financial_profile"]
    assert "key_risks" in body
    assert "information_gaps" in body


def test_management_call_endpoint_returns_well_formed_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Management Call Co.")

    response = api_client.post("/api/v1/deal-analyst/management-call", json={"company_id": company_id})

    assert response.status_code == 200
    assert "questions" in response.json()


def test_ic_materials_endpoint_returns_well_formed_result(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API IC Materials Co.")

    response = api_client.post("/api/v1/deal-analyst/ic-materials", json={"company_id": company_id})

    assert response.status_code == 200
    body = response.json()
    assert "Unavailable" in body["financial_profile"]
    assert "diligence_questions" in body


def test_analyze_endpoint_rejects_nonexistent_company(api_client: TestClient) -> None:
    response = api_client.post("/api/v1/deal-analyst/analyze", json={"company_id": 999999999})

    assert response.status_code == 404


def test_analyze_endpoint_validation_error_uses_consistent_envelope(api_client: TestClient) -> None:
    response = api_client.post("/api/v1/deal-analyst/analyze", json={"company_id": "not-an-int"})

    assert response.status_code == 422
    assert response.json()["error"] == "ValidationError"
