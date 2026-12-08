"""
Serper Adapter — Provider implementation for serper.dev Google Search API.

Implements the SearchProvider protocol for serper.dev's Google Search API.
Uses httpx (already a project dependency) with explicit timeouts and
bounded retries. Validates and normalizes provider responses defensively.

API Documentation: https://serper.dev/api
API Endpoint: https://google.serper.dev/search
Authentication: X-API-KEY header
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.external_search.interface import (
    SearchProvider,
    SearchRequest,
    SearchResponse,
    SearchResult,
    SearchError,
    SearchErrorCode,
    SerperConfig,
)

# Serper API endpoint
_SERPER_SEARCH_ENDPOINT = "/search"

# HTTP status codes that warrant a retry
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

# Status codes that indicate authentication/configuration failure
_AUTH_FAILURE_CODES = {401, 403}

# Status codes indicating quota exhaustion
_QUOTA_EXHAUSTED_CODES = {402, 429}

# Sentinel to distinguish "not provided" from "explicitly None"
_UNSET = object()


class SerperAdapter:
    """
    Serper.dev Google Search API adapter.

    Implements the SearchProvider protocol. Uses httpx with explicit
    timeouts and bounded retries. Validates and normalizes provider
    responses defensively. Never logs secrets or full authorization headers.
    """

    def __init__(self, config: "SerperConfig | None" = _UNSET):
        """
        Initialize the adapter with configuration.

        Args:
            config: SerperConfig with api_key, base_url, timeouts, retries.
                    If not provided, reads from application settings.
                    If explicitly None, the adapter constructs without config
                    and search() will return a typed configuration error
                    without making HTTP requests.
        """
        if config is _UNSET:
            settings = get_settings()
            api_key = getattr(settings, "serper_api_key", None)
            if api_key and str(api_key).strip():
                config = SerperConfig(api_key=str(api_key).strip())
            else:
                config = None
        elif config is None:
            config = None

        self._config = config
        self._client: httpx.AsyncClient | None = None

    @property
    def provider_name(self) -> str:
        return "serper"

    @property
    def config(self) -> "SerperConfig | None":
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
                    "X-API-KEY": self._config.api_key,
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
        """Build the Serper API request payload from normalized request."""
        payload = {
            "q": request.query,
            "num": min(request.max_results, self._config.max_results_per_request),
        }

        if request.location:
            payload["location"] = request.location
        if request.gl:
            payload["gl"] = request.gl
        if request.hl:
            payload["hl"] = request.hl
        if not request.safe_search:
            payload["safe"] = "off"

        return payload

    def _parse_response(
        self, response_data: dict[str, Any], query: str
    ) -> tuple[list[SearchResult], int]:
        """
        Parse and normalize Serper response into SearchResult tuples.

        Handles missing/malformed fields defensively. Never crashes on
        missing optional fields.
        """
        results: list[SearchResult] = []

        organic_results = response_data.get("organic", [])
        total_results = response_data.get("searchInformation", {}).get("totalResults", 0)

        for idx, item in enumerate(organic_results):
            try:
                title = item.get("title", "")
                url = item.get("link", "")
                snippet = item.get("snippet", "")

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
                    position=item.get("position", 0) or (len(results) + 1),
                    provider="serper",
                    retrieved_at=datetime.now(timezone.utc),
                    domain=domain,
                    favicon=None,
                )
                results.append(result)
            except Exception:
                continue

        search_info = response_data.get("searchInformation", {})
        total = int(search_info.get("totalResults", len(results)))

        return results, total

    def _classify_error(self, status_code: int, response_text: str) -> SearchError:
        """Classify HTTP error into typed SearchError."""
        if status_code in {401, 403}:
            return SearchError(
                code=SearchErrorCode.AUTHENTICATION_FAILED,
                message="Invalid or missing API key",
                provider="serper",
                retryable=False,
            )
        if status_code == 429:
            return SearchError(
                code=SearchErrorCode.RATE_LIMITED,
                message="Rate limit exceeded",
                provider="serper",
                retryable=True,
            )
        if status_code == 402:
            return SearchError(
                code=SearchErrorCode.QUOTA_EXHAUSTED,
                message="Quota exhausted",
                provider="serper",
                retryable=False,
            )
        if status_code in {500, 502, 503, 504}:
            return SearchError(
                code=SearchErrorCode.PROVIDER_ERROR,
                message=f"Provider returned HTTP {status_code}",
                provider="serper",
                retryable=True,
            )
        return SearchError(
            code=SearchErrorCode.PROVIDER_ERROR,
            message=f"Provider returned HTTP {status_code}",
            provider="serper",
            retryable=False,
        )

    async def search(self, request: "SearchRequest") -> "SearchResponse":
        """Execute a search request. Implements the SearchProvider protocol."""
        from app.services.external_search.interface import SearchRequest as InterfaceSearchRequest

        # If not configured, return typed error without HTTP request
        if self._config is None:
            from app.services.external_search.interface import (
                SearchErrorCode,
                SearchResponse,
            )
            return SearchResponse(
                query=request.query,
                results=(),
                total_results=0,
                search_time_ms=0,
                provider="serper",
                error="SERPER_API_KEY not configured",
            )

        # Convert interface request to internal request if needed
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
        from app.services.external_search.interface import (
            SearchError,
            SearchErrorCode,
            SearchRequest,
            SearchResponse,
            SearchResult,
        )
        from datetime import datetime

        payload = self._build_request_payload(request)
        headers = {"X-API-KEY": self._config.api_key}

        client = await self._get_client()
        start_time = time.perf_counter()

        for attempt in range(self._config.max_retries + 1):
            try:
                response = await client.post(
                    "/search",
                    json=payload,
                    headers=headers,
                )

                elapsed_ms = int((time.perf_counter() - start_time) * 1000)

                if response.status_code == 200:
                    try:
                        data = response.json()
                    except (ValueError, TypeError) as exc:
                        return SearchResponse(
                            query=request.query,
                            results=(),
                            total_results=0,
                            search_time_ms=elapsed_ms,
                            provider="serper",
                            error="Malformed JSON response from provider",
                        )

                    results, total = self._parse_response(data, request.query)

                    return SearchResponse(
                        query=request.query,
                        results=tuple(results),
                        total_results=total,
                        search_time_ms=elapsed_ms,
                        provider="serper",
                        cached=False,
                    )

                # Handle non-200 responses
                error = self._classify_error(response.status_code, response.text)

                # Don't retry auth failures or quota exhaustion
                if error.code in (SearchErrorCode.AUTHENTICATION_FAILED, SearchErrorCode.QUOTA_EXHAUSTED):
                    return SearchResponse(
                        query=request.query,
                        results=(),
                        total_results=0,
                        search_time_ms=int((time.perf_counter() - start_time) * 1000),
                        provider="serper",
                        error=error.message,
                        rate_limited=error.code == SearchErrorCode.RATE_LIMITED,
                        quota_exhausted=error.code == SearchErrorCode.QUOTA_EXHAUSTED,
                    )

                # Retry on transient errors
                if attempt < self._config.max_retries and error.retryable:
                    await asyncio.sleep(self._config.retry_backoff_ms / 1000 * (attempt + 1))
                    continue

                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="serper",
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
                    provider="serper",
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
                    provider="serper",
                    error="Network error",
                )

            except Exception as exc:
                return SearchResponse(
                    query=request.query,
                    results=(),
                    total_results=0,
                    search_time_ms=int((time.perf_counter() - start_time) * 1000),
                    provider="serper",
                    error=f"Unexpected error: {type(exc).__name__}",
                )

        # Exhausted retries
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        return SearchResponse(
            query=request.query,
            results=(),
            total_results=0,
            search_time_ms=elapsed_ms,
            provider="serper",
            error="Max retries exceeded",
        )


# Serper API endpoint
_SERPER_SEARCH_ENDPOINT = "/search"

# HTTP status codes that warrant a retry
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

# Status codes that indicate authentication/configuration failure
_AUTH_FAILURE_CODES = {401, 403}

# Status codes indicating quota exhaustion
_QUOTA_EXHAUSTED_CODES = {402, 429}

__all__ = ["SerperAdapter"]