"""Tests for local document storage (M6.2)."""

from __future__ import annotations

import hashlib

import pytest

from app.core.exceptions import InvalidStoragePathError, PayloadTooLargeError, UnsupportedMediaTypeError
from app.services import document_storage


def test_store_file_succeeds_and_returns_deterministic_hash(document_storage_path) -> None:
    content = b"%PDF-1.4 fake pdf content"
    result = document_storage.store_file(1, content, "application/pdf")

    assert result.file_hash == hashlib.sha256(content).hexdigest()
    assert result.file_size == len(content)
    assert result.storage_path.endswith(".pdf")

    stored_path = document_storage_path / result.storage_path
    assert stored_path.exists()
    assert stored_path.read_bytes() == content


def test_hash_generation_is_deterministic_and_content_sensitive() -> None:
    content_a = b"same bytes"
    content_b = b"same bytes"
    content_c = b"different bytes"

    assert document_storage.compute_file_hash(content_a) == document_storage.compute_file_hash(content_b)
    assert document_storage.compute_file_hash(content_a) != document_storage.compute_file_hash(content_c)


def test_storing_the_same_file_twice_reuses_the_same_path(document_storage_path) -> None:
    content = b"duplicate content"
    first = document_storage.store_file(2, content, "text/plain")
    second = document_storage.store_file(2, content, "text/plain")

    assert first.storage_path == second.storage_path
    assert first.file_hash == second.file_hash


def test_unsupported_mime_type_is_rejected(document_storage_path) -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        document_storage.store_file(1, b"data", "image/png")


def test_oversized_file_is_rejected(document_storage_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("DOCUMENT_MAX_FILE_SIZE", "10")
    get_settings.cache_clear()
    try:
        with pytest.raises(PayloadTooLargeError):
            document_storage.store_file(1, b"this is definitely more than 10 bytes", "text/plain")
    finally:
        get_settings.cache_clear()


def test_read_file_rejects_path_traversal_outside_storage_root(document_storage_path) -> None:
    with pytest.raises(InvalidStoragePathError):
        document_storage.read_file("../../etc/passwd")


def test_read_file_round_trips_a_stored_file(document_storage_path) -> None:
    content = b"round trip content"
    stored = document_storage.store_file(3, content, "application/pdf")

    assert document_storage.read_file(stored.storage_path) == content
