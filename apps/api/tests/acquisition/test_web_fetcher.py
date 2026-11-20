"""
Unit and security tests for the web fetcher module.
"""

import asyncio
import ipaddress
import socket
import pytest
import httpx
from unittest.mock import AsyncMock, MagicMock, patch

from app.acquisition.web_fetcher import (
    FetchErrorCode,
    WebFetchError,
    FetchResult,
    WebFetcherConfig,
    WebFetcher,
    DNSResolver,
    WebFetcherConfig,
)


class AsyncIteratorMock:
    """Mock async iterator for testing aiter_bytes."""
    def __init__(self, data: bytes = b""):
        self._data = data
        self._consumed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._consumed:
            self._consumed = True
            return self._data
        raise StopAsyncIteration


def make_async_iterator_mock(data: bytes = b"") -> "AsyncIteratorMock":
    """Create a mock async iterator for testing aiter_bytes."""
    class _AsyncIteratorMock:
        def __init__(self, data: bytes):
            self._data = data
            self._consumed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._consumed:
                self._consumed = True
                return self._data
            raise StopAsyncIteration

    return _AsyncIteratorMock()


def make_async_iterator_factory(data: bytes = b""):
    """Factory that returns a new async iterator instance when called."""
    def factory(*args, **kwargs):
        class _AsyncIteratorMock:
            def __init__(self, data: bytes):
                self._data = data
                self._consumed = False

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._consumed:
                    self._consumed = True
                    return self._data
                raise StopAsyncIteration

        return _AsyncIteratorMock(data)
    return factory


def make_aiter_bytes_mock(data: bytes = b"") -> MagicMock:
    """Create a mock for aiter_bytes that returns a proper async iterator."""
    mock = MagicMock()
    # side_effect returns the async iterator directly (not a coroutine)
    mock.side_effect = lambda *args, **kwargs: AsyncIteratorMock(data)
    return mock


def make_aiter_bytes_factory(data: bytes = b"") -> MagicMock:
    """Factory that creates a mock for aiter_bytes returning fresh iterators."""
    def factory(*args, **kwargs):
        mock = MagicMock()
        mock.side_effect = lambda *args, **kwargs: AsyncIteratorMock(data)
        return mock
    return MagicMock(side_effect=factory)


class TestWebFetcherConfig:
    """Tests for WebFetcherConfig."""

    def test_default_config(self):
        config = WebFetcherConfig()
        assert config.connect_timeout == 10.0
        assert config.read_timeout == 30.0
        assert config.max_response_size == 10 * 1024 * 1024
        assert config.max_redirects == 5
        assert "http" in config.allowed_schemes
        assert "https" in config.allowed_schemes
        assert "text/html" in config.allowed_content_types

    def test_custom_config(self):
        config = WebFetcherConfig(
            connect_timeout=5.0,
            read_timeout=15.0,
            max_redirects=3,
            user_agent="CustomBot/1.0",
        )
        assert config.connect_timeout == 5.0
        assert config.read_timeout == 15.0
        assert config.max_redirects == 3
        assert config.user_agent == "CustomBot/1.0"

    def test_blocked_ip_ranges_parsed(self):
        config = WebFetcherConfig()
        assert len(config.blocked_ip_ranges) > 0
        # Check that private ranges are blocked
        from ipaddress import ip_address
        private_ips = [
            ipaddress.ip_address("10.0.0.1"),
            ipaddress.ip_address("172.16.0.1"),
            ipaddress.ip_address("192.168.1.1"),
            ipaddress.ip_address("127.0.0.1"),
        ]
        for ip in private_ips:
            assert any(ip in blocked for blocked in config.blocked_ip_ranges)


class TestDNSResolver:
    """Tests for DNSResolver."""

    @pytest.fixture
    def resolver(self):
        return DNSResolver(cache_ttl=300, timeout=5.0)

    @pytest.mark.asyncio
    async def test_resolve_localhost(self, resolver):
        # This will actually resolve - mock if needed
        with patch("socket.getaddrinfo") as mock_getaddrinfo:
            mock_getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            ]
            ips = await resolver.resolve("localhost")
            assert len(ips) > 0
            assert any(str(ip) == "127.0.0.1" for ip in ips)

    @pytest.mark.asyncio
    async def test_cache_works(self, resolver):
        with patch("socket.getaddrinfo") as mock_getaddrinfo:
            mock_getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
            ]
            # First call
            ips1 = await resolver.resolve("example.com")
            # Second call should use cache
            ips2 = await resolver.resolve("example.com")
            assert ips1 == ips2
            # getaddrinfo should only be called once
            assert mock_getaddrinfo.call_count == 1

    @pytest.mark.asyncio
    async def test_dns_timeout(self, resolver):
        with patch("asyncio.get_event_loop") as mock_loop:
            mock_loop.return_value.run_in_executor.side_effect = asyncio.TimeoutError()
            with pytest.raises(WebFetchError) as exc_info:
                await resolver.resolve("example.com")
            assert exc_info.value.code == FetchErrorCode.DNS_RESOLUTION_FAILED


class TestWebFetcher:
    """Tests for WebFetcher."""

    @pytest.fixture
    def config(self):
        return WebFetcherConfig(
            connect_timeout=5.0,
            read_timeout=10.0,
            max_response_size=1024 * 1024,  # 1 MB for tests
            max_redirects=3,
        )

    @pytest.fixture
    def fetcher(self, config):
        return WebFetcher(config)

    @pytest.mark.asyncio
    async def test_validate_url_valid(self, fetcher):
        parsed = fetcher._validate_url("https://example.com")
        assert parsed.scheme == "https"
        assert parsed.hostname == "example.com"

    @pytest.mark.asyncio
    async def test_validate_url_invalid_scheme(self, fetcher):
        with pytest.raises(WebFetchError) as exc_info:
            fetcher._validate_url("ftp://example.com")
        assert exc_info.value.code == FetchErrorCode.INVALID_SCHEME

    @pytest.mark.asyncio
    async def test_validate_url_no_hostname(self, fetcher):
        with pytest.raises(WebFetchError) as exc_info:
            fetcher._validate_url("https://")
        assert exc_info.value.code == FetchErrorCode.INVALID_URL

    @pytest.mark.asyncio
    async def test_validate_url_invalid_port(self, fetcher):
        with pytest.raises(WebFetchError) as exc_info:
            fetcher._validate_url("https://example.com:99999")
        assert exc_info.value.code == FetchErrorCode.INVALID_URL

    @pytest.mark.asyncio
    async def test_is_blocked_ip(self, fetcher):
        from ipaddress import ip_address
        # Private IPs should be blocked
        assert fetcher._is_blocked_ip(ip_address("10.0.0.1")) is True
        assert fetcher._is_blocked_ip(ip_address("172.16.0.1")) is True
        assert fetcher._is_blocked_ip(ip_address("192.168.1.1")) is True
        assert fetcher._is_blocked_ip(ip_address("127.0.0.1")) is True
        assert fetcher._is_blocked_ip(ip_address("169.254.0.1")) is True
        # Public IPs should not be blocked
        assert fetcher._is_blocked_ip(ip_address("8.8.8.8")) is False
        assert fetcher._is_blocked_ip(ip_address("1.1.1.1")) is False

    @pytest.mark.asyncio
    async def test_resolve_and_validate_blocks_private(self, fetcher):
        from ipaddress import ip_address
        # Mock DNS resolver to return private IP
        fetcher._dns_resolver.resolve = AsyncMock(return_value=[ip_address("10.0.0.1")])
        with pytest.raises(WebFetchError) as exc_info:
            await fetcher._resolve_and_validate("private.example.com")
        assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED

    @pytest.mark.asyncio
    async def test_validate_redirect_loop(self, fetcher):
        redirect_chain = ["https://example.com", "https://example.org"]
        with pytest.raises(WebFetchError) as exc_info:
            await fetcher._validate_redirect("https://example.com", redirect_chain)
        assert exc_info.value.code == FetchErrorCode.REDIRECT_LOOP

    @pytest.mark.asyncio
    async def test_validate_redirect_invalid_scheme(self, fetcher):
        with pytest.raises(WebFetchError) as exc_info:
            await fetcher._validate_redirect("ftp://example.com", [])
        assert exc_info.value.code == FetchErrorCode.REDIRECT_TO_BLOCKED_HOST

    @pytest.mark.asyncio
    async def test_validate_redirect_to_private_ip(self, fetcher):
        with patch.object(fetcher, "_resolve_and_validate", new_callable=AsyncMock) as mock_resolve:
            from app.acquisition.web_fetcher import WebFetchError, FetchErrorCode
            mock_resolve.side_effect = WebFetchError(
                FetchErrorCode.PRIVATE_IP_BLOCKED,
                "Access to private IP range blocked: 10.0.0.1",
                "https://internal.example.com",
            )
            with pytest.raises(WebFetchError) as exc_info:
                await fetcher._validate_redirect("https://internal.example.com", [])
            assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED


class TestWebFetcherSecurity:
    """Security-focused tests for WebFetcher."""

    @pytest.fixture
    def fetcher(self):
        return WebFetcher(WebFetcherConfig(
            connect_timeout=5.0,
            read_timeout=5.0,
            max_response_size=1024 * 1024,
        ))

    @pytest.mark.asyncio
    async def test_ssrf_localhost_blocked(self, fetcher):
        """Test that localhost URLs are blocked."""
        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            from ipaddress import ip_address
            mock_resolver.resolve = AsyncMock(return_value=[ip_address("127.0.0.1")])
            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("http://localhost:8080/admin")
            assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED

    @pytest.mark.asyncio
    async def test_ssrf_private_network_blocked(self, fetcher):
        """Test that private network IPs are blocked."""
        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            from ipaddress import ip_address
            mock_resolver.resolve = AsyncMock(return_value=[ip_address("10.0.0.50")])
            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("http://internal.corp/api")
            assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED

    @pytest.mark.asyncio
    async def test_ssrf_cloud_metadata_blocked(self, fetcher):
        """Test that cloud metadata endpoints are blocked."""
        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            from ipaddress import ip_address
            # 169.254.169.254 is AWS/GCP/Azure metadata endpoint
            mock_resolver.resolve = AsyncMock(return_value=[ip_address("169.254.169.254")])
            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("http://169.254.169.254/latest/meta-data/")
            assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED

    @pytest.mark.asyncio
    async def test_redirect_to_private_ip_blocked(self, fetcher):
        """Test that redirects to private IPs are blocked."""
        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            from ipaddress import ip_address
            # First resolves to public, redirect goes to private
            mock_resolver.resolve = AsyncMock(side_effect=[
                [ip_address("93.184.216.34")],  # example.com
                [ip_address("192.168.1.100")],   # internal redirect
            ])
            with patch.object(fetcher, "_get_client") as mock_get_client:
                mock_client = AsyncMock()
                mock_get_client.return_value = mock_client

                # First response: redirect
                redirect_response = MagicMock()
                redirect_response.status_code = 302
                redirect_response.headers = {"location": "http://192.168.1.100/admin"}
                redirect_response.aiter_bytes = AsyncMock(return_value=iter([]))

                # Second response would be to private IP
                mock_client.get.side_effect = [
                    redirect_response,
                ]

                with pytest.raises(WebFetchError) as exc_info:
                    await fetcher.fetch("https://example.com")
                assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED

    @pytest.mark.asyncio
    async def test_response_size_limit(self, fetcher):
        """Test that oversized responses are rejected."""
        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client

            # Mock a response that exceeds size limit
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.headers = {"content-type": "text/html"}
            
            # Create an async iterator that yields oversized content
            async def oversized_chunks():
                yield b"x" * (1024 * 1024 + 1)
            
            # Create an async iterator class
            class OversizedAsyncIterator:
                def __init__(self):
                    self._gen = oversized_chunks()
                
                def __aiter__(self):
                    return self
                
                async def __anext__(self):
                    try:
                        return await self._gen.__anext__()
                    except StopAsyncIteration:
                        raise StopAsyncIteration
            
            mock_response.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: OversizedAsyncIterator())
            mock_response.aread = AsyncMock()

            mock_client.get.return_value = mock_response

            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("https://example.com")
            assert exc_info.value.code == FetchErrorCode.RESPONSE_TOO_LARGE

    @pytest.mark.asyncio
    async def test_invalid_content_type_rejected(self, fetcher):
        """Test that disallowed content types are rejected."""
        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.headers = {"content-type": "application/octet-stream"}
            mock_response.aiter_bytes = AsyncMock(return_value=iter([b"binary"]))

            mock_client.get.return_value = mock_response

            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("https://example.com/binary")
            assert exc_info.value.code == FetchErrorCode.INVALID_CONTENT_TYPE

    @pytest.mark.asyncio
    async def test_ssl_verification_failure(self, fetcher):
        """Test SSL certificate verification failure handling."""
        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client
            # httpx wraps SSL errors in ConnectError/TransportError
            import ssl
            mock_client.get.side_effect = ssl.SSLError("certificate verify failed")

            with pytest.raises(WebFetchError) as exc_info:
                await fetcher.fetch("https://expired.badssl.com")
            assert exc_info.value.code == FetchErrorCode.TLS_ERROR

    @pytest.mark.asyncio
    async def test_dns_rebinding_protection(self, fetcher):
        """Test that DNS rebinding is prevented by re-validating IPs on redirect."""
        redirect_chain = ["https://example.com"]

        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            from ipaddress import ip_address
            # First resolves to public IP
            # Redirect resolves to private IP
            mock_resolver.resolve = AsyncMock(side_effect=[
                [ip_address("93.184.216.34")],  # example.com
                [ip_address("10.0.0.1")],       # redirect target
            ])

            with patch.object(fetcher, "_get_client") as mock_get_client:
                mock_client = AsyncMock()
                mock_get_client.return_value = mock_client

                # First response: redirect
                redirect_response = MagicMock()
                redirect_response.status_code = 302
                redirect_response.headers = {"location": "http://internal.redirect"}
                redirect_response.aiter_bytes = AsyncMock(return_value=iter([]))

                mock_client.get.return_value = redirect_response

                with pytest.raises(WebFetchError) as exc_info:
                    await fetcher.fetch("https://example.com")
                assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED


class TestFetchResult:
    """Tests for FetchResult dataclass."""

    def test_fetch_result_creation(self):
        result = FetchResult(
            url="https://example.com",
            final_url="https://example.com",
            status_code=200,
            headers={"content-type": "text/html"},
            content=b"<html>Test</html>",
            content_type="text/html",
            encoding="utf-8",
            redirect_chain=["https://example.com"],
            elapsed_ms=150,
            content_hash="abc123",
        )
        assert result.url == "https://example.com"
        assert result.status_code == 200
        assert len(result.content) > 0
        assert result.content_hash == "abc123"


class TestWebFetcherIntegration:
    """Integration-style tests with mocked HTTP responses."""

    @pytest.fixture
    def fetcher(self):
        return WebFetcher(WebFetcherConfig(
            connect_timeout=5.0,
            read_timeout=10.0,
        ))

    @pytest.mark.asyncio
    async def test_fetch_success(self, fetcher):
        """Test successful fetch with mocked HTTP response."""
        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.headers = {"content-type": "text/html; charset=utf-8"}
            
            mock_response.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: AsyncIteratorMock(b"<html><title>Test</title></html>"))
            mock_response.aread = AsyncMock()

            mock_client.get.return_value = mock_response

            result = await fetcher.fetch("https://example.com")

            assert result.status_code == 200
            assert result.final_url == "https://example.com"
            assert b"<title>Test</title>" in result.content

    @pytest.mark.asyncio
    async def test_fetch_with_redirect(self, fetcher):
        """Test fetching with a single redirect."""
        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client

            # First response: redirect
            redirect_response = MagicMock()
            redirect_response.status_code = 301
            redirect_response.headers = {"location": "https://example.org"}
            redirect_response.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: AsyncIteratorMock())
            redirect_response.aread = AsyncMock()

            # Final response: success
            final_response = MagicMock()
            final_response.status_code = 200
            final_response.headers = {"content-type": "text/html"}
            final_response.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: AsyncIteratorMock(b"<html>Final</html>"))
            final_response.aread = AsyncMock()

            mock_client.get.side_effect = [redirect_response, final_response]

            result = await fetcher.fetch("https://example.com")

            assert result.status_code == 200
            assert result.final_url == "https://example.org"
            assert len(result.redirect_chain) == 2
            assert result.redirect_chain[0] == "https://example.com"
            assert result.redirect_chain[1] == "https://example.org"

    @pytest.mark.asyncio
    async def test_max_redirects_exceeded(self, fetcher):
        """Test that too many redirects raises an error."""
        fetcher.config.max_redirects = 2

        with patch.object(fetcher, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_get_client.return_value = mock_client

            # Create redirect responses that chain to different URLs
            def make_redirect_response(location: str) -> MagicMock:
                resp = MagicMock()
                resp.status_code = 302
                resp.headers = {"location": location}
                resp.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: AsyncIteratorMock())
                resp.aread = AsyncMock()
                return resp

            redirect_responses = [
                make_redirect_response("https://example.com/1"),
                make_redirect_response("https://example.com/2"),
                make_redirect_response("https://example.com/3"),
            ]

            mock_client = AsyncMock()
            mock_client.get.side_effect = redirect_responses

            with patch.object(fetcher, "_get_client", return_value=mock_client):
                with pytest.raises(WebFetchError) as exc_info:
                    await fetcher.fetch("https://example.com", max_redirects=2)

                assert exc_info.value.code == FetchErrorCode.TOO_MANY_REDIRECTS

    @pytest.mark.asyncio
    async def test_dns_rebinding_protection_on_redirect(self, fetcher):
        """Test that DNS rebinding is prevented by re-resolving on redirect."""
        from ipaddress import ip_address

        with patch.object(fetcher, "_dns_resolver") as mock_resolver:
            # First resolves to public IP
            # Redirect resolves to private IP
            mock_resolver.resolve = AsyncMock(side_effect=[
                [ip_address("93.184.216.34")],  # example.com - public
                [ip_address("10.0.0.1")],        # redirect target - private
            ])

            with patch.object(fetcher, "_get_client") as mock_get_client:
                mock_client = AsyncMock()
                mock_get_client.return_value = mock_client

                # First response: redirect to internal IP
                redirect_response = MagicMock()
                redirect_response.status_code = 302
                redirect_response.headers = {"location": "http://internal.example.com"}
                redirect_response.aiter_bytes = MagicMock(side_effect=lambda *a, **kw: AsyncIteratorMock())
                redirect_response.aread = AsyncMock()

                mock_client.get.return_value = redirect_response

                with pytest.raises(WebFetchError) as exc_info:
                    await fetcher.fetch("https://example.com")

                assert exc_info.value.code == FetchErrorCode.PRIVATE_IP_BLOCKED


# Helper to run tests
if __name__ == "__main__":
    pytest.main([__file__, "-v"])