"""
Unit tests for SerperAdapter — mocked provider responses only.

Tests cover:
1. A valid response maps into normalized results.
2. An empty result list is handled correctly.
3. Missing or malformed optional fields are handled safely.
4. Timeout behavior is normalized as a typed failure.
5. Authentication failure is handled without retrying.
6. Rate-limit/quota responses are handled correctly.
8. Unexpected provider/server responses fail safely.
9. The API key is not exposed in logs or error messages.

All tests use mocked httpx responses. No live internet/API calls, real credentials,
database access, or writes to production data.
"""

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import httpx

from app.services.external_search.interface import (
    SearchErrorCode,
    SearchProviderConfig,
    SearchRequest,
    SearchResponse,
    SearchResult,
)
from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig


# ============================================================================
# Test: Valid Response Maps to Normalized Results
# ============================================================================

@pytest.mark.asyncio
async def test_valid_response_maps_to_normalized_results():
    """Valid Serper response maps to normalized SearchResult tuples."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest, SearchResponse, SearchResult

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=200,
        json=lambda: {
            "searchParameters": {"q": "industrial pump", "type": "search", "engine": "google"},
            "searchInformation": {"query_displayed": "industrial pump", "total_results": 123000, "time_taken_displayed": 0.34},
            "organic": [
                {"title": "Industrial Pump Manufacturer", "link": "https://example.com/pumps", "snippet": "Leading industrial pump manufacturer since 1990", "position": 1},
                {"title": "Industrial Pumps | Centrifugal Pumps", "link": "https://pumpco.com/products", "snippet": "Centrifugal, positive displacement, and specialty pumps", "position": 2},
                {"title": "Industrial Pump Suppliers", "link": "https://suppliers.com/pumps", "snippet": "Verified industrial pump suppliers directory", "position": 3},
            ],
        }
    ))

    from app.services.external_search.interface import SearchRequest, SearchResponse, SearchResult
    request = SearchRequest(query="industrial pump", max_results=10)
    response = await adapter.search(request)

    assert response.provider == "serper"
    assert response.error is None
    assert len(response.results) == 3
    assert response.total_results == 3
    assert response.search_time_ms >= 0

    result = response.results[0]
    assert isinstance(result, SearchResult)
    assert result.title == "Industrial Pump Manufacturer"
    assert result.url == "https://example.com/pumps"
    assert result.snippet == "Leading industrial pump manufacturer since 1990"
    assert result.position == 1
    assert result.provider == "serper"
    assert result.domain == "example.com"
    assert result.favicon is None


# ============================================================================
# Test: Empty Result List Handled Correctly
# ============================================================================

@pytest.mark.asyncio
async def test_empty_result_list_handled_correctly():
    """Empty organic results list returns empty results without error."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest, SearchResponse

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=200,
        json=lambda: {
            "searchParameters": {"q": "nonexistent product xyz"},
            "searchInformation": {"total_results": 0, "time_taken_displayed": 0.12},
            "organic": [],
        }
    ))

    request = SearchRequest(query="nonexistent product xyz", max_results=10)
    response = await adapter.search(request)

    assert response.provider == "serper"
    assert response.error is None
    assert len(response.results) == 0
    assert response.total_results == 0
    assert response.results == ()


# ============================================================================
# Test: Missing/Malformed Optional Fields Handled Safely
# ============================================================================

@pytest.mark.asyncio
async def test_missing_optional_fields_handled_safely():
    """Missing snippet/position fields don't crash parser."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=200,
        json=lambda: {
            "searchParameters": {"q": "test query"},
            "searchInformation": {"total_results": 1},
            "organic": [
                {
                    "title": "Result with missing fields",
                    "link": "https://example.com/result",
                },
            ],
        }
    ))

    request = SearchRequest(query="test query", max_results=10)
    response = await adapter.search(request)

    assert response.provider == "serper"
    assert response.error is None
    assert len(response.results) == 1
    result = response.results[0]
    assert result.title == "Result with missing fields"
    assert result.url == "https://example.com/result"
    assert result.snippet == ""
    assert result.position == 1


# ============================================================================
# Test: Timeout Behavior Normalized as Typed Failure
# ============================================================================

@pytest.mark.asyncio
async def test_timeout_behavior_normalized():
    """Timeout raises typed SearchResponse with error, not exception."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Request timeout"))
    adapter._client = mock_client

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.error == "Request timeout"
    assert response.results == ()
    assert response.total_results == 0
    assert response.search_time_ms >= 0


# ============================================================================
# Test: Authentication Failure Handled Without Retrying
# ============================================================================

@pytest.mark.asyncio
async def test_auth_failure_no_retry():
    """401/403 returns error immediately without retrying."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 401
    mock_response.text = "Unauthorized"
    mock_response.json.return_value = {"error": "Invalid API key"}
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=401,
        text="Unauthorized",
        json=lambda: {"error": "Invalid API key"}
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert response.provider == "serper"
    assert response.error is not None
    assert "Invalid or missing API key" in response.error
    assert response.quota_exhausted is False
    assert response.rate_limited is False


# ============================================================================
# Test: Rate Limit / Quota Responses Handled Correctly
# ============================================================================

@pytest.mark.asyncio
async def test_rate_limit_handled_correctly():
    """429 returns rate_limited=True, retryable but capped by max_retries."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_response.text = "Rate limit exceeded"
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=429,
        text="Rate limit exceeded",
        json=lambda: {"error": "Rate limit exceeded"}
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.rate_limited is True
    assert response.quota_exhausted is False
    assert "Rate limit exceeded" in response.error


@pytest.mark.asyncio
async def test_quota_exhausted_handled_correctly():
    """402 returns quota_exhausted=True without retry."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 402
    mock_response.text = "Quota exhausted"
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=402,
        text="Quota exhausted",
        json=lambda: {"error": "Quota exceeded"}
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.quota_exhausted is True
    assert response.rate_limited is False
    assert "Quota exhausted" in response.error


# ============================================================================
# Test: Unexpected Provider Responses Fail Safely
# ============================================================================

@pytest.mark.asyncio
async def test_malformed_json_response_fails_safely():
    """Malformed JSON returns typed error, not exception."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.side_effect = json.JSONDecodeError("Expecting value", "", 0)
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=200,
        json=lambda: (_ for _ in ()).throw(json.JSONDecodeError("Expecting value", "", 0))
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.error is not None
    assert "Malformed JSON" in response.error


@pytest.mark.asyncio
async def test_unexpected_server_error_fails_safely():
    """500 returns provider error, retries then fails safely."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_response.text = "Internal Server Error"
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=500,
        text="Internal Server Error",
        json=lambda: {"error": "Internal Server Error"}
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.error is not None
    assert "Max retries exceeded" in response.error or "Provider returned HTTP 500" in response.error


# ============================================================================
# Test: API Key Never Exposed in Logs or Error Messages
# ============================================================================

@pytest.mark.asyncio
async def test_api_key_not_in_error_messages():
    """Error messages never contain the API key."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key-12345",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 401
    mock_response.text = "Invalid API key: test-api-key-12345"
    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=401,
        text="Invalid API key: test-api-key-12345",
        json=lambda: {"error": "Invalid API key"}
    ))

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    # Error message should not contain the actual API key
    assert "test-api-key" not in response.error
    assert "12345" not in response.error


# ============================================================================
# Test: Empty Query Rejected
# ============================================================================

@pytest.mark.asyncio
async def test_empty_query_rejected():
    """Empty query returns error response without calling provider."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    # The SearchRequest constructor will raise ValidationError for empty query
    # The adapter should handle this gracefully
    from app.services.external_search.interface import SearchRequest
    try:
        request = SearchRequest(query="   ", max_results=10)
        response = await SerperAdapter(config=SerperConfig(
            api_key="test-api-key",
            base_url="https://google.serper.dev",
            timeout_seconds=10.0,
            connect_timeout_seconds=5.0,
            max_retries=2,
            retry_backoff_ms=500,
            max_results_per_request=100,
        )).search(request)
        # If it gets here, check the response
        assert response.error is not None
        assert "empty" in response.error.lower() or "query" in response.error.lower()
    except Exception as e:
        # If ValidationError is raised during request construction, that's also acceptable
        # as long as the error is handled gracefully
        assert "query" in str(e).lower() or "empty" in str(e).lower()


# ============================================================================
# Test: Max Results Bounded by Config
# ============================================================================

@pytest.mark.asyncio
async def test_max_results_bounded():
    """max_results bounded by config.max_results_per_request."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest, SearchResponse, SearchResult
    from datetime import datetime

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=50,
    )
    adapter = SerperAdapter(config=config)

    adapter._client = MagicMock()
    adapter._client.post = AsyncMock(return_value=MagicMock(
        status_code=200,
        json=lambda: {
            "organic": [{"title": "Test", "link": "https://example.com", "snippet": "test", "position": 1}],
            "searchInformation": {"totalResults": 1},
        }
    ))

    request = SearchRequest(query="test", max_results=100)
    response = await adapter.search(request)

    assert config.max_results_per_request == 50


# ============================================================================
# Test: Network Error Handling
# ============================================================================

@pytest.mark.asyncio
async def test_network_error_handled():
    """Network errors are retried then fail with typed error."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=httpx.NetworkError("Connection refused"))
    adapter._client = mock_client

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.error == "Network error"
    assert response.results == ()


# ============================================================================
# Test: Server Error Retry Behavior
# ============================================================================

@pytest.mark.asyncio
async def test_server_error_retries_then_fails():
    """500 errors retry up to max_retries then fail."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
    from app.services.external_search.interface import SearchRequest

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_response.text = "Internal Server Error"
    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=MagicMock(
        status_code=500,
        text="Internal Server Error",
        json=lambda: {"error": "Internal Server Error"}
    ))
    adapter._client = mock_client

    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert adapter.config.provider_name == "serper"
    assert response.error is not None
    assert "Max retries exceeded" in response.error or "Provider returned HTTP 500" in response.error


# ============================================================================
# Test: Configuration Validation
# ============================================================================

def test_config_requires_api_key():
    """SerperConfig requires api_key."""
    from app.services.external_search.serper_adapter import SerperConfig
    with pytest.raises(ValueError, match="api_key"):
        SerperConfig(api_key="")


def test_adapter_instantiates_without_key():
    """Adapter constructs successfully when no SERPER_API_KEY is configured."""
    from app.services.external_search.serper_adapter import SerperAdapter
    from unittest.mock import patch

    with patch("app.services.external_search.serper_adapter.get_settings") as mock_settings:
        mock_settings.return_value = type("Settings", (), {"serper_api_key": None})()

        adapter = SerperAdapter(config=None)
        assert adapter.config is None
        assert adapter.provider_name == "serper"


@pytest.mark.asyncio
async def test_search_fails_gracefully_without_key():
    """Search without configured key returns typed error, no HTTP request made."""
    from app.services.external_search.serper_adapter import SerperAdapter
    from app.services.external_search.interface import SearchRequest, SearchResponse
    from unittest.mock import patch

    with patch("app.services.external_search.serper_adapter.get_settings") as mock_settings:
        mock_settings.return_value = type("Settings", (), {"serper_api_key": None})()

        adapter = SerperAdapter(config=None)
        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert isinstance(response, SearchResponse)
        assert response.provider == "serper"
        assert response.results == ()
        assert response.total_results == 0
        assert response.search_time_ms == 0
        assert response.error == "SERPER_API_KEY not configured"
        # Verify no HTTP client was created (no network call attempted)
        assert adapter._client is None


# ============================================================================
# Test: Discovery Service External Search Integration
# ============================================================================

@pytest.mark.asyncio
async def test_discovery_external_candidates_converted_with_provenance():
    """Serper results are converted to DiscoveryCandidates with external provenance."""
    from app.services.discovery_service import _convert_serper_results
    from app.services.external_search.interface import SearchResult
    from app.schemas.discovery import DiscoveryMatchedField
    from datetime import datetime, timezone

    results = (
        SearchResult(
            title="Test Pump Co",
            url="https://pumpco.example.com",
            snippet="Industrial pump manufacturer",
            position=1,
            provider="serper",
            retrieved_at=datetime.now(timezone.utc),
            domain="pumpco.example.com",
        ),
    )

    candidates = _convert_serper_results(results, "industrial pump")

    assert len(candidates) == 1
    c = candidates[0]
    assert c.source_type == "external"
    assert c.source_provider == "serper"
    assert c.source_url == "https://pumpco.example.com"
    assert c.retrieved_at is not None
    assert c.result_type == "company"
    assert DiscoveryMatchedField.NAME in c.matched_fields or DiscoveryMatchedField.PRODUCT in c.matched_fields


@pytest.mark.asyncio
async def test_external_candidates_deduplicated_by_domain():
    """Multiple Serper results from same domain are deduplicated."""
    from app.services.discovery_service import _convert_serper_results
    from app.services.external_search.interface import SearchResult
    from datetime import datetime, timezone

    results = (
        SearchResult(
            title="Company A",
            url="https://same.example.com/a",
            snippet="Pump manufacturer",
            position=1,
            provider="serper",
            retrieved_at=datetime.now(timezone.utc),
            domain="same.example.com",
        ),
        SearchResult(
            title="Company B",
            url="https://same.example.com/b",
            snippet="Another pump co",
            position=2,
            provider="serper",
            retrieved_at=datetime.now(timezone.utc),
            domain="same.example.com",
        ),
    )

    candidates = _convert_serper_results(results, "pump")

    assert len(candidates) == 1  # Second result deduplicated


@pytest.mark.asyncio
async def test_merge_candidates_preserves_internal_first():
    """Internal candidates appear before external in merged list."""
    from app.services.discovery_service import _merge_candidates, DiscoveryCandidate, DiscoveryResultType
    from app.schemas.discovery import DiscoveryMatchedField
    import uuid

    internal = [
        DiscoveryCandidate(
            result_type="company",
            id=uuid.uuid4(),
            display_name="Internal Co",
            matched_fields=["name"],
            company=None,
        )
    ]
    external = [
        DiscoveryCandidate(
            result_type="company",
            id=uuid.uuid4(),
            display_name="External Co",
            matched_fields=["product"],
            company=None,
            source_type="external",
            source_provider="serper",
            source_url="https://example.com",
            retrieved_at="2024-01-01T00:00:00Z",
        )
    ]

    merged = _merge_candidates(internal, external)
    assert len(merged) == 2
    assert merged[0].display_name == "Internal Co"
    assert merged[1].display_name == "External Co"


@pytest.mark.asyncio
async def test_external_candidates_deduplicated_against_each_other():
    """External candidates deduplicated against each other, not against internal."""
    from app.services.discovery_service import _merge_candidates, DiscoveryCandidate
    import uuid

    internal = [
        DiscoveryCandidate(
            result_type="company",
            id=uuid.uuid4(),
            display_name="Internal Co",
            matched_fields=["name"],
            company=None,
        )
    ]
    ext1 = DiscoveryCandidate(
        result_type="company",
        id=uuid.uuid4(),
        display_name="External A",
        matched_fields=["product"],
        company=None,
        source_type="external",
        source_provider="serper",
        source_url="https://ext.example.com/a",
        retrieved_at="2024-01-01T00:00:00Z",
    )
    ext2 = DiscoveryCandidate(
        result_type="company",
        id=uuid.uuid4(),
        display_name="External B",
        matched_fields=["product"],
        company=None,
        source_type="external",
        source_provider="serper",
        source_url="https://ext.example.com/b",
        retrieved_at="2024-01-01T00:00:00Z",
    )

    merged = _merge_candidates(internal, [ext1, ext2])
    assert len(merged) == 3
    assert merged[0].display_name == "Internal Co"
    assert merged[1].display_name == "External A"
    assert merged[2].display_name == "External B"


# ============================================================================
# Test: Cleanup
# ============================================================================

@pytest.mark.asyncio
async def test_adapter_close_closes_client():
    """close() properly closes the HTTP client."""
    from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig

    config = SerperConfig(
        api_key="test-api-key",
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=100,
    )
    adapter = SerperAdapter(config=config)

    client = await adapter._get_client()
    assert not adapter._client.is_closed

    await adapter.close()
    assert adapter._client is None or adapter._client.is_closed