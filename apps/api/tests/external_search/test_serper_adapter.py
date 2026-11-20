"""
Serper Adapter Tests — Unit tests with mocked HTTP responses.

Tests the SerperAdapter implementation without requiring a live API key.
Validates: initialization, missing-key behavior, error handling,
response parsing, result structure, and source metadata.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Skip parent conftest database fixtures
pytestmark = pytest.mark.skip_parent_conftest

from app.services.external_search.interface import SearchRequest, SearchErrorCode
from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig


class TestSerperAdapterInitialization:
    """Test adapter initialization and configuration."""

    def test_init_with_explicit_config(self):
        """Adapter initializes with explicit SerperConfig."""
        config = SerperConfig(api_key="test-key-123")
        adapter = SerperAdapter(config=config)

        assert adapter.config is not None
        assert adapter.config.api_key == "test-key-123"
        assert adapter.provider_name == "serper"

    def test_init_without_config_and_no_settings_key(self):
        """Adapter initializes with None config when no key in settings."""
        with patch("app.services.external_search.serper_adapter.get_settings") as mock_settings:
            mock_settings.return_value.serper_api_key = None
            mock_settings.return_value.enable_external_search = False

            adapter = SerperAdapter(config=None)

            assert adapter.config is None
            assert adapter.provider_name == "serper"

    def test_init_with_settings_key(self):
        """Adapter reads key from settings when config not provided."""
        with patch("app.services.external_search.serper_adapter.get_settings") as mock_settings:
            mock_settings.return_value.serper_api_key = "settings-key-456"
            mock_settings.return_value.enable_external_search = True

            adapter = SerperAdapter()

            assert adapter.config is not None
            assert adapter.config.api_key == "settings-key-456"

    def test_serper_config_validation(self):
        """SerperConfig rejects empty api_key."""
        with pytest.raises(ValueError, match="api_key must not be empty"):
            SerperConfig(api_key="")

        with pytest.raises(ValueError, match="api_key must not be empty"):
            SerperConfig(api_key="   ")

    def test_serper_config_defaults(self):
        """SerperConfig uses correct defaults."""
        config = SerperConfig(api_key="test-key")

        assert config.base_url == "https://google.serper.dev"
        assert config.timeout_seconds == 10.0
        assert config.connect_timeout_seconds == 5.0
        assert config.max_retries == 2
        assert config.retry_backoff_ms == 500
        assert config.max_results_per_request == 100
        assert config.provider_name == "serper"


class TestSerperAdapterMissingKeyBehavior:
    """Test adapter behavior when API key is not configured."""

    @pytest.mark.asyncio
    async def test_search_returns_typed_error_when_unconfigured(self):
        """search() returns typed configuration error without HTTP request."""
        adapter = SerperAdapter(config=None)

        request = SearchRequest(query="test query", max_results=10)
        response = await adapter.search(request)

        assert response.provider == "serper"
        assert response.error == "SERPER_API_KEY not configured"
        assert response.results == ()
        assert response.total_results == 0
        assert response.search_time_ms == 0

    @pytest.mark.asyncio
    async def test_search_does_not_create_client_when_unconfigured(self):
        """search() does not create HTTP client when unconfigured."""
        adapter = SerperAdapter(config=None)

        assert adapter._client is None

        request = SearchRequest(query="test query", max_results=10)
        await adapter.search(request)

        # Client should still be None since no HTTP request was made
        assert adapter._client is None


class TestSerperAdapterRequestPayload:
    """Test request payload building."""

    def test_build_request_payload_basic(self):
        """Basic payload includes query and num."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        request = SearchRequest(query="industrial pumps", max_results=10)
        payload = adapter._build_request_payload(request)

        assert payload["q"] == "industrial pumps"
        assert payload["num"] == 10

    def test_build_request_payload_respects_max_results_limit(self):
        """Payload num respects adapter's max_results_per_request."""
        config = SerperConfig(api_key="test-key", max_results_per_request=5)
        adapter = SerperAdapter(config=config)

        request = SearchRequest(query="test", max_results=100)
        payload = adapter._build_request_payload(request)

        assert payload["num"] == 5

    def test_build_request_payload_optional_fields(self):
        """Optional fields included when provided."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        request = SearchRequest(
            query="test",
            max_results=10,
            location="India",
            gl="in",
            hl="en",
            safe_search=False,
        )
        payload = adapter._build_request_payload(request)

        assert payload["location"] == "India"
        assert payload["gl"] == "in"
        assert payload["hl"] == "en"
        assert payload["safe"] == "off"

    def test_build_request_payload_omits_none_optional_fields(self):
        """None optional fields are omitted from payload."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        request = SearchRequest(query="test", max_results=10)
        payload = adapter._build_request_payload(request)

        assert "location" not in payload
        assert "gl" not in payload
        assert "hl" not in payload
        assert "safe" not in payload


class TestSerperAdapterResponseParsing:
    """Test response parsing and normalization."""

    def setup_method(self):
        self.config = SerperConfig(api_key="test-key")
        self.adapter = SerperAdapter(config=self.config)

    def test_parse_response_basic(self):
        """Parse standard Serper response with organic results."""
        response_data = {
            "organic": [
                {
                    "title": "Industrial Pump Manufacturer",
                    "link": "https://example.com/pumps",
                    "snippet": "Leading manufacturer of industrial pumps",
                    "position": 1,
                },
                {
                    "title": "Pump Supplier Directory",
                    "link": "https://supplier.com/pumps",
                    "snippet": "Find pump suppliers worldwide",
                    "position": 2,
                },
            ],
            "searchInformation": {"totalResults": 1500000},
        }

        results, total = self.adapter._parse_response(response_data, "industrial pumps")

        assert len(results) == 2
        assert total == 1500000

        r1 = results[0]
        assert r1.title == "Industrial Pump Manufacturer"
        assert r1.url == "https://example.com/pumps"
        assert r1.snippet == "Leading manufacturer of industrial pumps"
        assert r1.position == 1
        assert r1.provider == "serper"
        assert r1.domain == "example.com"
        assert r1.retrieved_at is not None

        r2 = results[1]
        assert r2.title == "Pump Supplier Directory"
        assert r2.domain == "supplier.com"

    def test_parse_response_missing_organic(self):
        """Handle response with no organic results."""
        response_data = {"searchInformation": {"totalResults": 0}}

        results, total = self.adapter._parse_response(response_data, "test")

        assert results == []
        assert total == 0

    def test_parse_response_malformed_items(self):
        """Skip malformed items gracefully."""
        response_data = {
            "organic": [
                {"title": "Valid Result", "link": "https://valid.com", "snippet": "OK", "position": 1},
                {"title": "", "link": "https://no-title.com", "snippet": "No title", "position": 2},
                {"title": "No URL", "snippet": "No URL", "position": 3},
                {"link": "https://no-title-2.com", "snippet": "No title 2", "position": 4},
                {"completely": "different structure"},
            ],
            "searchInformation": {"totalResults": 5},
        }

        results, total = self.adapter._parse_response(response_data, "test")

        # Only the first valid item should be parsed
        assert len(results) == 1
        assert results[0].title == "Valid Result"

    def test_parse_response_missing_search_information(self):
        """Handle missing searchInformation gracefully."""
        response_data = {"organic": [{"title": "Test", "link": "https://test.com", "snippet": "Test"}]}

        results, total = self.adapter._parse_response(response_data, "test")

        assert len(results) == 1
        # Falls back to len(results) when totalResults missing
        assert total == 1

    def test_parse_response_domain_extraction(self):
        """Domain correctly extracted from URL."""
        response_data = {
            "organic": [
                {"title": "Test", "link": "https://www.example.com/path?query=1", "snippet": "Test"},
                {"title": "Test2", "link": "http://subdomain.example.org/page", "snippet": "Test2"},
            ],
            "searchInformation": {"totalResults": 2},
        }

        results, _ = self.adapter._parse_response(response_data, "test")

        assert results[0].domain == "www.example.com"
        assert results[1].domain == "subdomain.example.org"

    def test_parse_response_domain_extraction_failure(self):
        """Domain extraction failure doesn't crash parsing."""
        response_data = {
            "organic": [{"title": "Test", "link": "not-a-valid-url", "snippet": "Test"}],
            "searchInformation": {"totalResults": 1},
        }

        results, _ = self.adapter._parse_response(response_data, "test")

        assert len(results) == 1
        # urlparse returns empty string for netloc on invalid URLs, not None
        assert results[0].domain == ""


class TestSerperAdapterErrorClassification:
    """Test HTTP error classification."""

    def setup_method(self):
        self.config = SerperConfig(api_key="test-key")
        self.adapter = SerperAdapter(config=self.config)

    def test_classify_auth_failure(self):
        """401/403 classified as authentication failure."""
        error = self.adapter._classify_error(401, "Unauthorized")
        assert error.code == SearchErrorCode.AUTHENTICATION_FAILED
        assert error.retryable is False

        error = self.adapter._classify_error(403, "Forbidden")
        assert error.code == SearchErrorCode.AUTHENTICATION_FAILED
        assert error.retryable is False

    def test_classify_rate_limited(self):
        """429 classified as rate limited (retryable)."""
        error = self.adapter._classify_error(429, "Too Many Requests")
        assert error.code == SearchErrorCode.RATE_LIMITED
        assert error.retryable is True

    def test_classify_quota_exhausted(self):
        """402 classified as quota exhausted."""
        error = self.adapter._classify_error(402, "Payment Required")
        assert error.code == SearchErrorCode.QUOTA_EXHAUSTED
        assert error.retryable is False

    def test_classify_provider_error_5xx(self):
        """5xx classified as provider error (retryable)."""
        for code in [500, 502, 503, 504]:
            error = self.adapter._classify_error(code, "Server Error")
            assert error.code == SearchErrorCode.PROVIDER_ERROR
            assert error.retryable is True

    def test_classify_other_errors(self):
        """Other errors classified as provider error (non-retryable)."""
        error = self.adapter._classify_error(400, "Bad Request")
        assert error.code == SearchErrorCode.PROVIDER_ERROR
        assert error.retryable is False

        error = self.adapter._classify_error(404, "Not Found")
        assert error.code == SearchErrorCode.PROVIDER_ERROR
        assert error.retryable is False


class TestSerperAdapterSearchFlow:
    """Test search flow with mocked HTTP client."""

    @pytest.fixture
    def mock_adapter(self):
        config = SerperConfig(
            api_key="test-key",
            max_retries=0,  # No retries for simpler tests
        )
        adapter = SerperAdapter(config=config)
        return adapter

    @pytest.mark.asyncio
    async def test_search_success(self, mock_adapter):
        """Successful search returns parsed results."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "organic": [
                {"title": "Test Result", "link": "https://test.com", "snippet": "Test snippet", "position": 1}
            ],
            "searchInformation": {"totalResults": 1},
        }

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test query", max_results=10)
        response = await mock_adapter.search(request)

        assert response.error is None
        assert len(response.results) == 1
        assert response.results[0].title == "Test Result"
        assert response.total_results == 1
        assert response.provider == "serper"
        # search_time_ms may be 0 in mocked tests, just verify it's an int >= 0
        assert isinstance(response.search_time_ms, int)
        assert response.search_time_ms >= 0

    @pytest.mark.asyncio
    async def test_search_malformed_json(self, mock_adapter):
        """Malformed JSON response returns error."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.side_effect = ValueError("Invalid JSON")

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test", max_results=10)
        response = await mock_adapter.search(request)

        assert response.error == "Malformed JSON response from provider"
        assert response.results == ()

    @pytest.mark.asyncio
    async def test_search_auth_failure_no_retry(self, mock_adapter):
        """Auth failure returns immediately without retry."""
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.text = "Unauthorized"

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test", max_results=10)
        response = await mock_adapter.search(request)

        assert response.error == "Invalid or missing API key"
        assert response.rate_limited is False
        assert response.quota_exhausted is False
        # Should only be called once (no retry)
        assert mock_client.post.call_count == 1

    @pytest.mark.asyncio
    async def test_search_rate_limited_no_retry(self, mock_adapter):
        """Rate limited returns immediately without retry."""
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.text = "Rate Limited"

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test", max_results=10)
        response = await mock_adapter.search(request)

        assert response.error == "Rate limit exceeded"
        assert response.rate_limited is True
        assert mock_client.post.call_count == 1

    @pytest.mark.asyncio
    async def test_search_timeout_triggers_retry(self, mock_adapter):
        """Timeout triggers retry logic."""
        import httpx
        mock_adapter.config.max_retries = 2

        mock_client = AsyncMock()
        # First two calls timeout, third succeeds
        mock_client.post.side_effect = [
            httpx.TimeoutException("Timeout"),
            httpx.TimeoutException("Timeout"),
            MagicMock(
                status_code=200,
                json=MagicMock(return_value={"organic": [], "searchInformation": {"totalResults": 0}}),
            ),
        ]
        mock_adapter._client = mock_client

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            request = SearchRequest(query="test", max_results=10)
            response = await mock_adapter.search(request)

        assert mock_client.post.call_count == 3
        assert mock_sleep.call_count == 2

    @pytest.mark.asyncio
    async def test_search_network_error_triggers_retry(self, mock_adapter):
        """Network error triggers retry logic."""
        import httpx
        mock_adapter.config.max_retries = 1

        mock_client = AsyncMock()
        mock_client.post.side_effect = [
            httpx.NetworkError("Connection failed"),
            MagicMock(
                status_code=200,
                json=MagicMock(return_value={"organic": [], "searchInformation": {"totalResults": 0}}),
            ),
        ]
        mock_adapter._client = mock_client

        with patch("asyncio.sleep", new_callable=AsyncMock):
            request = SearchRequest(query="test", max_results=10)
            response = await mock_adapter.search(request)

        assert mock_client.post.call_count == 2

    @pytest.mark.asyncio
    async def test_search_max_retries_exhausted(self, mock_adapter):
        """Max retries exhausted returns error."""
        import httpx
        mock_adapter.config.max_retries = 2

        mock_client = AsyncMock()
        mock_client.post.side_effect = httpx.TimeoutException("Persistent timeout")
        mock_adapter._client = mock_client

        with patch("asyncio.sleep", new_callable=AsyncMock):
            request = SearchRequest(query="test", max_results=10)
            response = await mock_adapter.search(request)

        # When timeout occurs on all attempts, adapter returns "Request timeout"
        # "Max retries exceeded" is a fallback that shouldn't normally be reached
        assert response.error == "Request timeout"
        assert mock_client.post.call_count == 3  # Initial + 2 retries

    @pytest.mark.asyncio
    async def test_search_provider_error_retry(self, mock_adapter):
        """5xx provider error triggers retry."""
        mock_adapter.config.max_retries = 1

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        mock_client = AsyncMock()
        mock_client.post.side_effect = [
            mock_response,
            MagicMock(
                status_code=200,
                json=MagicMock(return_value={"organic": [], "searchInformation": {"totalResults": 0}}),
            ),
        ]
        mock_adapter._client = mock_client

        with patch("asyncio.sleep", new_callable=AsyncMock):
            request = SearchRequest(query="test", max_results=10)
            response = await mock_adapter.search(request)

        assert mock_client.post.call_count == 2


class TestSerperAdapterResultStructure:
    """Test the structure and completeness of returned results."""

    @pytest.fixture
    def mock_adapter(self):
        config = SerperConfig(api_key="test-key", max_retries=0)
        adapter = SerperAdapter(config=config)
        return adapter

    @pytest.mark.asyncio
    async def test_result_contains_all_required_fields(self, mock_adapter):
        """SearchResult contains all required fields with correct types."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "organic": [
                {
                    "title": "Complete Result",
                    "link": "https://example.com/complete",
                    "snippet": "Full snippet here",
                    "position": 1,
                }
            ],
            "searchInformation": {"totalResults": 1},
        }

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test", max_results=10)
        response = await mock_adapter.search(request)

        result = response.results[0]

        # Required fields
        assert isinstance(result.title, str) and result.title
        assert isinstance(result.url, str) and result.url
        assert isinstance(result.snippet, str)
        assert isinstance(result.position, int) and result.position > 0
        assert isinstance(result.provider, str) and result.provider == "serper"
        assert result.retrieved_at is not None

        # Optional fields
        assert result.domain is not None
        assert result.favicon is None  # Not provided by Serper

    @pytest.mark.asyncio
    async def test_response_contains_metadata(self, mock_adapter):
        """SearchResponse contains all metadata fields."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "organic": [],
            "searchInformation": {"totalResults": 0},
        }

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_adapter._client = mock_client

        request = SearchRequest(query="test", max_results=10)
        response = await mock_adapter.search(request)

        assert response.query == "test"
        assert isinstance(response.results, tuple)
        assert isinstance(response.total_results, int)
        assert isinstance(response.search_time_ms, int)
        assert response.provider == "serper"
        assert response.cached is False
        assert response.error is None
        assert response.rate_limited is False
        assert response.quota_exhausted is False


class TestSerperAdapterIntegration:
    """Integration-style tests for the adapter in Discovery context."""

    @pytest.mark.asyncio
    async def test_adapter_used_in_discovery_service(self):
        """Verify discovery_service can create and use adapter."""
        from app.services.discovery_service import _fetch_external_candidates
        from app.core.config import Settings

        # Mock settings to enable external search with a test key
        test_settings = Settings(
            serper_api_key="test-integration-key",
            enable_external_search=True,
        )

        with patch("app.services.discovery_service.get_settings", return_value=test_settings):
            with patch("app.services.discovery_service.SerperAdapter") as mock_adapter_class:
                mock_adapter = AsyncMock()
                mock_adapter.search.return_value = MagicMock(
                    error=None,
                    results=(
                        MagicMock(
                            title="External Company",
                            url="https://external.com",
                            snippet="External snippet",
                            domain="external.com",
                            retrieved_at=MagicMock(isoformat=lambda: "2024-01-01T00:00:00"),
                        ),
                    ),
                    total_results=1,
                )
                mock_adapter_class.return_value = mock_adapter

                # This should not raise and should call the adapter
                candidates = await _fetch_external_candidates("industrial pumps")

                # Verify adapter was created with correct config
                mock_adapter_class.assert_called_once()
                call_kwargs = mock_adapter_class.call_args.kwargs
                assert call_kwargs["config"].api_key == "test-integration-key"
                assert call_kwargs["config"].max_results_per_request == 10
                assert call_kwargs["config"].max_retries == 0

                # Verify search was called
                mock_adapter.search.assert_called_once()
                search_request = mock_adapter.search.call_args.args[0]
                assert search_request.query == "industrial pumps"
                assert search_request.max_results == 10
                assert search_request.safe_search is True


class TestSerperAdapterClientLifecycle:
    """Test HTTP client creation and cleanup."""

    @pytest.mark.asyncio
    async def test_client_created_on_first_search(self):
        """HTTP client created lazily on first search."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        assert adapter._client is None

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post.return_value = MagicMock(
                status_code=200,
                json=MagicMock(return_value={"organic": [], "searchInformation": {"totalResults": 0}}),
            )
            mock_client_class.return_value = mock_client

            request = SearchRequest(query="test", max_results=10)
            await adapter.search(request)

            # Client should have been created
            mock_client_class.assert_called_once()
            assert adapter._client is mock_client

    @pytest.mark.asyncio
    async def test_client_reused_on_subsequent_searches(self):
        """Same HTTP client reused for subsequent searches."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post.return_value = MagicMock(
                status_code=200,
                json=MagicMock(return_value={"organic": [], "searchInformation": {"totalResults": 0}}),
            )
            mock_client_class.return_value = mock_client

            request = SearchRequest(query="test", max_results=10)
            await adapter.search(request)
            await adapter.search(request)
            await adapter.search(request)

            # Client should only be created once
            assert mock_client_class.call_count == 1

    @pytest.mark.asyncio
    async def test_close_cleans_up_client(self):
        """close() properly closes and nullifies client."""
        config = SerperConfig(api_key="test-key")
        adapter = SerperAdapter(config=config)

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value = mock_client

            request = SearchRequest(query="test", max_results=10)
            await adapter.search(request)

            assert adapter._client is not None

            await adapter.close()

            mock_client.aclose.assert_called_once()
            assert adapter._client is None