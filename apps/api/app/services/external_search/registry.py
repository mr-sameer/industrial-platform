"""
External Search Provider Registry — V2.3-A2.1

Provides a registry for search providers implementing the SearchProvider protocol.
Supports registration, lookup, enabled/disabled state, deterministic priority
ordering, and clean FastAPI lifespan initialization/shutdown.

Design principles:
- No global mutable state that leaks between tests
- Explicit dependency injection for testability
- Deterministic provider lookup order
- Vendor-independent provider lookup and lifecycle management
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any

from app.core.logging import get_logger
from app.services.external_search.interface import SearchProvider, SearchProviderConfig

logger = get_logger(__name__)


class ProviderRegistry:
    """
    Registry for external search providers.

    Providers are registered by name and can be retrieved for use.
    Supports enabled/disabled state and priority ordering.
    """

    def __init__(self) -> None:
        self._providers: dict[str, SearchProvider] = {}
        self._configs: dict[str, SearchProviderConfig] = {}
        self._enabled: set[str] = set()
        self._priorities: dict[str, int] = {}
        self._registration_order: dict[str, int] = {}
        self._registration_counter: int = 0

    def register(
        self,
        provider: SearchProvider,
        config: SearchProviderConfig | None = None,
        *,
        enabled: bool = True,
        priority: int | None = None,
    ) -> None:
        """
        Register a search provider.

        Args:
            provider: Provider instance implementing SearchProvider protocol
            config: Optional provider configuration for introspection
            enabled: Whether the provider is enabled for use (default: True)
            priority: Priority order (lower = higher priority). If None, uses default priority (1000).

        Raises:
            ValueError: If provider name conflicts with existing registration
        """
        name = provider.provider_name
        if name in self._providers:
            raise ValueError(
                f"Provider '{name}' already registered. Use a different name or unregister first."
            )

        self._providers[name] = provider
        if config is not None:
            self._configs[name] = config

        if enabled:
            self._enabled.add(name)
        else:
            self._enabled.discard(name)

        # Lower priority value = higher priority (tried first)
        if priority is None:
            priority = 1000
        self._priorities[name] = priority
        self._registration_order[name] = self._registration_counter
        self._registration_counter += 1

    def unregister(self, name: str) -> bool:
        """
        Unregister a provider by name.

        Args:
            name: Provider name to unregister

        Returns:
            True if provider was registered and removed, False if not found
        """
        if name not in self._providers:
            return False

        del self._providers[name]
        self._configs.pop(name, None)
        self._enabled.discard(name)
        self._priorities.pop(name, None)
        self._registration_order.pop(name, None)
        return True

    def get(self, name: str) -> SearchProvider | None:
        """Get a provider by name."""
        return self._providers.get(name)

    def get_enabled(self, name: str) -> SearchProvider | None:
        """Get an enabled provider by name."""
        if name not in self._enabled:
            return None
        return self._providers.get(name)

    def _sorted_names(self, names: list[str]) -> list[str]:
        """Sort provider names by priority (lower = higher priority), then by registration order."""
        return sorted(
            names,
            key=lambda n: (self._priorities.get(n, 1000), self._registration_order.get(n, 0)),
        )

    def get_default(self) -> SearchProvider | None:
        """Get the highest-priority enabled provider."""
        enabled_names = self._sorted_names(list(self._enabled))
        if not enabled_names:
            return None
        return self._providers[enabled_names[0]]

    def get_all_enabled(self) -> list[SearchProvider]:
        """Get all enabled providers in priority order."""
        enabled_names = self._sorted_names(list(self._enabled))
        return [self._providers[name] for name in enabled_names]

    def is_enabled(self, name: str) -> bool:
        """Check if a provider is enabled."""
        return name in self._enabled

    def enable(self, name: str) -> bool:
        """Enable a registered provider. Returns True if provider exists."""
        if name in self._providers:
            self._enabled.add(name)
            return True
        return False

    def disable(self, name: str) -> bool:
        """Disable a registered provider. Returns True if provider exists."""
        if name in self._providers:
            self._enabled.discard(name)
            return True
        return False

    def list_registered(self) -> list[str]:
        """List all registered provider names in priority order."""
        return self._sorted_names(list(self._providers.keys()))

    def list_enabled(self) -> list[str]:
        """List enabled provider names in priority order."""
        return self._sorted_names(list(self._enabled))

    def get_config(self, name: str) -> SearchProviderConfig | None:
        """Get provider configuration for introspection."""
        return self._configs.get(name)

    async def close_all(self) -> None:
        """
        Close underlying HTTP clients for all registered providers.

        Intended for FastAPI application shutdown so shared HTTP clients
        remain safely reusable across concurrent requests during runtime.
        """
        for name, provider in list(self._providers.items()):
            close_fn = getattr(provider, "close", None)
            if callable(close_fn):
                try:
                    result = close_fn()
                    if inspect.isawaitable(result):
                        await result
                except Exception as exc:  # noqa: BLE001 — shutdown must close remaining providers
                    logger.warning(
                        "external_search_provider_close_failed",
                        provider=name,
                        error=type(exc).__name__,
                    )

    def clear(self) -> None:
        """Clear all registrations. Primarily for test cleanup."""
        self._providers.clear()
        self._configs.clear()
        self._enabled.clear()
        self._priorities.clear()
        self._registration_order.clear()
        self._registration_counter = 0


# Interactive request timeout/retry budgets for registered external search providers.
# Bounded to prevent fallback cascades from exceeding proxy or SSE request budgets.
_INTERACTIVE_TIMEOUT_SECONDS = 8.0
_INTERACTIVE_CONNECT_TIMEOUT_SECONDS = 3.0
_INTERACTIVE_MAX_RETRIES = 1
_INTERACTIVE_RETRY_BACKOFF_MS = 250
_INTERACTIVE_MAX_RESULTS = 10


# Built-in vendor adapter factories keyed by normalized provider name.
# Kept data-driven so additional providers can be added without changing orchestration logic.
def _build_serper_provider(settings: Any) -> SearchProvider | None:
    api_key = getattr(settings, "serper_api_key", None)
    if not api_key or not str(api_key).strip():
        return None
    from app.services.external_search.interface import SerperConfig
    from app.services.external_search.serper_adapter import SerperAdapter

    return SerperAdapter(
        SerperConfig(
            api_key=str(api_key).strip(),
            timeout_seconds=_INTERACTIVE_TIMEOUT_SECONDS,
            connect_timeout_seconds=_INTERACTIVE_CONNECT_TIMEOUT_SECONDS,
            max_retries=_INTERACTIVE_MAX_RETRIES,
            retry_backoff_ms=_INTERACTIVE_RETRY_BACKOFF_MS,
            max_results_per_request=_INTERACTIVE_MAX_RESULTS,
        )
    )


def _build_tavily_provider(settings: Any) -> SearchProvider | None:
    api_key = getattr(settings, "tavily_api_key", None)
    if not api_key or not str(api_key).strip():
        return None
    from app.services.external_search.tavily_adapter import TavilyAdapter, TavilyConfig

    return TavilyAdapter(
        TavilyConfig(
            api_key=str(api_key).strip(),
            timeout_seconds=_INTERACTIVE_TIMEOUT_SECONDS,
            connect_timeout_seconds=_INTERACTIVE_CONNECT_TIMEOUT_SECONDS,
            max_retries=_INTERACTIVE_MAX_RETRIES,
            retry_backoff_ms=_INTERACTIVE_RETRY_BACKOFF_MS,
            max_results_per_request=_INTERACTIVE_MAX_RESULTS,
            search_depth="basic",
        )
    )


_PROVIDER_FACTORIES: dict[str, Callable[[Any], SearchProvider | None]] = {
    "serper": _build_serper_provider,
    "tavily": _build_tavily_provider,
}


def build_provider_for_name(provider_name: str, settings: Any) -> SearchProvider | None:
    """Build a configured SearchProvider adapter for a normalized provider name."""
    normalized = str(provider_name).strip().lower()
    factory = _PROVIDER_FACTORIES.get(normalized)
    if factory is None:
        return None
    return factory(settings)


async def _close_provider_instance(provider: SearchProvider, name: str) -> None:
    """Close a single provider instance safely without raising."""
    close_fn = getattr(provider, "close", None)
    if not callable(close_fn):
        return
    try:
        result = close_fn()
        if inspect.isawaitable(result):
            await result
    except Exception as exc:  # noqa: BLE001 — cleanup must not break lifecycle
        logger.warning(
            "external_search_provider_close_failed",
            provider=name,
            error=type(exc).__name__,
        )


def _schedule_or_close_replaced_provider(provider: SearchProvider, name: str) -> None:
    """Safely close a replaced provider instance during synchronous re-registration."""
    close_fn = getattr(provider, "close", None)
    if not callable(close_fn):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No running event loop: only invoke close if it is synchronous.
        if not inspect.iscoroutinefunction(close_fn):
            try:
                result = close_fn()
                if inspect.isawaitable(result):
                    result.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "external_search_provider_close_failed",
                    provider=name,
                    error=type(exc).__name__,
                )
        return
    loop.create_task(_close_provider_instance(provider, name))


def register_configured_providers(
    settings: Any,
    registry: ProviderRegistry | None = None,
) -> list[str]:
    """
    Register configured external search providers in the priority order
    specified by `settings.external_search_providers`.

    Only providers with valid credentials are registered. If a provider
    is already registered (for example across repeated lifespan invocations
    in tests), the replaced instance is scheduled for safe closure and
    replaced cleanly with the updated priority and config.

    Returns the list of registered provider names in priority order.
    """
    target_registry = registry if registry is not None else get_global_registry()
    configured_order = getattr(settings, "external_search_providers", None) or []

    registered: list[str] = []
    seen: set[str] = set()

    for idx, raw_name in enumerate(configured_order):
        provider_name = str(raw_name).strip().lower()
        if not provider_name or provider_name in seen:
            continue
        seen.add(provider_name)

        factory = _PROVIDER_FACTORIES.get(provider_name)
        if factory is None:
            logger.warning("external_search_unknown_provider_configured", provider=provider_name)
            continue

        provider = factory(settings)
        if provider is None:
            continue

        priority = (idx + 1) * 10
        existing = target_registry.get(provider.provider_name)
        if existing is not None:
            target_registry.unregister(provider.provider_name)
            _schedule_or_close_replaced_provider(existing, provider.provider_name)
        target_registry.register(
            provider,
            config=getattr(provider, "config", None),
            enabled=True,
            priority=priority,
        )
        registered.append(provider.provider_name)

    return registered


async def close_registered_providers(registry: ProviderRegistry | None = None) -> None:
    """Close all registered providers' HTTP clients and clear the registry on shutdown."""
    target_registry = registry if registry is not None else get_global_registry()
    await target_registry.close_all()
    target_registry.clear()


# Global registry instance (module-level singleton for production use)
_global_registry: ProviderRegistry | None = None


def get_global_registry() -> ProviderRegistry:
    """Get or create the global provider registry."""
    global _global_registry
    if _global_registry is None:
        _global_registry = ProviderRegistry()
    return _global_registry


def reset_global_registry() -> None:
    """
    Reset the global registry. Primarily for test isolation.

    Creates a fresh registry instance, discarding all registrations.
    """
    global _global_registry
    _global_registry = ProviderRegistry()


def register_provider(
    provider: SearchProvider,
    config: SearchProviderConfig | None = None,
    *,
    enabled: bool = True,
    priority: int | None = None,
) -> None:
    """Register a provider in the global registry."""
    get_global_registry().register(provider, config, enabled=enabled, priority=priority)


def get_provider(name: str) -> SearchProvider | None:
    """Get a provider from the global registry by name."""
    return get_global_registry().get(name)


def get_enabled_provider(name: str) -> SearchProvider | None:
    """Get an enabled provider from the global registry by name."""
    return get_global_registry().get_enabled(name)


def get_default_provider() -> SearchProvider | None:
    """Get the highest-priority enabled provider from the global registry."""
    return get_global_registry().get_default()


def get_all_enabled_providers() -> list[SearchProvider]:
    """Get all enabled providers from the global registry in priority order."""
    return get_global_registry().get_all_enabled()
