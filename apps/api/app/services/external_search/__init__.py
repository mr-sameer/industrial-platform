"""
External Search Service — Provider-neutral interface for web search.

This module defines a minimal, provider-neutral interface for external web
search. It is intentionally narrow in scope:

- One request/response type for web search (no images, news, shopping, etc.)
- One adapter implementation for Serper.dev (can be extended later)
- No fallback registry, caching, rate-limiting, or persistence — those
  belong in higher layers if/when needed.

The interface is deliberately minimal and stable. Provider-specific logic
lives in adapters; business logic should depend only on the protocol.
"""

from .interface import (
    SearchProvider,
    SearchRequest,
    SearchResponse,
    SearchResult,
    SearchError,
    SearchErrorCode,
    SearchProviderConfig,
)
from .serper_adapter import SerperAdapter, SerperConfig

__all__ = [
    "SearchProvider",
    "SearchRequest",
    "SearchResponse",
    "SearchResult",
    "SearchError",
    "SearchErrorCode",
    "SearchProviderConfig",
    "SerperAdapter",
    "SerperConfig",
]