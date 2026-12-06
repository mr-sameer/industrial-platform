"""Cloud-portable PostgreSQL URL normalization helpers for asyncpg & SQLAlchemy.

Managed PostgreSQL providers (Neon Free, AWS RDS, Supabase, Render) commonly supply
connection URLs using `postgresql://` (without `+asyncpg`) and libpq-style query
parameters such as `sslmode=require` or `channel_binding=require`.

`psycopg` accepts these query parameters natively, whereas `asyncpg` rejects
`sslmode` / `channel_binding` when forwarded as keyword arguments by SQLAlchemy.
This module normalizes URLs cleanly without hardcoding any cloud provider.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_ASYNCPG_SSLMODE_MAP: dict[str, str | bool] = {
    "disable": False,
    "allow": "prefer",
    "prefer": "prefer",
    "require": "require",
    "verify-ca": "verify-ca",
    "verify-full": "verify-full",
}

_STRIPPED_LIBPQ_PARAMS = frozenset({"sslmode", "channel_binding", "options"})


def normalize_asyncpg_url(
    url: str, *, for_sqlalchemy: bool = True
) -> tuple[str, dict[str, Any]]:
    """Return `(normalized_url, connect_args)` compatible with asyncpg / SQLAlchemy.

    - Leaves plain local Docker URLs (no `sslmode`, already `postgresql+asyncpg://`)
      untouched with empty `connect_args`.
    - Accepts `postgres://`, `postgresql://`, or `postgresql+asyncpg://`.
    - Translates `sslmode=...` into `connect_args={"ssl": ...}` and strips
      libpq-only params (`sslmode`, `channel_binding`) that asyncpg rejects.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme
    if for_sqlalchemy:
        if scheme in ("postgres", "postgresql"):
            scheme = "postgresql+asyncpg"
    else:
        if scheme in ("postgres", "postgresql+asyncpg"):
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
    parsed = urlparse(url)
    scheme = parsed.scheme
    if scheme in ("postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg2"):
        scheme = "postgresql+psycopg"
    return urlunparse(parsed._replace(scheme=scheme))


def resolve_sync_database_url(
    database_url: str,
    database_url_sync: str,
    *,
    default_sync_url: str,
) -> str:
    """Resolve the sync Alembic URL cleanly even when only DATABASE_URL is configured."""
    # If the operator configured a non-default DATABASE_URL (e.g., Neon Free / RDS)
    # without setting DATABASE_URL_SYNC separately, derive the sync URL from DATABASE_URL.
    if database_url_sync == default_sync_url and "localhost" not in database_url and "127.0.0.1" not in database_url:
        return normalize_psycopg_url(database_url)
    return normalize_psycopg_url(database_url_sync)


def parse_database_url_components(url: str) -> dict[str, str]:
    """Parse PostgreSQL URL components robustly (supports URLs with/without explicit port)."""
    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgres") or not parsed.hostname:
        raise ValueError("Could not parse DATABASE_URL")
    dbname = parsed.path.lstrip("/")
    if not dbname:
        raise ValueError("DATABASE_URL missing database name")
    return {
        "user": parsed.username or "",
        "password": parsed.password or "",
        "host": parsed.hostname,
        "port": str(parsed.port or 5432),
        "dbname": dbname,
    }
