"""
External Search Service — Provider-neutral interface for web search.

This module defines a minimal, provider-neutral interface for external web
search. It is intentionally narrow in scope:

- One request/response type for web search (no images, news, shopping, etc.)
- Adapter implementations for Serper.dev and Tavily (extensible)
- Provider registry for multi-provider support and lifecycle management
- Caching, rate-limiting, and persistence live in higher layers

The interface is deliberately minimal and stable. Provider-specific logic
lives in adapters; business logic should depend only on the protocol.
"""

from .interface import (
    SearchError,
    SearchErrorCode,
    SearchProvider,
    SearchProviderConfig,
    SearchRequest,
    SearchResponse,
    SearchResult,
    SerperConfig,
)
from .registry import (
    ProviderRegistry,
    build_provider_for_name,
    close_registered_providers,
    get_all_enabled_providers,
    get_default_provider,
    get_enabled_provider,
    get_global_registry,
    get_provider,
    register_configured_providers,
    register_provider,
    reset_global_registry,
)
from .serper_adapter import SerperAdapter
from .tavily_adapter import TavilyAdapter, TavilyConfig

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
    "TavilyAdapter",
    "TavilyConfig",
    "ProviderRegistry",
    "build_provider_for_name",
    "get_global_registry",
    "reset_global_registry",
    "register_provider",
    "register_configured_providers",
    "close_registered_providers",
    "get_provider",
    "get_enabled_provider",
    "get_default_provider",
    "get_all_enabled_providers",
]
