"""
Logo/cover image upload — Module 3B. Image processing (Pillow, CPU-
bound) always runs off the event loop via `run_in_threadpool` — never
called directly from an async def, which would block every other
in-flight request for the duration of the resize.
"""

from contextlib import suppress
from pathlib import Path
import re
import uuid

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.file_validation import scan_for_viruses, validate_image
from app.core.image_processing import (
    COVER_RESPONSIVE_WIDTHS,
    LOGO_THUMBNAIL_SIZE,
    make_responsive_variant,
    make_thumbnail,
)
from app.core.storage import (
    InvalidStorageKeyError,
    StorageBackend,
    extract_storage_key,
    make_object_key,
)
from app.models.company import Company

settings = get_settings()

_MEDIA_URL_PATTERN = re.compile(
    r"^(?:https?://[^/]+)?/api/v1/companies/([0-9a-fA-F-]{36})/media/(logo|cover)/([a-zA-Z0-9._-]+)$"
)


def _branding_media_url(company_id: uuid.UUID, category: str, key: str) -> str:
    """Build the strictly-allowlisted public branding media URL for a logo or cover image."""
    filename = Path(key).name
    return f"/api/v1/companies/{company_id}/media/{category}/{filename}"


async def upload_logo(
    db: AsyncSession,
    storage: StorageBackend,
    *,
    company: Company,
    filename: str,
    data: bytes,
    max_size_bytes: int,
) -> Company:
    content_type = validate_image(data, max_size_bytes=max_size_bytes)
    scan_for_viruses(data)

    original_key = make_object_key(
        company_id=company.id, category="logo", original_filename=filename
    )
    await storage.save(original_key, data, content_type)
    original_url = _branding_media_url(company.id, "logo", original_key)

    thumbnail_bytes = await run_in_threadpool(
        make_thumbnail, data, content_type, LOGO_THUMBNAIL_SIZE
    )
    thumb_key = make_object_key(
        company_id=company.id, category="logo", original_filename=f"thumb-{filename}"
    )
    await storage.save(thumb_key, thumbnail_bytes, content_type)
    thumbnail_url = _branding_media_url(company.id, "logo", thumb_key)

    # Replacing a logo: delete the previous files after the new ones are
    # safely stored (never leave the company with no logo if the new
    # upload fails partway) — best-effort, a failed cleanup here doesn't
    # roll back the successful upload.
    old_logo_url, old_thumb_url = company.logo_url, company.logo_thumbnail_url

    company.logo_url = original_url
    company.logo_thumbnail_url = thumbnail_url
    await db.commit()
    await db.refresh(company)

    if old_logo_url and old_logo_url != original_url:
        await _try_delete_by_url(storage, old_logo_url)
    if old_thumb_url and old_thumb_url != thumbnail_url:
        await _try_delete_by_url(storage, old_thumb_url)

    return company


async def delete_logo(db: AsyncSession, storage: StorageBackend, *, company: Company) -> Company:
    old_logo_url, old_thumb_url = company.logo_url, company.logo_thumbnail_url
    company.logo_url = None
    company.logo_thumbnail_url = None
    await db.commit()
    await db.refresh(company)
    if old_logo_url:
        await _try_delete_by_url(storage, old_logo_url)
    if old_thumb_url:
        await _try_delete_by_url(storage, old_thumb_url)
    return company


async def upload_cover_image(
    db: AsyncSession,
    storage: StorageBackend,
    *,
    company: Company,
    filename: str,
    data: bytes,
    max_size_bytes: int,
) -> Company:
    """
    Stores the largest responsive variant's URL as `cover_image_url` —
    the module brief's "Responsive rendering" requirement is satisfied by
    generating every configured width variant (COVER_RESPONSIVE_WIDTHS)
    and storing them all, so a future `srcset`-aware frontend can request
    the right one; `Company.cover_image_url` alone always points at a
    usable image for clients that just want one.
    """
    content_type = validate_image(data, max_size_bytes=max_size_bytes)
    scan_for_viruses(data)

    old_cover_url = company.cover_image_url
    largest_url: str | None = None
    for width in COVER_RESPONSIVE_WIDTHS:
        variant_bytes = await run_in_threadpool(make_responsive_variant, data, content_type, width)
        key = make_object_key(
            company_id=company.id, category="cover", original_filename=f"{width}w-{filename}"
        )
        await storage.save(key, variant_bytes, content_type)
        largest_url = _branding_media_url(
            company.id, "cover", key
        )  # COVER_RESPONSIVE_WIDTHS is ascending — last write wins, i.e. the largest

    company.cover_image_url = largest_url
    await db.commit()
    await db.refresh(company)

    if old_cover_url and old_cover_url != largest_url:
        await _try_delete_by_url(storage, old_cover_url)

    return company


async def delete_cover_image(
    db: AsyncSession, storage: StorageBackend, *, company: Company
) -> Company:
    old_cover_url = company.cover_image_url
    company.cover_image_url = None
    await db.commit()
    await db.refresh(company)
    if old_cover_url:
        await _try_delete_by_url(storage, old_cover_url)
    return company


async def _try_delete_by_url(storage: StorageBackend, url: str) -> None:
    """
    Best-effort cleanup of a superseded/removed branding image. Supports both
    the V2.3-A1 `/api/v1/companies/{id}/media/{logo|cover}/{filename}` URL and
    legacy `/uploads/...` URLs safely. Never raises.
    """
    key: str | None = None
    match = _MEDIA_URL_PATTERN.fullmatch(url.strip())
    if match:
        company_id_str, category, filename = match.groups()
        key = f"companies/{company_id_str}/{category}/{filename}"
    else:
        with suppress(InvalidStorageKeyError):
            key = extract_storage_key(url)

    if not key:
        return
    with suppress(OSError, InvalidStorageKeyError):
        await storage.delete(key)
