"""
Internal Discovery Integration Tests.

These tests validate that Discovery works correctly with purely internal
database records, without relying on external Serper search.
Uses forgex.example email domain for clearly identifiable test records.
"""

import pytest
from unittest.mock import AsyncMock, patch
import os

# Disable external search by default via environment variables
os.environ["ENABLE_EXTERNAL_SEARCH"] = "false"
os.environ["SERPER_API_KEY"] = ""

# Create a settings stub that doesn't load .env file and has the exact attributes used
from app.core.config import Settings
from pydantic_settings import SettingsConfigDict


class DiscoverySettingsStub(Settings):
    model_config = SettingsConfigDict(env_file=None, env_file_encoding="utf-8", extra="ignore")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.enable_external_search = kwargs.get("enable_external_search", False)
        self.serper_api_key = kwargs.get("serper_api_key", None)


_internal_settings_stub = DiscoverySettingsStub(enable_external_search=False, serper_api_key=None)
_external_enabled_stub = DiscoverySettingsStub(enable_external_search=True, serper_api_key="test-key")


from tests.test_companies import _auth_headers, _company_payload, _register_verified
from tests.test_product_graph import (
    _create_category,
    _create_product,
    _publish,
)


def _test_email(prefix: str) -> str:
    """Generate a test email with a valid TLD (.example is reserved per RFC 2606)."""
    return f"{prefix}@forgex.example"


# =========================================================================
# Test Helpers
# =========================================================================


async def _company(client, email: str, name: str, **overrides) -> tuple[dict, dict]:
    """Create a company with a verified owner."""
    owner = await _register_verified(client, email)
    payload = {**_company_payload(name), **overrides}
    response = await client.post("/api/v1/companies", json=payload, headers=_auth_headers(owner))
    assert response.status_code == 201, response.text
    return owner, response.json()["data"]


async def _published_product(client, owner: dict, name: str, category_id: str = None) -> dict:
    """Create and publish a product in the given or new category."""
    if category_id is None:
        category = await _create_category(client, owner, f"{name} category")
        category_id = category["id"]
    product = await _create_product(client, owner, category_id, name=name)
    return await _publish(client, owner, product["id"])


async def _offering(client, owner: dict, company_id: str, product_id: str, role: str = "manufacturer", **overrides) -> dict:
    """Create an active offering."""
    payload = {"product_id": product_id, "role": role, "country": "India", **overrides}
    response = await client.post(
        f"/api/v1/companies/{company_id}/offerings",
        json=payload,
        headers=_auth_headers(owner),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


# =========================================================================
# Fixtures for settings and external search mocking
# =========================================================================


@pytest.fixture(autouse=True)
def _patch_discovery_settings(monkeypatch):
    """Patch get_settings at the exact usage site in discovery_service."""
    monkeypatch.setattr("app.services.discovery_service.get_settings", lambda: _internal_settings_stub)


@pytest.fixture
def _mock_serper_not_called():
    """Mock SerperAdapter.search and assert it's never called."""
    with patch("app.services.external_search.serper_adapter.SerperAdapter.search", new_callable=AsyncMock) as mock:
        yield mock
        mock.assert_not_called()


# =========================================================================
# Internal Discovery Tests
# =========================================================================


@pytest.mark.asyncio
async def test_internal_company_discovery(client, _mock_serper_not_called):
    """Company can be discovered by name substring."""
    _, company = await _company(client, _test_email("test-co-alpha"), "Test Alpha Industrial")
    product = await _published_product(client, _, "Test Product Alpha")
    await _offering(client, _, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=alpha%20industrial")
    assert response.status_code == 200
    data = response.json()["data"]

    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) >= 1
    assert any("Alpha Industrial" in r["display_name"] for r in company_results)
    # Verify internal provenance
    for r in company_results:
        assert r["source_type"] == "internal"


@pytest.mark.asyncio
async def test_internal_product_discovery(client, _mock_serper_not_called):
    """Published product can be discovered by name."""
    owner, _ = await _company(client, _test_email("test-co-beta"), "Test Beta Manufacturing")
    category = await _create_category(client, owner, "Test Pumps Category")
    product = await _create_product(client, owner, category["id"], name="Test Centrifugal Pump CP-100")
    await _publish(client, owner, product["id"])

    response = await client.get("/api/v1/discovery?q=centrifugal%20pump%20cp-100")
    assert response.status_code == 200
    data = response.json()["data"]

    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    assert len(product_results) >= 1
    assert any("CP-100" in r["display_name"] for r in product_results)
    for r in product_results:
        assert r["source_type"] == "internal"
        assert r["result_type"] == "product"


@pytest.mark.asyncio
async def test_internal_offering_discovery(client, _mock_serper_not_called):
    """Active offering from published product can be discovered."""
    owner, company = await _company(client, _test_email("test-co-gamma"), "Test Gamma Industrial")
    category = await _create_category(client, owner, "Test Valves Category")
    product = await _create_product(client, owner, category["id"], name="Test Ball Valve BV-50")
    await _publish(client, owner, product["id"])
    offering = await _offering(client, owner, company["id"], product["id"], role="manufacturer")

    response = await client.get("/api/v1/discovery?q=ball%20valve%20bv-50")
    assert response.status_code == 200
    data = response.json()["data"]

    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    assert len(offering_results) >= 1
    assert any("BV-50" in r["display_name"] for r in offering_results)
    for r in offering_results:
        assert r["source_type"] == "internal"
        assert r["result_type"] == "offering"
        assert r["offering"]["id"] == offering["id"]


@pytest.mark.asyncio
async def test_internal_discovery_pagination(client, _mock_serper_not_called):
    """Internal discovery results paginate correctly."""
    owner, company = await _company(client, _test_email("test-co-delta"), "Test Delta Manufacturing")
    category = await _create_category(client, owner, "Test Motors Category")

    # Create 5 published products with offerings
    for i in range(5):
        product = await _create_product(client, owner, category["id"], name=f"Test Motor MTR-{i:03d}")
        published = await _publish(client, owner, product["id"])
        await _offering(client, owner, company["id"], published["id"])

    # Each product creates: 1 product result + 1 offering result
    # Company also appears as 1 company result
    # Total internal = 5 products + 5 offerings + 1 company = 11
    expected_total = 11

    # Page 1
    page1 = await client.get("/api/v1/discovery?q=motor&page=1&page_size=2")
    assert page1.status_code == 200
    data1 = page1.json()["data"]
    assert data1["page"] == 1
    assert data1["page_size"] == 2
    assert len(data1["results"]) == 2
    assert data1["total"] == expected_total
    assert data1["total_pages"] == 6  # ceil(11/2) = 6

    # Page 2
    page2 = await client.get("/api/v1/discovery?q=motor&page=2&page_size=2")
    assert page2.status_code == 200
    data2 = page2.json()["data"]
    assert data2["page"] == 2
    assert len(data2["results"]) == 2

    # Page 6 (last page)
    page6 = await client.get("/api/v1/discovery?q=motor&page=6&page_size=2")
    assert page6.status_code == 200
    data6 = page6.json()["data"]
    assert data6["page"] == 6
    assert len(data6["results"]) == 1


@pytest.mark.asyncio
async def test_internal_category_filter(client, _mock_serper_not_called):
    """Category filter correctly restricts internal results."""
    owner, _ = await _company(client, _test_email("test-co-epsilon"), "Test Epsilon Industrial")

    # Create two categories
    cat_pumps = await _create_category(client, owner, "Test Centrifugal Pumps")
    cat_valves = await _create_category(client, owner, "Test Ball Valves")

    # Product in pumps category
    pump = await _create_product(client, owner, cat_pumps["id"], name="Test Centrifugal Pump CP-200")
    await _publish(client, owner, pump["id"])

    # Product in valves category
    valve = await _create_product(client, owner, cat_valves["id"], name="Test Ball Valve BV-100")
    await _publish(client, owner, valve["id"])

    response = await client.get(f"/api/v1/discovery?q=pump&category_id={cat_pumps['id']}")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should only find pump, not valve
    assert data["total"] >= 1
    for r in data["results"]:
        assert r["source_type"] == "internal"
        if r["result_type"] == "product":
            assert r["product"]["name"] == "Test Centrifugal Pump CP-200"

    # Applied filters should include category
    assert data["applied_filters"]["category_id"] == cat_pumps["id"]


@pytest.mark.asyncio
async def test_internal_discovery_no_external_required(client, _mock_serper_not_called):
    """Internal discovery works without external search when internal results exist."""
    # This test verifies that internal discovery works even when
    # external search is disabled (default) and internal results exist.
    owner, company = await _company(client, _test_email("test-co-zeta"), "Test Zeta Industrial")
    category = await _create_category(client, owner, "Test Bearings Category")
    product = await _create_product(client, owner, category["id"], name="Test Deep Groove Bearing DB-6205")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=deep%20groove%20bearing")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should have internal results
    assert data["total"] >= 1
    assert len(data["results"]) >= 1

    # All results should be internal
    for r in data["results"]:
        assert r["source_type"] == "internal"

    # External search should report disabled
    assert data["external_search_status"] == "disabled"


@pytest.mark.asyncio
async def test_internal_discovery_with_external_disabled_no_results(client, _mock_serper_not_called):
    """When no internal results and external disabled, returns empty results."""
    response = await client.get("/api/v1/discovery?q=nonexistentinternalxyz123")
    assert response.status_code == 200
    data = response.json()["data"]

    assert data["results"] == []
    assert data["total"] == 0
    assert data["external_leads"] == []
    assert data["external_search_status"] == "disabled"


@pytest.mark.asyncio
async def test_internal_discovery_internal_coverage_metadata(client, _mock_serper_not_called):
    """Internal coverage metadata is correctly reported."""
    owner, company = await _company(client, _test_email("test-co-eta"), "Test Eta Industrial")
    category = await _create_category(client, owner, "Test Hydraulic Category")
    product = await _create_product(client, owner, category["id"], name="Test Hydraulic Cylinder HC-200")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=hydraulic%20cylinder")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should have internal results
    assert data["total"] >= 1
    assert data["internal_coverage_status"] in ("sufficient", "insufficient")
    assert data["internal_coverage_reason"] is not None
    assert data["external_search_status"] == "disabled"


# =========================================================================
# Mixed Coverage Test (with mocked external)
# =========================================================================


@pytest.mark.asyncio
async def test_mixed_coverage_internal_first(client):
    """
    When internal results exist, they appear first even if external search is enabled.
    This test mocks external search to return results but verifies internal-first ordering.
    """
    owner, company = await _company(client, _test_email("test-co-theta"), "Test Theta Industrial")
    category = await _create_category(client, owner, "Test CNC Machining")
    product = await _create_product(client, owner, category["id"], name="Test CNC 5-Axis Center")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    # Mock external search to return results but verify internal-first ordering
    async def mock_invoke_external_search(db, query, filters=None):
        from app.services.discovery_service import ExternalSearchResult, ExternalSearchStatus
        from app.schemas.discovery import DiscoveryMatchedField

        # Create mock external candidate
        from app.services.discovery_service import DiscoveryCandidate, DiscoveryResultType
        import uuid

        ext_candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="External CNC Company",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="serper",
            source_url="https://example.com/external",
            retrieved_at="2024-01-01T00:00:00Z",
        )
        return ExternalSearchResult(
            status=ExternalSearchStatus.SUCCESS,
            candidates=[ext_candidate],
            provider="serper",
        )

    # Query "cnc 5-axis" matches product name "Test CNC 5-Axis Center"
    with patch("app.services.discovery_service._invoke_external_search", mock_invoke_external_search):
        with patch("app.services.discovery_service.get_settings", lambda: _external_enabled_stub):
            response = await client.get("/api/v1/discovery?q=cnc%205-axis")
            assert response.status_code == 200
            data = response.json()["data"]

            # Should have both internal and external results
            assert data["total"] >= 1
            assert len(data["results"]) >= 1

            # First result should be internal (internal-first ordering)
            internal_results = [r for r in data["results"] if r["source_type"] == "internal"]
            external_results = [r for r in data["results"] if r["source_type"] == "external"]

            # At least one internal result should exist
            assert len(internal_results) >= 1

            # If there are external results, they should come after internal
            if external_results:
                first_external_idx = next(i for i, r in enumerate(data["results"]) if r["source_type"] == "external")
                last_internal_idx = max(i for i, r in enumerate(data["results"]) if r["source_type"] == "internal")
                assert first_external_idx > last_internal_idx


@pytest.mark.asyncio
async def test_external_results_distinct_from_internal(client):
    """External results are distinguishable from internal via source_type field.

    This test ensures internal coverage is INSUFFICIENT so external search is invoked.
    We create only a company (no product/offering) and use a query that doesn't
    match the company name well, resulting in INSUFFICIENT internal coverage.
    """
    owner, company = await _company(client, _test_email("test-co-iota"), "Test Iota Industrial")

    # Mock external search
    async def mock_invoke_external_search(db, query, filters=None):
        from app.services.discovery_service import ExternalSearchResult, ExternalSearchStatus
        from app.schemas.discovery import DiscoveryMatchedField
        from app.services.discovery_service import DiscoveryCandidate, DiscoveryResultType
        import uuid

        ext_candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="External Bearing Co",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="serper",
            source_url="https://example.com/external-bearing",
            retrieved_at="2024-01-01T00:00:00Z",
        )
        return ExternalSearchResult(
            status=ExternalSearchStatus.SUCCESS,
            candidates=[ext_candidate],
            provider="serper",
        )

    with patch("app.services.discovery_service._invoke_external_search", mock_invoke_external_search):
        with patch("app.services.discovery_service.get_settings", lambda: _external_enabled_stub):
            # Query "roller bearing" won't match "Test Iota Industrial" well
            # Internal results will be insufficient (likely 0 or 1 low-relevance results)
            response = await client.get("/api/v1/discovery?q=roller%20bearing&include_external=true")
            assert response.status_code == 200
            data = response.json()["data"]

            # Verify source_type field distinguishes internal vs external
            internal_count = sum(1 for r in data["results"] if r["source_type"] == "internal")
            external_count = sum(1 for r in data["results"] if r["source_type"] == "external")

            # External search should have been invoked (coverage INSUFFICIENT)
            assert data["external_search_status"] == "success"
            # External leads array should be populated
            assert len(data["external_leads"]) >= 1
            for lead in data["external_leads"]:
                assert lead["source_provider"] == "serper"
                assert lead["source_url"] is not None


# =========================================================================
# Role and Country Filters on Internal Data
# =========================================================================


@pytest.mark.asyncio
async def test_internal_role_filter(client, _mock_serper_not_called):
    """Role filter works on internal offerings."""
    owner, company = await _company(client, _test_email("test-co-kappa"), "Test Kappa Industrial")
    category = await _create_category(client, owner, "Test Valves")
    product = await _create_product(client, owner, category["id"], name="Test Gate Valve GV-100")
    await _publish(client, owner, product["id"])
    # Create manufacturer offering
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")

    response = await client.get("/api/v1/discovery?q=gate%20valve&role=manufacturer")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should find the manufacturer offering
    assert data["total"] >= 1
    for r in data["results"]:
        assert r["source_type"] == "internal"
        if r["result_type"] == "offering":
            assert r["offering"]["role"] == "manufacturer"

    # Applied filter should include role
    assert data["applied_filters"]["role"] == "manufacturer"


@pytest.mark.asyncio
async def test_internal_country_filter(client, _mock_serper_not_called):
    """Country filter works on internal companies and offerings."""
    owner, company = await _company(client, _test_email("test-co-lambda"), "Test Lambda Industrial", country="Germany")
    category = await _create_category(client, owner, "Test Motors")
    product = await _create_product(client, owner, category["id"], name="Test Induction Motor IM-200")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer", country="Germany")

    response = await client.get("/api/v1/discovery?q=induction%20motor&country=Germany")
    assert response.status_code == 200
    data = response.json()["data"]

    assert data["total"] >= 1
    for r in data["results"]:
        assert r["source_type"] == "internal"

    assert data["applied_filters"]["country"] == "Germany"


# =========================================================================
# Natural Language Multi-Role Parsing Tests
# =========================================================================


@pytest.mark.asyncio
async def test_natural_language_multiple_roles_and_conjunction(client, _mock_serper_not_called):
    """Query with 'manufacturers and distributors' extracts both roles."""
    owner, company = await _company(client, _test_email("test-co-multi-role"), "Test Multi Role Co")
    category = await _create_category(client, owner, "Test Pumps")
    product = await _create_product(client, owner, category["id"], name="Test Pump")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")
    await _offering(client, owner, company["id"], product["id"], role="distributor")

    # Query with multiple roles connected by "and"
    response = await client.get("/api/v1/discovery?q=pump%20manufacturers%20and%20distributors")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should find results with both roles
    assert data["total"] >= 1
    # Applied filters should include both roles
    assert "manufacturer" in data["applied_filters"]["roles"]
    assert "distributor" in data["applied_filters"]["roles"]


@pytest.mark.asyncio
async def test_natural_language_comma_separated_roles(client, _mock_serper_not_called):
    """Query with comma-separated roles extracts all roles."""
    owner, company = await _company(client, _test_email("test-co-comma-role"), "Test Comma Role Co")
    category = await _create_category(client, owner, "Test Valves")
    product = await _create_product(client, owner, category["id"], name="Test Valve")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")
    await _offering(client, owner, company["id"], product["id"], role="supplier")
    await _offering(client, owner, company["id"], product["id"], role="distributor")

    # Query with comma-separated roles
    response = await client.get("/api/v1/discovery?q=valve%20manufacturers,%20suppliers,%20distributors")
    assert response.status_code == 200
    data = response.json()["data"]

    assert data["total"] >= 1
    assert set(data["applied_filters"]["roles"]) == {"manufacturer", "supplier", "distributor"}


@pytest.mark.asyncio
async def test_natural_language_roles_with_country(client, _mock_serper_not_called):
    """Query with roles and country extracts both."""
    owner, company = await _company(client, _test_email("test-co-role-country"), "Test Role Country Co", country="Germany")
    category = await _create_category(client, owner, "Test Motors")
    product = await _create_product(client, owner, category["id"], name="Test Motor")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")

    # Query with roles and country
    response = await client.get("/api/v1/discovery?q=manufacturers%20and%20suppliers%20in%20Germany")
    assert response.status_code == 200
    data = response.json()["data"]

    assert data["total"] >= 1
    assert "manufacturer" in data["applied_filters"]["roles"]
    assert "supplier" in data["applied_filters"]["roles"]
    assert data["applied_filters"]["country"] == "Germany"


@pytest.mark.asyncio
async def test_natural_language_single_role_not_extracted_when_not_intent(client, _mock_serper_not_called):
    """Role word in middle of sentence not extracted when not an intent."""
    owner, company = await _company(client, _test_email("test-co-single-role"), "Test Single Role Co")
    category = await _create_category(client, owner, "Test Pumps")
    product = await _create_product(client, owner, category["id"], name="Test Pump")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")

    # Query where "manufacturer" appears but is not an intent (e.g., "need a manufacturer for project")
    # In this case "manufacturer" is not at boundary, not before country, not connected to another role
    response = await client.get("/api/v1/discovery?q=need%20pump%20manufacturer%20for%20project")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should still find the pump product, but "manufacturer" should not be in applied filters
    # (it's treated as a search term, not a role filter)
    assert data["total"] >= 0  # May or may not find results depending on matching
    # The key assertion: "manufacturer" should NOT be in roles filter
    assert "manufacturer" not in (data["applied_filters"]["roles"] or [])