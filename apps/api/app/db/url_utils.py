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

    normalized = urlunparse(
        parsed._replace(
            scheme=scheme,
            query=urlencode(kept_pairs),
        )
    )
    return normalized, connect_args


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
