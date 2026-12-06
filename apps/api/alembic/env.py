"""Alembic migration environment (cloud-portable sync psycopg v3 runner).

Supports:
- Local Docker PostgreSQL via `DATABASE_URL_SYNC`
- Managed TLS PostgreSQL (Neon Free, AWS RDS, Supabase) via either
  `DATABASE_URL_SYNC` or `DATABASE_URL` with `?sslmode=require`
- Safe handling of URL-encoded passwords containing `%` (bypasses configparser
  interpolation by passing the resolved URL directly to `create_engine`).
"""

from logging.config import fileConfig

from sqlalchemy import create_engine, pool

import app.models  # noqa: F401 — ensure all ORM models are registered on Base.metadata
from alembic import context
from app.core.config import Settings, get_settings
from app.db.session import Base
from app.db.url_utils import resolve_sync_database_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

settings = get_settings()
_default_sync = Settings.model_fields["database_url_sync"].default
_sync_url = resolve_sync_database_url(
    settings.database_url,
    settings.database_url_sync,
    default_sync_url=_default_sync,
)


def run_migrations_offline() -> None:
    context.configure(
        url=_sync_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_sync_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
