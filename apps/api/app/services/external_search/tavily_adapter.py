"""
Tavily Adapter — Provider implementation for tavily.com Search API.

Implements the SearchProvider protocol for Tavily's search API.
Uses httpx with explicit timeouts and bounded retries. Validates and
normalizes provider responses defensively.

API Documentation: https://docs.tavily.com/docs/api-reference
API Endpoint: https://api.tavily.com/search
Authentication: Bearer token in Authorization header
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.external_search.interface import (
    SearchError,
    SearchErrorCode,
    SearchProvider,
    SearchProviderConfig,
    SearchRequest,
    SearchResponse,
    SearchResult,
)

# Tavily API endpoint
_TAVILY_SEARCH_ENDPOINT = "/search"

# HTTP status codes that warrant a retry
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

# Status codes that indicate authentication/configuration failure
_AUTH_FAILURE_CODES = {401, 403}

# Status codes indicating quota exhaustion
_QUOTA_EXHAUSTED_CODES = {402, 429}

# Sentinel to distinguish "not provided" from "explicitly None"
_UNSET = object()


class TavilyConfig:
    """Tavily-specific configuration. Extends base provider config."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.tavily.com",
        timeout_seconds: float = 10.0,
        connect_timeout_seconds: float = 5.0,
        max_retries: int = 2,
        retry_backoff_ms: int = 500,
        max_results_per_request: int = 100,
        search_depth: str = "basic",  # "basic" or "advanced"
    ):
        if not api_key or not api_key.strip():
            raise ValueError("api_key must not be empty")
        if search_depth not in ("basic", "advanced"):
            raise ValueError("search_depth must be 'basic' or 'advanced'")
        self.name = "tavily"
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.connect_timeout_seconds = connect_timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_ms = retry_backoff_ms
        self.max_results_per_request = max_results_per_request
        self.search_depth = search_depth

    @property
    def provider_name(self) -> str:
        return "tavily"


class TavilyAdapter:
    """
    Tavily Search API adapter.

    Implements the SearchProvider protocol. Uses httpx with explicit
    timeouts and bounded retries. Validates and normalizes provider
    responses defensively. Never logs secrets or full authorization headers.
    """

    def __init__(self, config: "TavilyConfig | None" = _UNSET):
        """
        Initialize the adapter with configuration.

        Args:
            config: TavilyConfig with api_key, base_url, timeouts, retries.
                    If not provided (_UNSET), reads from application settings.
                    If explicitly None, the adapter constructs without config
                    and search() will return a typed configuration error
                    without making HTTP requests.
        """
        if config is _UNSET:
            settings = get_settings()
            api_key = getattr(settings, "tavily_api_key", None)
            if api_key and str(api_key).strip():
                config = TavilyConfig(api_key=str(api_key).strip())
            else:
                config = None
        elif config is None:
            config = None

        self._config = config
        self._client: httpx.AsyncClient | None = None

    @property
    def provider_name(self) -> str:
        return "tavily"

    @property
    def config(self) -> "TavilyConfig | None":
        return self._config

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create a shared httpx client with configured timeouts."""
        if self._client is None or getattr(self._client, "is_closed", False) is True:
            if self._config is None:
                raise RuntimeError("Cannot create client: adapter not configured")
            self._client = httpx.AsyncClient(
                base_url=self._config.base_url,
                timeout=httpx.Timeout(
                    connect=self._config.connect_timeout_seconds,
                    read=self._config.timeout_seconds,
                    write=self._config.timeout_seconds,
                    pool=self._config.timeout_seconds,
                ),
                headers={
                    "Authorization": f"Bearer {self._config.api_key}",
                    "Content-Type": "application/json",
                },
                follow_redirects=False,
            )
        return self._client

    async def close(self) -> None:
        """Close the underlying HTTP client. Call on application shutdown."""
        client = self._client
        self._client = None
        if client is not None:
            await client.aclose()

    def _build_request_payload(self, request: "SearchRequest") -> dict[str, Any]:
        """Build the Tavily API request payload from normalized request."""
        payload: dict[str, Any] = {
            "query": request.query,
            "max_results": min(request.max_results, self._config.max_results_per_request),
            "search_depth": self._config.search_depth,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }

        return payload

    def _parse_response(
        self, response_data: dict[str, Any], query: str
    ) -> tuple[list[SearchResult], int]:
        """
        Parse and normalize Tavily response into SearchResult tuples.

        Handles missing/malformed fields defensively. Never crashes on
        missing optional fields.
        """
        results: list[SearchResult] = []

        if not isinstance(response_data, dict):
            return results, 0

        raw_results = response_data.get("results")
        tavily_results = raw_results if isinstance(raw_results, list) else []
        total_results = len(tavily_results)

        for idx, item in enumerate(tavily_results):
            try:
                title = item.get("title", "")
                url = item.get("url", "")
                snippet = item.get("content", "")  # Tavily uses "content" for snippet

                if not title or not url:
                    continue

                domain = None
                try:
                    from urllib.parse import urlparse

                    parsed = urlparse(url)
                    domain = parsed.netloc
                except Exception:
                    pass

                result = SearchResult(
                    title=title.strip(),
                    url=url.strip(),
                    snippet=snippet.strip() if snippet else "",
                    position=idx + 1,
                    provider="tavily",
                    retrieved_at=datetime.now(timezone.utc),
                    domain=domain,
                    favicon=None,
                )
                results.append(result)
            except Exception:
                continue

        return results, total_results

    def _classify_error(self, status_code: int, response_text: str) -> SearchError:
        """Classify HTTP error into typed SearchError."""
        if status_code in {401, 403}:
            return SearchError(
                code=SearchErrorCode.AUTHENTICATION_FAILED,
                message="Invalid or missing API key",
                provider="tavily",
                retryable=False,
            )
        if status_code == 429:
            return SearchError(
                code=SearchErrorCode.RATE_LIMITED,
                message="Rate limit exceeded",
                provider="tavily",
                retryable=True,
            )
        if status_code == 402:
            return SearchError(
                code=SearchErrorCode.QUOTA_EXHAUSTED,
                message="Quota exhausted",
                provider="tavily",
                retryable=False,
            )
        if status_code in {500, 502, 503, 504}:
            return SearchError(
                code=SearchErrorCode.PROVIDER_ERROR,
                message=f"Provider returned HTTP {status_code}",
                provider="tavily",
                retryable=True,
            )
        return SearchError(
            code=SearchErrorCode.PROVIDER_ERROR,
            message=f"Provider returned HTTP {status_code}",
            provider="tavily",
            retryable=False,
        )

    async def search(self, request: "SearchRequest") -> "SearchResponse":
        """Execute a search request. Implements the SearchProvider protocol."""
        if self._config is None:
            return SearchResponse(
                query=request.query,
                results=(),
                total_results=0,
                search_time_ms=0,
                provider="tavily",
                error="TAVILY_API_KEY not configured",
            )

        if not isinstance(request, SearchRequest):
            internal_request = SearchRequest(
                query=request.query,
                max_results=request.max_results,
                search_type=request.search_type,
                location=request.location,
                gl=request.gl,
                hl=request.hl,
                safe_search=request.safe_search,
                recency_days=request.recency_days,
            )
        else:
            internal_request = request

        return await self._search_internal(internal_request)

    async def _search_internal(self, request: "SearchRequest") -> "SearchResponse":
        """Internal search implementation with retry logic."""
        payload = self._build_request_payload(request)

        client = await self._get_client()
        start_time = time.perf_counter()

        for attempt in range(self._config.max_retries + 1):
            try:
                response = await client.post(
                    _TAVILY_SEARCH_ENDPOINT,
                    json=payload,
                )

                elapsed_ms = int((time.perf_counter() - start_time) * 1000)

                if response.status_code == 200:
                    try:
                        data = response.json()
                    except (ValueError, TypeError):
                        return SearchResponse(
                            query=request.query,
                            results=(),
                            total_results=0,
                            search_time_ms=elapsed_ms,
                            provider="tavily",
                            error="Malformed JSON response from provider",
                        )

                    results, total = self._parse_response(data, request.query)

                    return SearchResponse(
                        query=request.query,
                        results=tuple(results),
                        total_results=total,
                        search_time_ms=elapsed_ms,
                        provider="tavily",
                        cached=False,
                    )

                error = self._classify_error(response.status_code, response.text)

                if error.code in (
                    SearchErrorCode.AUTHENTICATION_FAILED,
                    SearchErrorCode.QUOTA_EXHAUSTED,
                ):
                    return SearchResponse(
                        query=request.query,
                        results=(),
                        total_results=0,
                        search_time_ms=int((time.perf_counter() - start_time) * 1000),
                        provider="tavily",
                        error=error.message,
                        rate_limited=error.code == SearchErrorCode.RATE_LIMITED,
                        quota_exhausted=error.code == SearchErrorCode.QUOTA_EXHAUSTED,
                    )

                if attempt < self._config.max_retries and error.retryable:
                    await asyncio.sleep(self._config.retry_backoff_ms / 1000 * (attempt + 1))
                    continue

                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="tavily",
                    error=error.message,
                    rate_limited=error.code == SearchErrorCode.RATE_LIMITED,
                    quota_exhausted=error.code == SearchErrorCode.QUOTA_EXHAUSTED,
                )

            except httpx.TimeoutException:
                if attempt < self._config.max_retries:
                    await asyncio.sleep(self._config.retry_backoff_ms / 1000 * (attempt + 1))
                    continue
                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="tavily",
                    error="Request timeout",
                )

            except httpx.NetworkError:
                if attempt < self._config.max_retries:
                    await asyncio.sleep(self._config.retry_backoff_ms / 1000 * (attempt + 1))
                    continue
                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="tavily",
                    error="Network error",
                )

            except Exception as exc:
                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="tavily",
                    error=f"Unexpected error: {type(exc).__name__}",
                )

        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        return SearchResponse(
            query=request.query,
            results=(),
            total_results=0,
            search_time_ms=elapsed_ms,
            provider="tavily",
            error="Max retries exceeded",
        )


__all__ = ["TavilyAdapter", "TavilyConfig"]
