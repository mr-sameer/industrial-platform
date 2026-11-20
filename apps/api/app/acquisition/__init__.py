"""Website acquisition package for ForgeX."""

from app.acquisition.web_fetcher import (
    FetchErrorCode,
    WebFetchError,
    FetchResult,
    WebFetcherConfig,
    WebFetcher,
    DNSResolver,
    fetch_url,
)
from app.acquisition.robots import RobotsChecker, RobotsResult, create_robots_checker
from app.acquisition.rate_limit import (
    DomainRateLimiter,
    DomainRateLimiterConfig,
    RateLimitResult,
    create_domain_rate_limiter,
)

__all__ = [
    "FetchErrorCode",
    "WebFetchError",
    "FetchResult",
    "WebFetcherConfig",
    "WebFetcher",
    "DNSResolver",
    "fetch_url",
    "RobotsChecker",
    "RobotsResult",
    "create_robots_checker",
    "DomainRateLimiter",
    "DomainRateLimiterConfig",
    "RateLimitResult",
    "create_domain_rate_limiter",
]