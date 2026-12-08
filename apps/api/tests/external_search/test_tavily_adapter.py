"""
Tavily Adapter Tests — Unit tests with mocked HTTP responses.

Tests the TavilyAdapter implementation without requiring a live API key.
Validates: initialization, missing-key behavior, error handling,
response parsing, result structure, and source metadata.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.external_search.interface import SearchErrorCode, SearchRequest
from app.services.external_search.tavily_adapter import TavilyAdapter, TavilyConfig

# Skip parent conftest database fixtures
pytestmark = pytest.mark.skip_parent_conftest


class TestTavilyAdapterInitialization:
    """Test adapter initialization and configuration."""

    def test_init_with_explicit_config(self):
        """Adapter initializes with explicit TavilyConfig."""
        config = TavilyConfig(api_key="test-key-123")
        adapter = TavilyAdapter(config=config)

        assert adapter.config is not None
        assert adapter.config.api_key == "test-key-123"
        assert adapter.provider_name == "tavily"

    def test_init_without_config_and_no_settings_key(self):
        """Adapter initializes with None config when no key in settings."""
        with patch("app.services.external_search.tavily_adapter.get_settings") as mock_settings:
            mock_settings.return_value.tavily_api_key = None
            mock_settings.return_value.enable_external_search = False

            adapter = TavilyAdapter(config=None)

            assert adapter.config is None
            assert adapter.provider_name == "tavily"

    def test_init_with_settings_key(self):
        """Adapter reads key from settings when config not provided."""
        with patch("app.services.external_search.tavily_adapter.get_settings") as mock_settings:
            mock_settings.return_value.tavily_api_key = "settings-key-456"
            mock_settings.return_value.enable_external_search = True

            adapter = TavilyAdapter()

            assert adapter.config is not None
            assert adapter.config.api_key == "settings-key-456"

    def test_tavily_config_validation(self):
        """TavilyConfig rejects empty api_key."""
        with pytest.raises(ValueError, match="api_key must not be empty"):
            TavilyConfig(api_key="")

        with pytest.raises(ValueError, match="api_key must not be empty"):
            TavilyConfig(api_key="   ")

    def test_tavily_config_search_depth_validation(self):
        """TavilyConfig rejects invalid search_depth."""
        with pytest.raises(ValueError, match="search_depth must be 'basic' or 'advanced'"):
            TavilyConfig(api_key="test-key", search_depth="invalid")

    def test_tavily_config_defaults(self):
        """TavilyConfig uses correct defaults."""
        config = TavilyConfig(api_key="test-key")

        assert config.base_url == "https://api.tavily.com"
        assert config.timeout_seconds == 10.0
        assert config.connect_timeout_seconds == 5.0
        assert config.max_retries == 2
        assert config.retry_backoff_ms == 500
        assert config.max_results_per_request == 100
        assert config.search_depth == "basic"
        assert config.provider_name == "tavily"


class TestTavilyAdapterMissingKeyBehavior:
    """Test adapter behavior when API key is not configured."""

    @pytest.mark.asyncio
    async def test_search_returns_typed_error_when_unconfigured(self):
        """search() returns typed configuration error without HTTP request."""
        adapter = TavilyAdapter(config=None)

        request = SearchRequest(query="test query", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "TAVILY_API_KEY not configured"
        assert response.results == ()
        assert response.total_results == 0
        assert response.search_time_ms == 0

    @pytest.mark.asyncio
    async def test_search_does_not_create_client_when_unconfigured(self):
        """search() does not create HTTP client when unconfigured."""
        adapter = TavilyAdapter(config=None)

        assert adapter._client is None

        request = SearchRequest(query="test query", max_results=10)
        await adapter.search(request)

        assert adapter._client is None


class TestTavilyAdapterRequestPayload:
    """Test request payload building."""

    def test_build_request_payload_basic(self):
        """Basic payload includes query, max_results, and search_depth."""
        config = TavilyConfig(api_key="test-key")
        adapter = TavilyAdapter(config=config)

        request = SearchRequest(query="industrial pumps", max_results=10)
        payload = adapter._build_request_payload(request)

        assert payload["query"] == "industrial pumps"
        assert payload["max_results"] == 10
        assert payload["search_depth"] == "basic"
        assert payload["include_answer"] is False
        assert payload["include_raw_content"] is False
        assert payload["include_images"] is False

    def test_build_request_payload_respects_max_results_limit(self):
        """Payload max_results respects adapter's max_results_per_request."""
        config = TavilyConfig(api_key="test-key", max_results_per_request=5)
        adapter = TavilyAdapter(config=config)

        request = SearchRequest(query="test", max_results=100)
        payload = adapter._build_request_payload(request)

        assert payload["max_results"] == 5

    def test_build_request_payload_custom_search_depth(self):
        """Custom search_depth is used in payload."""
        config = TavilyConfig(api_key="test-key", search_depth="advanced")
        adapter = TavilyAdapter(config=config)

        request = SearchRequest(query="test", max_results=10)
        payload = adapter._build_request_payload(request)

        assert payload["search_depth"] == "advanced"


class TestTavilyAdapterResponseParsing:
    """Test response parsing and normalization."""

    def setup_method(self):
        self.config = TavilyConfig(api_key="test-key")
        self.adapter = TavilyAdapter(config=self.config)

    def test_parse_response_basic(self):
        """Parse standard Tavily response with results."""
        response_data = {
            "results": [
                {
                    "title": "Industrial Pump Manufacturer",
                    "url": "https://example.com/pumps",
                    "content": "Leading manufacturer of industrial pumps since 1990",
                    "score": 0.95,
                },
                {
                    "title": "Pump Supplier Directory",
                    "url": "https://supplier.com/pumps",
                    "content": "Find pump suppliers worldwide",
                    "score": 0.87,
                },
            ],
        }

        results, total = self.adapter._parse_response(response_data, "industrial pumps")

        assert len(results) == 2
        assert total == 2

        r1 = results[0]
        assert r1.title == "Industrial Pump Manufacturer"
        assert r1.url == "https://example.com/pumps"
        assert r1.snippet == "Leading manufacturer of industrial pumps since 1990"
        assert r1.position == 1
        assert r1.provider == "tavily"
        assert r1.domain == "example.com"

    def test_parse_response_empty_results(self):
        """Empty results list returns empty results without error."""
        response_data = {"results": []}

        results, total = self.adapter._parse_response(response_data, "nonexistent")

        assert len(results) == 0
        assert total == 0

    def test_parse_response_missing_optional_fields(self):
        """Missing optional fields don't crash parser."""
        response_data = {
            "results": [
                {
                    "title": "Result with missing fields",
                    "url": "https://example.com/result",
                },
            ],
        }

        results, total = self.adapter._parse_response(response_data, "test query")

        assert len(results) == 1
        result = results[0]
        assert result.title == "Result with missing fields"
        assert result.url == "https://example.com/result"
        assert result.snippet == ""
        assert result.position == 1

    def test_parse_response_skips_invalid_items(self):
        """Items missing title or url are skipped."""
        response_data = {
            "results": [
                {"title": "Valid", "url": "https://valid.com", "content": "ok"},
                {"url": "https://notitle.com", "content": "missing title"},
                {"title": "No URL", "content": "missing url"},
            ],
        }

        results, total = self.adapter._parse_response(response_data, "test")

        assert len(results) == 1
        assert results[0].title == "Valid"

    def test_parse_response_domain_extraction(self):
        """Domain is extracted from URL."""
        response_data = {
            "results": [
                {"title": "Test", "url": "https://www.example.com/path", "content": "test"},
            ],
        }

        results, total = self.adapter._parse_response(response_data, "test")

        assert results[0].domain == "www.example.com"


class TestTavilyAdapterErrorHandling:
    """Test error handling and classification."""

    def setup_method(self):
        self.config = TavilyConfig(api_key="test-key")
        self.adapter = TavilyAdapter(config=self.config)

    def test_classify_auth_failure(self):
        """401/403 classified as authentication failure."""
        error = self.adapter._classify_error(401, "Unauthorized")
        assert error.code == SearchErrorCode.AUTHENTICATION_FAILED
        assert error.retryable is False

        error = self.adapter._classify_error(403, "Forbidden")
        assert error.code == SearchErrorCode.AUTHENTICATION_FAILED
        assert error.retryable is False

    def test_classify_rate_limit(self):
        """429 classified as rate limited (retryable)."""
        error = self.adapter._classify_error(429, "Too Many Requests")
        assert error.code == SearchErrorCode.RATE_LIMITED
        assert error.retryable is True

    def test_classify_quota_exhausted(self):
        """402 classified as quota exhausted (not retryable)."""
        error = self.adapter._classify_error(402, "Payment Required")
        assert error.code == SearchErrorCode.QUOTA_EXHAUSTED
        assert error.retryable is False

    def test_classify_server_errors(self):
        """5xx classified as provider error (retryable)."""
        for code in [500, 502, 503, 504]:
            error = self.adapter._classify_error(code, "Server Error")
            assert error.code == SearchErrorCode.PROVIDER_ERROR
            assert error.retryable is True

    def test_classify_other_errors(self):
        """Other codes classified as provider error (not retryable)."""
        error = self.adapter._classify_error(400, "Bad Request")
        assert error.code == SearchErrorCode.PROVIDER_ERROR
        assert error.retryable is False


class TestTavilyAdapterSearchIntegration:
    """Integration tests with mocked HTTP responses."""

    @pytest.mark.asyncio
    async def test_valid_response_maps_to_normalized_results(self):
        """Valid Tavily response maps to normalized SearchResult tuples."""
        config = TavilyConfig(api_key="test-api-key", max_retries=0)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                json=lambda: {
                    "results": [
                        {
                            "title": "Industrial Pump Manufacturer",
                            "url": "https://example.com/pumps",
                            "content": "Leading industrial pump manufacturer since 1990",
                            "score": 0.95,
                        },
                        {
                            "title": "Industrial Pumps | Centrifugal Pumps",
                            "url": "https://pumpco.com/products",
                            "content": "Centrifugal, positive displacement, and specialty pumps",
                            "score": 0.87,
                        },
                        {
                            "title": "Industrial Pump Suppliers",
                            "url": "https://suppliers.com/pumps",
                            "content": "Verified industrial pump suppliers directory",
                            "score": 0.82,
                        },
                    ],
                },
            )
        )

        request = SearchRequest(query="industrial pump", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error is None
        assert len(response.results) == 3
        assert response.total_results == 3
        assert response.search_time_ms >= 0

        result = response.results[0]
        assert result.title == "Industrial Pump Manufacturer"
        assert result.url == "https://example.com/pumps"
        assert result.snippet == "Leading industrial pump manufacturer since 1990"
        assert result.position == 1
        assert result.provider == "tavily"
        assert result.domain == "example.com"
        assert result.favicon is None

    @pytest.mark.asyncio
    async def test_empty_result_list_handled_correctly(self):
        """Empty results list returns empty results without error."""
        config = TavilyConfig(api_key="test-api-key", max_retries=0)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: {"results": []})
        )

        request = SearchRequest(query="nonexistent product xyz", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error is None
        assert len(response.results) == 0
        assert response.total_results == 0
        assert response.results == ()

    @pytest.mark.asyncio
    async def test_missing_optional_fields_handled_safely(self):
        """Missing content field doesn't crash parser."""
        config = TavilyConfig(api_key="test-api-key", max_retries=0)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                json=lambda: {
                    "results": [
                        {
                            "title": "Result with missing content",
                            "url": "https://example.com/result",
                        },
                    ],
                },
            )
        )

        request = SearchRequest(query="test query", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error is None
        assert len(response.results) == 1
        result = response.results[0]
        assert result.title == "Result with missing content"
        assert result.url == "https://example.com/result"
        assert result.snippet == ""
        assert result.position == 1

    @pytest.mark.asyncio
    async def test_authentication_failure_no_retry(self):
        """Authentication failure returns error without retrying."""
        config = TavilyConfig(api_key="test-api-key", max_retries=2, retry_backoff_ms=1)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(status_code=401, text="Unauthorized")
        )

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "Invalid or missing API key"
        assert response.rate_limited is False
        assert response.quota_exhausted is False
        assert len(response.results) == 0
        adapter._client.post.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_quota_exhausted_no_retry(self):
        """402 quota exhaustion returns typed flag without retrying."""
        config = TavilyConfig(api_key="test-api-key", max_retries=2, retry_backoff_ms=1)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(status_code=402, text="Quota exhausted")
        )

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "Quota exhausted"
        assert response.quota_exhausted is True
        assert response.rate_limited is False
        adapter._client.post.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_rate_limited_retryable(self):
        """Rate limit returns retryable error."""
        config = TavilyConfig(api_key="test-api-key", max_retries=1, retry_backoff_ms=1)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(status_code=429, text="Rate limit exceeded")
        )

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert "Rate limit" in response.error
        assert response.rate_limited is True

    @pytest.mark.asyncio
    async def test_timeout_behavior_normalized(self):
        """Timeout returns typed SearchResponse with error, not exception."""
        config = TavilyConfig(api_key="test-api-key", max_retries=1, retry_backoff_ms=1)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(side_effect=httpx.TimeoutException("Request timed out"))

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "Request timeout"
        assert len(response.results) == 0

    @pytest.mark.asyncio
    async def test_network_error_behavior(self):
        """Network error returns typed SearchResponse with error."""
        config = TavilyConfig(api_key="test-api-key", max_retries=1, retry_backoff_ms=1)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(side_effect=httpx.NetworkError("Connection failed"))

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "Network error"

    @pytest.mark.asyncio
    async def test_malformed_json_response(self):
        """Malformed JSON returns typed error."""
        config = TavilyConfig(api_key="test-api-key", max_retries=0)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                json=lambda: (_ for _ in ()).throw(ValueError("Invalid JSON")),
            )
        )

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "tavily"
        assert response.error == "Malformed JSON response from provider"

    @pytest.mark.asyncio
    async def test_api_key_not_in_error_messages(self):
        """API key is never exposed in error messages."""
        config = TavilyConfig(api_key="secret-api-key-12345", max_retries=0)
        adapter = TavilyAdapter(config=config)

        adapter._client = MagicMock()
        adapter._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=401,
                text="Invalid API key: secret-api-key-12345",
            )
        )

        request = SearchRequest(query="test", max_results=10)
        response = await adapter.search(request)

        assert "secret-api-key-12345" not in response.error
        assert "secret-api-key-12345" not in str(response)

    @pytest.mark.asyncio
    async def test_close_closes_client(self):
        """close() closes the underlying HTTP client."""
        config = TavilyConfig(api_key="test-key")
        adapter = TavilyAdapter(config=config)

        mock_client = MagicMock()
        mock_client.aclose = AsyncMock()
        adapter._client = mock_client

        await adapter.close()

        mock_client.aclose.assert_called_once()
        assert adapter._client is None

    @pytest.mark.asyncio
    async def test_client_disables_redirects_and_handles_null_results(self):
        """LOW-01: API-key POST clients disable redirects and handle null results safely."""
        from app.services.external_search.interface import SerperConfig
        from app.services.external_search.serper_adapter import SerperAdapter

        tavily = TavilyAdapter(config=TavilyConfig(api_key="test-key", max_retries=0))
        serper = SerperAdapter(config=SerperConfig(api_key="test-key", max_retries=0))
        t_client = await tavily._get_client()
        s_client = await serper._get_client()
        try:
            assert t_client.follow_redirects is False
            assert s_client.follow_redirects is False
        finally:
            await tavily.close()
            await serper.close()

        # Null `results` array returns empty list cleanly without TypeError
        parsed, total = tavily._parse_response({"results": None}, "pumps")
        assert parsed == []
        assert total == 0
