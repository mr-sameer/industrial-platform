"""
Provider Registry Tests — Unit tests for the ProviderRegistry class,
priority-aware settings registration, and shutdown lifecycle.

Tests registration, lookup, enabled/disabled state, priority ordering,
duplicate handling, lifespan registration/shutdown, and test isolation.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

# Skip parent conftest database fixtures
pytestmark = pytest.mark.skip_parent_conftest

from app.services.external_search.interface import (
    SearchProviderConfig,
    SearchRequest,
    SerperConfig,
)
from app.services.external_search.registry import (
    ProviderRegistry,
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
from app.services.external_search.serper_adapter import SerperAdapter
from app.services.external_search.tavily_adapter import TavilyAdapter, TavilyConfig


class MockProvider:
    """Mock SearchProvider for testing."""

    def __init__(self, name: str):
        self._name = name
        self.close = AsyncMock()

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def config(self) -> SearchProviderConfig | None:
        return None

    async def search(self, request) -> None:
        return None


class TestProviderRegistry:
    """Test the ProviderRegistry class."""

    def setup_method(self):
        """Fresh registry for each test."""
        self.registry = ProviderRegistry()

    def teardown_method(self):
        """Clean up global registry after each test."""
        reset_global_registry()

    def test_register_and_get(self):
        """Register a provider and retrieve it by name."""
        provider = MockProvider("test")
        self.registry.register(provider)

        retrieved = self.registry.get("test")
        assert retrieved is provider

    def test_register_with_config(self):
        """Register a provider with configuration."""
        provider = MockProvider("test")
        config = SearchProviderConfig(name="test", api_key="key123")
        self.registry.register(provider, config=config)

        retrieved_config = self.registry.get_config("test")
        assert retrieved_config is config
        assert retrieved_config.api_key == "key123"

    def test_register_enabled_by_default(self):
        """Providers are enabled by default."""
        provider = MockProvider("test")
        self.registry.register(provider)

        assert self.registry.is_enabled("test")
        assert self.registry.get_enabled("test") is provider

    def test_register_disabled(self):
        """Register a provider as disabled."""
        provider = MockProvider("test")
        self.registry.register(provider, enabled=False)

        assert not self.registry.is_enabled("test")
        assert self.registry.get_enabled("test") is None
        assert self.registry.get("test") is provider  # Still retrievable

    def test_duplicate_registration_raises(self):
        """Registering same name twice raises ValueError."""
        provider1 = MockProvider("test")
        provider2 = MockProvider("test")
        self.registry.register(provider1)

        with pytest.raises(ValueError, match="already registered"):
            self.registry.register(provider2)

    def test_unregister(self):
        """Unregister removes provider."""
        provider = MockProvider("test")
        self.registry.register(provider)

        assert self.registry.unregister("test") is True
        assert self.registry.get("test") is None
        assert not self.registry.is_enabled("test")

    def test_unregister_nonexistent(self):
        """Unregistering nonexistent returns False."""
        assert self.registry.unregister("nonexistent") is False

    def test_priority_ordering(self):
        """Providers are ordered by priority."""
        p1 = MockProvider("low")
        p2 = MockProvider("high")
        p3 = MockProvider("medium")

        self.registry.register(p1, priority=10)
        self.registry.register(p2, priority=0)
        self.registry.register(p3, priority=5)

        assert self.registry.list_registered() == ["high", "medium", "low"]

    def test_priority_append_when_none(self):
        """Providers with no priority append to end."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        self.registry.register(p1, priority=0)
        self.registry.register(p2)  # No priority

        assert self.registry.list_registered() == ["first", "second"]

    def test_get_default_returns_highest_priority_enabled(self):
        """get_default returns first enabled provider in priority order."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        p3 = MockProvider("third")

        self.registry.register(p1, enabled=False)
        self.registry.register(p2, enabled=True)
        self.registry.register(p3, enabled=True)

        assert self.registry.get_default() is p2

    def test_get_default_none_when_all_disabled(self):
        """get_default returns None when no providers enabled."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")

        self.registry.register(p1, enabled=False)
        self.registry.register(p2, enabled=False)

        assert self.registry.get_default() is None

    def test_get_all_enabled_returns_enabled_only(self):
        """get_all_enabled returns only enabled providers in priority order."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        p3 = MockProvider("third")

        self.registry.register(p1, enabled=True)
        self.registry.register(p2, enabled=False)
        self.registry.register(p3, enabled=True)

        enabled = self.registry.get_all_enabled()
        assert len(enabled) == 2
        assert enabled[0] is p1
        assert enabled[1] is p3

    def test_enable_disable(self):
        """Enable/disable changes provider state."""
        provider = MockProvider("test")
        self.registry.register(provider, enabled=True)

        self.registry.disable("test")
        assert not self.registry.is_enabled("test")
        assert self.registry.get_enabled("test") is None

        self.registry.enable("test")
        assert self.registry.is_enabled("test")
        assert self.registry.get_enabled("test") is provider

    def test_enable_nonexistent_returns_false(self):
        """Enable on nonexistent returns False."""
        assert self.registry.enable("nonexistent") is False

    def test_disable_nonexistent_returns_false(self):
        """Disable on nonexistent returns False."""
        assert self.registry.disable("nonexistent") is False

    def test_list_registered_and_enabled(self):
        """List methods return correct names."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        p3 = MockProvider("third")

        self.registry.register(p1, enabled=True)
        self.registry.register(p2, enabled=False)
        self.registry.register(p3, enabled=True)

        assert self.registry.list_registered() == ["first", "second", "third"]
        assert self.registry.list_enabled() == ["first", "third"]

    def test_clear(self):
        """Clear removes all registrations."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        self.registry.register(p1)
        self.registry.register(p2)

        self.registry.clear()

        assert self.registry.get("first") is None
        assert self.registry.get("second") is None
        assert self.registry.list_registered() == []

    @pytest.mark.asyncio
    async def test_close_all_closes_every_provider_even_on_error(self):
        """close_all closes all registered providers even if one raises."""
        p1 = MockProvider("first")
        p1.close = AsyncMock(side_effect=RuntimeError("close boom"))
        p2 = MockProvider("second")
        self.registry.register(p1)
        self.registry.register(p2)

        await self.registry.close_all()

        p1.close.assert_awaited_once()
        p2.close.assert_awaited_once()


class TestGlobalRegistryFunctions:
    """Test the global registry convenience functions."""

    def setup_method(self):
        reset_global_registry()

    def teardown_method(self):
        reset_global_registry()

    def test_register_provider_global(self):
        """register_provider adds to global registry."""
        provider = MockProvider("global-test")
        register_provider(provider)

        assert get_provider("global-test") is provider
        assert get_enabled_provider("global-test") is provider

    def test_get_provider_global(self):
        """get_provider retrieves from global registry."""
        provider = MockProvider("global-test")
        register_provider(provider)

        assert get_provider("global-test") is provider
        assert get_provider("nonexistent") is None

    def test_get_enabled_provider_global(self):
        """get_enabled_provider retrieves only enabled."""
        provider = MockProvider("global-test")
        register_provider(provider, enabled=False)

        assert get_provider("global-test") is provider
        assert get_enabled_provider("global-test") is None

        reset_global_registry()
        register_provider(provider, enabled=True)
        assert get_enabled_provider("global-test") is provider

    def test_get_default_provider_global(self):
        """get_default_provider returns highest priority enabled."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        register_provider(p1, enabled=False)
        register_provider(p2, enabled=True)

        assert get_default_provider() is p2

    def test_get_all_enabled_providers_global(self):
        """get_all_enabled_providers returns all enabled in order."""
        p1 = MockProvider("first")
        p2 = MockProvider("second")
        p3 = MockProvider("third")
        register_provider(p1, enabled=True)
        register_provider(p2, enabled=False)
        register_provider(p3, enabled=True)

        enabled = get_all_enabled_providers()
        assert len(enabled) == 2
        assert enabled[0] is p1
        assert enabled[1] is p3

    def test_reset_global_registry(self):
        """reset_global_registry clears all state."""
        provider = MockProvider("test")
        register_provider(provider)

        reset_global_registry()

        assert get_provider("test") is None
        assert get_default_provider() is None
        assert get_all_enabled_providers() == []


class TestConfiguredProviderLifecycle:
    """Test lifespan registration respecting configured priority and clean shutdown."""

    def setup_method(self):
        reset_global_registry()

    def teardown_method(self):
        reset_global_registry()

    def test_register_configured_providers_respects_priority_order(self):
        """Configured order determines provider priority (tavily first, then serper)."""
        settings = SimpleNamespace(
            serper_api_key="serper-key",
            tavily_api_key="tavily-key",
            external_search_providers=["tavily", "serper"],
        )

        registered = register_configured_providers(settings)

        assert registered == ["tavily", "serper"]
        enabled = get_all_enabled_providers()
        assert [p.provider_name for p in enabled] == ["tavily", "serper"]
        assert isinstance(enabled[0], TavilyAdapter)
        assert isinstance(enabled[1], SerperAdapter)

    def test_register_configured_providers_skips_missing_keys_and_unknown(self):
        """Only providers with credentials are registered; unknown entries ignored."""
        settings = SimpleNamespace(
            serper_api_key=None,
            tavily_api_key="tavily-key",
            external_search_providers=["unknown", "serper", "tavily"],
        )

        registered = register_configured_providers(settings)

        assert registered == ["tavily"]
        assert get_provider("serper") is None
        assert get_provider("tavily") is not None
        # LOW-03: config is registered alongside provider & interactive timeouts are bounded
        tavily_cfg = get_global_registry().get_config("tavily")
        assert tavily_cfg is not None
        assert tavily_cfg.timeout_seconds <= 8.0
        assert tavily_cfg.max_retries <= 1

    @pytest.mark.asyncio
    async def test_reregistering_provider_schedules_close_on_replaced_instance(self):
        """LOW-03: Re-registering an existing provider safely closes the replaced instance."""
        settings = SimpleNamespace(
            serper_api_key=None,
            tavily_api_key="tavily-key-1",
            external_search_providers=["tavily"],
        )
        register_configured_providers(settings)
        first_provider = get_provider("tavily")
        assert first_provider is not None
        old_client = MagicMock()
        old_client.aclose = AsyncMock()
        first_provider._client = old_client

        # Re-registering replaces first_provider and schedules close on old_client
        register_configured_providers(settings)
        await asyncio.sleep(0)
        old_client.aclose.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_registered_providers_closes_clients_and_clears_registry(self):
        """Shutdown closes shared HTTP clients and clears registered providers."""
        settings = SimpleNamespace(
            serper_api_key="serper-key",
            tavily_api_key="tavily-key",
            external_search_providers=["serper", "tavily"],
        )
        register_configured_providers(settings)

        serper = get_provider("serper")
        tavily = get_provider("tavily")
        assert serper is not None and tavily is not None

        serper_client = MagicMock()
        serper_client.aclose = AsyncMock()
        serper._client = serper_client

        tavily_client = MagicMock()
        tavily_client.aclose = AsyncMock()
        tavily._client = tavily_client

        await close_registered_providers()

        serper_client.aclose.assert_awaited_once()
        tavily_client.aclose.assert_awaited_once()
        assert get_all_enabled_providers() == []

    @pytest.mark.asyncio
    async def test_shared_http_clients_safe_under_concurrent_requests(self):
        """Concurrent requests safely reuse one shared httpx.AsyncClient per adapter."""
        for adapter, response_payload in [
            (
                TavilyAdapter(TavilyConfig(api_key="test-key", max_retries=0)),
                {"results": [{"title": "Pump Co", "url": "https://pump.example", "content": "Pumps"}]},
            ),
            (
                SerperAdapter(SerperConfig(api_key="test-key", max_retries=0)),
                {
                    "organic": [
                        {
                            "title": "Pump Co",
                            "link": "https://pump.example",
                            "snippet": "Pumps",
                            "position": 1,
                        }
                    ],
                    "searchInformation": {"totalResults": 1},
                },
            ),
        ]:
            transport = httpx.MockTransport(
                lambda request, payload=response_payload: httpx.Response(200, json=payload)
            )
            adapter._client = httpx.AsyncClient(
                base_url=adapter.config.base_url,
                transport=transport,
            )
            client_id = id(adapter._client)

            responses = await asyncio.gather(
                *(
                    adapter.search(SearchRequest(query=f"industrial pump {idx}", max_results=5))
                    for idx in range(6)
                )
            )

            assert len(responses) == 6
            assert all(r.error is None and len(r.results) == 1 for r in responses)
            # Client remains open and reused across concurrent requests
            assert adapter._client is not None
            assert id(adapter._client) == client_id
            assert not adapter._client.is_closed

            # Closed cleanly only on explicit shutdown
            await adapter.close()
            assert adapter._client is None


class TestRegistryTestIsolation:
    """Verify test isolation - each test gets clean registry."""

    def test_isolation_between_tests(self):
        """Global registry is clean at start of each test."""
        assert get_default_provider() is None
        assert get_all_enabled_providers() == []


class TestProtocolCompliance:
    """Verify the registry works with any SearchProvider implementation."""

    def setup_method(self):
        self.registry = ProviderRegistry()

    def teardown_method(self):
        reset_global_registry()

    def test_accepts_any_searchprovider(self):
        """Registry accepts any object implementing SearchProvider protocol."""

        class CustomProvider:
            def __init__(self, name: str):
                self._name = name

            @property
            def provider_name(self) -> str:
                return self._name

            @property
            def config(self):
                return None

            async def search(self, request):
                return None

        provider = CustomProvider("custom")
        self.registry.register(provider)

        assert self.registry.get("custom") is provider
        assert self.registry.get("custom").provider_name == "custom"
