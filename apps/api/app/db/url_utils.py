"""Cloud-portable PostgreSQL URL normalization and validation helpers for asyncpg & SQLAlchemy.

Managed PostgreSQL providers (Neon Free, AWS RDS, Supabase, Render) commonly supply
connection URLs using `postgresql://` (without `+asyncpg`) and libpq-style query
parameters such as `sslmode=require` or `channel_binding=require`.

`psycopg` accepts these query parameters natively, whereas `asyncpg` rejects
`sslmode` / `channel_binding` when forwarded as keyword arguments by SQLAlchemy.
This module normalizes and validates PostgreSQL URLs cleanly without hardcoding
any cloud provider and without leaking credentials in error messages.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import ParseResult, parse_qsl, urlencode, urlparse, urlunparse

_VALID_POSTGRES_SCHEMES = frozenset(
    {
        "postgres",
        "postgresql",
        "postgresql+asyncpg",
        "postgresql+psycopg",
        "postgresql+psycopg2",
    }
)

_ASYNCPG_SSLMODE_MAP: dict[str, str | bool] = {
    "disable": False,
    "allow": "prefer",
    "prefer": "prefer",
    "require": "require",
    "verify-ca": "verify-ca",
    "verify-full": "verify-full",
}

_STRIPPED_LIBPQ_PARAMS = frozenset({"sslmode", "channel_binding", "options"})


def _clean_and_validate_postgres_url(url: str) -> ParseResult:
    """Strip accidental whitespace/outer quotes and enforce a valid PostgreSQL URI.

    Error messages intentionally never echo the raw URL or embedded password.
    """
    cleaned = (url or "").strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()

    if cleaned.lower().startswith("psql "):
        raise ValueError(
            "Invalid DATABASE_URL: remove the leading 'psql' command and provide only "
            "the 'postgresql://...' connection URI."
        )

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _VALID_POSTGRES_SCHEMES:
        scheme_desc = repr(scheme) if scheme else "'<empty>'"
        raise ValueError(
            f"Invalid DATABASE_URL scheme {scheme_desc}: expected a PostgreSQL connection "
            "URI starting with 'postgresql://' or 'postgresql+asyncpg://' "
            "(not an HTTP/HTTPS console or API URL)."
        )

    if not parsed.hostname:
        raise ValueError("Invalid DATABASE_URL: missing PostgreSQL hostname.")
    if not parsed.path.lstrip("/"):
        raise ValueError("Invalid DATABASE_URL: missing PostgreSQL database name.")

    return parsed


def normalize_asyncpg_url(
    url: str, *, for_sqlalchemy: bool = True
) -> tuple[str, dict[str, Any]]:
    """Return `(normalized_url, connect_args)` compatible with asyncpg / SQLAlchemy.

    - Leaves plain local Docker URLs (no `sslmode`, already `postgresql+asyncpg://`)
      untouched with empty `connect_args`.
    - Accepts `postgres://`, `postgresql://`, `postgresql+asyncpg://`,
      `postgresql+psycopg://`, or `postgresql+psycopg2://` (with or without
      accidental surrounding quotes/whitespace).
    - Rejects non-PostgreSQL schemes (e.g., `https://`, `rediss://`, `psql ...`)
      with a redacted, actionable `ValueError`.
    - Translates `sslmode=...` into `connect_args={"ssl": ...}` and strips
      libpq-only params (`sslmode`, `channel_binding`, `options`) that asyncpg rejects.
    - Disables prepared-statement caching (`statement_cache_size=0`) automatically
      for PgBouncer transaction-pooled hosts (`-pooler.`).
    """
    parsed = _clean_and_validate_postgres_url(url)
    scheme = parsed.scheme.lower()
    if for_sqlalchemy:
        if scheme != "postgresql+asyncpg":
            scheme = "postgresql+asyncpg"
    else:
        if scheme != "postgresql":
            scheme = "postgresql"

    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept_pairs: list[tuple[str, str]] = []
    connect_args: dict[str, Any] = {}

    for key, value in query_pairs:
        lower_key = key.lower()
        if lower_key == "sslmode":
            mapped = _ASYNCPG_SSLMODE_MAP.get(value.strip().lower())
            if mapped is not None:
                connect_args["ssl"] = mapped
            continue
        if lower_key in _STRIPPED_LIBPQ_PARAMS:
            continue
        kept_pairs.append((key, value))

    if for_sqlalchemy and parsed.hostname and "-pooler." in parsed.hostname:
        # PgBouncer transaction poolers (e.g., Neon `-pooler` endpoints) do not share
        # prepared statement state across pooled backend connections.
        connect_args["statement_cache_size"] = 0

    normalized = urlunparse(
        parsed._replace(
            scheme=scheme,
            query=urlencode(kept_pairs),
        )
    )
    return normalized, connect_args


def normalize_psycopg_url(url: str) -> str:
    """Return a sync SQLAlchemy URL using the installed `psycopg` (v3) driver.

    Managed Postgres hosts (Neon Free, Render, AWS RDS) commonly provide URLs
    starting with `postgresql://` or `postgres://` (or callers may pass an
    `asyncpg` URL). SQLAlchemy's default `postgresql://` driver tries to import
    `psycopg2`, which is not installed when using `psycopg` v3. Preserves query
    parameters such as `sslmode=require` and `channel_binding=require`.
    """
    parsed = _clean_and_validate_postgres_url(url)
    return urlunparse(parsed._replace(scheme="postgresql+psycopg"))


def resolve_sync_database_url(
    database_url: str,
    database_url_sync: str,
    *,
    default_sync_url: str,
) -> str:
    """Resolve the sync Alembic URL cleanly even when only DATABASE_URL is configured."""
    # If the operator configured a non-default DATABASE_URL (e.g., Neon Free / RDS)
    # without setting DATABASE_URL_SYNC separately, derive the sync URL from DATABASE_URL.
    if (
        database_url_sync == default_sync_url
        and "localhost" not in database_url
        and "127.0.0.1" not in database_url
    ):
        return normalize_psycopg_url(database_url)
    return normalize_psycopg_url(database_url_sync)


def parse_database_url_components(url: str) -> dict[str, str]:
    """Parse PostgreSQL URL components robustly (supports URLs with/without explicit port)."""
    parsed = _clean_and_validate_postgres_url(url)
    return {
        "user": parsed.username or "",
        "password": parsed.password or "",
        "host": parsed.hostname or "",
        "port": str(parsed.port or 5432),
        "dbname": parsed.path.lstrip("/"),
    }
