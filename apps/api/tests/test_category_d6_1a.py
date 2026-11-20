"""
D6-1A Category Description tests.
Tests for nullable category description field and category update API.
"""

import pytest
from tests.test_companies import _auth_headers, _register_verified


def _category_payload(name: str = "Test Category", parent_id: str | None = None, description: str | None = None) -> dict:
    payload = {"name": name}
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if description is not None:
        payload["description"] = description
    return payload


async def _create_category(client, owner, name: str = "Test Category", parent_id: str | None = None, description: str | None = None) -> dict:
    res = await client.post(
        "/api/v1/product-categories", json=_category_payload(name, parent_id, description), headers=_auth_headers(owner)
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]


# --------------------------------------------------------------------------
# Category Description Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_category_without_description(client):
    """Category creation without description should succeed with null description."""
    owner = await _register_verified(client, "cat-no-desc@example.com")
    category = await _create_category(client, owner, "Pumps")
    assert category["name"] == "Pumps"
    assert category["slug"] == "pumps"
    assert category["parent_id"] is None
    assert category["description"] is None


@pytest.mark.asyncio
async def test_create_category_with_description(client):
    """Category creation with description should persist and return the description."""
    owner = await _register_verified(client, "cat-with-desc@example.com")
    category = await _create_category(
        client, owner, "Centrifugal Pumps", description="Single-stage horizontal centrifugal pumps for industrial use"
    )
    assert category["name"] == "Centrifugal Pumps"
    assert category["description"] == "Single-stage horizontal centrifugal pumps for industrial use"


@pytest.mark.asyncio
async def test_category_retrieval_includes_description(client):
    """GET /product-categories should include description in response."""
    owner = await _register_verified(client, "cat-retrieve-desc@example.com")
    created = await _create_category(client, owner, "Valves", description="Industrial valve category")
    
    list_res = await client.get("/api/v1/product-categories")
    assert list_res.status_code == 200
    categories = list_res.json()["data"]
    found = next((c for c in categories if c["id"] == created["id"]), None)
    assert found is not None
    assert found["description"] == "Industrial valve category"


@pytest.mark.asyncio
async def test_update_category_description(client):
    """PATCH /product-categories/{id} with description should update it."""
    owner = await _register_verified(client, "cat-update-desc@example.com")
    category = await _create_category(client, owner, "Bearings", description="Original description")
    assert category["description"] == "Original description"

    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"description": "Updated description"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["description"] == "Updated description"
    assert updated["name"] == "Bearings"  # unchanged


@pytest.mark.asyncio
async def test_update_category_clear_description(client):
    """PATCH with explicit null description should clear the description."""
    owner = await _register_verified(client, "cat-clear-desc@example.com")
    category = await _create_category(client, owner, "Seals", description="To be cleared")
    assert category["description"] == "To be cleared"

    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"description": None},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["description"] is None


@pytest.mark.asyncio
async def test_update_category_omit_description_preserves_existing(client):
    """PATCH omitting description should preserve existing description."""
    owner = await _register_verified(client, "cat-preserve-desc@example.com")
    category = await _create_category(client, owner, "Couplings", description="Preserve me")
    assert category["description"] == "Preserve me"

    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "Couplings Updated"},  # only name, no description field
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["description"] == "Preserve me"
    assert updated["name"] == "Couplings Updated"


@pytest.mark.asyncio
async def test_patch_empty_body_preserves_all_fields(client):
    """Empty PATCH body should preserve both description and parent_id."""
    owner = await _register_verified(client, "cat-empty-patch@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"], description="Original description")
    assert child["parent_id"] == parent["id"]
    assert child["description"] == "Original description"

    # Empty PATCH - no fields provided
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["parent_id"] == parent["id"]
    assert updated["description"] == "Original description"
    assert updated["name"] == "Child"


@pytest.mark.asyncio
async def test_patch_omit_parent_id_preserves_existing(client):
    """PATCH omitting parent_id should preserve existing parent when updating other fields."""
    owner = await _register_verified(client, "cat-preserve-parent@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"], description="Original description")
    assert child["parent_id"] == parent["id"]

    # Update only description, omit parent_id
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"description": "Updated description"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["parent_id"] == parent["id"]  # preserved
    assert updated["description"] == "Updated description"
    assert updated["name"] == "Child"


@pytest.mark.asyncio
async def test_patch_missing_category_returns_404(client):
    """PATCH on non-existent category should return 404."""
    owner = await _register_verified(client, "cat-404@example.com")
    fake_id = "00000000-0000-0000-0000-000000000000"
    
    res = await client.patch(
        f"/api/v1/product-categories/{fake_id}",
        json={"description": "Test"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "CATEGORY_NOT_FOUND"


@pytest.mark.asyncio
async def test_existing_category_creation_list_behavior_intact(client):
    """Existing category creation and list behavior should remain unchanged."""
    owner = await _register_verified(client, "cat-existing@example.com")
    
    # Create multiple categories
    cat1 = await _create_category(client, owner, "Pumps")
    cat2 = await _create_category(client, owner, "Valves")
    cat3 = await _create_category(client, owner, "Motors")
    
    # List should return all
    list_res = await client.get("/api/v1/product-categories")
    assert list_res.status_code == 200
    categories = list_res.json()["data"]
    names = {c["name"] for c in categories}
    assert "Pumps" in names
    assert "Valves" in names
    assert "Motors" in names
    
    # All should have description field (null by default)
    for c in categories:
        assert "description" in c


@pytest.mark.asyncio
async def test_child_category_with_description(client):
    """Child category creation with description should work."""
    owner = await _register_verified(client, "cat-child-desc@example.com")
    parent = await _create_category(client, owner, "Industrial Equipment")
    child = await _create_category(
        client, owner, "Packaging Machinery", parent_id=parent["id"], description="Packaging equipment category"
    )
    assert child["parent_id"] == parent["id"]
    assert child["description"] == "Packaging equipment category"
    
    # Parent should still be retrievable
    list_res = await client.get("/api/v1/product-categories")
    categories = list_res.json()["data"]
    parent_found = next((c for c in categories if c["id"] == parent["id"]), None)
    assert parent_found is not None
    assert parent_found["description"] is None


@pytest.mark.asyncio
async def test_update_category_parent_id(client):
    """PATCH should allow updating parent_id."""
    owner = await _register_verified(client, "cat-update-parent@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    child = await _create_category(client, owner, "Child", parent_id=parent1["id"])
    assert child["parent_id"] == parent1["id"]

    # Move child to parent2
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": parent2["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["parent_id"] == parent2["id"]


@pytest.mark.asyncio
async def test_update_category_make_root(client):
    """PATCH with explicit null parent_id should make category a root."""
    owner = await _register_verified(client, "cat-make-root@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"])
    assert child["parent_id"] == parent["id"]

    # Make child a root category
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": None},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200, res.text
    updated = res.json()["data"]
    assert updated["parent_id"] is None


@pytest.mark.asyncio
async def test_update_category_invalid_parent_404(client):
    """PATCH with non-existent parent_id should return 404."""
    owner = await _register_verified(client, "cat-invalid-parent@example.com")
    category = await _create_category(client, owner, "Test Category")
    fake_parent_id = "00000000-0000-0000-0000-000000000000"

    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"parent_id": fake_parent_id},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "CATEGORY_NOT_FOUND"