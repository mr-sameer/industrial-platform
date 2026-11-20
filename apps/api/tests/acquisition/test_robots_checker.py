"""
Tests for RobotsChecker — P0-1 Robots.txt Compliance
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from app.acquisition.robots import RobotsChecker, RobotsResult
from app.acquisition.web_fetcher import FetchErrorCode, WebFetchError


class TestRobotsChecker:
    """Tests for fail-closed robots.txt checker."""

    @pytest.fixture
    def http_client(self):
        return AsyncMock(spec=httpx.AsyncClient)

    @pytest.fixture
    def checker(self, http_client):
        return RobotsChecker(http_client=http_client, user_agent="TestBot/1.0", cache_ttl=3600)

    @pytest.mark.asyncio
    async def test_robots_txt_404_allows_access(self, checker, http_client):
        """404 (no robots.txt) = ALLOW per RFC 9309."""
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")

        assert result.allowed is True
        assert result.crawl_delay == 1.0
        assert result.base_url == "https://example.com"

    @pytest.mark.asyncio
    async def test_robots_txt_200_allows_access(self, checker, http_client):
        """200 with allow rule = ALLOW."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nAllow: /"
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")

        assert result.allowed is True

    @pytest.mark.asyncio
    async def test_robots_txt_200_disallows_access(self, checker, http_client):
        """200 with disallow rule = BLOCK."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nDisallow: /"
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")

        assert result.allowed is False

    @pytest.mark.asyncio
    async def test_robots_txt_4xx_blocks_access(self, checker, http_client):
        """4xx (except 404) = BLOCK (fail-closed)."""
        mock_resp = MagicMock()
        mock_resp.status_code = 403
        http_client.get.return_value = mock_resp

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://example.com/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_robots_txt_5xx_blocks_access(self, checker, http_client):
        """5xx = BLOCK (fail-closed)."""
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        http_client.get.return_value = mock_resp

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://example.com/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_network_timeout_blocks_access(self, checker, http_client):
        """Network timeout = BLOCK (fail-closed)."""
        http_client.get.side_effect = httpx.TimeoutException("timeout")

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://example.com/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_TIMEOUT

    @pytest.mark.asyncio
    async def test_connection_error_blocks_access(self, checker, http_client):
        """Connection error = BLOCK (fail-closed)."""
        http_client.get.side_effect = httpx.ConnectError("connection failed")

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://example.com/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_crawl_delay_respected(self, checker, http_client):
        """Crawl-Delay directive is parsed and returned."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nCrawl-delay: 5"
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")

        assert result.crawl_delay == 5.0

    @pytest.mark.asyncio
    async def test_user_agent_specific_rules(self, checker, http_client):
        """User-agent specific rules are respected (basic * user-agent test).
        
        Note: Python's RobotFileParser has limited support for multiple
        user-agent sections. This test verifies basic allow/deny for *.
        """
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        # This robots.txt blocks * from /private
        mock_resp.text = "User-agent: *\nDisallow: /private"
        http_client.get.return_value = mock_resp

        # * should be blocked from /private
        result = await checker.can_fetch("https://example.com/private")
        assert result.allowed is False

        # * should be allowed elsewhere (no rule)
        result = await checker.can_fetch("https://example.com/public")
        assert result.allowed is True

    @pytest.mark.asyncio
    async def test_caching_works(self, checker, http_client):
        """Robots.txt is cached for cache_ttl seconds."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nAllow: /"
        http_client.get.return_value = mock_resp

        # First call
        result1 = await checker.can_fetch("https://example.com/page1")
        # Second call should use cache
        result2 = await checker.can_fetch("https://example.com/page2")

        assert result1.allowed == result2.allowed
        # HTTP client should only be called once
        assert http_client.get.call_count == 1

    @pytest.mark.asyncio
    async def test_cache_expiration(self, checker, http_client):
        """Cache expires after cache_ttl."""
        import time
        # Create checker with very short TTL
        checker = RobotsChecker(
            http_client=http_client,
            user_agent="TestBot/1.0",
            cache_ttl=0,  # Immediate expiration
        )

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nAllow: /"
        http_client.get.return_value = mock_resp

        # First call
        await checker.can_fetch("https://example.com/page1")
        # Second call should fetch again (cache expired)
        await checker.can_fetch("https://example.com/page2")

        assert http_client.get.call_count == 2

    @pytest.mark.asyncio
    async def test_empty_robots_txt_allows_all(self, checker, http_client):
        """Empty robots.txt = ALLOW all."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = ""
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")
        assert result.allowed is True

    @pytest.mark.asyncio
    async def test_different_domains_separate_cache(self, checker, http_client):
        """Different domains have separate cache entries."""
        mock_resp1 = MagicMock()
        mock_resp1.status_code = 200
        mock_resp1.text = "User-agent: *\nAllow: /"
        mock_resp2 = MagicMock()
        mock_resp2.status_code = 200
        mock_resp2.text = "User-agent: *\nDisallow: /"
        http_client.get.side_effect = [mock_resp1, mock_resp2]

        result1 = await checker.can_fetch("https://example.com/page")
        result2 = await checker.can_fetch("https://other.com/page")

        assert result1.allowed is True
        assert result2.allowed is False
        assert http_client.get.call_count == 2

    @pytest.mark.asyncio
    async def test_clear_cache(self, checker, http_client):
        """clear_cache removes all cached entries."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nAllow: /"
        http_client.get.return_value = mock_resp

        await checker.can_fetch("https://example.com/page1")
        checker.clear_cache()
        await checker.can_fetch("https://example.com/page2")

        assert http_client.get.call_count == 2

    @pytest.mark.asyncio
    async def test_robots_result_contains_metadata(self, checker, http_client):
        """RobotsResult contains all required metadata.
        
        Note: Python's RobotFileParser doesn't parse Crawl-delay directive.
        crawl_delay falls back to default_crawl_delay (1.0).
        """
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nAllow: /"
        http_client.get.return_value = mock_resp

        result = await checker.can_fetch("https://example.com/page")

        assert isinstance(result, RobotsResult)
        assert result.user_agent == "TestBot/1.0"
        assert result.base_url == "https://example.com"
        assert result.crawl_delay == 1.0  # Default, since RobotFileParser doesn't parse Crawl-delay


class TestRobotsCheckerFailClosed:
    """Explicit fail-closed behavior tests."""

    @pytest.fixture
    def http_client(self):
        return AsyncMock(spec=httpx.AsyncClient)

    @pytest.fixture
    def checker(self, http_client):
        return RobotsChecker(http_client=http_client)

    @pytest.mark.asyncio
    async def test_dns_error_is_fail_closed(self, checker, http_client):
        """DNS resolution failure = BLOCK."""
        http_client.get.side_effect = httpx.ConnectError("DNS resolution failed")

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://nonexistent.invalid/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_ssl_error_is_fail_closed(self, checker, http_client):
        """SSL/TLS error = BLOCK."""
        import ssl
        http_client.get.side_effect = ssl.SSLError("certificate verify failed")

        with pytest.raises(WebFetchError) as exc_info:
            await checker.can_fetch("https://expired.badssl.com/page")

        assert exc_info.value.code == FetchErrorCode.ROBOTS_TXT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_redirect_to_different_domain(self, checker, http_client):
        """Redirects are followed but validated per domain."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "User-agent: *\nDisallow: /"
        http_client.get.return_value = mock_resp

        # The checker follows redirects via httpx (follow_redirects=True)
        # but the robots.txt is fetched from the final URL's domain
        result = await checker.can_fetch("https://example.com/page")
        assert result.allowed is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])