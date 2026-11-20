"""
Robots.txt Compliance Checker — Phase 2.1

Implements fail-closed robots.txt policy as per architecture corrections:
- Deny on network error, timeout, or retrieval failure
- Deny on 4xx/5xx response (except 404)
- Allow on 404 (no robots.txt = standard behavior)
- Cache with 1hr TTL
- Respect Crawl-Delay directives
- Parse and enforce User-agent rules
"""

import ssl
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.acquisition.web_fetcher import WebFetchError, FetchErrorCode
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class RobotsResult:
    """Result of a robots.txt check."""
    allowed: bool
    crawl_delay: float
    user_agent: str
    base_url: str


class RobotsChecker:
    """
    Fail-closed robots.txt checker.
    
    Policy (per architecture corrections):
    - No robots.txt (404) = ALLOW (standard RFC 9309 behavior)
    - robots.txt returns 4xx/5xx = BLOCK (cannot verify permissions)
    - Network timeout/error = BLOCK (fail-closed)
    - Parse error = BLOCK (cannot interpret rules)
    - Explicit allow = ALLOW
    - Explicit disallow = BLOCK
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        user_agent: str = "ForgeXBot/1.0 (+https://discover.forgex.ai/bot)",
        cache_ttl: int = 3600,  # 1 hour
        default_crawl_delay: float = 1.0,
        request_timeout: float = 5.0,
    ):
        self._http_client = http_client
        self._user_agent = user_agent
        self._cache_ttl = cache_ttl
        self._default_crawl_delay = default_crawl_delay
        self._request_timeout = request_timeout
        self._cache: dict[str, tuple[RobotFileParser, float]] = {}

    async def can_fetch(self, url: str, user_agent: Optional[str] = None) -> RobotsResult:
        """
        Check if URL can be fetched per robots.txt.
        
        Returns RobotsResult with allowed status and crawl delay.
        Raises WebFetchError on failure (fail-closed).
        """
        ua = user_agent or self._user_agent
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"

        # Check cache first
        if base in self._cache:
            parser, cached_at = self._cache[base]
            if time.time() - cached_at < self._cache_ttl:
                allowed = parser.can_fetch(ua, url)
                crawl_delay = parser.crawl_delay(ua) or self._default_crawl_delay
                return RobotsResult(
                    allowed=allowed,
                    crawl_delay=crawl_delay,
                    user_agent=ua,
                    base_url=base,
                )

        # Fetch robots.txt with strict timeout
        robots_url = f"{base}/robots.txt"
        try:
            resp = await self._http_client.get(
                robots_url,
                timeout=httpx.Timeout(self._request_timeout),
                follow_redirects=True,
            )
        except httpx.TimeoutException:
            logger.warning("robots_txt_timeout", url=robots_url, base_url=base)
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_TIMEOUT,
                f"robots.txt fetch timeout after {self._request_timeout}s",
                url,
            )
        except httpx.ConnectError as e:
            logger.warning("robots_txt_connection_error", url=robots_url, base_url=base, error=str(e))
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_UNREACHABLE,
                f"robots.txt connection error: {e}",
                url,
            )
        except httpx.HTTPError as e:
            logger.warning("robots_txt_http_error", url=robots_url, base_url=base, error=str(e))
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_UNREACHABLE,
                f"robots.txt HTTP error: {e}",
                url,
            )
        except ssl.SSLError as e:
            logger.warning("robots_txt_ssl_error", url=robots_url, base_url=base, error=str(e))
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_UNREACHABLE,
                f"robots.txt SSL error: {e}",
                url,
            )

        # Handle response status
        if resp.status_code == 404:
            # No robots.txt = ALLOW (standard behavior)
            parser = RobotFileParser()
            parser.parse("")
            self._cache[base] = (parser, time.time())
            return RobotsResult(
                allowed=True,
                crawl_delay=self._default_crawl_delay,
                user_agent=ua,
                base_url=base,
            )

        if resp.status_code >= 400:
            # 4xx/5xx = BLOCK (conservative)
            logger.warning(
                "robots_txt_error_status",
                url=robots_url,
                base_url=base,
                status_code=resp.status_code,
            )
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_UNREACHABLE,
                f"robots.txt returned {resp.status_code}",
                url,
            )

        # Parse robots.txt
        try:
            parser = RobotFileParser()
            parser.parse(resp.text.splitlines())
            self._cache[base] = (parser, time.time())
        except Exception as e:
            logger.error("robots_txt_parse_error", url=robots_url, base_url=base, error=str(e))
            raise WebFetchError(
                FetchErrorCode.ROBOTS_TXT_UNREACHABLE,
                f"robots.txt parse error: {e}",
                url,
            )

        allowed = parser.can_fetch(ua, url)
        crawl_delay = parser.crawl_delay(ua) or self._default_crawl_delay

        logger.debug(
            "robots_txt_checked",
            url=url,
            base_url=base,
            allowed=allowed,
            crawl_delay=crawl_delay,
        )

        return RobotsResult(
            allowed=allowed,
            crawl_delay=crawl_delay,
            user_agent=ua,
            base_url=base,
        )

    def clear_cache(self) -> None:
        """Clear the robots.txt cache."""
        self._cache.clear()

    def get_cached_parser(self, base_url: str) -> Optional[RobotFileParser]:
        """Get cached parser if valid."""
        if base_url in self._cache:
            parser, cached_at = self._cache[base_url]
            if time.time() - cached_at < self._cache_ttl:
                return parser
        return None


async def create_robots_checker(
    http_client: httpx.AsyncClient,
    user_agent: str = "ForgeXBot/1.0 (+https://discover.forgex.ai/bot)",
    cache_ttl: int = 3600,
    default_crawl_delay: float = 1.0,
    request_timeout: float = 5.0,
) -> RobotsChecker:
    """Factory function to create a RobotsChecker instance."""
    return RobotsChecker(
        http_client=http_client,
        user_agent=user_agent,
        cache_ttl=cache_ttl,
        default_crawl_delay=default_crawl_delay,
        request_timeout=request_timeout,
    )


__all__ = ["RobotsChecker", "RobotsResult", "create_robots_checker"]