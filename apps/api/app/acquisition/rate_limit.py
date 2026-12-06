"""
Domain Rate Limiter — Phase 2.1

Redis-backed token bucket per domain for polite crawling.
Implements atomic, concurrency-safe rate limiting using Lua scripts.
"""

import time
from dataclasses import dataclass
from typing import Optional

import redis.asyncio as redis

from app.core.logging import get_logger
from app.db.redis_client import prefix_redis_key

logger = get_logger(__name__)

# Lua script for atomic token bucket consume
# Returns (allowed: int, tokens_remaining: float, retry_after: float)
TOKEN_BUCKET_CONSUME_SCRIPT = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local tokens_requested = tonumber(ARGV[3])
local now = tonumber(ARGV[4])

local bucket = redis.call('HMGET', key, 'tokens', 'last_refill')
local tokens = tonumber(bucket[1])
local last_refill = tonumber(bucket[2])

if tokens == nil then
    -- New bucket, initialize with full burst
    tokens = burst
    last_refill = now
end

-- Calculate token refill since last request
local elapsed = now - last_refill
local refill = elapsed * rate
tokens = math.min(burst, tokens + refill)

local allowed = 0
local retry_after = 0

if tokens >= tokens_requested then
    tokens = tokens - tokens_requested
    allowed = 1
else
    -- Calculate time until enough tokens available
    retry_after = (tokens_requested - tokens) / rate
end

-- Update bucket
redis.call('HMSET', key, 'tokens', tokens, 'last_refill', now)
redis.call('EXPIRE', key, math.ceil(burst / rate) + 60)

return {allowed, tokens, retry_after}
"""

# Lua script for getting current bucket state without consuming
TOKEN_BUCKET_PEEK_SCRIPT = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local now = tonumber(ARGV[3])

local bucket = redis.call('HMGET', key, 'tokens', 'last_refill')
local tokens = tonumber(bucket[1])
local last_refill = tonumber(bucket[2])

if tokens == nil then
    return {burst, 0}
end

local elapsed = now - last_refill
local refill = elapsed * rate
tokens = math.min(burst, tokens + refill)

return {tokens, 0}
"""


@dataclass(frozen=True)
class RateLimitResult:
    """Result of a rate limit check/consume operation."""
    allowed: bool
    tokens_remaining: float
    retry_after: float  # seconds until next token available (0 if allowed)


class DomainRateLimiter:
    """
    Token bucket rate limiter per domain, backed by Redis.
    
    Features:
    - Atomic operations via Lua scripts (concurrency-safe)
    - Configurable rate (requests/second) and burst capacity
    - Automatic cleanup via TTL
    - Graceful degradation when Redis unavailable
    """

    def __init__(
        self,
        redis_client: redis.Redis,
        default_rate: float = 0.1,      # 1 request per 10 seconds
        default_burst: int = 1,         # Allow 1 request burst
        key_prefix: str = "ratelimit:domain:",
    ):
        self._redis = redis_client
        self._default_rate = default_rate
        self._default_burst = default_burst
        self._key_prefix = key_prefix
        self._consume_sha: Optional[str] = None
        self._peek_sha: Optional[str] = None

    async def _load_scripts(self) -> None:
        """Load Lua scripts into Redis."""
        if self._consume_sha is None:
            self._consume_sha = await self._redis.script_load(TOKEN_BUCKET_CONSUME_SCRIPT)
        if self._peek_sha is None:
            self._peek_sha = await self._redis.script_load(TOKEN_BUCKET_PEEK_SCRIPT)

    def _make_key(self, domain: str) -> str:
        """Create Redis key for domain, respecting REDIS_KEY_PREFIX."""
        return prefix_redis_key(f"{self._key_prefix}{domain.lower()}")

    async def acquire(
        self,
        domain: str,
        tokens: int = 1,
        rate: Optional[float] = None,
        burst: Optional[int] = None,
    ) -> RateLimitResult:
        """
        Attempt to acquire tokens for a domain.
        
        Args:
            domain: Domain to rate limit (e.g., "example.com")
            tokens: Number of tokens to consume (default 1)
            rate: Custom rate in requests/second (default: default_rate)
            burst: Custom burst capacity (default: default_burst)
            
        Returns:
            RateLimitResult with allowed status and retry info
        """
        rate = rate if rate is not None else self._default_rate
        burst = burst if burst is not None else self._default_burst
        key = self._make_key(domain)
        now = time.time()

        try:
            await self._load_scripts()
            result = await self._redis.evalsha(
                self._consume_sha,
                1,  # number of keys
                key,
                str(rate),
                str(burst),
                str(tokens),
                str(now),
            )
            allowed = bool(int(result[0]))
            tokens_remaining = float(result[1])
            retry_after = float(result[2])
            
            logger.debug(
                "rate_limit_acquire",
                domain=domain,
                allowed=allowed,
                tokens_remaining=tokens_remaining,
                retry_after=retry_after,
            )
            
            return RateLimitResult(
                allowed=allowed,
                tokens_remaining=tokens_remaining,
                retry_after=retry_after,
            )
        except redis.RedisError as e:
            # Graceful degradation: allow on Redis failure but log warning
            logger.warning(
                "rate_limit_redis_error",
                domain=domain,
                error=str(e),
                action="allowing_request",
            )
            return RateLimitResult(
                allowed=True,
                tokens_remaining=0,
                retry_after=0,
            )

    async def peek(self, domain: str, rate: Optional[float] = None, burst: Optional[int] = None) -> float:
        """
        Check current token count without consuming.
        
        Returns:
            Current available tokens (float)
        """
        rate = rate if rate is not None else self._default_rate
        burst = burst if burst is not None else self._default_burst
        key = self._make_key(domain)
        now = time.time()

        try:
            await self._load_scripts()
            result = await self._redis.evalsha(
                self._peek_sha,
                1,
                key,
                str(rate),
                str(burst),
                str(now),
            )
            return float(result[0])
        except redis.RedisError as e:
            logger.warning("rate_limit_peek_error", domain=domain, error=str(e))
            return float(burst)  # Assume full burst on error

    async def wait_if_needed(
        self,
        domain: str,
        tokens: int = 1,
        rate: Optional[float] = None,
        burst: Optional[int] = None,
        max_wait: float = 300.0,
    ) -> RateLimitResult:
        """
        Wait until tokens are available, up to max_wait seconds.
        
        Returns:
            RateLimitResult when allowed or max_wait exceeded
        """
        import asyncio
        
        deadline = time.time() + max_wait
        
        while True:
            result = await self.acquire(domain, tokens, rate, burst)
            if result.allowed:
                return result
            
            wait_time = min(result.retry_after, deadline - time.time())
            if wait_time <= 0:
                return RateLimitResult(
                    allowed=False,
                    tokens_remaining=0,
                    retry_after=deadline - time.time(),
                )
            
            await asyncio.sleep(wait_time)

    async def reset_domain(self, domain: str) -> None:
        """Reset rate limit for a specific domain."""
        key = self._make_key(domain)
        try:
            await self._redis.delete(key)
            logger.debug("rate_limit_reset", domain=domain)
        except redis.RedisError as e:
            logger.warning("rate_limit_reset_error", domain=domain, error=str(e))

    async def close(self) -> None:
        """Close Redis connection (if we own it)."""
        # Don't close if we don't own the client
        pass


class DomainRateLimiterConfig:
    """Configuration for domain rate limiting."""
    
    def __init__(
        self,
        default_rate: float = 0.1,      # requests per second
        default_burst: int = 1,         # max burst
        respect_crawl_delay: bool = True,
        max_crawl_delay: float = 60.0,  # cap crawl-delay at 60s
    ):
        self.default_rate = default_rate
        self.default_burst = default_burst
        self.respect_crawl_delay = respect_crawl_delay
        self.max_crawl_delay = max_crawl_delay

    def rate_from_crawl_delay(self, crawl_delay: Optional[float]) -> float:
        """Convert crawl-delay (seconds) to rate (requests/second)."""
        if not self.respect_crawl_delay or crawl_delay is None:
            return self.default_rate
        delay = min(crawl_delay, self.max_crawl_delay)
        if delay <= 0:
            return self.default_rate
        return 1.0 / delay


async def create_domain_rate_limiter(
    redis_client: redis.Redis,
    config: Optional[DomainRateLimiterConfig] = None,
) -> DomainRateLimiter:
    """Factory function to create a DomainRateLimiter."""
    config = config or DomainRateLimiterConfig()
    return DomainRateLimiter(
        redis_client=redis_client,
        default_rate=config.default_rate,
        default_burst=config.default_burst,
    )


__all__ = [
    "DomainRateLimiter",
    "DomainRateLimiterConfig",
    "RateLimitResult",
    "create_domain_rate_limiter",
]