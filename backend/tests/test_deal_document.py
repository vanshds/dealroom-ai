"""Tests for deal document metadata (M6.1)."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.deal_document import DealDocument
from app.schemas.company import CompanyCreate
from app.services import company_service, deal_document_service


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _create(db_session, company_id: int, **overrides):
    defaults = dict(
        company_id=company_id,
        document_type="annual_report",
        title="FY2023 Annual Report",
        file_name="annual-report.pdf",
        file_hash="a" * 64,
        mime_type="application/pdf",
        file_size=1024,
        source="manual_upload",
        source_reference=None,
    )
    defaults.update(overrides)
    return deal_document_service.create_document(db_session, **defaults)


def test_create_document_persists_metadata_and_defaults_to_uploaded(db_session) -> None:
    company_id = _new_company(db_session, "Document Test Co.")
    document, created = _create(db_session, company_id)

    assert created is True
    assert document.id is not None
    assert document.company_id == company_id
    assert document.status == "uploaded"
    assert document.processed_at is None


def test_company_relationship_is_enforced_by_foreign_key(db_session) -> None:
    with pytest.raises(IntegrityError):
        _create(db_session, company_id=999_999_999)
    db_session.rollback()


def test_duplicate_file_hash_for_same_company_is_idempotent(db_session) -> None:
    company_id = _new_company(db_session, "Duplicate Hash Co.")
    first, first_created = _create(db_session, company_id, file_hash="b" * 64)
    second, second_created = _create(db_session, company_id, file_hash="b" * 64, title="Different title")

    assert first_created is True
    assert second_created is False
    assert first.id == second.id
    # The original metadata is preserved - a duplicate upload does not overwrite it.
    assert second.title == "FY2023 Annual Report"


def test_same_file_hash_for_different_companies_creates_separate_documents(db_session) -> None:
    company_a = _new_company(db_session, "Company A Docs")
    company_b = _new_company(db_session, "Company B Docs")

    doc_a, _ = _create(db_session, company_a, file_hash="c" * 64)
    doc_b, _ = _create(db_session, company_b, file_hash="c" * 64)

    assert doc_a.id != doc_b.id


def test_invalid_document_type_is_rejected_by_check_constraint(db_session) -> None:
    company_id = _new_company(db_session, "Invalid Type Co.")
    with pytest.raises(IntegrityError):
        _create(db_session, company_id, document_type="not_a_real_type", file_hash="d" * 64)
    db_session.rollback()


def test_invalid_status_is_rejected_by_check_constraint(db_session) -> None:
    company_id = _new_company(db_session, "Invalid Status Co.")
    document = DealDocument(
        company_id=company_id,
        document_type="other",
        title="Bad status",
        file_name="x.txt",
        file_hash="e" * 64,
        mime_type="text/plain",
        file_size=10,
        status="not_a_real_status",
    )
    db_session.add(document)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_get_document_not_found_raises(db_session) -> None:
    from app.core.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        deal_document_service.get_document(db_session, 999_999_999)


def test_list_documents_filters_by_company_and_document_type(db_session) -> None:
    company_a = _new_company(db_session, "List Filter Company A")
    company_b = _new_company(db_session, "List Filter Company B")

    _create(db_session, company_a, file_hash="f" * 64, document_type="annual_report")
    _create(db_session, company_a, file_hash="1" + "f" * 63, document_type="merger_agreement")
    _create(db_session, company_b, file_hash="2" + "f" * 63, document_type="annual_report")

    items, total = deal_document_service.list_documents(db_session, company_id=company_a)
    assert total == 2
    assert all(item.company_id == company_a for item in items)

    items, total = deal_document_service.list_documents(
        db_session, company_id=company_a, document_type="merger_agreement"
    )
    assert total == 1
    assert items[0].document_type == "merger_agreement"


def test_status_transitions(db_session) -> None:
    company_id = _new_company(db_session, "Status Transition Co.")
    document, _ = _create(db_session, company_id, file_hash="9" * 64)

    document = deal_document_service.mark_processing(db_session, document)
    assert document.status == "processing"

    document = deal_document_service.mark_processed(db_session, document)
    assert document.status == "processed"
    assert document.processed_at is not None
    assert document.failure_reason is None


def test_mark_failed_preserves_reason_and_never_marks_processed(db_session) -> None:
    company_id = _new_company(db_session, "Failure Reason Co.")
    document, _ = _create(db_session, company_id, file_hash="8" * 64)

    document = deal_document_service.mark_failed(db_session, document, "extraction error: corrupt PDF")
    assert document.status == "failed"
    assert document.failure_reason == "extraction error: corrupt PDF"
    assert document.processed_at is None
