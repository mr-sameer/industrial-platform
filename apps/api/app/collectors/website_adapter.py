"""
WebsiteAdapter — Stage 2.3

SourceAdapter implementation for website acquisition. Integrates
WebFetcher, HTMLParser, RobotsChecker, and DomainRateLimiter to
perform secure, compliant website acquisition.

Accepts targeted website URLs and returns CollectedItem objects
with full provenance tracking for the acquisition pipeline.
"""

import hashlib
import json
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx

from app.acquisition.html_parser import HTMLParser, ParsedHTML, parse_html
from app.acquisition.rate_limit import DomainRateLimiter, DomainRateLimiterConfig, create_domain_rate_limiter
from app.acquisition.robots import RobotsChecker, create_robots_checker
from app.acquisition.web_fetcher import WebFetcher, WebFetcherConfig, FetchResult, WebFetchError, FetchErrorCode
from app.collectors.base import (
    CollectedItem,
    NonRetryableCollectorError,
    RetryableCollectorError,
    SourceAdapter,
)
from app.models.raw_observation import FetchMethod, SourceType


class WebsiteAdapterConfigError(NonRetryableCollectorError):
    """Raised when website adapter configuration is invalid."""
    pass


class WebsiteFetchError(RetryableCollectorError):
    """Raised when a website fetch fails in a retryable way."""
    pass


class WebsiteNonRetryableError(NonRetryableCollectorError):
    """Raised when a website fetch fails in a non-retryable way."""
    pass


class RobotsDeniedError(NonRetryableCollectorError):
    """Raised when robots.txt denies access."""
    pass


class RateLimitExceededError(RetryableCollectorError):
    """Raised when domain rate limit is exceeded."""
    pass


def _content_hash_of(raw_content: dict[str, object]) -> str:
    """Compute SHA-256 hash of canonicalized raw content."""
    canonical = json.dumps(raw_content, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _extract_domain(url: str) -> str:
    """Extract domain from URL for rate limiting."""
    parsed = urlparse(url)
    return parsed.netloc.lower()


def _normalize_parsed_html(parsed: ParsedHTML, source_url: str, crawl_depth: int) -> dict[str, object]:
    """
    Convert ParsedHTML to a JSON-serializable dict for RawObservation storage.
    
    Preserves all evidence references and structured data.
    """
    def evidence_to_dict(evidence_list):
        return [
            {
                "element_type": e.element_type.value,
                "selector": e.selector,
                "attribute": e.attribute,
                "raw_value": e.raw_value,
                "line_number": e.line_number,
            }
            for e in evidence_list
        ]

    def extracted_field_to_dict(field):
        if field is None:
            return None
        return {
            "name": field.name,
            "value": field.value,
            "evidence": evidence_to_dict(field.evidence),
            "confidence": field.confidence,
        }

    # Convert schema.org records
    schema_org = []
    for record in parsed.schema_org:
        schema_org.append({
            "id": record.id,
            "types": record.types,
            "properties": record.properties,
            "raw_json": record.raw_json,
            "evidence": evidence_to_dict(record.evidence),
        })

    # Convert microdata records
    microdata = []
    for record in parsed.microdata:
        microdata.append({
            "id": record.id,
            "item_type": record.item_type,
            "properties": record.properties,
            "evidence": evidence_to_dict(record.evidence),
        })

    # Convert RDFa records
    rdfa = []
    for record in parsed.rdfa:
        rdfa.append({
            "id": record.id,
            "types": record.types,
            "properties": record.properties,
            "evidence": evidence_to_dict(record.evidence),
        })

    # Convert tables
    tables = []
    for table in parsed.tables:
        tables.append({
            "id": table.id,
            "caption": table.caption,
            "headers": table.headers,
            "rows": table.rows,
            "source_url": table.source_url,
            "evidence": evidence_to_dict(table.evidence),
        })

    return {
        "url": parsed.url,
        "extracted_at": parsed.extracted_at.isoformat() if parsed.extracted_at else None,
        "content_hash": parsed.content_hash,
        "source_url": source_url,
        "crawl_depth": crawl_depth,
        "metadata": {
            "title": extracted_field_to_dict(parsed.title),
            "meta_description": extracted_field_to_dict(parsed.meta_description),
            "meta_keywords": extracted_field_to_dict(parsed.meta_keywords),
            "canonical_url": extracted_field_to_dict(parsed.canonical_url),
            "og_metadata": {k: extracted_field_to_dict(v) for k, v in parsed.og_metadata.items()},
            "twitter_metadata": {k: extracted_field_to_dict(v) for k, v in parsed.twitter_metadata.items()},
        },
        "structured_data": {
            "schema_org": schema_org,
            "microdata": microdata,
            "rdfa": rdfa,
        },
        "tables": tables,
        "content": {
            "headings": [extracted_field_to_dict(h) for h in parsed.headings],
            "main_text": extracted_field_to_dict(parsed.main_text),
            "paragraphs": [extracted_field_to_dict(p) for p in parsed.paragraphs],
        },
        "links": [extracted_field_to_dict(l) for l in parsed.links],
        "images": [extracted_field_to_dict(i) for i in parsed.images],
        "contact_info": {k: extracted_field_to_dict(v) for k, v in parsed.contact_info.items()},
        "warnings": parsed.warnings,
        "parser_version": parsed.parser_version,
    }


class WebsiteAdapter(SourceAdapter):
    """
    SourceAdapter implementation for website acquisition.
    
    Config keys:
    - urls: list[str] — Target URLs to acquire (required, max 50)
    - max_depth: int — Crawl depth (default 0, not used for recursive crawling in this phase)
    - respect_robots_txt: bool — Whether to check robots.txt (default True)
    - rate_limit: dict — Domain rate limit config (rate, burst)
    - extraction_config: dict — Extraction parameters
    
    Returns CollectedItem objects with full provenance for the acquisition pipeline.
    
    For testing, optional dependencies can be injected:
    - fetcher: WebFetcher instance
    - robots_checker: RobotsChecker instance
    - rate_limiter: DomainRateLimiter instance
    - html_parser: HTMLParser instance
    """
    
    adapter_type = "website"

    def __init__(
        self,
        http_client: httpx.AsyncClient | None = None,
        redis_client=None,
        # Test injection points
        fetcher=None,
        robots_checker=None,
        rate_limiter=None,
        html_parser=None,
    ):
        """
        Initialize the WebsiteAdapter.
        
        Args:
            http_client: Shared httpx.AsyncClient (created if not provided)
            redis_client: Redis client for rate limiting (created if not provided)
            fetcher: Optional WebFetcher for testing
            robots_checker: Optional RobotsChecker for testing
            rate_limiter: Optional DomainRateLimiter for testing
            html_parser: Optional HTMLParser for testing
        """
        self._http_client = http_client
        self._redis_client = redis_client
        self._owns_http_client = http_client is None
        self._owns_redis_client = redis_client is None
        
        # Test injection points
        self._fetcher = fetcher
        self._robots_checker = robots_checker
        self._rate_limiter = rate_limiter
        self._html_parser = html_parser
        self._owns_fetcher = fetcher is None
        self._owns_robots_checker = robots_checker is None
        self._owns_rate_limiter = rate_limiter is None
        self._owns_html_parser = html_parser is None

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                follow_redirects=False,
            )
            self._owns_http_client = True
        return self._http_client

    async def _get_redis_client(self):
        """Get or create Redis client."""
        if self._redis_client is None:
            import redis.asyncio as redis
            from app.core.config import get_settings
            settings = get_settings()
            self._redis_client = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
            )
            self._owns_redis_client = True
        return self._redis_client

    async def close(self) -> None:
        """Close owned resources."""
        if self._owns_http_client and self._http_client:
            await self._http_client.aclose()
            self._http_client = None
        if self._owns_redis_client and self._redis_client:
            await self._redis_client.aclose()
            self._redis_client = None
        if self._owns_fetcher and self._fetcher:
            await self._fetcher.close()
            self._fetcher = None
        if self._owns_robots_checker and self._robots_checker:
            await self._robots_checker._http_client.aclose() if self._robots_checker._http_client else None
            self._robots_checker = None
        if self._owns_rate_limiter and self._rate_limiter:
            await self._rate_limiter.close()
            self._rate_limiter = None
        if self._owns_html_parser and self._html_parser:
            self._html_parser = None

    def validate_config(self, config: dict[str, Any]) -> None:
        """
        Validate website adapter configuration.
        
        Args:
            config: Adapter configuration
            
        Raises:
            WebsiteAdapterConfigError: If config is invalid
        """
        urls = config.get("urls")
        if not urls:
            raise WebsiteAdapterConfigError("urls is required")
        
        if not isinstance(urls, list):
            raise WebsiteAdapterConfigError("urls must be a list")
        
        if len(urls) == 0:
            raise WebsiteAdapterConfigError("urls list cannot be empty")
        
        if len(urls) > 50:
            raise WebsiteAdapterConfigError("Maximum 50 URLs per job")
        
        # Validate each URL
        for url in urls:
            if not isinstance(url, str):
                raise WebsiteAdapterConfigError(f"URL must be string, got {type(url)}")
            try:
                parsed = urlparse(url)
                if parsed.scheme not in ("http", "https"):
                    raise WebsiteAdapterConfigError(f"Invalid scheme in URL: {url}")
                if not parsed.netloc:
                    raise WebsiteAdapterConfigError(f"Invalid URL (no host): {url}")
            except Exception as e:
                raise WebsiteAdapterConfigError(f"Invalid URL '{url}': {e}")

        # Validate max_depth
        max_depth = config.get("max_depth", 0)
        if not isinstance(max_depth, int) or max_depth < 0 or max_depth > 3:
            raise WebsiteAdapterConfigError("max_depth must be integer 0-3")

        # Validate rate_limit config
        rate_limit = config.get("rate_limit")
        if rate_limit is not None:
            if not isinstance(rate_limit, dict):
                raise WebsiteAdapterConfigError("rate_limit must be a dict")
            if "rate" in rate_limit and (not isinstance(rate_limit["rate"], (int, float)) or rate_limit["rate"] <= 0):
                raise WebsiteAdapterConfigError("rate_limit.rate must be positive number")
            if "burst" in rate_limit and (not isinstance(rate_limit["burst"], int) or rate_limit["burst"] <= 0):
                raise WebsiteAdapterConfigError("rate_limit.burst must be positive integer")

    async def collect(self, config: dict[str, Any]) -> list[CollectedItem]:
        """
        Perform website acquisition for the configured URLs.
        
        Args:
            config: Adapter configuration with urls and optional parameters
            
        Returns:
            List of CollectedItem objects with full provenance
            
        Raises:
            RetryableCollectorError: For transient failures
            NonRetryableCollectorError: For permanent failures
        """
        urls = config.get("urls", [])
        max_depth = config.get("max_depth", 0)
        respect_robots = config.get("respect_robots_txt", True)
        rate_limit_config = config.get("rate_limit", {})
        extraction_config = config.get("extraction_config", {})

        # Initialize components (use injected or create new)
        if self._fetcher is None:
            http_client = await self._get_http_client()
            fetcher_config = WebFetcherConfig(
                connect_timeout=10.0,
                read_timeout=30.0,
                max_response_size=10 * 1024 * 1024,  # 10 MB
                max_html_parse_size=5 * 1024 * 1024,  # 5 MB
                max_redirects=5,
                user_agent="ForgeXBot/1.0 (+https://discover.forgex.ai/bot)",
                verify_ssl=True,
            )
            self._fetcher = WebFetcher(fetcher_config)
            self._owns_fetcher = True
        fetcher = self._fetcher
        
        if self._robots_checker is None:
            http_client = await self._get_http_client()
            self._robots_checker = await create_robots_checker(
                http_client=httpx.AsyncClient(timeout=httpx.Timeout(5.0)),
                user_agent="ForgeXBot/1.0 (+https://discover.forgex.ai/bot)",
                cache_ttl=3600,
                default_crawl_delay=1.0,
                request_timeout=5.0,
            )
            self._owns_robots_checker = True
        robots_checker = self._robots_checker
        
        if self._rate_limiter is None:
            redis_client = await self._get_redis_client()
            rate_limit_config_obj = DomainRateLimiterConfig(
                default_rate=rate_limit_config.get("rate", 0.1),
                default_burst=rate_limit_config.get("burst", 1),
                respect_crawl_delay=True,
                max_crawl_delay=60.0,
            )
            self._rate_limiter = await create_domain_rate_limiter(redis_client, rate_limit_config_obj)
            self._owns_rate_limiter = True
        rate_limiter = self._rate_limiter
        
        if self._html_parser is None:
            self._html_parser = HTMLParser(
                max_html_size=extraction_config.get("max_html_size", 5 * 1024 * 1024),
                remove_boilerplate=extraction_config.get("remove_boilerplate", True),
                extract_tables=extraction_config.get("extract_tables", True),
                extract_links=extraction_config.get("extract_links", True),
                extract_contact=extraction_config.get("extract_contact", True),
                extract_images=extraction_config.get("extract_images", True),
                min_text_length=extraction_config.get("min_text_length", 50),
            )
            self._owns_html_parser = True
        html_parser = self._html_parser

        collected_items = []
        
        try:
            for url in urls:
                # Normalize URL
                parsed_url = urlparse(url)
                if not parsed_url.scheme:
                    url = "https://" + url
                
                # Check robots.txt
                if respect_robots:
                    try:
                        robots_result = await robots_checker.can_fetch(url)
                        if not robots_result.allowed:
                            raise RobotsDeniedError(f"robots.txt denies access to {url}")
                        
                        # Apply crawl delay from robots.txt
                        if robots_result.crawl_delay > 0:
                            import asyncio
                            await asyncio.sleep(robots_result.crawl_delay)
                    except Exception as e:
                        if isinstance(e, (RobotsDeniedError, WebsiteFetchError)):
                            raise
                        # On robots.txt error, fail closed
                        raise RobotsDeniedError(f"robots.txt check failed for {url}: {e}")
                
                # Apply rate limiting
                domain = _extract_domain(url)
                rate_limit_result = await rate_limiter.acquire(domain)
                if not rate_limit_result.allowed:
                    raise RateLimitExceededError(f"Rate limit exceeded for domain {domain}")
                
                # Fetch the URL
                try:
                    fetch_result: FetchResult = await fetcher.fetch(url)
                except WebFetchError as e:
                    # Classify error as retryable or non-retryable
                    if e.code in (FetchErrorCode.CONNECTION_TIMEOUT, FetchErrorCode.READ_TIMEOUT,
                                  FetchErrorCode.CONNECTION_ERROR, FetchErrorCode.DNS_RESOLUTION_FAILED):
                        raise WebsiteFetchError(f"Fetch failed for {url}: {e.message}")
                    else:
                        raise WebsiteNonRetryableError(f"Fetch failed for {url}: {e.message}")
                
                # Check content type
                if not fetch_result.content_type.startswith("text/html"):
                    # Not HTML, skip parsing but still create observation
                    pass
                
                # Parse HTML
                parsed_html = html_parser.parse(
                    fetch_result.content,
                    fetch_result.content_type,
                    fetch_result.final_url
                )
                
                # Normalize parsed HTML for storage
                normalized_content = _normalize_parsed_html(
                    parsed_html,
                    fetch_result.final_url,
                    0  # crawl_depth = 0 for seed URLs
                )
                
                # Compute content hash
                content_hash = _content_hash_of(normalized_content)
                
                # Create CollectedItem with full provenance
                collected_items.append(CollectedItem(
                    raw_content=normalized_content,
                    content_hash=content_hash,
                    external_identifier=url,  # URL as stable identifier
                    source_type=SourceType.WEB,
                    fetch_method=FetchMethod.HTTP_GET,
                    source_url=fetch_result.final_url,
                    crawl_depth=0,
                ))
        
        finally:
            # Cleanup
            await robots_checker._http_client.aclose() if robots_checker._http_client else None
            await fetcher.close()
            await rate_limiter.close()
            if self._owns_http_client and self._http_client:
                await self._http_client.aclose()
                self._http_client = None
            if self._owns_redis_client and self._redis_client:
                await self._redis_client.aclose()
                self._redis_client = None
        
        return collected_items

    def source_metadata(self) -> dict[str, Any]:
        """Return adapter metadata."""
        return {
            "adapter_type": self.adapter_type,
            "capabilities": ["html", "json-ld", "microdata", "rdfa", "tables", "contact_info"],
        }


