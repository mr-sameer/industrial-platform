"""
Tests for Nemotron client with mocked HTTP responses.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.services.nemotron_client import (
    NemotronClient,
    NemotronConfig,
    NemotronRequest,
    NemotronAuthError,
    NemotronRateLimitError,
    NemotronTimeoutError,
    NemotronProviderError,
    NemotronResponseParseError,
)


class TestNemotronClient:
    """Tests for Nemotron API client."""

    @pytest.fixture
    def config(self):
        return NemotronConfig(
            api_key="test-key",
            base_url="https://api.test.com/v1",
            model="test-model",
            timeout_seconds=30.0,
        )

    @pytest.fixture
    def client(self, config):
        return NemotronClient(config=config)

    @pytest.mark.asyncio
    async def test_extract_success(self, client):
        """Successful extraction returns parsed response."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "choices": [{
                    "message": {
                        "content": '{"intent": {"type": "find_manufacturer", "confidence": "explicit"}, "product_or_category": {"value": "pumps", "confidence": "explicit"}, "country": {"value": "India", "confidence": "explicit"}, "city": null, "certifications": {"value": ["ISO"], "confidence": "explicit"}, "quantity": {"value": "100", "confidence": "explicit"}, "budget": null, "timeline": null, "technical_criteria": [], "ambiguities": [], "unrecognized": [], "overall_confidence": 0.9}'
                    }
                }]
            }
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="I need 100 ISO pumps in India")
            response = await client.extract(request)

            assert response.intent["type"] == "find_manufacturer"
            assert response.product_or_category["value"] == "pumps"
            assert response.country["value"] == "India"
            assert response.certifications["value"] == ["ISO"]
            assert response.quantity["value"] == "100"
            assert response.overall_confidence == 0.9

    @pytest.mark.asyncio
    async def test_extract_auth_error(self, client):
        """401 response raises NemotronAuthError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 401
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronAuthError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_rate_limit_error(self, client):
        """429 response raises NemotronRateLimitError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 429
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronRateLimitError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_provider_error(self, client):
        """5xx response raises NemotronProviderError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 500
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronProviderError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_timeout(self, client):
        """Timeout raises NemotronTimeoutError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http
            mock_http.post.side_effect = httpx.TimeoutException("Timeout")

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronTimeoutError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_request_error(self, client):
        """Network error raises NemotronError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http
            mock_http.post.side_effect = httpx.RequestError("Connection failed")

            request = NemotronRequest(text="test")
            with pytest.raises(Exception) as exc_info:
                await client.extract(request)
            assert "Nemotron request failed" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_extract_invalid_json_response(self, client):
        """Invalid JSON in response raises NemotronResponseParseError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "choices": [{
                    "message": {"content": "not valid json"}
                }]
            }
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronResponseParseError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_malformed_response_structure(self, client):
        """Malformed response structure raises NemotronResponseParseError."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"unexpected": "structure"}
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            with pytest.raises(NemotronResponseParseError):
                await client.extract(request)

    @pytest.mark.asyncio
    async def test_extract_missing_fields_handled(self, client):
        """Missing fields in Nemotron response are set to None."""
        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get_client:
            mock_http = AsyncMock()
            mock_get_client.return_value = mock_http

            mock_response = MagicMock()
            mock_response.status_code = 200
            # Missing several required fields
            mock_response.json.return_value = {
                "choices": [{
                    "message": {
                        "content": '{"intent": {"type": "find_manufacturer", "confidence": "explicit"}}'
                    }
                }]
            }
            mock_http.post.return_value = mock_response

            request = NemotronRequest(text="test")
            response = await client.extract(request)

            assert response.intent["type"] == "find_manufacturer"
            assert response.country is None
            assert response.city is None
            assert response.technical_criteria == []
            assert response.ambiguities == []
            assert response.unrecognized == []

    def test_client_init_requires_config_or_enabled(self):
        """Client requires config or enabled settings."""
        with patch("app.services.nemotron_client.get_settings") as mock_settings:
            mock_settings.return_value.enable_nemotron_extraction = False
            with pytest.raises(ValueError, match="Nemotron extraction is disabled"):
                NemotronClient()

    def test_client_init_requires_api_key(self):
        """Client requires API key when enabled."""
        with patch("app.services.nemotron_client.get_settings") as mock_settings:
            mock_settings.return_value.enable_nemotron_extraction = True
            mock_settings.return_value.nemotron_api_key = None
            with pytest.raises(ValueError, match="NEMOTRON_API_KEY not configured"):
                NemotronClient()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])