"""
External Search Interface — Provider-neutral types and protocol.

This module defines the stable, provider-agnostic interface for external
web search. Implementations (adapters) must conform to the SearchProvider
protocol. All types are frozen dataclasses for immutability and safety.

Design principles:
- No service functions that commit to DB
- No caching, rate-limiting, or fallback logic here (higher-layer concerns)
- Pure data structures + protocol for testability and replaceability
- Explicit error taxonomy for typed error handling
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator


class SearchErrorCode(str, Enum):
    """Typed error codes for search failures."""

    TIMEOUT = "TIMEOUT"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"
    MALFORMED_RESPONSE = "MALFORMED_RESPONSE"
    NETWORK_ERROR = "NETWORK_ERROR"


class SearchError(Exception):
    """
    Typed search error with structured code and safe message.

    Never includes secrets, API keys, or raw authorization headers.
    """

    code: SearchErrorCode
    message: str
    provider: str
    retryable: bool

    def __init__(
        self,
        code: SearchErrorCode,
        message: str,
        provider: str,
        retryable: bool = False,
    ):
        self.code = code
        self.message = message
        self.provider = provider
        self.retryable = retryable
        super().__init__(f"[{code.value}] {provider}: {message}")


class SearchType(str, Enum):
    """Supported search types. Extend as providers add capabilities."""

    WEB = "web"


@dataclass(frozen=True)
class SearchProviderConfig:
    """
    Provider configuration. Injected at construction time; never hard-coded.

    Secrets (api_key) are injected via Settings/env; never hard-coded.
    """

    name: str
    api_key: str
    base_url: str = "https://api.serper.dev"
    timeout_seconds: float = 10.0
    connect_timeout_seconds: float = 5.0
    max_retries: int = 2
    retry_backoff_ms: int = 500
    max_results_per_request: int = 100


class SearchRequest(BaseModel):
    """
    Validated search request. Immutable after construction.

    Only web search is supported in this MVP. Other search types
    (images, news, shopping, etc.) are explicitly out of scope.
    """

    query: str = Field(..., min_length=1, max_length=500)
    max_results: int = Field(default=10, ge=1, le=100)
    search_type: str = Field(default="web")
    location: str | None = None
    gl: str | None = None
    hl: str | None = None
    safe_search: bool = True
    recency_days: int | None = Field(default=None, ge=1, le=365)

    @field_validator("query")
    @classmethod
    def _non_empty_query(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("query must not be empty or whitespace")
        return v.strip()


@dataclass(frozen=True)
class SearchResult:
    """
    Normalized search result. Provider-agnostic.

    All fields are optional except title, url, and snippet to handle
    provider variability gracefully. Position is 1-based.
    """

    title: str
    url: str
    snippet: str
    position: int
    provider: str
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    domain: str | None = None
    favicon: str | None = None


@dataclass(frozen=True)
class SearchResponse:
    """
    Normalized search response. Provider-agnostic.

    Includes minimal request metadata for observability.
    """

    query: str
    results: tuple[SearchResult, ...]
    total_results: int
    search_time_ms: int
    provider: str
    cached: bool = False
    error: str | None = None
    rate_limited: bool = False
    quota_exhausted: bool = False


@runtime_checkable
class SearchProvider(Protocol):
    """
    Provider-agnostic search protocol.

    Implementations must be async, handle their own timeouts/retries,
    and never leak secrets in errors or logs.
    """

    async def search(self, request: "SearchRequest") -> "SearchResponse":
        """Execute a search request and return normalized results."""
        ...

    @property
    def provider_name(self) -> str:
        """Human-readable provider identifier for logging/metrics."""
        ...

    @property
    def config(self) -> "SerperConfig | SearchProviderConfig":
        """Provider configuration (for introspection)."""
        ...


class SerperConfig:
    """Serper-specific configuration. Extends base provider config."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://google.serper.dev",
        timeout_seconds: float = 10.0,
        connect_timeout_seconds: float = 5.0,
        max_retries: int = 2,
        retry_backoff_ms: int = 500,
        max_results_per_request: int = 100,
    ):
        if not api_key or not api_key.strip():
            raise ValueError("api_key must not be empty")
        self.name = "serper"
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.connect_timeout_seconds = connect_timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_ms = retry_backoff_ms
        self.max_results_per_request = max_results_per_request

    @property
    def provider_name(self) -> str:
        return "serper"