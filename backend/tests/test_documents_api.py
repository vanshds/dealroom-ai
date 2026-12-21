"""API tests for the Deal Document endpoints (M6.9)."""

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


def test_upload_document_stores_metadata(api_client: TestClient, db_session: Session, document_storage_path) -> None:
    company_id = _new_company(db_session, "API Upload Co.")
    content = build_pdf(["API upload test content"])

    response = api_client.post(
        "/api/v1/documents",
        files={"file": ("test.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "annual_report", "title": "API Test Doc"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["company_id"] == company_id
    assert body["status"] == "uploaded"
    assert body["file_hash"] is not None


def test_duplicate_upload_returns_existing_document(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "API Duplicate Co.")
    content = build_pdf(["Duplicate content"])

    first = api_client.post(
        "/api/v1/documents",
        files={"file": ("test.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "other", "title": "First"},
    )
    second = api_client.post(
        "/api/v1/documents",
        files={"file": ("test.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "other", "title": "Second"},
    )

    assert first.json()["id"] == second.json()["id"]


def test_unsupported_file_type_is_rejected(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "API Bad Type Co.")

    response = api_client.post(
        "/api/v1/documents",
        files={"file": ("image.png", b"fake image bytes", "image/png")},
        data={"company_id": str(company_id), "document_type": "other", "title": "Bad Type"},
    )

    assert response.status_code == 415


def test_get_document_not_found_returns_404(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/documents/999999999")
    assert response.status_code == 404
    assert response.json()["error"] == "NotFoundError"


def test_process_and_retrieve_pages_and_chunks(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "API Process Co.")
    content = build_pdf(["First page for API processing test"])

    upload = api_client.post(
        "/api/v1/documents",
        files={"file": ("test.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "other", "title": "Process Test"},
    )
    document_id = upload.json()["id"]

    process_response = api_client.post(f"/api/v1/documents/{document_id}/process")
    assert process_response.status_code == 200
    assert process_response.json()["status"] == "processed"

    pages_response = api_client.get(f"/api/v1/documents/{document_id}/pages")
    assert pages_response.status_code == 200
    assert len(pages_response.json()) == 1

    chunks_response = api_client.get(f"/api/v1/documents/{document_id}/chunks")
    assert chunks_response.status_code == 200
    assert len(chunks_response.json()) > 0


def test_list_documents_filters_by_company(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_a = _new_company(db_session, "API List Co. A")
    company_b = _new_company(db_session, "API List Co. B")

    for company_id, title in [(company_a, "A1"), (company_a, "A2"), (company_b, "B1")]:
        api_client.post(
            "/api/v1/documents",
            files={"file": (f"{title}.txt", f"{title} content".encode(), "text/plain")},
            data={"company_id": str(company_id), "document_type": "other", "title": title},
        )

    response = api_client.get(f"/api/v1/documents?company_id={company_a}")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2


def test_search_returns_empty_results_gracefully(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "API Search Empty Co.")

    response = api_client.post(
        "/api/v1/documents/search",
        json={"company_id": company_id, "query_text": "anything at all", "top_k": 5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["results"] == []
    assert body["total_results"] == 0


def test_search_after_processing_returns_provenance(
    api_client: TestClient, db_session: Session, document_storage_path
) -> None:
    company_id = _new_company(db_session, "API Search Co.")
    content = build_pdf(["Searchable investor presentation content"])

    upload = api_client.post(
        "/api/v1/documents",
        files={"file": ("test.pdf", content, "application/pdf")},
        data={"company_id": str(company_id), "document_type": "investor_presentation", "title": "Investor Deck"},
    )
    document_id = upload.json()["id"]
    api_client.post(f"/api/v1/documents/{document_id}/process")

    response = api_client.post(
        "/api/v1/documents/search",
        json={"company_id": company_id, "query_text": "investor presentation content", "top_k": 5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_results"] > 0
    assert body["results"][0]["document_title"] == "Investor Deck"
