"""
Centralized, typed application settings.

All configuration flows through this module — nothing else in the codebase
should call os.environ / os.getenv directly. That keeps every setting
discoverable in one place and lets pydantic validate types and required
values at startup instead of failing deep inside request handling.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_local_upload_path() -> str:
    """
    Default for `upload_storage_path` when nothing else specifies it —
    i.e. genuinely bare `uvicorn app.main:app --reload`, no `.env`
    override. Deliberately NOT a Docker path ("/app/uploads" only
    exists inside the container filesystem — see
    docs/adr/0030-upload-storage-path-configuration-bug.md for the
    incident this fixes). Computed relative to this file's own location
    (apps/api/app/core/config.py -> apps/api/uploads), not the process's
    current working directory, so it resolves to the same real,
    writable place regardless of which directory `uvicorn` was invoked
    from. Docker overrides this via an explicit UPLOAD_STORAGE_PATH env
    var (docker-compose.yml) and always has, unaffected by this change.
    """
    return str(Path(__file__).resolve().parent.parent.parent / "uploads")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- General ----
    environment: str = Field(default="development")
    log_level: str = Field(default="info")
    service_name: str = Field(default="industrial-platform-api")
    service_version: str = Field(default="0.1.0")

    # ---- API ----
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_cors_origins: str = Field(default="http://localhost:3000")

    # ---- Database ----
    # These `localhost:5432` defaults are the bare-metal/native-Postgres
    # value ONLY (same value as apps/api/.env.example) — they are never
    # what a Docker-run API actually uses: docker-compose.yml's `api`
    # service sets DATABASE_URL/DATABASE_URL_SYNC explicitly to
    # `postgres:5432` (the Compose network's own service hostname) via
    # its `environment:` block, which always wins over both this default
    # and root .env's own value (confirmed identical: `postgres:5432`).
    # A real incident this documents: an ad-hoc script run bare (`python
    # scripts/...`, no apps/api/.env present) silently falls back to
    # THIS default and lands on whatever is listening on the host's
    # localhost:5432 — which, if a native/Homebrew Postgres is also
    # running, is that instance, not the canonical Docker database, with
    # no error of any kind. If you need the canonical Docker-hosted
    # database from outside a container, use `docker exec platform-postgres
    # psql ...` or `docker compose exec api ...` — never assume this
    # default reaches it.
    database_url: str = Field(
        default="postgresql+asyncpg://platform_user:change_me_locally@localhost:5432/industrial_platform"
    )
    database_url_sync: str = Field(
        default="postgresql+psycopg://platform_user:change_me_locally@localhost:5432/industrial_platform"
    )
    db_pool_size: int = Field(default=10)
    db_max_overflow: int = Field(default=5)

    # ---- Redis ----
    redis_url: str = Field(default="redis://localhost:6379/0")
    redis_key_prefix: str = Field(default="")

    # ---- Auth (Module 2) ----
    # NOTE: the default below is fine for local dev only. Every non-local
    # environment MUST set JWT_SECRET_KEY explicitly — see .env.example
    # and docs/adr/0010-jwt-authentication-strategy.md.
    jwt_secret_key: str = Field(default="dev-only-insecure-secret-change-me")
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=15)
    jwt_refresh_token_expire_days: int = Field(default=7)

    # ---- Auth hardening (Module 2.5) ----
    # Used to build links in emails (verification, password reset) — the
    # API has no server-rendered pages of its own, so these always point
    # at the web app.
    web_app_base_url: str = Field(default="http://localhost:3000")

    # ---- File storage (Module 3B) ----
    # See app.core.storage — LocalStorageBackend today; both of these
    # exist so a future S3Backend only needs new env vars, not new code
    # paths, to take over (bucket name / endpoint would replace
    # storage_path / public_base_url).
    upload_storage_path: str = Field(default_factory=_default_local_upload_path)
    upload_public_base_url: str = Field(default="http://localhost:8000/uploads")
    upload_max_logo_size_bytes: int = Field(default=5 * 1024 * 1024)  # 5 MB
    upload_max_cover_size_bytes: int = Field(default=10 * 1024 * 1024)  # 10 MB
    upload_max_document_size_bytes: int = Field(default=15 * 1024 * 1024)  # 15 MB

    # Rate limiting (Redis-backed, see app.core.rate_limit). Each pair is
    # (max attempts, window in seconds) unless noted otherwise.
    rate_limit_login_per_ip: int = Field(default=10)
    rate_limit_login_per_ip_window_seconds: int = Field(default=60)
    rate_limit_login_per_account: int = Field(default=5)
    rate_limit_login_per_account_window_seconds: int = Field(default=300)
    rate_limit_register_per_ip: int = Field(default=5)
    rate_limit_register_per_ip_window_seconds: int = Field(default=3600)
    rate_limit_forgot_password_per_ip: int = Field(default=5)
    rate_limit_forgot_password_per_ip_window_seconds: int = Field(default=3600)
    rate_limit_refresh_per_ip: int = Field(default=30)
    rate_limit_refresh_per_ip_window_seconds: int = Field(default=60)
    rate_limit_verify_email_per_ip: int = Field(default=10)
    rate_limit_verify_email_per_ip_window_seconds: int = Field(default=3600)

    # ---- USA industrial data sources (Module 6D) ----
    # Both already existed in .env before this field was added (real
    # local credentials) — this just exposes them through the one
    # sanctioned config path (see this module's own docstring: nothing
    # else may call os.getenv directly). SEC EDGAR's public API needs
    # no key, only a self-identifying User-Agent — see
    # app.collectors.sec_edgar_adapter.
    census_api_key: str | None = Field(default=None)
    usitc_dataweb_api_token: str | None = Field(default=None)

    # ---- Nemotron & Razemind V2.1 Conversational AI Provider Settings ----
    nemotron_api_key: str | None = Field(default=None)
    nemotron_base_url: str = Field(default="https://integrate.api.nvidia.com/v1")
    nemotron_model: str = Field(default="nvidia/nemotron-3-ultra-550b-a55b")
    nemotron_timeout_seconds: float = Field(default=30.0)
    enable_nemotron_extraction: bool = Field(default=False)

    ai_provider: str = Field(default="nemotron")
    enable_conversational_ai: bool = Field(default=True)
    ai_connect_timeout_seconds: float = Field(default=5.0)
    ai_read_timeout_seconds: float = Field(default=30.0)
    ai_write_timeout_seconds: float = Field(default=10.0)
    ai_pool_timeout_seconds: float = Field(default=5.0)
    ai_total_timeout_seconds: float = Field(default=90.0)
    ai_intent_timeout_seconds: float = Field(default=8.0)
    ai_max_retries: int = Field(default=1)
    ai_max_input_tokens: int = Field(default=8192)
    ai_max_output_tokens: int = Field(default=2560)
    ai_context_max_messages: int = Field(default=10)
    # Optional M2 capability-tiered overrides (None collapses to nemotron_model).
    ai_classifier_model: str | None = Field(default=None)
    ai_general_model: str | None = Field(default=None)
    ai_classifier_max_tokens: int = Field(default=160)
    ai_include_stream_usage: bool = Field(default=True)
    ai_retry_after_max_seconds: float = Field(default=10.0)
    ai_sse_heartbeat_seconds: float = Field(default=12.0)
    guest_conversation_ttl_hours: int = Field(default=24)
    guest_general_rate_limit_per_session: int = Field(default=30)
    guest_general_rate_limit_per_ip: int = Field(default=60)
    guest_general_rate_limit_window_seconds: int = Field(default=300)
    guest_ai_rate_limit_per_session: int = Field(default=12)
    guest_ai_rate_limit_per_ip: int = Field(default=30)
    guest_ai_rate_limit_window_seconds: int = Field(default=900)
    rate_limit_general_per_user: int = Field(default=180)
    rate_limit_ai_per_user: int = Field(default=60)
    rate_limit_ai_window_seconds: int = Field(default=3600)
    guest_conversation_create_rate_limit_per_ip: int = Field(default=30)
    guest_conversation_create_window_seconds: int = Field(default=3600)

    # ---- Cloud Portability & Free-Tier Background Processing Controls ----
    # Disable outbox polling on free-tier scale-to-zero databases (e.g., Neon Free)
    # so idle compute hours are not consumed by background polling.
    enable_outbox_processor: bool = Field(default=True)
    outbox_poll_interval_seconds: float = Field(default=5.0)
    enable_arq_pool: bool = Field(default=True)

    # ---- External Search & V2.2 Intelligence Routing ----
    enable_external_search: bool = Field(default=False)
    serper_api_key: str | None = Field(default=None)
    tavily_api_key: str | None = Field(default=None)
    external_search_providers: list[str] = Field(default=["serper", "tavily"])
    enable_intelligence_routing: bool = Field(default=True)

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]
        if not self.is_production and "http://localhost:3001" not in origins:
            origins.append("http://localhost:3001")
        return origins

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @field_validator("redis_key_prefix")
    @classmethod
    def _validate_redis_key_prefix(cls, value: str) -> str:
        if any(ord(ch) < 32 for ch in value):
            raise ValueError(
                "REDIS_KEY_PREFIX must not contain whitespace or control characters"
            )
        cleaned = value.strip()
        if any(ch.isspace() for ch in cleaned):
            raise ValueError(
                "REDIS_KEY_PREFIX must not contain whitespace or control characters"
            )
        return cleaned

    @model_validator(mode="after")
    def _guard_default_jwt_secret_in_production(self) -> "Settings":
        if self.is_production and self.jwt_secret_key == "dev-only-insecure-secret-change-me":
            raise ValueError(
                "JWT_SECRET_KEY must be set to a real secret when ENVIRONMENT=production"
            )
        return self

    @model_validator(mode="after")
    def _guard_wildcard_cors_in_production(self) -> "Settings":
        """
        Closes architecture-review weakness #12: nothing previously
        stopped API_CORS_ORIGINS=* (or a comma-separated list containing
        "*") from being deployed to production, which combined with
        allow_credentials=True in main.py's CORSMiddleware would let any
        origin make credentialed requests. Fail fast at startup instead.
        """
        if self.is_production and "*" in self.cors_origins_list:
            raise ValueError(
                "API_CORS_ORIGINS must not contain '*' when ENVIRONMENT=production "
                "(combined with allow_credentials=True, a wildcard origin would let "
                "any site make credentialed requests)"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor — safe to call repeatedly (e.g. as a FastAPI dependency)."""
    return Settings()
