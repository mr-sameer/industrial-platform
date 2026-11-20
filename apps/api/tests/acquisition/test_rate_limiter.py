"""
Tests for DomainRateLimiter — P0-2 Domain Rate Limiting
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import redis.asyncio as redis
from app.acquisition.rate_limit import (
    DomainRateLimiter,
    DomainRateLimiterConfig,
    RateLimitResult,
    create_domain_rate_limiter,
)


class TestDomainRateLimiter:
    """Tests for Redis-backed token bucket rate limiter."""

    @pytest.fixture
    def mock_redis(self):
        return AsyncMock(spec=redis.Redis)

    @pytest.fixture
    def limiter(self, mock_redis):
        return DomainRateLimiter(
            redis_client=mock_redis,
            default_rate=0.1,  # 1 request per 10 seconds
            default_burst=1,
            key_prefix="test:ratelimit:domain:",
        )

    @pytest.mark.asyncio
    async def test_first_request_allowed(self, limiter, mock_redis):
        """First request to a domain should be allowed (full burst)."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 1.0, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.acquire("example.com")

        assert result.allowed is True
        assert result.tokens_remaining == 1.0
        assert result.retry_after == 0.0

    @pytest.mark.asyncio
    async def test_burst_exhausted_blocks(self, limiter, mock_redis):
        """Request exceeding burst should be blocked with retry_after."""
        mock_redis.evalsha = AsyncMock(return_value=[0, 0.0, 10.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.acquire("example.com", tokens=2)  # Request 2 tokens, burst=1

        assert result.allowed is False
        assert result.tokens_remaining == 0.0
        assert result.retry_after == 10.0

    @pytest.mark.asyncio
    async def test_custom_rate_and_burst(self, limiter, mock_redis):
        """Custom rate and burst parameters should be used."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 5.0, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.acquire("example.com", rate=1.0, burst=5, tokens=1)

        assert result.allowed is True
        assert result.tokens_remaining == 5.0

    @pytest.mark.asyncio
    async def test_redis_error_graceful_degradation_allows(self, limiter, mock_redis):
        """Redis error should allow request (graceful degradation)."""
        import redis as redis_lib
        mock_redis.evalsha = AsyncMock(side_effect=redis_lib.RedisError("Connection refused"))
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.acquire("example.com")

        assert result.allowed is True
        assert result.tokens_remaining == 0
        assert result.retry_after == 0

    @pytest.mark.asyncio
    async def test_peek_returns_tokens(self, limiter, mock_redis):
        """peek should return current token count without consuming."""
        mock_redis.evalsha = AsyncMock(return_value=[0.5, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        tokens = await limiter.peek("example.com")

        assert tokens == 0.5

    @pytest.mark.asyncio
    async def test_peek_redis_error_returns_burst(self, limiter, mock_redis):
        """peek on Redis error should return full burst."""
        import redis as redis_lib
        mock_redis.evalsha = AsyncMock(side_effect=redis_lib.RedisError("Connection refused"))
        mock_redis.script_load = AsyncMock(return_value="sha123")

        tokens = await limiter.peek("example.com")

        assert tokens == 1  # default_burst

    @pytest.mark.asyncio
    async def test_wait_if_needed_allows_immediately(self, limiter, mock_redis):
        """wait_if_needed should return immediately if tokens available."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 1.0, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.wait_if_needed("example.com", max_wait=1.0)

        assert result.allowed is True

    @pytest.mark.asyncio
    async def test_wait_if_needed_timeout(self, limiter, mock_redis):
        """wait_if_needed should timeout if max_wait exceeded."""
        # Always return blocked
        mock_redis.evalsha = AsyncMock(return_value=[0, 0.0, 100.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.wait_if_needed("example.com", max_wait=0.01)

        assert result.allowed is False
        # retry_after may be slightly negative due to execution time, just check it's not positive large
        assert result.retry_after <= 0.01

    @pytest.mark.asyncio
    async def test_reset_domain(self, limiter, mock_redis):
        """reset_domain should delete the rate limit key."""
        mock_redis.delete = AsyncMock(return_value=1)

        await limiter.reset_domain("example.com")

        mock_redis.delete.assert_called_once_with("test:ratelimit:domain:example.com")

    @pytest.mark.asyncio
    async def test_case_insensitive_domain(self, limiter, mock_redis):
        """Domain should be lowercased for rate limiting."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 1.0, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        await limiter.acquire("EXAMPLE.COM")
        await limiter.acquire("Example.Com")

        # Both should use the same lowercased key
        calls = mock_redis.evalsha.call_args_list
        assert len(calls) == 2
        # The key argument should be the same for both
        assert "example.com" in str(calls[0])
        assert "example.com" in str(calls[1])

    @pytest.mark.asyncio
    async def test_rate_limit_result_structure(self, limiter, mock_redis):
        """RateLimitResult should have correct structure."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 0.5, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        result = await limiter.acquire("example.com")

        assert isinstance(result, RateLimitResult)
        assert hasattr(result, 'allowed')
        assert hasattr(result, 'tokens_remaining')
        assert hasattr(result, 'retry_after')
        assert isinstance(result.allowed, bool)
        assert isinstance(result.tokens_remaining, float)
        assert isinstance(result.retry_after, float)


class TestDomainRateLimiterConfig:
    """Tests for DomainRateLimiterConfig."""

    def test_default_config(self):
        config = DomainRateLimiterConfig()
        assert config.default_rate == 0.1
        assert config.default_burst == 1
        assert config.respect_crawl_delay is True
        assert config.max_crawl_delay == 60.0

    def test_custom_config(self):
        config = DomainRateLimiterConfig(
            default_rate=1.0,
            default_burst=10,
            respect_crawl_delay=False,
            max_crawl_delay=30.0,
        )
        assert config.default_rate == 1.0
        assert config.default_burst == 10
        assert config.respect_crawl_delay is False
        assert config.max_crawl_delay == 30.0

    def test_rate_from_crawl_delay_none(self):
        config = DomainRateLimiterConfig()
        rate = config.rate_from_crawl_delay(None)
        assert rate == config.default_rate

    def test_rate_from_crawl_delay_zero(self):
        config = DomainRateLimiterConfig()
        rate = config.rate_from_crawl_delay(0)
        assert rate == config.default_rate

    def test_rate_from_crawl_delay_positive(self):
        config = DomainRateLimiterConfig()
        rate = config.rate_from_crawl_delay(2.0)  # 2 second delay
        assert rate == 0.5  # 1/2 = 0.5 req/s

    def test_rate_from_crawl_delay_capped(self):
        config = DomainRateLimiterConfig(max_crawl_delay=10.0)
        rate = config.rate_from_crawl_delay(100.0)  # Should be capped at 10s
        assert rate == 0.1  # 1/10 = 0.1 req/s

    def test_rate_from_crawl_delay_respect_disabled(self):
        config = DomainRateLimiterConfig(respect_crawl_delay=False)
        rate = config.rate_from_crawl_delay(2.0)
        assert rate == config.default_rate


class TestDomainRateLimiterIntegration:
    """Integration-style tests with mocked Redis."""

    @pytest.fixture
    def mock_redis(self):
        return AsyncMock(spec=redis.Redis)

    @pytest.mark.asyncio
    async def test_factory_function(self, mock_redis):
        """create_domain_rate_limiter should return configured limiter."""
        config = DomainRateLimiterConfig(default_rate=0.5, default_burst=5)
        limiter = await create_domain_rate_limiter(mock_redis, config)

        assert isinstance(limiter, DomainRateLimiter)
        assert limiter._default_rate == 0.5
        assert limiter._default_burst == 5

    @pytest.mark.asyncio
    async def test_factory_without_config(self, mock_redis):
        """create_domain_rate_limiter should work without explicit config."""
        limiter = await create_domain_rate_limiter(mock_redis)

        assert isinstance(limiter, DomainRateLimiter)
        assert limiter._default_rate == 0.1
        assert limiter._default_burst == 1

    @pytest.mark.asyncio
    async def test_concurrent_requests_atomic(self, mock_redis):
        """Multiple concurrent acquire calls should be atomic via Lua."""
        # Simulate token bucket state changes
        call_count = 0
        async def mock_evalsha(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return [1, 2 - call_count, 0.0]  # First two allowed
            return [0, 0.0, 5.0]  # Third blocked

        mock_redis.evalsha = AsyncMock(side_effect=mock_evalsha)
        mock_redis.script_load = AsyncMock(return_value="sha123")

        limiter = DomainRateLimiter(mock_redis, default_rate=1.0, default_burst=2)

        result1 = await limiter.acquire("example.com")
        result2 = await limiter.acquire("example.com")
        result3 = await limiter.acquire("example.com")

        assert result1.allowed is True
        assert result2.allowed is True
        assert result3.allowed is False


class TestDomainRateLimiterLuaScripts:
    """Tests for Lua script behavior."""

    @pytest.fixture
    def mock_redis(self):
        return AsyncMock(spec=redis.Redis)

    @pytest.mark.asyncio
    async def test_scripts_loaded_once(self, mock_redis):
        """Lua scripts should be loaded only once."""
        mock_redis.evalsha = AsyncMock(return_value=[1, 1.0, 0.0])
        mock_redis.script_load = AsyncMock(return_value="sha123")

        limiter = DomainRateLimiter(mock_redis)

        await limiter.acquire("example.com")
        await limiter.acquire("example.com")
        await limiter.acquire("example.com")

        # script_load should be called only twice (once for each script)
        assert mock_redis.script_load.call_count == 2

    @pytest.mark.asyncio
    async def test_new_bucket_initialized_with_burst(self, mock_redis):
        """New domain bucket should start with full burst capacity."""
        # First call returns nil tokens (new bucket), second call uses initialized bucket
        call_count = 0
        async def mock_evalsha(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return [1, 1.0, 0.0]  # New bucket initialized with burst=1
            return [1, 0.0, 0.0]  # Subsequent call

        mock_redis.evalsha = AsyncMock(side_effect=mock_evalsha)
        mock_redis.script_load = AsyncMock(return_value="sha123")

        limiter = DomainRateLimiter(mock_redis, default_rate=0.1, default_burst=1)

        result1 = await limiter.acquire("newdomain.com")
        result2 = await limiter.acquire("newdomain.com")

        assert result1.allowed is True
        assert result1.tokens_remaining == 1.0  # Full burst initially


if __name__ == "__main__":
    pytest.main([__file__, "-v"])