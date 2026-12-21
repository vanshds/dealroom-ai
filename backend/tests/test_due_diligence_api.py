"""API tests for the AI Due Diligence Copilot endpoints (M7.11).

The API layer always uses the configured provider (default: mock, with no
per-request injection point) - these tests exercise real HTTP requests end
to end and check response shape/status, company isolation, and the
safe-default mock behavior, rather than forcing specific "grounded"
outcomes (which the service-level tests already cover with an injected,
queued MockLLMProvider).
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.schemas.company import CompanyCreate
from app.services import company_service
from tests.pdf_test_helpers import build_pdf


def _new_company(db_session: Session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload_and_process(api_client: TestClient, company_id: int, content: bytes, title: str) -> int:
    upload = api_client.post(
        "/api/v1/documents",
        files={"file": (f"{title}.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "other", "title": title},
    )
    document_id = upload.json()["id"]
    api_client.post(f"/api/v1/documents/{document_id}/process")
    return document_id


def test_ask_endpoint_returns_well_formed_answer(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Ask Co.")
    _upload_and_process(api_client, company_id, build_pdf(["Some disclosed content."]), "Doc")

    response = api_client.post(
        "/api/v1/due-diligence/ask", json={"company_id": company_id, "question": "What does the document say?"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["company_id"] == company_id
    assert body["grounding_status"] in ("grounded", "partially_grounded", "insufficient_evidence", "provider_error")
    assert "citations" in body and "evidence" in body


def test_ask_endpoint_with_no_documents_is_insufficient_evidence(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Ask No Docs Co.")

    response = api_client.post("/api/v1/due-diligence/ask", json={"company_id": company_id, "question": "Anything?"})

    assert response.status_code == 200
    assert response.json()["grounding_status"] == "insufficient_evidence"
    assert response.json()["citations"] == []


def test_ask_endpoint_rejects_document_id_from_another_company(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_a = _new_company(db_session, "API Isolation Co. A")
    company_b = _new_company(db_session, "API Isolation Co. B")
    doc_b_id = _upload_and_process(api_client, company_b, build_pdf(["B content"]), "B Doc")

    response = api_client.post(
        "/api/v1/due-diligence/ask",
        json={"company_id": company_a, "question": "Anything?", "document_id": doc_b_id},
    )

    assert response.status_code == 404
    assert response.json()["error"] == "NotFoundError"


def test_analyze_endpoint_returns_category_result(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Analyze Co.")

    response = api_client.post(
        "/api/v1/due-diligence/analyze", json={"company_id": company_id, "category": "litigation"}
    )

    assert response.status_code == 200
    assert response.json()["category"] == "litigation"


def test_analyze_endpoint_rejects_invalid_category(api_client: TestClient, db_session: Session) -> None:
    company_id = _new_company(db_session, "API Analyze Invalid Co.")

    response = api_client.post(
        "/api/v1/due-diligence/analyze", json={"company_id": company_id, "category": "not_a_real_category"}
    )

    assert response.status_code == 422


def test_risks_endpoint_returns_well_formed_result(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Risks Co.")

    response = api_client.post("/api/v1/due-diligence/risks", json={"company_id": company_id})

    assert response.status_code == 200
    assert response.json()["risks"] == []
    assert response.json()["grounding_status"] == "insufficient_evidence"


def test_compare_endpoint_requires_both_documents_in_same_company(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_a = _new_company(db_session, "API Compare Co. A")
    company_b = _new_company(db_session, "API Compare Co. B")
    doc_a_id = _upload_and_process(api_client, company_a, build_pdf(["A content"]), "A Doc")
    doc_b_id = _upload_and_process(api_client, company_b, build_pdf(["B content"]), "B Doc")

    response = api_client.post(
        "/api/v1/due-diligence/compare",
        json={"company_id": company_a, "document_id_a": doc_a_id, "document_id_b": doc_b_id},
    )

    assert response.status_code == 404


def test_checklist_endpoint_returns_one_item_per_category(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Checklist Co.")

    response = api_client.post("/api/v1/due-diligence/checklist", json={"company_id": company_id})

    assert response.status_code == 200
    assert len(response.json()["items"]) == 20


def test_summary_endpoint_returns_all_sections(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Summary Co.")

    response = api_client.post("/api/v1/due-diligence/summary", json={"company_id": company_id})

    assert response.status_code == 200
    body = response.json()
    for key in ("business", "financial", "customers", "suppliers", "operations", "management", "legal_regulatory", "strategic"):
        assert key in body


def test_followups_endpoint_returns_questions_list(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Followups Co.")

    response = api_client.post("/api/v1/due-diligence/followups", json={"company_id": company_id})

    assert response.status_code == 200
    assert "questions" in response.json()


def test_ask_endpoint_validation_error_uses_consistent_envelope(api_client: TestClient) -> None:
    response = api_client.post("/api/v1/due-diligence/ask", json={"company_id": "not-an-int", "question": ""})

    assert response.status_code == 422
    assert response.json()["error"] == "ValidationError"
