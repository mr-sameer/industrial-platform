"""Regression tests for cloud-portable PostgreSQL URL normalization and invalid URL guards."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.db.url_utils import (
    normalize_asyncpg_url,
    normalize_psycopg_url,
    parse_database_url_components,
    resolve_sync_database_url,
)


def test_local_docker_and_localhost_urls_preserved_unchanged():
    local = "postgresql+asyncpg://platform_user:localpw@localhost:5432/industrial_platform"
    norm, args = normalize_asyncpg_url(local, for_sqlalchemy=True)
    assert norm == local
    assert args == {}

    docker = "postgresql+asyncpg://platform_user:localpw@postgres:5432/industrial_platform"
    norm_d, args_d = normalize_asyncpg_url(docker, for_sqlalchemy=True)
    assert norm_d == docker
    assert args_d == {}


def test_neon_pooled_url_normalization_and_sqlalchemy_engine_creation():
    neon_pooled = (
        "postgresql://razemind_owner:fake_pw@ep-test-1234-pooler.c-5.ap-southeast-1.aws.neon.tech/"
        "razemind_test?sslmode=require&channel_binding=require"
    )
    sa_url, sa_args = normalize_asyncpg_url(neon_pooled, for_sqlalchemy=True)
    assert sa_url == (
        "postgresql+asyncpg://razemind_owner:fake_pw@"
        "ep-test-1234-pooler.c-5.ap-southeast-1.aws.neon.tech/razemind_test"
    )
    assert sa_args == {"ssl": "require", "statement_cache_size": 0}

    # Verify SQLAlchemy loads the asyncpg dialect cleanly without connecting
    engine = create_async_engine(sa_url, connect_args=sa_args)
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "asyncpg"

    # Raw asyncpg DSN for startup connectivity probe
    raw_dsn, raw_args = normalize_asyncpg_url(neon_pooled, for_sqlalchemy=False)
    assert raw_dsn.startswith("postgresql://")
    assert "sslmode" not in raw_dsn
    assert "channel_binding" not in raw_dsn
    assert raw_args == {"ssl": "require"}


def test_supports_postgres_alias_psycopg_input_and_accidental_outer_quotes():
    quoted_postgres = (
        "  'postgres://user:fake_pw@ep-direct.aws.neon.tech/neondb?sslmode=verify-full'  "
    )
    norm, args = normalize_asyncpg_url(quoted_postgres, for_sqlalchemy=True)
    assert norm == "postgresql+asyncpg://user:fake_pw@ep-direct.aws.neon.tech/neondb"
    assert args == {"ssl": "verify-full"}

    sync_input = "postgresql+psycopg://user:fake_pw@rds.example.com:5432/appdb?sslmode=require"
    norm_async, args_async = normalize_asyncpg_url(sync_input, for_sqlalchemy=True)
    assert norm_async == "postgresql+asyncpg://user:fake_pw@rds.example.com:5432/appdb"
    assert args_async == {"ssl": "require"}


def test_alembic_sync_url_derivation_preserves_sslmode_and_channel_binding():
    neon_pooled = (
        "postgresql://razemind_owner:fake_pw@ep-test-1234-pooler.c-5.ap-southeast-1.aws.neon.tech/"
        "razemind_test?sslmode=require&channel_binding=require"
    )
    sync_url = normalize_psycopg_url(neon_pooled)
    assert sync_url.startswith("postgresql+psycopg://")
    assert "sslmode=require" in sync_url
    assert "channel_binding=require" in sync_url

    default_sync = Settings.model_fields["database_url_sync"].default
    derived = resolve_sync_database_url(
        neon_pooled, default_sync, default_sync_url=default_sync
    )
    assert derived == sync_url


@pytest.mark.parametrize(
    "bad_url,expected_fragment",
    [
        ("https://console.neon.tech/app/projects/frosty-brook-53808159", "scheme 'https'"),
        ("https://ep-test.apirest.ap-southeast-1.aws.neon.tech/neondb/rest/v1", "scheme 'https'"),
        ("http://localhost:8000", "scheme 'http'"),
        ("rediss://default:secret_tok@ap1-test.upstash.io:6379", "scheme 'rediss'"),
        ("psql 'postgresql://u:secret_pw@ep-test.aws.neon.tech/db?sslmode=require'", "leading 'psql'"),
        ("", "scheme '<empty>'"),
        ("postgresql://u:secret_pw@ep-test.aws.neon.tech/", "missing PostgreSQL database name"),
        ("postgresql:///only_db_no_host", "missing PostgreSQL hostname"),
    ],
)
def test_rejects_invalid_and_https_database_urls_without_leaking_credentials(
    bad_url: str, expected_fragment: str
):
    with pytest.raises(ValueError) as exc_async:
        normalize_asyncpg_url(bad_url, for_sqlalchemy=True)
    msg_async = str(exc_async.value)
    assert expected_fragment in msg_async
    assert "secret_pw" not in msg_async
    assert "secret_tok" not in msg_async

    with pytest.raises(ValueError) as exc_sync:
        normalize_psycopg_url(bad_url)
    msg_sync = str(exc_sync.value)
    assert expected_fragment in msg_sync
    assert "secret_pw" not in msg_sync
    assert "secret_tok" not in msg_sync


def test_parse_database_url_components_handles_default_and_explicit_ports():
    parsed_default = parse_database_url_components(
        "postgresql://razemind_owner:fake_pw@ep-test-pooler.aws.neon.tech/razemind_test?sslmode=require"
    )
    assert parsed_default["host"] == "ep-test-pooler.aws.neon.tech"
    assert parsed_default["port"] == "5432"
    assert parsed_default["dbname"] == "razemind_test"

    parsed_explicit = parse_database_url_components(
        "postgresql+asyncpg://platform_user:localpw@localhost:5434/industrial_platform_test"
    )
    assert parsed_explicit["port"] == "5434"
    assert parsed_explicit["dbname"] == "industrial_platform_test"
