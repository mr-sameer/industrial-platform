"""
File storage abstraction — Module 3B. Everything that uploads a file
(logo, cover image, verification documents) goes through this interface,
never through raw filesystem calls, so a future S3 (or GCS/Azure Blob)
backend is a drop-in swap — see docs/adr/0029-module-3b-verification-and-identity.md.

Design principle: callers work with **keys** (opaque, storage-backend-
chosen string identifiers), never filesystem paths — this is what makes
the interface S3-compatible from day one, since S3 has no concept of a
"path" the way a local disk does, only object keys within a bucket.
"""

import re
import uuid
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse

from app.core.config import get_settings

settings = get_settings()

_UNSAFE_CHARS = re.compile(r"[^a-zA-Z0-9._-]")
_SAFE_SEGMENT = re.compile(r"^[a-zA-Z0-9._-]+$")


class InvalidStorageKeyError(ValueError):
    """Raised when a storage key is malformed, empty, or attempts path traversal."""


def validate_storage_key(key: str) -> str:
    """
    Validate an opaque storage key against path traversal, absolute paths,
    backslashes, null bytes, encoded traversal markers, and unsafe characters.

    Returns the validated relative POSIX-style key.
    """
    if not isinstance(key, str) or not key or key != key.strip():
        raise InvalidStorageKeyError("Storage key must be a non-empty string.")
    if "\x00" in key or "\\" in key or key.startswith("/") or key.endswith("/"):
        raise InvalidStorageKeyError("Invalid storage key format.")

    decoded = unquote(key)
    if "\x00" in decoded or "\\" in decoded or decoded.startswith("/"):
        raise InvalidStorageKeyError("Invalid encoded storage key.")

    for candidate in (key, decoded):
        if "//" in candidate:
            raise InvalidStorageKeyError("Empty path segment in storage key.")
        segments = candidate.split("/")
        for seg in segments:
            if not seg or seg in (".", "..") or not _SAFE_SEGMENT.fullmatch(seg):
                raise InvalidStorageKeyError("Unsafe segment in storage key.")

    return key


def extract_storage_key(stored_ref: str, *, expected_prefix: str | None = None) -> str:
    """
    Resolve a validated storage key from either a stored opaque key or a legacy
    `/uploads/<key>` URL persisted before V2.3-A1 hardening.
    """
    if not isinstance(stored_ref, str) or not stored_ref.strip():
        raise InvalidStorageKeyError("Stored document reference is empty.")

    raw = stored_ref.strip()
    candidate = raw

    base = settings.upload_public_base_url.rstrip("/") + "/"
    if raw.startswith(base):
        candidate = raw[len(base) :]
    elif raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        path = parsed.path or ""
        if "/uploads/" in path:
            candidate = path.split("/uploads/", 1)[1]
        else:
            raise InvalidStorageKeyError("Unrecognized legacy upload URL.")
    elif raw.startswith("/uploads/"):
        candidate = raw[len("/uploads/") :]

    validated = validate_storage_key(candidate)
    if expected_prefix is not None:
        prefix = expected_prefix if expected_prefix.endswith("/") else f"{expected_prefix}/"
        if not validated.startswith(prefix) or len(validated) <= len(prefix):
            raise InvalidStorageKeyError("Storage key is outside the allowed namespace.")
    return validated


def _build_key(*, prefix: str, original_filename: str) -> str:
    """
    Shared sanitization/uniqueness logic behind every key-builder below.
    Never trusts the original filename directly (path traversal, unsafe
    characters) — only a sanitized extension and sanitized stem are kept.
    """
    raw_suffix = Path(original_filename).suffix.lower()
    cleaned_ext = _UNSAFE_CHARS.sub("", raw_suffix.lstrip("."))[:16]
    suffix = f".{cleaned_ext}" if cleaned_ext else ""
    stem = _UNSAFE_CHARS.sub("-", Path(original_filename).stem)[:60] or "file"
    unique = uuid.uuid4().hex[:12]
    return f"{prefix}/{unique}-{stem}{suffix}"


def make_object_key(*, company_id: uuid.UUID, category: str, original_filename: str) -> str:
    """Builds a storage key like `companies/<company_id>/<category>/<uuid>-<safe-filename>`."""
    return _build_key(
        prefix=f"companies/{company_id}/{category}", original_filename=original_filename
    )


def make_source_document_key(*, category: str, original_filename: str) -> str:
    """
    Company-agnostic variant of make_object_key — for acquisition-
    pipeline source material (e.g. an uploaded manufacturer catalogue
    PDF, Checkpoint 1 of the Document -> Structured Product Data
    design) that belongs to no single Company's own verification
    evidence (VerificationDocument, Module 3B uses make_object_key
    directly, unchanged). Shares the identical sanitization/uniqueness
    logic as make_object_key via _build_key — never a duplicated or
    divergent implementation.
    """
    return _build_key(prefix=f"source-documents/{category}", original_filename=original_filename)


class StorageBackend(Protocol):
    """
    Every method is key-based (never a raw filesystem path) so any
    implementation — local disk today, S3/GCS/Azure Blob tomorrow — can
    satisfy this interface without callers changing at all.
    """

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        """Stores `data` under `key`. Returns a URL the file can be fetched from."""
        ...

    async def delete(self, key: str) -> None:
        """Deletes the object at `key`. Safe to call on a key that doesn't exist."""
        ...

    def get_url(self, key: str) -> str:
        """Returns the fetchable URL for `key`, without touching storage."""
        ...

    def read_bytes(self, key: str) -> bytes:
        """
        Synchronous read of a previously-saved object's raw bytes.
        Deliberately NOT async, unlike save()/delete() — this exists
        specifically for app.collectors.base.SourceAdapter.collect()
        implementations (e.g. DocumentExtractionAdapter, Checkpoint 1 of
        the Document -> Structured Product Data design), which are
        synchronous by contract (that module's own docstring: every
        adapter's collect() runs inline inside
        acquisition_service.create_and_run_job, an already-running
        coroutine, with no way to await anything from within a plain
        `def collect()`) and therefore cannot use save()/delete()'s
        async interface. Raises FileNotFoundError if no object exists
        at `key` — callers (adapters) must translate this to
        NonRetryableCollectorError, never retry it.
        """
        ...


class LocalStorageBackend:
    """
    Development/self-hosted implementation — writes to a local directory
    (see `settings.upload_storage_path`). Private documents are served ONLY
    through authenticated, authorization-checked API routes — never via an
    unauthenticated `/uploads` StaticFiles mount.

    NOTE: Local container disk on Render Free is ephemeral (cleared on sleep,
    restart, or redeploy) and is not shared across replicas — durable cloud
    storage requires an S3-compatible StorageBackend in a later phase.
    """

    def __init__(self, base_path: str | None = None, base_url: str | None = None):
        self._base_path = Path(base_path or settings.upload_storage_path)
        self._base_url = (base_url or settings.upload_public_base_url).rstrip("/")

    def _resolve_safe_path(self, key: str) -> Path:
        validated = validate_storage_key(key)
        base = self._base_path.resolve()
        target = (base / validated).resolve()
        if target == base or not target.is_relative_to(base):
            raise InvalidStorageKeyError("Storage key escapes base storage directory.")
        return target

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        target = self._resolve_safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return self.get_url(key)

    async def delete(self, key: str) -> None:
        target = self._resolve_safe_path(key)
        target.unlink(missing_ok=True)

    def get_url(self, key: str) -> str:
        validated = validate_storage_key(key)
        return f"{self._base_url}/{validated}"

    def read_bytes(self, key: str) -> bytes:
        target = self._resolve_safe_path(key)
        return target.read_bytes()  # raises FileNotFoundError naturally if missing


_backend: StorageBackend = LocalStorageBackend()


def get_storage_backend() -> StorageBackend:
    return _backend
