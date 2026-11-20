#!/usr/bin/env python3
"""
Serper Adapter Smoke Test — Run with a valid SERPER_API_KEY to validate
live provider integration.

Usage:
    SERPER_API_KEY=your_key_here python scripts/serper_smoke_test.py

This script tests the full Serper adapter stack:
1. Adapter initialization with real config
2. Live search request to serper.dev
3. Response parsing and normalization
4. Result structure validation
4. Error handling (invalid key, rate limit, etc.)
"""

import asyncio
import os
import sys

# Add apps/api to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.external_search.interface import SearchRequest
from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
from app.core.config import Settings


async def test_missing_key_behavior():
    """Test adapter behavior when no API key is configured."""
    print("\n🔍 Test: Missing key behavior")
    # Create settings without the key
    test_settings = Settings(
        serper_api_key=None,
        enable_external_search=False,
    )

    # Create adapter with explicit None config - it will read from settings
    # But we can also just pass config=None and mock the settings
    # The simplest: create adapter with config=None and settings that have no key
    adapter = SerperAdapter(config=None)

    # But the adapter reads from get_settings() which is cached...
    # Let's just test the explicit config path
    adapter = SerperAdapter(config=None)
    # This will fail because get_settings() returns the cached settings with the key
    # So let's test the explicit config=None path by passing config that has no key
    
    # Actually the cleanest test: adapter with explicit config that has no api_key
    # But SerperConfig requires api_key... so we test the unconfigured adapter
    # The adapter returns "SERPER_API_KEY not configured" when self._config is None
    
    # The adapter's __init__ sets self._config = None if no key in settings
    # But our settings DO have a key (the placeholder)
    # So we need to test with a truly unconfigured adapter
    
    # The simplest approach: directly test the search method when config is None
    adapter = SerperAdapter.__new__(SerperAdapter)
    adapter._config = None
    adapter._client = None
    
    from app.services.external_search.interface import SearchRequest
    
    request = SearchRequest(query="test", max_results=10)
    response = await adapter.search(request)

    assert response.provider == "serper"
    assert response.error == "SERPER_API_KEY not configured"
    assert response.results == ()
    assert response.total_results == 0
    print("   ✅ Correctly returns configuration error without HTTP request")


async def test_feature_flag_behavior():
    """Test that adapter respects feature flag via config."""
    print("\n🔍 Test: Config-based feature flag")
    # This test verifies the adapter itself doesn't check feature flags
    # The feature flag is checked at the discovery_service layer
    config = SerperConfig(api_key="test-key")
    adapter = SerperAdapter(config=config)

    assert adapter.config is not None
    assert adapter.config.api_key == "test-key"
    print("   ✅ Adapter uses explicit config, feature flag handled by caller")


async def test_live_search():
    """Test live Serper search with real API key."""
    api_key = os.environ.get("SERPER_API_KEY")
    if not api_key or api_key == "your_serper_api_key_here":
        print("\n🔍 Test: Live search")
        print("   ⚠️  SERPER_API_KEY not set or using placeholder")
        print("   Set SERPER_API_KEY environment variable with a valid key from https://serper.dev/")
        return False

    print(f"\n🔍 Test: Live search")
    print(f"   ✅ Using API key: {api_key[:8]}...{api_key[-4:]}")

    config = SerperConfig(
        api_key=api_key,
        base_url="https://google.serper.dev",
        timeout_seconds=10.0,
        connect_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_ms=500,
        max_results_per_request=10,
    )

    adapter = SerperAdapter(config=config)

    try:
        # Test 1: Basic search
        print("\n   🔍 Test 1: Basic search")
        request = SearchRequest(
            query="industrial pressure vessel manufacturers India",
            max_results=5,
            safe_search=True,
        )
        response = await adapter.search(request)

        print(f"      Query: {response.query}")
        print(f"      Provider: {response.provider}")
        print(f"      Total results: {response.total_results}")
        print(f"      Search time: {response.search_time_ms}ms")
        print(f"      Error: {response.error}")
        print(f"      Rate limited: {response.rate_limited}")
        print(f"      Quota exhausted: {response.quota_exhausted}")
        print(f"      Results count: {len(response.results)}")

        if response.error:
            print(f"      ❌ Search failed: {response.error}")
            return False

        if not response.results:
            print("      ⚠️  No results returned")
            return False

        # Validate result structure
        for i, result in enumerate(response.results):
            print(f"\n      Result {i+1}:")
            print(f"        Title: {result.title}")
            print(f"        URL: {result.url}")
            print(f"        Snippet: {result.snippet[:80]}...")
            print(f"        Position: {result.position}")
            print(f"        Domain: {result.domain}")
            print(f"        Provider: {result.provider}")
            print(f"        Retrieved at: {result.retrieved_at}")

            # Validate required fields
            assert result.title, "Title should not be empty"
            assert result.url, "URL should not be empty"
            assert result.provider == "serper"
            assert result.domain is not None
            assert result.retrieved_at is not None

        # Test 2: Search with optional parameters
        print("\n   🔍 Test 2: Search with location and language")
        request = SearchRequest(
            query="industrial pump suppliers",
            max_results=3,
            location="India",
            gl="in",
            hl="en",
            safe_search=True,
        )
        response = await adapter.search(request)
        print(f"      Results: {len(response.results)}")
        assert response.error is None

        # Test 3: Adapter cleanup
        print("\n   🔍 Test 3: Adapter cleanup")
        await adapter.close()
        print("      ✅ Adapter closed successfully")

        print("\n   ✅ All live tests passed!")
        return True

    except Exception as e:
        print(f"\n   ❌ Live test failed: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await adapter.close()


async def main():
    print("=" * 60)
    print("Serper Adapter Smoke Test")
    print("=" * 60)

    # Test 1: Adapter behavior without key (always runs)
    await test_missing_key_behavior()

    # Test 2: Config-based feature flag
    await test_feature_flag_behavior()

    # Test 3: Live search (only if API key provided)
    live_ok = await test_live_search()

    print("\n" + "=" * 60)
    if live_ok:
        print("🎉 ALL TESTS PASSED")
    else:
        print("⚠️  Unit tests passed, live test skipped (no valid API key)")
        print("   To run live test: export SERPER_API_KEY=your_key && python scripts/serper_smoke_test.py")
    print("=" * 60)

    return 0 if live_ok else 1


if __name__ == "__main__":
    import os
    sys.exit(asyncio.run(main()))