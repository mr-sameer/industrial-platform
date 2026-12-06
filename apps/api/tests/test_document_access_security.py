"""
Razemind V2.3-A1 — Document Access Security Hardening regression suite.

Verifies:
1. Public unauthenticated `/uploads/*` StaticFiles mount is completely removed (404).
2. Private company verification documents require authentication + ACTIVE company
   membership (or Platform Role.ADMIN) via `/api/v1/companies/{id}/documents/{doc_id}/download`.
3. Private admin acquisition source documents require Platform Role.ADMIN via
   `/api/v1/documents/{storage_key:path}`.
4. Guest conversation tokens (no user JWT) cannot download private documents (401).
5. Cross-user IDOR attempts return 404; inactive members receive 403; non-admin
   callers on admin source documents receive 403.
6. Soft-deleted and missing documents return 404 without leaking filesystem paths.
7. Path traversal, absolute paths, backslash/encoded traversal, cross-namespace keys,
   and symlink escapes are rejected at both route and LocalStorageBackend layers.
8. Public company branding images (`logo`/`cover`) remain accessible strictly through
   the allowlisted `/api/v1/companies/{id}/media/{category}/{filename}` endpoint,
   and `category="documents"` is rejected.
9. Legacy persisted `/uploads/...` VerificationDocument.file_url rows remain
   downloadable through the authenticated endpoint without any DB migration.
10. Private verification document URLs are not leaked in public discovery evidence.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.storage import (
    InvalidStorageKeyError,
    LocalStorageBackend,
    extract_storage_key,
    get_storage_backend,
    make_object_key,
    make_source_document_key,
    validate_storage_key,
)
from app.db.session import AsyncSessionLocal
from app.models.verification_document import DocumentStatus, VerificationDocument
from app.services.discovery_service import _fetch_certification_evidence
from tests.test_acquisition import _register_admin
from tests.test_companies import _auth_headers, _register_verified
from tests.test_company_verification import (
    _create_verified_owner_company,
    _make_test_image_bytes,
    _make_test_pdf_bytes,
)


async def _upload_company_doc(client, owner, company, filename: str = "gst-cert.pdf") -> dict:
    pdf_bytes = _make_test_pdf_bytes()
    res = await client.post(
        f"/api/v1/companies/{company['id']}/documents",
        data={"document_type": "gst_certificate"},
        files={"file": (filename, pdf_bytes, "application/pdf")},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]


# --------------------------------------------------------------------------
# 1. Removal of unauthenticated /uploads mount
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_public_uploads_static_mount_is_removed_for_private_documents(client):
    owner, company = await _create_verified_owner_company(client, "sec-uploads-owner@example.com")
    doc = await _upload_company_doc(client, owner, company, filename="secret-gst.pdf")

    # Fetch stored opaque storage key from DB to prove direct /uploads access fails even if key is known
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(VerificationDocument).where(VerificationDocument.id == uuid.UUID(doc["id"]))
            )
        ).scalar_one()
        raw_key = row.file_url

    assert raw_key.startswith(f"companies/{company['id']}/documents/")
    assert not raw_key.startswith("http")
    assert doc["file_url"] == f"/api/v1/companies/{company['id']}/documents/{doc['id']}/download"

    # Unauthenticated direct /uploads access MUST 404
    direct_res = await client.get(f"/uploads/{raw_key}")
    assert direct_res.status_code == 404

    # Also test admin source document direct /uploads access
    admin = await _register_admin(client, "sec-uploads-admin@example.com")
    src_res = await client.post(
        "/api/v1/documents",
        files={"file": ("internal-catalog.pdf", _make_test_pdf_bytes(), "application/pdf")},
        headers=_auth_headers(admin),
    )
    assert src_res.status_code == 201
    storage_key = src_res.json()["data"]["storage_key"]
    direct_src = await client.get(f"/uploads/{storage_key}")
    assert direct_src.status_code == 404


# --------------------------------------------------------------------------
# 2. Company verification document download: owner, members, admin, outsider, guest
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_company_document_download_auth_and_ownership_matrix(client):
    owner, company = await _create_verified_owner_company(client, "sec-doc-owner@example.com")
    pdf_bytes = _make_test_pdf_bytes()
    res = await client.post(
        f"/api/v1/companies/{company['id']}/documents",
        data={"document_type": "iso"},
        files={"file": ("iso-9001.pdf", pdf_bytes, "application/pdf")},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 201
    doc = res.json()["data"]
    download_url = doc["file_url"]
    assert download_url == f"/api/v1/companies/{company['id']}/documents/{doc['id']}/download"

    # Unauthenticated request -> 401
    unauth = await client.get(download_url)
    assert unauth.status_code == 401

    # Guest conversation token (no user JWT) -> 401
    conv_res = await client.post("/api/v1/conversations", json={})
    guest_token = conv_res.json()["data"]["guest_token"]
    guest_res = await client.get(
        download_url, headers={"X-Razemind-Guest-Token": guest_token}
    )
    assert guest_res.status_code == 401

    # Document owner (ACTIVE company owner) -> 200 + exact PDF bytes + security headers
    owner_dl = await client.get(download_url, headers=_auth_headers(owner))
    assert owner_dl.status_code == 200
    assert owner_dl.content == pdf_bytes
    assert owner_dl.headers["content-type"].startswith("application/pdf")
    assert owner_dl.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in owner_dl.headers["cache-control"]
    assert "attachment" in owner_dl.headers["content-disposition"]

    # Another authenticated user (non-member outsider) -> IDOR-safe 404
    outsider = await _register_verified(client, "sec-doc-outsider@example.com")
    outsider_dl = await client.get(download_url, headers=_auth_headers(outsider))
    assert outsider_dl.status_code == 404

    # Invited (inactive) company member -> 403
    invited = await _register_verified(client, "sec-doc-invited@example.com")
    add_res = await client.post(
        f"/api/v1/companies/{company['id']}/members",
        json={"user_id": invited["user"]["id"], "role": "viewer"},
        headers=_auth_headers(owner),
    )
    assert add_res.status_code == 201
    member_id = add_res.json()["data"]["id"]
    invited_dl = await client.get(download_url, headers=_auth_headers(invited))
    assert invited_dl.status_code == 403

    # Once membership is activated -> 200
    await client.patch(
        f"/api/v1/companies/{company['id']}/members/{member_id}",
        json={"status": "active"},
        headers=_auth_headers(invited),
    )
    active_member_dl = await client.get(download_url, headers=_auth_headers(invited))
    assert active_member_dl.status_code == 200
    assert active_member_dl.content == pdf_bytes

    # Platform Role.ADMIN reviewer (not a company member) -> 200
    admin = await _register_admin(client, "sec-doc-admin@example.com")
    admin_dl = await client.get(download_url, headers=_auth_headers(admin))
    assert admin_dl.status_code == 200
    assert admin_dl.content == pdf_bytes

    # Pending review queue also exposes authenticated download URL (never /uploads)
    pending_res = await client.get(
        "/api/v1/companies/documents/pending", headers=_auth_headers(admin)
    )
    assert pending_res.status_code == 200
    queued = next(i for i in pending_res.json()["data"]["items"] if i["id"] == doc["id"])
    assert queued["file_url"] == download_url

    # Cross-company IDOR check for admin -> mismatched company_id returns 404
    _, other_company = await _create_verified_owner_company(
        client, "sec-doc-other-owner@example.com", name="Other Industrial Co"
    )
    mismatch = await client.get(
        f"/api/v1/companies/{other_company['id']}/documents/{doc['id']}/download",
        headers=_auth_headers(admin),
    )
    assert mismatch.status_code == 404


@pytest.mark.asyncio
async def test_soft_deleted_and_missing_company_documents_return_404(client):
    owner, company = await _create_verified_owner_company(client, "sec-del-owner@example.com")
    doc = await _upload_company_doc(client, owner, company)
    download_url = doc["file_url"]

    # Missing random document_id -> 404
    missing = await client.get(
        f"/api/v1/companies/{company['id']}/documents/{uuid.uuid4()}/download",
        headers=_auth_headers(owner),
    )
    assert missing.status_code == 404

    # Soft-delete document -> owner and admin can no longer download it (404)
    del_res = await client.delete(
        f"/api/v1/companies/{company['id']}/documents/{doc['id']}",
        headers=_auth_headers(owner),
    )
    assert del_res.status_code == 204

    after_del = await client.get(download_url, headers=_auth_headers(owner))
    assert after_del.status_code == 404


@pytest.mark.asyncio
async def test_legacy_persisted_uploads_file_url_still_downloads_when_authenticated(client):
    """Rows persisted before V2.3-A1 (with http://localhost:8000/uploads/...) remain
    accessible through the authenticated download route with zero DB migration."""
    owner, company = await _create_verified_owner_company(client, "sec-legacy-owner@example.com")
    doc = await _upload_company_doc(client, owner, company)

    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(VerificationDocument).where(VerificationDocument.id == uuid.UUID(doc["id"]))
            )
        ).scalar_one()
        key = row.file_url
        row.file_url = f"http://localhost:8000/uploads/{key}"
        await db.commit()

    dl = await client.get(doc["file_url"], headers=_auth_headers(owner))
    assert dl.status_code == 200
    assert dl.content == _make_test_pdf_bytes()


@pytest.mark.asyncio
async def test_tampered_company_document_storage_reference_rejected_without_path_leak(client):
    owner, company = await _create_verified_owner_company(client, "sec-tamper-owner@example.com")
    doc = await _upload_company_doc(client, owner, company)

    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(VerificationDocument).where(VerificationDocument.id == uuid.UUID(doc["id"]))
            )
        ).scalar_one()
        row.file_url = "../../.env"
        await db.commit()

    res = await client.get(doc["file_url"], headers=_auth_headers(owner))
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_STORAGE_KEY"
    assert ".env" not in res.text
    assert get_settings().upload_storage_path not in res.text


# --------------------------------------------------------------------------
# 3. Admin source document download, RBAC, missing file, invalid keys & traversal
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_admin_source_document_download_rbac_and_path_traversal(client):
    admin = await _register_admin(client, "sec-src-admin@example.com")
    owner, company = await _create_verified_owner_company(client, "sec-src-owner@example.com")
    pdf_bytes = _make_test_pdf_bytes()

    up = await client.post(
        "/api/v1/documents",
        files={"file": ("pump-catalogue.pdf", pdf_bytes, "application/pdf")},
        headers=_auth_headers(admin),
    )
    assert up.status_code == 201
    storage_key = up.json()["data"]["storage_key"]

    # Unauthenticated -> 401
    assert (await client.get(f"/api/v1/documents/{storage_key}")).status_code == 401

    # Guest token -> 401
    conv = await client.post("/api/v1/conversations", json={})
    guest_tok = conv.json()["data"]["guest_token"]
    assert (
        await client.get(
            f"/api/v1/documents/{storage_key}",
            headers={"X-Razemind-Guest-Token": guest_tok},
        )
    ).status_code == 401

    # Regular authenticated user (even a company Owner) -> 403
    assert (
        await client.get(
            f"/api/v1/documents/{storage_key}", headers=_auth_headers(owner)
        )
    ).status_code == 403

    # Platform Admin -> 200 + exact bytes + security headers
    ok = await client.get(f"/api/v1/documents/{storage_key}", headers=_auth_headers(admin))
    assert ok.status_code == 200
    assert ok.content == pdf_bytes
    assert ok.headers["content-type"].startswith("application/pdf")
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in ok.headers["cache-control"]

    # Missing file inside valid namespace -> 404 (no filesystem path leaked)
    missing = await client.get(
        "/api/v1/documents/source-documents/uploads/000000000000-nonexistent.pdf",
        headers=_auth_headers(admin),
    )
    assert missing.status_code == 404
    assert get_settings().upload_storage_path not in missing.text

    # Path traversal & invalid storage key attempts -> 400 INVALID_STORAGE_KEY
    for bad_path in [
        "source-documents/uploads/%2e%2e/%2e%2e/.env",
        "source-documents/uploads/..%5c..%5c.env",
        f"companies/{company['id']}/documents/secret.pdf",
        "source-documents/uploads/nested/extra.pdf",
        "etc/passwd",
    ]:
        bad_res = await client.get(
            f"/api/v1/documents/{bad_path}", headers=_auth_headers(admin)
        )
        assert bad_res.status_code == 400, f"Expected 400 for {bad_path}, got {bad_res.status_code}"
        assert bad_res.json()["error"]["code"] == "INVALID_STORAGE_KEY"
        assert get_settings().upload_storage_path not in bad_res.text


# --------------------------------------------------------------------------
# 4. Public branding media isolation (logo/cover allowed, documents forbidden)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_public_branding_media_serves_logo_only_and_rejects_documents_category(client):
    owner, company = await _create_verified_owner_company(client, "sec-media-owner@example.com")
    logo_res = await client.post(
        f"/api/v1/companies/{company['id']}/logo",
        files={"file": ("logo.png", _make_test_image_bytes((400, 400)), "image/png")},
        headers=_auth_headers(owner),
    )
    assert logo_res.status_code == 200
    logo_url = logo_res.json()["data"]["logo_url"]
    assert logo_url.startswith(f"/api/v1/companies/{company['id']}/media/logo/")

    # Public branding logo works without auth + sets nosniff
    pub_logo = await client.get(logo_url)
    assert pub_logo.status_code == 200
    assert pub_logo.headers["x-content-type-options"] == "nosniff"

    # Attempting to access private `documents` category through `/media/` is rejected (422)
    doc = await _upload_company_doc(client, owner, company, filename="private.pdf")
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(VerificationDocument).where(VerificationDocument.id == uuid.UUID(doc["id"]))
            )
        ).scalar_one()
        doc_filename = Path(row.file_url).name

    blocked = await client.get(
        f"/api/v1/companies/{company['id']}/media/documents/{doc_filename}"
    )
    assert blocked.status_code == 422

    # Encoded traversal in media filename is rejected
    trav = await client.get(
        f"/api/v1/companies/{company['id']}/media/logo/..%2fdocuments%2f{doc_filename}"
    )
    assert trav.status_code in (400, 404)


# --------------------------------------------------------------------------
# 5. LocalStorageBackend defense-in-depth & symlink escape prevention
# --------------------------------------------------------------------------


def test_storage_key_validation_and_symlink_escape_blocked(tmp_path):
    base = tmp_path / "uploads"
    base.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET")

    backend = LocalStorageBackend(base_path=str(base))

    for bad_key in [
        "",
        "   ",
        "/etc/passwd",
        "../secret.txt",
        "companies/../../secret.txt",
        "companies\\foo\\bar.pdf",
        "companies/abc/documents/%2e%2e/secret.txt",
        "companies/abc/documents/file\x00.pdf",
        "companies//documents/file.pdf",
    ]:
        with pytest.raises(InvalidStorageKeyError):
            validate_storage_key(bad_key)
        with pytest.raises(InvalidStorageKeyError):
            backend.read_bytes(bad_key)

    # Symlink placed inside base pointing outside base MUST be rejected
    link_dir = base / "source-documents" / "uploads"
    link_dir.mkdir(parents=True)
    symlink_path = link_dir / "escape.pdf"
    os.symlink(outside, symlink_path)
    with pytest.raises(InvalidStorageKeyError):
        backend.read_bytes("source-documents/uploads/escape.pdf")

    # extract_storage_key enforces expected_prefix cleanly
    valid = extract_storage_key(
        "http://localhost:8000/uploads/companies/abc/documents/123-iso.pdf",
        expected_prefix="companies/abc/documents/",
    )
    assert valid == "companies/abc/documents/123-iso.pdf"
    with pytest.raises(InvalidStorageKeyError):
        extract_storage_key(
            "companies/other/documents/123-iso.pdf",
            expected_prefix="companies/abc/documents/",
        )

    # Adversarial upload filenames (traversal + unsafe chars in stem & extension)
    # must always sanitize into strictly valid storage keys
    for weird_name in ["../../etc/passwd", "evil;name.p df", "..\\..\\secret.pdf%20", ".hidden"]:
        obj_key = make_object_key(
            company_id=uuid.uuid4(), category="documents", original_filename=weird_name
        )
        src_key = make_source_document_key(category="uploads", original_filename=weird_name)
        assert validate_storage_key(obj_key) == obj_key
        assert validate_storage_key(src_key) == src_key


# --------------------------------------------------------------------------
# 6. Public discovery certification evidence must not leak private file_url
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_discovery_certification_evidence_does_not_leak_private_file_url(client):
    owner, company = await _create_verified_owner_company(client, "sec-disc-owner@example.com")
    doc = await _upload_company_doc(client, owner, company, filename="iso-cert.pdf")

    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(VerificationDocument).where(VerificationDocument.id == uuid.UUID(doc["id"]))
            )
        ).scalar_one()
        row.status = DocumentStatus.VERIFIED
        await db.commit()

        evidence_map = await _fetch_certification_evidence(db, {uuid.UUID(company["id"])})
        items = evidence_map[uuid.UUID(company["id"])]
        assert len(items) == 1
        assert items[0]["source_url"] is None
