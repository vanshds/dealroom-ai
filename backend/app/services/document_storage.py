"""Local filesystem storage for uploaded deal documents (M6.2).

Deliberately local-disk only for now - no cloud storage. The storage path
is entirely derived from the file's own SHA-256 hash, never from a
caller-supplied filename or path, so this is immune to path traversal by
construction: there is no user input in the path at all.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import InvalidStoragePathError, PayloadTooLargeError, UnsupportedMediaTypeError

SUPPORTED_MIME_TYPES: dict[str, str] = {
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


@dataclass(frozen=True)
class StoredFile:
    storage_path: str  # relative to the storage root - safe to persist as source_reference
    file_hash: str  # SHA-256 hex digest
    file_size: int


def compute_file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def validate_mime_type(mime_type: str) -> None:
    if mime_type not in SUPPORTED_MIME_TYPES:
        raise UnsupportedMediaTypeError(
            f"Unsupported MIME type '{mime_type}'. Supported types: {', '.join(sorted(SUPPORTED_MIME_TYPES))}."
        )


def validate_file_size(file_size: int) -> None:
    max_size = get_settings().document_max_file_size
    if file_size > max_size:
        raise PayloadTooLargeError(
            f"File size {file_size} bytes exceeds the maximum allowed size of {max_size} bytes."
        )


def storage_root() -> Path:
    root = Path(get_settings().document_storage_path)
    root.mkdir(parents=True, exist_ok=True)
    return root


def store_file(company_id: int, content: bytes, mime_type: str) -> StoredFile:
    """Validates and persists a file's bytes to local disk.

    The stored path is `<storage_root>/<company_id>/<sha256>.<ext>` - fully
    deterministic from content and never influenced by the caller-provided
    original filename (which is preserved only as metadata, on
    DealDocument.file_name, never used to build a path).
    """
    validate_mime_type(mime_type)
    validate_file_size(len(content))

    file_hash = compute_file_hash(content)
    extension = SUPPORTED_MIME_TYPES[mime_type]

    company_dir = storage_root() / str(int(company_id))
    company_dir.mkdir(parents=True, exist_ok=True)

    absolute_path = company_dir / f"{file_hash}{extension}"
    if not absolute_path.exists():
        absolute_path.write_bytes(content)

    relative_path = f"{company_id}/{file_hash}{extension}"
    return StoredFile(storage_path=relative_path, file_hash=file_hash, file_size=len(content))


def read_file(storage_path: str) -> bytes:
    """Reads a previously stored file back by its storage-relative path.

    `storage_path` must be one this module itself produced (via
    `store_file`, persisted as DealDocument.source_reference) - never a
    caller-supplied path. Resolves and checks the result stays under the
    storage root as defense in depth against a corrupted/tampered value.
    """
    root = storage_root().resolve()
    resolved = (root / storage_path).resolve()
    if root not in resolved.parents and resolved != root:
        raise InvalidStoragePathError(f"Storage path '{storage_path}' resolves outside the storage root.")
    return resolved.read_bytes()
