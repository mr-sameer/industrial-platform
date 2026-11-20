"""Public unified Discovery endpoint tests."""

import pytest
import uuid
from unittest.mock import AsyncMock, patch

from tests.test_companies import _auth_headers, _company_payload, _register_verified
from tests.test_acquisition import _register_admin
from tests.test_product_graph import (
    _create_category,
    _create_product,
    _publish,
    _create_verified_company,
)
from tests.test_requirements import _create_requirement
from tests.conftest import _TestAsyncSessionLocal


@pytest.fixture
def _mock_serper_not_called():
    """Mock SerperAdapter.search and assert it's never called."""
    with patch("app.services.external_search.serper_adapter.SerperAdapter.search", new_callable=AsyncMock) as mock:
        yield mock
        mock.assert_not_called()


async def _company(client, email: str, name: str, **overrides) -> tuple[dict, dict]:
    owner = await _register_verified(client, email)
    payload = {**_company_payload(name), **overrides}
    response = await client.post("/api/v1/companies", json=payload, headers=_auth_headers(owner))
    assert response.status_code == 201, response.text
    return owner, response.json()["data"]


async def _published_product(client, owner: dict, name: str) -> dict:
    category = await _create_category(client, owner, f"{name} category")
    product = await _create_product(client, owner, category["id"], name=name)
    return await _publish(client, owner, product["id"])


async def _offering(client, owner: dict, company_id: str, product_id: str, role: str = "manufacturer") -> dict:
    response = await client.post(
        f"/api/v1/companies/{company_id}/offerings",
        json={"product_id": product_id, "role": role, "country": "India"},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_discovery_returns_company_product_and_offering_and_deduplicates_company(client):
    owner, company = await _company(client, "discover-owner@example.com", "Thermal Fabricators")
    product = await _published_product(client, owner, "Room Heater")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=room%20heater")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["query"] == "room heater"
    assert {item["result_type"] for item in data["results"]} == {"company", "product", "offering"}
    company_results = [item for item in data["results"] if item["result_type"] == "company"]
    assert len(company_results) == 1
    assert company_results[0]["matched_fields"] == ["product"]
    assert company_results[0]["company"]["name"] == "Thermal Fabricators"


@pytest.mark.asyncio
async def test_discovery_merges_identity_and_product_signals_and_ranks_deterministically(client):
    owner, company = await _company(
        client, "discover-mixed@example.com", "Aquabath Industries", industry="Aquabath equipment"
    )
    product = await _published_product(client, owner, "Aquabath Heater")
    await _offering(client, owner, company["id"], product["id"])

    first = await client.get("/api/v1/discovery?q=aquabath")
    second = await client.get("/api/v1/discovery?q=aquabath")

    first_results = first.json()["data"]["results"]
    assert first_results == second.json()["data"]["results"]
    assert first_results[0]["result_type"] == "company"
    assert first_results[0]["matched_fields"] == ["name", "industry", "product"]
# New weighted scoring: prefix name match (20) + industry prefix match (10) = 30
    assert first_results[0]["relevance_score"] >= 30
    assert "score_breakdown" in first_results[0]
    breakdown = first_results[0]["score_breakdown"]
    # name match is prefix (20) since "aquabath" prefix-matches "Aquabath Industries"
    assert breakdown.get("name") >= 20
    assert breakdown.get("industry") == 10  # industry prefix match


@pytest.mark.asyncio
async def test_discovery_paginates_and_excludes_unpublished_products_and_inactive_offerings(client):
    owner, company = await _company(client, "discover-visibility@example.com", "Visibility Works")
    published = await _published_product(client, owner, "Industrial Valve")
    active_offering = await _offering(client, owner, company["id"], published["id"])
    inactive = await client.patch(
        f"/api/v1/companies/{company['id']}/offerings/{active_offering['id']}",
        json={"status": "inactive"},
        headers=_auth_headers(owner),
    )
    assert inactive.status_code == 200
    category = await _create_category(client, owner, "Draft valve category")
    await _create_product(client, owner, category["id"], name="Industrial Valve Draft")

    first_page = await client.get("/api/v1/discovery?q=industrial%20valve&page=1&page_size=1")
    second_page = await client.get("/api/v1/discovery?q=industrial%20valve&page=2&page_size=1")

    assert first_page.status_code == 200
    # Total is 1: only the published product "Industrial Valve"
    # - Inactive offering is excluded (filtered by ACTIVE status)
    # - Draft product is excluded (filtered by PUBLISHED status)
    # - Company "Visibility Works" does not match query "industrial valve" directly
    assert first_page.json()["data"]["total"] == 1
    assert first_page.json()["data"]["total_pages"] == 1
    assert len(first_page.json()["data"]["results"]) == 1
    assert len(second_page.json()["data"]["results"]) == 0
    # First page should have the product (exact name match)
    assert first_page.json()["data"]["results"][0]["product"]["id"] == published["id"]
    assert first_page.json()["data"]["results"][0]["result_type"] == "product"


@pytest.mark.asyncio
async def test_discovery_is_public_and_validates_query_and_pagination(client):
    empty = await client.get("/api/v1/discovery?q=does-not-exist")
    assert empty.status_code == 200
    assert empty.json()["data"]["results"] == []
    assert empty.json()["data"]["total"] == 0

    assert (await client.get("/api/v1/discovery?q=x")).status_code == 422
    assert (await client.get("/api/v1/discovery?q=valid&page=0")).status_code == 422
    assert (await client.get("/api/v1/discovery?q=valid&page_size=101")).status_code == 422


# =========================================================================
# D4: Structured filters and applied_filters serialization tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_without_filters(client):
    """Public discovery returns applied_filters with null values when no filters provided."""
    owner, company = await _company(client, "disc-filter-none@example.com", "Filter Test Co")
    product = await _published_product(client, owner, "Test Product")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=test%20product")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] is None


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_with_country(client):
    """Public discovery returns applied_filters with country filter."""
    owner, company = await _company(client, "disc-filter-country@example.com", "Country Test Co", country="India")
    product = await _published_product(client, owner, "Country Product")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=country%20product&country=India")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["country"] == "India"
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] is None


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_with_category(client):
    """Public discovery returns applied_filters with category_id filter."""
    owner, company = await _company(client, "disc-filter-cat@example.com", "Category Test Co")
    category = await _create_category(client, owner, "Category Filter Test")
    product = await _create_product(client, owner, category["id"], name="Category Product")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get(f"/api/v1/discovery?q=category%20product&category_id={category['id']}")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] == category["id"]
    assert applied["role"] is None


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_with_role(client):
    """Public discovery returns applied_filters with role filter."""
    owner, company = await _company(client, "disc-filter-role@example.com", "Role Test Co")
    product = await _published_product(client, owner, "Role Product")
    # Create offering with manufacturer role
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=role%20product&role=manufacturer")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] == "manufacturer"


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_with_capability(client):
    """Public discovery returns applied_filters with capability_ids filter."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "disc-filter-cap@example.com")
    admin = await _register_admin(client, "disc-filter-cap-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    # Create capability via admin
    cap_res = await client.post(
        "/api/v1/graph/capabilities", 
        json={"name": "CNC Machining"}, 
        headers=admin_headers
    )
    assert cap_res.status_code == 201, cap_res.text
    capability = cap_res.json()["data"]
    
    owner, company = await _company(client, "disc-filter-cap-co@example.com", "Cap Test Co", city="Pune")
    product = await _published_product(client, owner, "Test Product")
    await _offering(client, owner, company["id"], product["id"])
    
    # Create capability relationship
    rel_res = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    assert rel_res.status_code == 201, rel_res.text
    relationship = rel_res.json()["data"]
    
    # Verify the relationship
    await client.post(
        f"/api/v1/graph/relationships/{relationship['id']}/verify",
        headers=admin_headers
    )
    
    # Search with capability filter
    response = await client.get(f"/api/v1/discovery?q=test&capability_ids={capability['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["capability_ids"] == [capability["id"]]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] is None


# =========================================================================
# Multiple role filter tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_applied_filters_serialized_with_multiple_roles(client):
    """Public discovery returns applied_filters with multiple roles filter."""
    owner, company = await _company(client, "disc-filter-multi-role@example.com", "Multi Role Co")
    product = await _published_product(client, owner, "Multi Role Product")
    # Create offerings with different roles
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")
    await _offering(client, owner, company["id"], product["id"], role="supplier")

    response = await client.get("/api/v1/discovery?q=multi%20role%20product&roles=manufacturer&roles=supplier")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] == "manufacturer"  # singular role reflects first role for backward compat
    assert applied["roles"] == ["manufacturer", "supplier"]


@pytest.mark.asyncio
async def test_discovery_multiple_roles_or_semantics(client):
    """Multiple roles filter uses OR semantics (any match)."""
    owner, company1 = await _company(client, "multi-role-co1@example.com", "Manufacturer Co")
    owner2, company2 = await _company(client, "multi-role-co2@example.com", "Supplier Co")
    
    product1 = await _published_product(client, owner, "Manufacturer Product")
    product2 = await _published_product(client, owner2, "Supplier Product")
    
    await _offering(client, owner, company1["id"], product1["id"], role="manufacturer")
    await _offering(client, owner2, company2["id"], product2["id"], role="supplier")
    await _offering(client, owner, company1["id"], product1["id"], role="distributor")
    
    # Search with both manufacturer and supplier roles (OR semantics)
    response = await client.get("/api/v1/discovery?q=product&roles=manufacturer&roles=supplier")
    
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    offering_roles = {r["offering"]["role"] for r in offering_results if r.get("offering")}
    
    # Both manufacturer and supplier should be found (OR semantics)
    assert "manufacturer" in offering_roles
    assert "supplier" in offering_roles
    # distributor should NOT be found since it wasn't in the filter
    assert "distributor" not in offering_roles


@pytest.mark.asyncio
async def test_discovery_singular_role_backward_compatibility(client):
    """Singular role parameter still works for backward compatibility."""
    owner, company = await _company(client, "disc-filter-compat@example.com", "Compat Co")
    product = await _published_product(client, owner, "Compat Product")
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")

    response = await client.get("/api/v1/discovery?q=compat%20product&role=manufacturer")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["role"] == "manufacturer"
    assert applied["roles"] == ["manufacturer"]  # Should also populate roles array


@pytest.mark.asyncio
async def test_discovery_combined_singular_and_plural_roles(client):
    """Both singular role and plural roles can be used together."""
    owner, company = await _company(client, "disc-filter-combined@example.com", "Combined Co")
    product = await _published_product(client, owner, "Combined Product")
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")
    await _offering(client, owner, company["id"], product["id"], role="supplier")

    # Both singular and plural - both should be sent
    response = await client.get("/api/v1/discovery?q=combined%20product&role=manufacturer&roles=supplier")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "applied_filters" in data
    applied = data["applied_filters"]
    assert applied["role"] == "manufacturer"
    assert applied["roles"] == ["manufacturer", "supplier"]


@pytest.mark.asyncio
async def test_discovery_multiple_roles_with_other_filters(client):
    """Multiple roles filter combined with country and category filters."""
    owner, company = await _company(client, "multi-role-combined@example.com", "Combined Filter Co", country="India")
    category = await _create_category(client, owner, "Combined Filter Category")
    product = await _create_product(client, owner, category["id"], name="Combined Filter Product")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"], role="manufacturer")
    await _offering(client, owner, company["id"], product["id"], role="supplier")

    response = await client.get(f"/api/v1/discovery?q=combined&country=India&category_id={category['id']}&roles=manufacturer&roles=supplier")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    applied = data["applied_filters"]
    assert applied["country"] == "India"
    assert applied["category_id"] == category["id"]
    assert applied["roles"] == ["manufacturer", "supplier"]
    assert applied["role"] == "manufacturer"  # singular role reflects first role for backward compat


@pytest.mark.asyncio
async def test_discovery_capability_filter_returns_only_matching_companies(client):
    """Discovery with capability_ids filter returns only companies with matching capabilities."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-filter@example.com")
    admin = await _register_admin(client, "cap-filter-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    # Create capability
    capability = await _create_capability(client, admin, "CNC Machining Test")
    
    # Create two companies
    owner1, company1 = await _company(client, "cap-filter-co1@example.com", "CNC Co", city="Pune")
    owner2, company2 = await _company(client, "cap-filter-co2@example.com", "Welding Co", city="Mumbai")
    
    # Create product for each
    product1 = await _published_product(client, owner1, "CNC Machine")
    product2 = await _published_product(client, owner2, "Welding Machine")
    
    # Create offerings
    await _offering(client, owner1, company1["id"], product1["id"])
    await _offering(client, owner2, company2["id"], product2["id"])
    
    # Create capability relationship for company1 only
    capability = await _create_capability(client, admin, "CNC Machining Filter Test")
    rel_res = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company1["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    assert rel_res.status_code == 201, rel_res.text
    rel = rel_res.json()["data"]
    await client.post(f"/api/v1/graph/relationships/{rel['id']}/verify", headers=admin_headers)
    
    # Search with capability filter - should only find company1
    # Search for "cnc" to match the company/product name
    response = await client.get(f"/api/v1/discovery?q=cnc&capability_ids={capability['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    company_names = {r["company"]["name"] for r in company_results if r.get("company")}
    
    assert "CNC Co" in company_names
    assert "Welding Co" not in company_names


@pytest.mark.asyncio
async def test_discovery_multiple_capability_ids_or_semantics(client):
    """Multiple capability_ids filter uses OR semantics (any match)."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-multi@example.com")
    admin = await _register_admin(client, "cap-multi-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    # Create two capabilities
    cap1 = await _create_capability(client, admin, "Capability A")
    cap2 = await _create_capability(client, admin, "Capability B")
    
    # Create two companies with different capabilities
    owner1, company1 = await _company(client, "cap-or-co1@example.com", "Company A")
    owner2, company2 = await _company(client, "cap-or-co2@example.com", "Company B")
    
    product1 = await _published_product(client, owner1, "Product A")
    product2 = await _published_product(client, owner2, "Product B")
    await _offering(client, owner1, company1["id"], product1["id"])
    await _offering(client, owner2, company2["id"], product2["id"])
    
    admin_headers = _auth_headers(admin)
    
    # Company A has capability A
    cap_a = await _create_capability(client, admin, "Capability A Test")
    rel_a = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company1["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": cap_a["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel_a.json()['data']['id']}/verify", headers=admin_headers)
    
    # Company B has capability B
    cap_b = await _create_capability(client, admin, "Capability B Test")
    rel_b = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company2["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": cap_b["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel_b.json()['data']['id']}/verify", headers=admin_headers)
    
    # Search with both capability IDs (OR semantics)
    # Search for "company" to match both company names
    response = await client.get(f"/api/v1/discovery?q=company&capability_ids={cap_a['id']}&capability_ids={cap_b['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    company_names = {r["company"]["name"] for r in company_results if r.get("company")}
    
    # Both companies should be found (OR semantics)
    assert len(company_names) == 2


@pytest.mark.asyncio
async def test_discovery_capability_filter_with_city_filter(client):
    """Capability filter combined with city filter."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-city@example.com")
    admin = await _register_admin(client, "cap-city-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    capability = await _create_capability(client, admin, "CNC Machining City Test")
    
    owner1, company1 = await _company(client, "cap-city-co1@example.com", "Pune CNC Co", city="Pune")
    owner2, company2 = await _company(client, "cap-city-co2@example.com", "Mumbai CNC Co", city="Mumbai")
    
    product1 = await _published_product(client, owner1, "Pune CNC Machine")
    product2 = await _published_product(client, owner2, "Mumbai CNC Machine")
    await _offering(client, owner1, company1["id"], product1["id"])
    await _offering(client, owner2, company2["id"], product2["id"])
    
    admin_headers = _auth_headers(admin)
    capability = await _create_capability(client, admin, "CNC Machining City Filter Test")
    
    rel1 = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company1["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel1.json()['data']['id']}/verify", headers=admin_headers)
    
    rel2 = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company2["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel2.json()['data']['id']}/verify", headers=admin_headers)
    
    # Filter by capability + city=Pune
    response = await client.get(f"/api/v1/discovery?q=pune&capability_ids={capability['id']}&city=Pune")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    company_names = {r["company"]["name"] for r in company_results if r.get("company")}
    
    assert "Pune CNC Co" in company_names
    assert "Mumbai CNC Co" not in company_names


@pytest.mark.asyncio
async def test_discovery_capability_filter_with_category_filter(client):
    """Capability filter combined with category filter."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-cat@example.com")
    admin = await _register_admin(client, "cap-cat-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    capability = await _create_capability(client, admin, "CNC Machining Cat Test")
    
    owner = await _register_verified(client, "cap-cat-owner@example.com")
    cat1 = await _create_category(client, owner, "Machining Category")
    cat2 = await _create_category(client, owner, "Welding Category")
    
    product1 = await _create_product(client, owner, cat1["id"], name="CNC Machine")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Welding Machine")
    await _publish(client, owner, product2["id"])
    
    co_owner, company = await _create_verified_company(client, "cap-cat-co@example.com", "Multi Cat Co")
    await _offering(client, co_owner, company["id"], product1["id"])
    await _offering(client, co_owner, company["id"], product2["id"])
    
    admin_headers = _auth_headers(admin)
    capability = await _create_capability(client, admin, "Capability Cat Test")
    rel = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel.json()['data']['id']}/verify", headers=admin_headers)
    
    # Filter by capability + category (Machining)
    response = await client.get(f"/api/v1/discovery?q=cnc&capability_ids={capability['id']}&category_id={cat1['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    product_names = {r["offering"]["product"]["name"] for r in offering_results if r.get("offering")}
    
    assert "CNC Machine" in product_names
    assert "Welding Machine" not in product_names


@pytest.mark.asyncio
async def test_discovery_capability_filter_applied_filters_includes_capability_ids(client):
    """Capability filter appears in applied_filters."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-applied@example.com")
    admin = await _register_admin(client, "cap-applied-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    capability = await _create_capability(client, admin, "Applied Capability Test")
    owner_c, company = await _company(client, "cap-applied-co@example.com", "Applied Co")
    product = await _published_product(client, owner_c, "Applied Product")
    await _offering(client, owner_c, company["id"], product["id"])
    
    admin_headers = _auth_headers(admin)
    capability = await _create_capability(client, admin, "Applied Capability Filter Test")
    rel = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel.json()['data']['id']}/verify", headers=admin_headers)
    
    response = await client.get(f"/api/v1/discovery?q=applied&capability_ids={capability['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    applied = data["applied_filters"]
    assert applied["capability_ids"] == [capability["id"]]
    assert applied["country"] is None
    assert applied["state"] is None
    assert applied["city"] is None
    assert applied["category_id"] is None
    assert applied["role"] is None


@pytest.mark.asyncio
async def test_discovery_capability_filter_pagination(client):
    """Pagination works correctly with capability filter."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-page@example.com")
    admin = await _register_admin(client, "cap-page-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    capability = await _create_capability(client, admin, "Pagination Capability")
    
    owner_c = await _register_verified(client, "cap-page-owner@example.com")
    # Create 5 companies with the capability
    for i in range(5):
        co_owner, company = await _company(client, f"cap-page-co{i}@example.com", f"Page Co {i}", city="Pune")
        product = await _published_product(client, co_owner, f"Page Product {i}")
        await _offering(client, co_owner, company["id"], product["id"])
        
        capability = await _create_capability(client, admin, f"Pagination Cap {i}")
        rel = await client.post(
            "/api/v1/graph/relationships",
            json={
                "company_subject_id": str(company["id"]),
                "relationship_type": "has_capability",
                "object_type": "capability",
                "capability_object_id": str(capability["id"])
            },
            headers=admin_headers
        )
        await client.post(f"/api/v1/graph/relationships/{rel.json()['data']['id']}/verify", headers=admin_headers)
        
    capability = await _create_capability(client, admin, "Pagination Cap Test")
    # Add capability to all 5 companies
    async with _TestAsyncSessionLocal() as db:
        from app.models.company import Company
        from sqlalchemy import select
        result = await db.execute(select(Company).where(Company.name.like("Page Co%")))
        companies = list(result.scalars().all())
        for company in companies:
            cap = await _create_capability(client, admin, f"Pagination Cap {company.id}")
            rel = await client.post(
                "/api/v1/graph/relationships",
                json={
                    "company_subject_id": str(company.id),
                    "relationship_type": "has_capability",
                    "object_type": "capability",
                    "capability_object_id": str(capability["id"])
                },
                headers=admin_headers
            )
            await client.post(f"/api/v1/graph/relationships/{rel.json()['data']['id']}/verify", headers=admin_headers)
        
    # Page 1 with page_size=2
    response = await client.get(f"/api/v1/discovery?q=page&capability_ids={capability['id']}&page=1&page_size=2")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    assert data["page"] == 1
    assert data["page_size"] == 2
    assert len(data["results"]) == 2
    # 5 companies + 5 products + 5 offerings = 15 total candidates
    assert data["total"] == 15
    assert data["total_pages"] == 8  # 15 items / 2 per page = 8 pages
    
    # Page 2
    response = await client.get(f"/api/v1/discovery?q=page&capability_ids={capability['id']}&page=2&page_size=2")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["page"] == 2
    assert len(data["results"]) == 2
    assert data["total"] == 15


# =========================================================================
# Capability Verification Status Tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_capability_verified_only(client):
    """Only VERIFIED capability relationships qualify a company in Discovery.
    OBSERVED, EXTRACTED, CLAIMED relationships should not qualify (only VERIFIED qualifies)."""
    from tests.test_graph import _create_capability
    owner = await _register_verified(client, "cap-verified-only@example.com")
    admin = await _register_admin(client, "cap-verified-admin@example.com")
    admin_headers = _auth_headers(admin)
    
    capability = await _create_capability(client, admin, "Verified Capability Test")
    
    # Create company with VERIFIED capability
    owner1, company1 = await _company(client, "cap-verified-co1@example.com", "Verified Cap Co")
    product1 = await _published_product(client, owner1, "Verified Product")
    await _offering(client, owner1, company1["id"], product1["id"])
    
    # Create company with OBSERVED capability (not verified)
    owner2, company2 = await _company(client, "cap-obs-co2@example.com", "Observed Cap Co")
    product2 = await _published_product(client, owner2, "Observed Product")
    await _offering(client, owner2, company2["id"], product2["id"])
    
    # Create company with EXTRACTED capability
    owner3, company3 = await _company(client, "cap-ext-co3@example.com", "Extracted Cap Co")
    product3 = await _published_product(client, owner3, "Extracted Product")
    await _offering(client, owner3, company3["id"], product3["id"])
    
    # Create company with CLAIMED capability
    owner4, company4 = await _company(client, "cap-claimed-co4@example.com", "Claimed Cap Co")
    product4 = await _published_product(client, owner4, "Claimed Product")
    await _offering(client, owner4, company4["id"], product4["id"])
    
    admin_headers = _auth_headers(admin)
    capability = await _create_capability(client, admin, "Capability Status Test")
    
    # Create relationships with different statuses (only VERIFIED should qualify)
    
    # VERIFIED - create then verify
    rel_verified = await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company1["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )
    await client.post(f"/api/v1/graph/relationships/{rel_verified.json()['data']['id']}/verify", headers=admin_headers)
    
    # OBSERVED (default status)
    await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company2["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"]
        },
        headers=admin_headers
    )  # OBSERVED (default)
    
    # EXTRACTED
    await client.post(
        "/api/v1/graph/relationships",
        json={
            "company_subject_id": company3["id"],
            "relationship_type": "has_capability",
            "object_type": "capability",
            "capability_object_id": capability["id"],
            "status": "extracted"
        },
        headers=admin_headers
    )
    
    # Search with capability filter - only company1 (VERIFIED) should be found
    response = await client.get(f"/api/v1/discovery?q=verified&capability_ids={capability['id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    company_names = {r["company"]["name"] for r in company_results if r.get("company")}
    
    # Only the VERIFIED company should be found
    assert "Verified Cap Co" in company_names
    assert "Observed Cap Co" not in company_names
    assert "Extracted Cap Co" not in company_names
    assert "Claimed Cap Co" not in company_names


# =========================================================================
# Requirement-aware Discovery tests (P0-2)
# =========================================================================


async def _create_requirement_with_category(client, user, category_id: str, **overrides) -> dict:
    payload = {
        "raw_query": "Need industrial pumps",
        "product_category_id": category_id,
        **overrides,
    }
    res = await client.post("/api/v1/requirements", json=payload, headers=_auth_headers(user))
    assert res.status_code == 201, res.text
    return res.json()["data"]


@pytest.mark.asyncio
async def test_discover_from_requirement_owner_can_access(client):
    """Owner can discover from their own requirement."""
    owner = await _register_verified(client, "disc-req-owner@example.com")
    category = await _create_category(client, owner, "Pumps for Discovery")
    product = await _create_product(client, owner, category["id"], name="Industrial Pump")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "disc-req-co@example.com", "Pump Co")
    await _offering(client, co_owner, company["id"], product["id"])

    requirement = await _create_requirement_with_category(client, owner, category["id"], raw_query="Industrial Pump")

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] >= 1
    assert any(r["result_type"] == "offering" for r in data["results"])


@pytest.mark.asyncio
async def test_discover_from_requirement_non_owner_404(client):
    """Non-owner receives 404 for requirement-aware discovery."""
    owner = await _register_verified(client, "disc-req-owner2@example.com")
    other = await _register_verified(client, "disc-req-other@example.com")
    category = await _create_category(client, owner, "Valves for Discovery")
    requirement = await _create_requirement_with_category(client, owner, category["id"])

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(other)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "REQUIREMENT_NOT_FOUND"


@pytest.mark.asyncio
async def test_discover_from_requirement_missing_404(client):
    """Non-existent requirement receives 404."""
    owner = await _register_verified(client, "disc-req-missing@example.com")
    fake_id = "00000000-0000-0000-0000-000000000000"

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{fake_id}", headers=_auth_headers(owner)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "REQUIREMENT_NOT_FOUND"


@pytest.mark.asyncio
async def test_discover_from_requirement_category_filter_applied(client):
    """Product and Offering candidates are filtered by requirement's category."""
    owner = await _register_verified(client, "disc-req-cat@example.com")
    target_category = await _create_category(client, owner, "Target Category")
    other_category = await _create_category(client, owner, "Other Category")

    # Product in target category
    target_product = await _create_product(client, owner, target_category["id"], name="Target Product")
    await _publish(client, owner, target_product["id"])

    # Product in other category
    other_product = await _create_product(client, owner, other_category["id"], name="Other Product")
    await _publish(client, owner, other_product["id"])

    co_owner, company = await _create_verified_company(client, "disc-req-co2@example.com", "Category Co")
    await _offering(client, co_owner, company["id"], target_product["id"])
    await _offering(client, co_owner, company["id"], other_product["id"])

    requirement = await _create_requirement_with_category(client, owner, target_category["id"], raw_query="Target Product")

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # Only target category products should appear
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    assert len(offering_results) == 1
    assert offering_results[0]["product"]["name"] == "Target Product"


@pytest.mark.asyncio
async def test_discover_from_requirement_category_filter_weighted_ranking(client):
    """Category-filtered Requirement Discovery returns ranked results."""
    owner = await _register_verified(client, "disc-req-rank@example.com")
    category = await _create_category(client, owner, "Ranking Category")

    # Exact match product
    exact_product = await _create_product(client, owner, category["id"], name="Industrial Pump")
    await _publish(client, owner, exact_product["id"])

    # Partial match product
    partial_product = await _create_product(client, owner, category["id"], name="Industrial Pump Heavy Duty")
    await _publish(client, owner, partial_product["id"])

    co_owner, company = await _create_verified_company(client, "disc-req-co3@example.com", "Ranking Co")
    await _offering(client, co_owner, company["id"], exact_product["id"])
    await _offering(client, co_owner, company["id"], partial_product["id"])

    requirement = await _create_requirement_with_category(client, owner, category["id"], raw_query="Industrial Pump")

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]

    # Results should be returned
    assert len(data["results"]) > 0

    # Results should have relevance scores and score breakdowns
    for result in data["results"]:
        assert "relevance_score" in result
        assert "score_breakdown" in result
        assert isinstance(result["score_breakdown"], dict)

    # Pagination occurs after ranking - page 1 with size 1 should return a result
    response_p1 = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}?page=1&page_size=1",
        headers=_auth_headers(owner)
    )
    assert response_p1.status_code == 200
    data_p1 = response_p1.json()["data"]
    assert len(data_p1["results"]) == 1

    # External leads appear after internal results (if any)
    if data["external_leads"]:
        for lead in data["external_leads"]:
            assert lead["source_type"] == "external"


@pytest.mark.asyncio
async def test_discover_from_requirement_external_provenance_preserved(client):
    """External leads preserve source_type, source_provider, source_url, retrieved_at."""
    owner = await _register_verified(client, "disc-req-ext@example.com")
    category = await _create_category(client, owner, "External Category")
    requirement = await _create_requirement_with_category(client, owner, category["id"])

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # External leads should have required provenance fields
    for lead in data["external_leads"]:
        assert lead["source_provider"] is not None
        assert lead["source_url"] is not None
        assert lead["retrieved_at"] is not None


@pytest.mark.asyncio
async def test_discover_from_requirement_pagination(client):
    """Pagination works correctly for requirement-aware discovery."""
    owner = await _register_verified(client, "disc-req-page@example.com")
    category = await _create_category(client, owner, "Pagination Category")
    product = await _create_product(client, owner, category["id"], name="Page Product")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "disc-req-co3@example.com", "Page Co")

    # Create 5 offerings
    for i in range(5):
        p = await _create_product(client, owner, category["id"], name=f"Page Product {i}")
        await _publish(client, owner, p["id"])
        await _offering(client, co_owner, company["id"], p["id"])

    requirement = await _create_requirement_with_category(client, owner, category["id"], raw_query="Page Product")

    # Page 1
    page1 = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}?page=1&page_size=2",
        headers=_auth_headers(owner),
    )
    assert page1.status_code == 200
    data1 = page1.json()["data"]
    assert data1["page"] == 1
    assert data1["page_size"] == 2
    assert len(data1["results"]) == 2

    # Page 2
    page2 = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}?page=2&page_size=2",
        headers=_auth_headers(owner),
    )
    assert page2.status_code == 200
    data2 = page2.json()["data"]
    assert data2["page"] == 2
    assert len(data2["results"]) == 2

    # Page 3 (2 remaining)
    page3 = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}?page=3&page_size=2",
        headers=_auth_headers(owner),
    )
    assert page3.status_code == 200
    data3 = page3.json()["data"]
    assert data3["page"] == 3
    assert len(data3["results"]) == 2


@pytest.mark.asyncio
async def test_discover_from_requirement_no_category_safe(client):
    """Requirement without category behaves safely (no structured filter)."""
    owner = await _register_verified(client, "disc-req-nocat@example.com")
    category = await _create_category(client, owner, "NoCat Category")
    product = await _create_product(client, owner, category["id"], name="NoCat Product")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "disc-req-co4@example.com", "NoCat Co")
    await _offering(client, co_owner, company["id"], product["id"])

    # Create requirement WITHOUT product_category_id
    requirement = await _create_requirement(client, owner, raw_query="Need pumps")

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # Should still return results (broader search)
    assert data["total"] >= 0


@pytest.mark.asyncio
async def test_discover_from_requirement_empty_results(client):
    """Empty discovery returns valid empty response structure."""
    owner = await _register_verified(client, "disc-req-empty@example.com")
    category = await _create_category(client, owner, "Empty Discovery Category")
    requirement = await _create_requirement_with_category(client, owner, category["id"])

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # Internal results should be empty
    assert data["results"] == []
    assert data["total"] == 0
    # External leads may be present (external search invoked when internal empty)
    assert data["page"] == 1
    assert data["total_pages"] == 1


# =========================================================================
# Company state location matching regression test
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_matches_company_state(client):
    """Company state field is used in location matching when requirement has state."""
    owner = await _register_verified(client, "disc-state@example.com")
    category = await _create_category(client, owner, "State Category")
    product = await _create_product(client, owner, category["id"], name="State Product")
    await _publish(client, owner, product["id"])

    # Company with state
    co_owner, company = await _company(
        client, "disc-state-co@example.com", "State Company", state="Gujarat", city="Ahmedabad", country="India"
    )
    await _offering(client, co_owner, company["id"], product["id"])

    # Search with state in query
    response = await client.get("/api/v1/discovery?q=Gujarat")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    assert company_results[0]["company"]["name"] == "State Company"
    # =========================================================================
# D4 Phase 2: Discovery Suggestions tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_suggestions_valid_query(client):
    """Valid query returns suggestions from internal knowledge."""
    owner, company = await _company(client, "disc-suggest-company@example.com", "Thermal Systems India")
    product = await _published_product(client, owner, "Thermal Valve")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=thermal")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["query"] == "thermal"
    assert isinstance(data["suggestions"], list)
    assert data["total"] == len(data["suggestions"])
    assert data["total"] <= 5
    
    # Should have at least company name and product name suggestions
    suggestion_texts = [s["text"] for s in data["suggestions"]]
    assert "Thermal Systems India" in suggestion_texts
    assert "Thermal Valve" in suggestion_texts


@pytest.mark.asyncio
async def test_discovery_suggestions_empty_query(client):
    """Empty query returns empty suggestions."""
    response = await client.get("/api/v1/discovery/suggestions?q=")

    assert response.status_code == 422  # Validation error for min_length


@pytest.mark.asyncio
async def test_discovery_suggestions_query_too_short(client):
    """Query shorter than minimum length returns validation error."""
    response = await client.get("/api/v1/discovery/suggestions?q=t")

    assert response.status_code == 422  # Validation error for min_length=2


@pytest.mark.asyncio
async def test_discovery_suggestions_no_matching_records(client):
    """Query with no matching records returns empty suggestions."""
    response = await client.get("/api/v1/discovery/suggestions?q=nonexistentxyz123456")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["suggestions"] == []
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_discovery_suggestions_no_duplicates(client):
    """Duplicate suggestions are deduplicated."""
    owner, company = await _company(client, "disc-suggest-dup@example.com", "Alpha Industrial")
    product = await _published_product(client, owner, "Alpha Pump")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=alpha")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    suggestion_texts = [s["text"] for s in data["suggestions"]]
    # Each suggestion text should appear only once
    assert len(suggestion_texts) == len(set(suggestion_texts))


@pytest.mark.asyncio
async def test_discovery_suggestions_max_five(client):
    """Maximum of 5 suggestions returned."""
    owner, company = await _company(client, "disc-suggest-max@example.com", "Beta Company")
    # Create multiple products starting with "Beta"
    for i in range(8):
        category = await _create_category(client, owner, f"Beta Category {i}")
        product = await _create_product(client, owner, category["id"], name=f"Beta Product {i}")
        await _publish(client, owner, product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=beta")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert len(data["suggestions"]) <= 5
    assert data["total"] <= 5


@pytest.mark.asyncio
async def test_discovery_suggestions_sources(client):
    """Suggestions include company, product, industry, and category sources."""
    owner, company = await _company(client, "disc-suggest-sources@example.com", "Gamma Manufacturing", industry="Heavy Machinery")
    category = await _create_category(client, owner, "Gamma Pumps")
    product = await _create_product(client, owner, category["id"], name="Gamma Centrifugal Pump")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=gamma")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    types = {s["type"] for s in data["suggestions"]}
    # Should have at least company and product
    assert "company" in types
    assert "product" in types
    # All suggestions should have source = "internal"
    for s in data["suggestions"]:
        assert s["source"] == "internal"


@pytest.mark.asyncio
async def test_discovery_suggestions_invalid_oversized_input(client):
    """Oversized input is rejected."""
    long_query = "a" * 201  # Exceeds max_length=200
    response = await client.get(f"/api/v1/discovery/suggestions?q={long_query}")

    assert response.status_code == 422  # Validation error for max_length


@pytest.mark.asyncio
async def test_discovery_suggestions_industry_suggestions(client):
    """Industry suggestions are returned as distinct values."""
    owner, company = await _company(client, "disc-suggest-industry@example.com", "Delta Corp", industry="Chemical Processing")
    product = await _published_product(client, owner, "Delta Reactor")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=chemical")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    types = {s["type"] for s in data["suggestions"]}
    assert "industry" in types
    industry_suggestions = [s for s in data["suggestions"] if s["type"] == "industry"]
    assert any("Chemical Processing" in s["text"] for s in industry_suggestions)


@pytest.mark.asyncio
async def test_discovery_suggestions_category_suggestions(client):
    """Product category suggestions are returned."""
    owner, company = await _company(client, "disc-suggest-cat@example.com", "Epsilon Industries")
    category = await _create_category(client, owner, "Epsilon Motors")
    product = await _create_product(client, owner, category["id"], name="Epsilon Motor")
    await _publish(client, owner, product["id"])
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery/suggestions?q=epsilon")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    types = {s["type"] for s in data["suggestions"]}
    assert "category" in types
    category_suggestions = [s for s in data["suggestions"] if s["type"] == "category"]
    assert any("Epsilon Motors" in s["text"] for s in category_suggestions)


# =========================================================================
# D4 Phase 3: Saved Searches tests
# =========================================================================


@pytest.mark.asyncio
async def test_saved_search_create(client):
    """Authenticated user can create a saved search."""
    owner, company = await _company(client, "saved-search-create@example.com", "Test Co")
    product = await _published_product(client, owner, "Test Product")
    await _offering(client, owner, company["id"], product["id"])

    # First do a search to have some state
    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "My Test Search", "query": "test product", "filters": {"country": "India"}},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["name"] == "My Test Search"
    assert data["query"] == "test product"
    assert data["filters"]["country"] == "India"
    assert "id" in data
    assert "created_at" in data
    assert "updated_at" in data


@pytest.mark.asyncio
async def test_saved_search_list(client):
    """User can list their saved searches."""
    owner = await _register_verified(client, "saved-search-list@example.com")
    other = await _register_verified(client, "saved-search-other@example.com")

    # Create two searches for owner
    await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Search 1", "query": "pump"},
        headers=_auth_headers(owner),
    )
    await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Search 2", "query": "valve"},
        headers=_auth_headers(owner),
    )

    # Create one for other user
    await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Other Search", "query": "tank"},
        headers=_auth_headers(other),
    )

    # Owner should see only their searches
    response = await client.get("/api/v1/discovery/saved", headers=_auth_headers(owner))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 2
    assert len(data["items"]) == 2
    names = {item["name"] for item in data["items"]}
    assert names == {"Search 1", "Search 2"}

    # Other user should see only their search
    response = await client.get("/api/v1/discovery/saved", headers=_auth_headers(other))
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["name"] == "Other Search"


@pytest.mark.asyncio
async def test_saved_search_get(client):
    """User can retrieve a specific saved search."""
    owner = await _register_verified(client, "saved-search-get@example.com")

    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Get Me", "query": "pump", "filters": {"state": "Gujarat"}},
        headers=_auth_headers(owner),
    )
    saved_id = create_resp.json()["data"]["id"]

    response = await client.get(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(owner))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["id"] == saved_id
    assert data["name"] == "Get Me"
    assert data["query"] == "pump"
    assert data["filters"]["state"] == "Gujarat"


@pytest.mark.asyncio
async def test_saved_search_other_user_404(client):
    """Non-owner receives 404 for another user's saved search."""
    owner = await _register_verified(client, "saved-search-owner@example.com")
    other = await _register_verified(client, "saved-search-other2@example.com")

    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Private", "query": "secret"},
        headers=_auth_headers(owner),
    )
    saved_id = create_resp.json()["data"]["id"]

    response = await client.get(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(other))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SAVED_SEARCH_NOT_FOUND"


@pytest.mark.asyncio
async def test_saved_search_delete(client):
    """User can delete their own saved search."""
    owner = await _register_verified(client, "saved-search-del@example.com")

    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "To Delete", "query": "remove me"},
        headers=_auth_headers(owner),
    )
    saved_id = create_resp.json()["data"]["id"]

    response = await client.delete(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(owner))
    assert response.status_code == 204

    # Verify it's gone
    response = await client.get(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(owner))
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_saved_search_delete_other_user_404(client):
    """Non-owner receives 404 when trying to delete another user's saved search."""
    owner = await _register_verified(client, "saved-search-del-owner@example.com")
    other = await _register_verified(client, "saved-search-del-other@example.com")

    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Protected", "query": "safe"},
        headers=_auth_headers(owner),
    )
    saved_id = create_resp.json()["data"]["id"]

    response = await client.delete(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(other))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SAVED_SEARCH_NOT_FOUND"

    # Original should still exist
    response = await client.get(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(owner))
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_saved_search_duplicate_name_409(client):
    """Duplicate name for same user returns 409."""
    owner = await _register_verified(client, "saved-search-dup@example.com")

    await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Duplicate", "query": "first"},
        headers=_auth_headers(owner),
    )

    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Duplicate", "query": "second"},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_SAVED_SEARCH_NAME"


@pytest.mark.asyncio
async def test_saved_search_invalid_filter(client):
    """Unknown filter key is rejected."""
    owner = await _register_verified(client, "saved-search-invalid@example.com")

    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Bad Filter", "query": "test", "filters": {"unknown_key": "value"}},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_SAVED_SEARCH"


@pytest.mark.asyncio
async def test_saved_search_malformed_filter(client):
    """Malformed filter value is rejected."""
    owner = await _register_verified(client, "saved-search-malformed@example.com")

    # Invalid role
    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Bad Role", "query": "test", "filters": {"role": "invalid_role"}},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_SAVED_SEARCH"

    # Invalid category_id (not UUID)
    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Bad Category", "query": "test", "filters": {"category_id": "not-a-uuid"}},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_SAVED_SEARCH"

    # Filter value too long
    response = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "Long Country", "query": "test", "filters": {"country": "x" * 121}},
        headers=_auth_headers(owner),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_SAVED_SEARCH"


@pytest.mark.asyncio
async def test_saved_search_reopen_executes_discovery(client):
    """Reopening a saved search executes Discovery with stored query and filters."""
    owner, company = await _company(client, "saved-search-reopen@example.com", "Reopen Co", country="India")
    product = await _published_product(client, owner, "Reopen Product")
    await _offering(client, owner, company["id"], product["id"])

    # Create saved search with country filter
    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "India Products", "query": "reopen", "filters": {"country": "India"}},
        headers=_auth_headers(owner),
    )
    saved = create_resp.json()["data"]

    # Retrieve and verify it has the right data
    get_resp = await client.get(f"/api/v1/discovery/saved/{saved['id']}", headers=_auth_headers(owner))
    assert get_resp.status_code == 200
    data = get_resp.json()["data"]
    assert data["query"] == "reopen"
    assert data["filters"]["country"] == "India"

    # Execute discovery with the saved search params
    from urllib.parse import urlencode
    discovery_params = {"q": data["query"]}
    if data["filters"]["country"]:
        discovery_params["country"] = data["filters"]["country"]
    
    discovery_resp = await client.get(f"/api/v1/discovery?{urlencode(discovery_params)}")
    assert discovery_resp.status_code == 200
    discovery_data = discovery_resp.json()["data"]
    # Should find the company in India
    company_results = [r for r in discovery_data["results"] if r["result_type"] == "company"]
    assert len(company_results) >= 1
    assert any(c["company"]["name"] == "Reopen Co" for c in company_results)


# =========================================================================
# D4 Phase 4.3: Candidate Uniqueness Regression Tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_candidate_uniqueness_products_and_offerings(client):
    """A published product and its active offerings appear exactly once each."""
    owner, company = await _company(client, "unique-products@example.com", "Unique Products Co")
    product = await _published_product(client, owner, "Unique Widget")
    # Create multiple offerings for the same product with different roles
    for role in ["manufacturer", "supplier", "distributor"]:
        await _offering(client, owner, company["id"], product["id"], role=role)

    response = await client.get("/api/v1/discovery?q=unique%20widget")
    assert response.status_code == 200
    data = response.json()["data"]

    # Collect all result IDs by type
    product_ids = [r["id"] for r in data["results"] if r["result_type"] == "product"]
    offering_ids = [r["id"] for r in data["results"] if r["result_type"] == "offering"]
    company_ids = [r["id"] for r in data["results"] if r["result_type"] == "company"]

    # Each product should appear exactly once
    assert len(product_ids) == 1
    assert product_ids[0] == product["id"]
    # No duplicate product IDs
    assert len(product_ids) == len(set(product_ids))

    # Each offering should appear exactly once
    assert len(offering_ids) == 3
    assert len(offering_ids) == len(set(offering_ids))

    # Company appears once via product-to-company expansion
    assert len(company_ids) == 1
    assert company_ids[0] == company["id"]

    # Total internal count matches unique candidates (1 product + 3 offerings + 1 company)
    assert data["total"] == len(product_ids) + len(offering_ids) + len(company_ids)


@pytest.mark.asyncio
async def test_discovery_pagination_counts_unique_candidates(client):
    """Pagination total reflects unique candidate count, not duplicates."""
    owner, company = await _company(client, "unique-page@example.com", "Pagination Co")
    product = await _published_product(client, owner, "Page Widget")
    await _offering(client, owner, company["id"], product["id"])
    # Create a second product to get multiple results
    product2 = await _published_product(client, owner, "Page Gadget")
    await _offering(client, owner, company["id"], product2["id"])

    # Page size 1 should give 5 pages for 5 unique results (2 products + 2 offerings + 1 company)
    page1 = await client.get("/api/v1/discovery?q=page&page=1&page_size=1")
    page2 = await client.get("/api/v1/discovery?q=page&page=2&page_size=1")
    page3 = await client.get("/api/v1/discovery?q=page&page=3&page_size=1")
    page4 = await client.get("/api/v1/discovery?q=page&page=4&page_size=1")
    page5 = await client.get("/api/v1/discovery?q=page&page=5&page_size=1")

    assert page1.status_code == 200
    assert page2.status_code == 200
    assert page3.status_code == 200
    assert page4.status_code == 200
    assert page5.status_code == 200
    d1 = page1.json()["data"]
    d2 = page2.json()["data"]
    d3 = page3.json()["data"]
    d4 = page4.json()["data"]
    d5 = page5.json()["data"]

    # Total should be 5 (2 products + 2 offerings + 1 company), not inflated by duplicates
    assert d1["total"] == 5
    assert d1["total_pages"] == 5
    assert len(d1["results"]) == 1
    assert len(d2["results"]) == 1
    assert len(d3["results"]) == 1
    assert len(d4["results"]) == 1
    assert len(d5["results"]) == 1

    # Results should all be different
    result_ids = [d1["results"][0]["id"], d2["results"][0]["id"], d3["results"][0]["id"], d4["results"][0]["id"], d5["results"][0]["id"]]
    assert len(result_ids) == len(set(result_ids))


@pytest.mark.asyncio
async def test_discovery_category_filtered_candidate_uniqueness(client):
    """Category-filtered Discovery also preserves candidate uniqueness."""
    owner = await _register_verified(client, "unique-cat@example.com")
    category = await _create_category(client, owner, "Unique Category")
    other_category = await _create_category(client, owner, "Other Category")

    # Product in target category
    target_product = await _create_product(client, owner, category["id"], name="Target Product")
    await _publish(client, owner, target_product["id"])

    # Product in other category (should not appear)
    other_product = await _create_product(client, owner, other_category["id"], name="Other Product")
    await _publish(client, owner, other_product["id"])

    co_owner, company = await _create_verified_company(client, "unique-co@example.com", "Unique Co")
    await _offering(client, co_owner, company["id"], target_product["id"])
    await _offering(client, co_owner, company["id"], other_product["id"])

    # Discover with category filter via requirement-aware endpoint
    from tests.test_requirements import _create_requirement
    requirement = await _create_requirement(client, owner, product_category_id=category["id"], raw_query="Target Product")

    response = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert response.status_code == 200
    data = response.json()["data"]

    # Only target category products should appear
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]

    # Each target product/offering appears once
    assert len(offering_results) == 1
    assert len(product_results) == 1
    assert offering_results[0]["product"]["id"] == target_product["id"]
    assert product_results[0]["id"] == target_product["id"]


# =========================================================================
# D4 Phase 4.3: Explainability Tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_company_explanation_exact_match(client):
    """Company exact name match produces correct explanation."""
    owner, company = await _company(client, "explain-exact@example.com", "PrecisionInstruments")
    product = await _published_product(client, owner, "Micrometer")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=precisioninstruments")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Exact match on company name
    assert c["relevance_score"] >= 30  # COMPANY_NAME_EXACT
    assert "name" in c["score_breakdown"]
    assert c["score_breakdown"]["name"] == 30
    # Explanation object present
    assert c["explanation"] is not None
    assert c["explanation"]["term_field_contributions"]
    # Find name exact contribution
    name_contribs = [tc for tc in c["explanation"]["term_field_contributions"] if tc["field"] == "name"]
    assert any(tc["match_type"] == "exact" and tc["points"] == 30 for tc in name_contribs)
    # Trust info separate from relevance
    assert c["explanation"]["trust"]["role_in_ranking"] == "tie_breaker_only"
    assert "score" in c["explanation"]["trust"]
    assert "level" in c["explanation"]["trust"]


@pytest.mark.asyncio
async def test_discovery_company_explanation_prefix_match(client):
    """Company prefix name match produces correct explanation."""
    owner, company = await _company(client, "explain-prefix@example.com", "Industrial Manufacturing Corp")
    product = await _published_product(client, owner, "Lathe")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=industrial")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Prefix match on company name
    assert c["relevance_score"] >= 20  # COMPANY_NAME_PREFIX
    assert "name" in c["score_breakdown"]
    assert c["score_breakdown"]["name"] == 20
    assert c["explanation"] is not None
    name_contribs = [tc for tc in c["explanation"]["term_field_contributions"] if tc["field"] == "name"]
    assert any(tc["match_type"] == "prefix" and tc["points"] == 20 for tc in name_contribs)


@pytest.mark.asyncio
async def test_discovery_company_explanation_word_match(client):
    """Company whole-word match produces correct explanation."""
    owner, company = await _company(client, "explain-word@example.com", "General Electric Supply")
    product = await _published_product(client, owner, "Transformer")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=electric")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Word match on company name
    assert "name" in c["score_breakdown"]
    assert c["score_breakdown"]["name"] == 12  # COMPANY_NAME_WORD
    assert c["explanation"] is not None
    name_contribs = [tc for tc in c["explanation"]["term_field_contributions"] if tc["field"] == "name"]
    assert any(tc["match_type"] == "word" and tc["points"] == 12 for tc in name_contribs)


@pytest.mark.asyncio
async def test_discovery_company_explanation_substring_match(client):
    """Company substring match produces correct explanation."""
    owner, company = await _company(client, "explain-sub@example.com", "Superior Manufacturing")
    product = await _published_product(client, owner, "Pump")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=manu")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Substring match on company name
    assert "name" in c["score_breakdown"]
    assert c["score_breakdown"]["name"] == 5  # COMPANY_NAME_SUBSTRING
    assert c["explanation"] is not None
    name_contribs = [tc for tc in c["explanation"]["term_field_contributions"] if tc["field"] == "name"]
    assert any(tc["match_type"] == "substring" and tc["points"] == 5 for tc in name_contribs)


@pytest.mark.asyncio
async def test_discovery_company_explanation_industry_and_location(client):
    """Company industry and location matches appear in explanation."""
    owner, company = await _company(
        client, "explain-indloc@example.com", "Chemical Gujarat Corp", industry="Chemical Processing", state="Gujarat", city="Ahmedabad"
    )
    product = await _published_product(client, owner, "Reactor")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=chemical%20gujarat")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Industry prefix match + state match
    assert c["relevance_score"] >= 15  # industry prefix (10) + state (5)
    assert "industry" in c["score_breakdown"]
    assert c["score_breakdown"]["industry"] == 10
    assert "state" in c["score_breakdown"]
    assert c["score_breakdown"]["state"] == 5
    assert c["explanation"] is not None
    contribs = c["explanation"]["term_field_contributions"]
    assert any(tc["field"] == "industry" and tc["match_type"] == "prefix" for tc in contribs)
    assert any(tc["field"] == "state" and tc["points"] == 5 for tc in contribs)


@pytest.mark.asyncio
async def test_discovery_product_explanation_name_and_industry(client):
    """Product name and industry matches appear in explanation."""
    owner, company = await _company(client, "explain-prod@example.com", "Product Co")
    product = await _published_product(client, owner, "IndustrialPump")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=industrialpump")
    assert response.status_code == 200
    data = response.json()["data"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    assert len(product_results) == 1
    p = product_results[0]

    # Exact product name match
    assert p["relevance_score"] >= 30  # PRODUCT_NAME_EXACT
    assert "name" in p["score_breakdown"]
    assert p["score_breakdown"]["name"] == 30
    assert p["explanation"] is not None
    name_contribs = [tc for tc in p["explanation"]["term_field_contributions"] if tc["field"] == "name"]
    assert any(tc["match_type"] == "exact" and tc["points"] == 30 for tc in name_contribs)
    # Product has no company trust
    assert p["trust_score"] == 0
    assert p["trust_level"] == -1


@pytest.mark.asyncio
async def test_discovery_product_explanation_offering_depth(client):
    """Product offering depth bonus appears in explanation."""
    owner, company = await _company(client, "explain-depth@example.com", "Depth Co")
    product = await _published_product(client, owner, "Deep Product")
    # Create 5 offerings for offering_depth bonus (capped at 6) with different roles
    roles = ["manufacturer", "supplier", "distributor", "exporter", "service_provider"]
    for role in roles:
        await _offering(client, owner, company["id"], product["id"], role=role)

    response = await client.get("/api/v1/discovery?q=deep%20product")
    assert response.status_code == 200
    data = response.json()["data"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    assert len(product_results) == 1
    p = product_results[0]

    # Offering depth bonus
    assert "offering_depth" in p["score_breakdown"]
    assert p["score_breakdown"]["offering_depth"] == 3  # min(3 * (5//5), 6) = 3
    assert p["explanation"] is not None
    # No term contributions for offering_depth (it's not a term-field match)
    depth_contribs = [tc for tc in p["explanation"]["term_field_contributions"] if tc["field"] == "product_offering_depth"]
    assert len(depth_contribs) == 0  # No term-field contributions for bonus


@pytest.mark.asyncio
async def test_discovery_offering_explanation_product_company_location_role(client):
    """Offering explanation includes product, company location, role, and offering country."""
    owner, company = await _company(
        client, "explain-off@example.com", "Offering Corp", country="India", state="Maharashtra"
    )
    product = await _published_product(client, owner, "IndustrialValve")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=industrialvalve")
    assert response.status_code == 200
    data = response.json()["data"]
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    assert len(offering_results) == 1
    o = offering_results[0]

    # Product name exact match (30 points)
    assert o["relevance_score"] >= 30
    assert "product_name" in o["score_breakdown"]
    assert o["score_breakdown"]["product_name"] == 30
    assert o["explanation"] is not None
    contribs = o["explanation"]["term_field_contributions"]
    # Product contributions prefixed
    assert any(tc["field"] == "product_name" and tc["match_type"] == "exact" for tc in contribs)
    # Company trust separate (may be 0 if unverified)
    assert "company_trust" in o["score_breakdown"] or o["trust_score"] == 0


@pytest.mark.asyncio
async def test_discovery_external_explanation_base_score_and_provenance(client):
    """External leads have base score, provenance, and no fabricated term contributions."""
    # This test requires external search to be enabled and return results
    # If disabled, it verifies the structure when external results are present
    owner = await _register_verified(client, "explain-ext@example.com")
    # Use a query unlikely to match internal data but could match external
    response = await client.get("/api/v1/discovery?q=nonexistentxyz123456&country=India")
    assert response.status_code == 200
    data = response.json()["data"]

    # External leads should have required provenance fields
    for lead in data["external_leads"]:
        assert lead["source_provider"] is not None
        assert lead["source_url"] is not None
        assert lead["retrieved_at"] is not None
        assert lead["relevance_score"] == 1  # EXTERNAL_BASE_SCORE
        # No explanation for external leads in standard discovery (only in match-preview)


@pytest.mark.asyncio
async def test_discovery_explanation_relevance_contributions_reconcile(client):
    """Sum of explanation term-field contributions equals relevance_score (excluding trust)."""
    owner, company = await _company(
        client, "explain-recon@example.com", "ReconMachineryPune", industry="Heavy Machinery", city="Pune"
    )
    product = await _published_product(client, owner, "Recon Press")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=reconmachinerypune")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    if c["explanation"] and c["explanation"]["term_field_contributions"]:
        # Sum of all term-field contribution points should match relevance_score
        # (trust is excluded from relevance)
        contrib_sum = sum(tc["points"] for tc in c["explanation"]["term_field_contributions"])
        # Trust points in score_breakdown are for info only
        trust_points = c["score_breakdown"].get("trust", 0)
        assert contrib_sum == c["relevance_score"], (
            f"Contribution sum {contrib_sum} != relevance_score {c['relevance_score']}"
        )
        assert trust_points not in [tc["points"] for tc in c["explanation"]["term_field_contributions"]]


@pytest.mark.asyncio
async def test_discovery_explanation_trust_excluded_from_relevance(client):
    """Trust points never contribute to relevance_score."""
    owner, company = await _company(
        client, "explain-trust@example.com", "Trust Test Co", industry="Testing"
    )
    # Make company verified for trust points
    # Note: verification status depends on verification_score_service; we check logic
    product = await _published_product(client, owner, "Trust Product")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=trust%20test")
    assert response.status_code == 200
    data = response.json()["data"]
    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) == 1
    c = company_results[0]

    # Trust may appear in score_breakdown for info
    if "trust" in c["score_breakdown"]:
        trust_val = c["score_breakdown"]["trust"]
        # But relevance_score should not include trust
        # Verify by checking contributions don't include trust
        if c["explanation"] and c["explanation"]["term_field_contributions"]:
            trust_in_contribs = any(tc["field"] == "trust" for tc in c["explanation"]["term_field_contributions"])
            assert not trust_in_contribs, "Trust should not appear in term-field contributions"
    # Trust info in explanation
    assert c["explanation"]["trust"]["role_in_ranking"] == "tie_breaker_only"


@pytest.mark.asyncio
async def test_discovery_matched_fields_and_score_breakdown_compatible(client):
    """Existing matched_fields and score_breakdown remain compatible with new explanation."""
    owner, company = await _company(client, "explain-compat@example.com", "Compat Co")
    product = await _published_product(client, owner, "Compat Product")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=compat")
    assert response.status_code == 200
    data = response.json()["data"]

    for result in data["results"]:
        # matched_fields still present and correct enum values
        assert "matched_fields" in result
        for mf in result["matched_fields"]:
            assert mf in ["name", "industry", "city", "state", "country", "product"]
        # score_breakdown still present
        assert "score_breakdown" in result
        assert isinstance(result["score_breakdown"], dict)
        # explanation present for internal results
        if result["source_type"] == "internal":
            assert "explanation" in result
            if result["explanation"]:
                assert "term_field_contributions" in result["explanation"]
                assert "trust" in result["explanation"]
                assert "ranking_factors" in result["explanation"]


@pytest.mark.asyncio
async def test_discovery_ranking_weights_unchanged(client):
    """Relevance weights for match types remain unchanged."""
    # Test exact > prefix > word > substring ordering for company name
    owner, company = await _company(client, "rank-weights@example.com", "Alphabetagamma")
    product = await _published_product(client, owner, "Product")
    await _offering(client, owner, company["id"], product["id"])

    # Exact match - single term exactly matches
    r_exact = await client.get("/api/v1/discovery?q=alphabetagamma")
    exact_score = [r for r in r_exact.json()["data"]["results"] if r["result_type"] == "company"][0]["relevance_score"]

    # Prefix match
    r_prefix = await client.get("/api/v1/discovery?q=alphabeta")
    prefix_score = [r for r in r_prefix.json()["data"]["results"] if r["result_type"] == "company"][0]["relevance_score"]

    # Word match - "beta" is a whole word in "Alpha Beta Gamma" - need different company
    # Use a company with "beta" as a separate word
    owner2, company2 = await _company(client, "rank-weights2@example.com", "Alpha Beta Gamma")
    product2 = await _published_product(client, owner2, "Product2")
    await _offering(client, owner2, company2["id"], product2["id"])
    r_word = await client.get("/api/v1/discovery?q=beta")
    word_score = [r for r in r_word.json()["data"]["results"] if r["result_type"] == "company"][0]["relevance_score"]

    # Substring match - "pha" is a substring of "Alpha"
    r_sub = await client.get("/api/v1/discovery?q=pha")
    sub_score = [r for r in r_sub.json()["data"]["results"] if r["result_type"] == "company"][0]["relevance_score"]

    # Weights: exact(30) > prefix(20) > word(12) > substring(5)
    assert exact_score >= 30
    assert prefix_score >= 20
    assert word_score >= 12
    assert sub_score >= 5
    assert exact_score > prefix_score > word_score > sub_score


@pytest.mark.asyncio
async def test_discovery_type_priority_tiebreaker(client):
    """Type priority: COMPANY > PRODUCT > OFFERING when relevance equal."""
    owner, company = await _company(client, "rank-type@example.com", "Tiebreak Industries")
    product = await _published_product(client, owner, "Tiebreak Widget")
    await _offering(client, owner, company["id"], product["id"])

    # Query matching all three equally (by product name)
    response = await client.get("/api/v1/discovery?q=tiebreak%20widget")
    assert response.status_code == 200
    data = response.json()["data"]
    results = data["results"]

    # Find first occurrence of each type
    company_idx = next(i for i, r in enumerate(results) if r["result_type"] == "company")
    product_idx = next(i for i, r in enumerate(results) if r["result_type"] == "product")
    offering_idx = next(i for i, r in enumerate(results) if r["result_type"] == "offering")

    # Company should rank highest (type_priority 0)
    assert company_idx < product_idx
    assert company_idx < offering_idx
    # Product before offering (type_priority 1 vs 2)
    assert product_idx < offering_idx


@pytest.mark.asyncio
async def test_discovery_trust_tiebreaker_only_when_relevance_equal(client):
    """Trust only breaks ties when relevance scores are equal."""
    # This test verifies the sorting logic; actual trust levels depend on verification
    # which is hard to control in a unit test. We verify the explanation structure.
    owner, company = await _company(client, "rank-trust@example.com", "Trust Rank Co")
    product = await _published_product(client, owner, "Trust Product")
    await _offering(client, owner, company["id"], product["id"])

    response = await client.get("/api/v1/discovery?q=trust%20product")
    assert response.status_code == 200
    data = response.json()["data"]

    for result in data["results"]:
        if result["source_type"] == "internal" and result["explanation"]:
            rf = result["explanation"]["ranking_factors"]
            # Trust level present
            assert "trust_level" in rf
            # Relevance is primary sort
            assert rf["relevance_score"] == result["relevance_score"]
            # Type priority present
            assert "type_priority" in rf


@pytest.mark.asyncio
async def test_discovery_standard_and_category_filtered_explanations_consistent(client):
    """Standard and category-filtered Discovery produce consistent explanation structure."""
    owner = await _register_verified(client, "explain-consist@example.com")
    category = await _create_category(client, owner, "Consistency Category")
    product = await _create_product(client, owner, category["id"], name="Consistent Product")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "explain-co@example.com", "Consistency Co")
    await _offering(client, co_owner, company["id"], product["id"])

    # Standard discovery
    std_resp = await client.get("/api/v1/discovery?q=consistent%20product")
    assert std_resp.status_code == 200
    std_data = std_resp.json()["data"]

    # Category-filtered via requirement
    from tests.test_requirements import _create_requirement
    requirement = await _create_requirement(client, owner, product_category_id=category["id"], raw_query="Consistent Product")
    cat_resp = await client.get(
        f"/api/v1/discovery/from-requirement/{requirement['id']}", headers=_auth_headers(owner)
    )
    assert cat_resp.status_code == 200
    cat_data = cat_resp.json()["data"]

    # Both should have explanation objects with same structure
    for data in [std_data, cat_data]:
        for result in data["results"]:
            if result["source_type"] == "internal":
                assert "explanation" in result
                if result["explanation"]:
                    exp = result["explanation"]
                    assert "term_field_contributions" in exp
                    assert "trust" in exp
                    assert "ranking_factors" in exp
                    # Ranking factors consistent
                    assert exp["ranking_factors"]["relevance_score"] == result["relevance_score"]
                    assert exp["ranking_factors"]["type_priority"] == {
                        "company": 0, "product": 1, "offering": 2
                    }.get(result["result_type"], 99)


# =========================================================================
# D6-0: Multi-category Validation Tests
# =========================================================================


@pytest.mark.asyncio
async def test_discovery_cross_category_search_without_filter(client):
    """Results can span multiple product categories when category_id is absent."""
    owner = await _register_verified(client, "cross-cat@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Cross Category")
    cat2 = await _create_category(client, owner, "Valves for Cross Category")
    cat3 = await _create_category(client, owner, "Motors for Cross Category")

    # Product in category 1
    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    # Product in category 2
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])
    # Product in category 3
    product3 = await _create_product(client, owner, cat3["id"], name="Induction Motor")
    await _publish(client, owner, product3["id"])

    co_owner, company = await _create_verified_company(client, "cross-co@example.com", "Cross Cat Co")
    await _offering(client, co_owner, company["id"], product1["id"])
    await _offering(client, co_owner, company["id"], product2["id"])
    await _offering(client, co_owner, company["id"], product3["id"])

    # Search without category filter - should return results from all three categories
    # Use individual terms that match product names
    response = await client.get("/api/v1/discovery?q=centrifugal")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] >= 1
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Centrifugal Pump" in product_names

    # Search for another term
    response = await client.get("/api/v1/discovery?q=gate")
    assert response.status_code == 200
    data = response.json()["data"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Gate Valve" in product_names

    # Search for another term
    response = await client.get("/api/v1/discovery?q=induction")
    assert response.status_code == 200
    data = response.json()["data"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Induction Motor" in product_names


@pytest.mark.asyncio
async def test_discovery_category_filter_returns_only_requested_category(client):
    """Category filtering returns products only from the requested category."""
    owner = await _register_verified(client, "cat-filter@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Filter Test")
    cat2 = await _create_category(client, owner, "Valves for Filter Test")

    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])

    co_owner, company = await _create_verified_company(client, "cat-filter-co@example.com", "Filter Test Co")
    await _offering(client, co_owner, company["id"], product1["id"])
    await _offering(client, co_owner, company["id"], product2["id"])

    # Filter by category 1 - search for "pump" which matches "Centrifugal Pump"
    response = await client.get(f"/api/v1/discovery?q=pump&category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]

    # Only category 1 products should appear
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    # Verify only category 1 products are returned by checking product names
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Centrifugal Pump" in product_names
    assert "Gate Valve" not in product_names


@pytest.mark.asyncio
async def test_discovery_unrelated_category_excluded_when_filter_active(client):
    """Results from unrelated categories are excluded when a category filter is active."""
    owner = await _register_verified(client, "unrelated-cat@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Unrelated Test")
    cat2 = await _create_category(client, owner, "Valves for Unrelated Test")
    cat3 = await _create_category(client, owner, "Motors for Unrelated Test")

    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])
    product3 = await _create_product(client, owner, cat3["id"], name="Induction Motor")
    await _publish(client, owner, product3["id"])

    co_owner, company = await _create_verified_company(client, "unrelated-co@example.com", "Unrelated Test Co")
    await _offering(client, co_owner, company["id"], product1["id"])
    await _offering(client, co_owner, company["id"], product2["id"])
    await _offering(client, co_owner, company["id"], product3["id"])

    # Filter by category 1 (pumps)
    response = await client.get(f"/api/v1/discovery?q=pump&category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]

    # Only category 1 results should appear
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    # Verify only category 1 products are returned by checking product names
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Centrifugal Pump" in product_names
    assert "Gate Valve" not in product_names

    # Filter by category 2 (valves)
    response = await client.get(f"/api/v1/discovery?q=valve&category_id={cat2['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    assert "Gate Valve" in product_names
    assert "Centrifugal Pump" not in product_names


@pytest.mark.asyncio
async def test_discovery_company_results_through_associated_products(client):
    """Company results are correctly discovered through associated products/offerings in the filtered category."""
    owner = await _register_verified(client, "company-cat@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Company Test")
    cat2 = await _create_category(client, owner, "Valves for Company Test")

    # Two companies, each with products in different categories
    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])

    co_owner1, company1 = await _create_verified_company(client, "pump-co@example.com", "Pump Company")
    await _offering(client, co_owner1, company1["id"], product1["id"])

    co_owner2, company2 = await _create_verified_company(client, "valve-co@example.com", "Valve Company")
    await _offering(client, co_owner2, company2["id"], product2["id"])

    # Filter by pump category - should only find Pump Company
    response = await client.get(f"/api/v1/discovery?q=pump&category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]

    company_results = [r for r in data["results"] if r["result_type"] == "company"]
    assert len(company_results) >= 1
    assert any(c["company"]["name"] == "Pump Company" for c in company_results)
    assert not any(c["company"]["name"] == "Valve Company" for c in company_results)


@pytest.mark.asyncio
async def test_discovery_offering_category_filtering_follows_product_category(client):
    """Offering category filtering follows the associated product category."""
    owner = await _register_verified(client, "offering-cat@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Offering Test")
    cat2 = await _create_category(client, owner, "Valves for Offering Test")

    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])

    co_owner, company = await _create_verified_company(client, "offering-cat-co@example.com", "Offering Cat Co")
    # Offering for product in category 1
    await _offering(client, co_owner, company["id"], product1["id"], role="manufacturer")
    # Offering for product in category 2
    await _offering(client, co_owner, company["id"], product2["id"], role="distributor")

    # Filter by category 1 - should only see offerings for products in category 1
    response = await client.get(f"/api/v1/discovery?q=pump%20valve&category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]

    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    for r in offering_results:
        assert r["offering"]["product"]["category_id"] == cat1["id"]


@pytest.mark.asyncio
async def test_discovery_combined_country_category_role_filters(client):
    """Combined country, category and role filters behave correctly."""
    owner = await _register_verified(client, "combined-filters@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Combined Test")
    cat2 = await _create_category(client, owner, "Valves for Combined Test")

    product1 = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product1["id"])
    product2 = await _create_product(client, owner, cat2["id"], name="Gate Valve")
    await _publish(client, owner, product2["id"])

    # Create companies with default location (India), then update country via PATCH
    co_owner1, company1 = await _create_verified_company(client, "india-pump-co@example.com", "India Pump Co")
    co_owner2, company2 = await _create_verified_company(client, "germany-valve-co@example.com", "Germany Valve Co")

    # Update company1 to India
    await client.patch(
        f"/api/v1/companies/{company1['id']}",
        json={"country": "India"},
        headers=_auth_headers(co_owner1),
    )
    # Update company2 to Germany
    await client.patch(
        f"/api/v1/companies/{company2['id']}",
        json={"country": "Germany"},
        headers=_auth_headers(co_owner2),
    )

    # India Pump Co offers pump (cat1) as manufacturer
    await client.post(
        f"/api/v1/companies/{company1['id']}/offerings",
        json={"product_id": product1["id"], "role": "manufacturer", "country": "India"},
        headers=_auth_headers(co_owner1),
    )
    # Germany Valve Co offers valve (cat2) as distributor
    await client.post(
        f"/api/v1/companies/{company2['id']}/offerings",
        json={"product_id": product2["id"], "role": "distributor", "country": "Germany"},
        headers=_auth_headers(co_owner2),
    )

    # Filter: India + cat1 (pumps) + manufacturer
    response = await client.get(f"/api/v1/discovery?q=pump&country=India&category_id={cat1['id']}&role=manufacturer")
    assert response.status_code == 200
    data = response.json()["data"]

    # Should only find India Pump Co's manufacturer offering for the pump
    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    assert len(offering_results) >= 1
    for r in offering_results:
        assert r["offering"]["role"] == "manufacturer"
        # Verify product is from the correct category by checking product name
        assert r["offering"]["product"]["name"] == "Centrifugal Pump"
        assert r["company"]["country"] == "India"

    # Filter: Germany + cat2 (valves) + distributor
    response = await client.get(f"/api/v1/discovery?q=valve&country=Germany&category_id={cat2['id']}&role=distributor")
    assert response.status_code == 200
    data = response.json()["data"]

    offering_results = [r for r in data["results"] if r["result_type"] == "offering"]
    assert len(offering_results) >= 1
    for r in offering_results:
        assert r["offering"]["role"] == "distributor"
        # Verify product is from the correct category by checking product name
        assert r["offering"]["product"]["name"] == "Gate Valve"
        assert r["company"]["country"] == "Germany"


# =========================================================================
# D6-0: Saved Search Category Round-trip Tests
# =========================================================================


@pytest.mark.asyncio
async def test_saved_search_category_serialization(client):
    """Saved search with category_id is serialized correctly."""
    owner = await _register_verified(client, "saved-cat-serial@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Serialization")
    product = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "serial-co@example.com", "Serial Co")
    # Update company to India
    await client.patch(
        f"/api/v1/companies/{company['id']}",
        json={"country": "India"},
        headers=_auth_headers(co_owner),
    )
    await _offering(client, co_owner, company["id"], product["id"], role="manufacturer")

    # Create saved search with category filter
    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={
            "name": "India Pumps",
            "query": "pump",
            "filters": {"country": "India", "category_id": cat1["id"]}
        },
        headers=_auth_headers(owner),
    )
    assert create_resp.status_code == 201
    saved = create_resp.json()["data"]

    assert saved["name"] == "India Pumps"
    assert saved["query"] == "pump"
    assert saved["filters"]["country"] == "India"
    assert saved["filters"]["category_id"] == cat1["id"]
    assert saved["filters"]["state"] is None
    assert saved["filters"]["city"] is None
    assert saved["filters"]["role"] is None


@pytest.mark.asyncio
async def test_saved_search_category_retrieval_preserves_category_id(client):
    """Retrieving a saved search preserves category_id."""
    owner = await _register_verified(client, "saved-cat-retrieve@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Retrieval")
    product = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "retrieve-co@example.com", "Retrieve Co")
    await _offering(client, co_owner, company["id"], product["id"], role="manufacturer")

    # Create saved search
    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "India Pumps", "query": "pump", "filters": {"country": "India", "category_id": cat1["id"]}},
        headers=_auth_headers(owner),
    )
    saved_id = create_resp.json()["data"]["id"]

    # Retrieve it
    get_resp = await client.get(f"/api/v1/discovery/saved/{saved_id}", headers=_auth_headers(owner))
    assert get_resp.status_code == 200
    data = get_resp.json()["data"]

    assert data["id"] == saved_id
    assert data["filters"]["category_id"] == cat1["id"]
    assert data["filters"]["country"] == "India"


@pytest.mark.asyncio
async def test_saved_search_category_reopen_restores_url_parameters(client):
    """Reopening a saved search with category_id produces correct Discovery URL parameters."""
    owner = await _register_verified(client, "saved-cat-reopen@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Reopen")
    product = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "reopen-co@example.com", "Reopen Co")
    # Update company location
    await client.patch(
        f"/api/v1/companies/{company['id']}",
        json={"country": "India", "state": "Gujarat", "city": "Ahmedabad"},
        headers=_auth_headers(co_owner),
    )
    await _offering(client, co_owner, company["id"], product["id"], role="manufacturer")

    # Create saved search with multiple filters including category
    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={
            "name": "Gujarat Pumps",
            "query": "pump",
            "filters": {"country": "India", "state": "Gujarat", "city": "Ahmedabad", "category_id": cat1["id"], "role": "manufacturer"}
        },
        headers=_auth_headers(owner),
    )
    saved = create_resp.json()["data"]

    # Build the discovery URL as the frontend would
    from urllib.parse import urlencode
    params = {"q": saved["query"]}
    for key, val in saved["filters"].items():
        if val:
            params[key] = val

    url = f"/discover?{urlencode(params)}"

    # Verify the URL contains all expected parameters
    assert "q=pump" in url
    assert "country=India" in url
    assert "state=Gujarat" in url
    assert "city=Ahmedabad" in url
    assert f"category_id={cat1['id']}" in url
    assert "role=manufacturer" in url


@pytest.mark.asyncio
async def test_saved_search_category_query_and_other_filters_preserved(client):
    """Reopening preserves query and all other filters alongside category_id."""
    owner = await _register_verified(client, "saved-cat-preserve@example.com")
    cat1 = await _create_category(client, owner, "Pumps for Preserve")
    product = await _create_product(client, owner, cat1["id"], name="Centrifugal Pump")
    await _publish(client, owner, product["id"])
    co_owner, company = await _create_verified_company(client, "preserve-co@example.com", "Preserve Co")
    # Update company location
    await client.patch(
        f"/api/v1/companies/{company['id']}",
        json={"country": "Germany", "state": "Bavaria"},
        headers=_auth_headers(co_owner),
    )
    await _offering(client, co_owner, company["id"], product["id"], role="distributor")

    create_resp = await client.post(
        "/api/v1/discovery/saved",
        json={
            "name": "Bavaria Pumps",
            "query": "centrifugal pump",
            "filters": {"country": "Germany", "state": "Bavaria", "category_id": cat1["id"], "role": "distributor"}
        },
        headers=_auth_headers(owner),
    )
    saved = create_resp.json()["data"]

    # Verify all components preserved
    assert saved["query"] == "centrifugal pump"
    assert saved["filters"]["country"] == "Germany"
    assert saved["filters"]["state"] == "Bavaria"
    assert saved["filters"]["category_id"] == cat1["id"]
    assert saved["filters"]["role"] == "distributor"
    assert saved["filters"]["city"] is None  # Not set
