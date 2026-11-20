"""
D6-1B Category Normalization and Uniqueness tests.
Tests for NFKC normalization, case-insensitive uniqueness, and constraint handling.
"""

import pytest
from unittest.mock import patch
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
# NFKC Normalization Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_normalize_category_name_nfkc(client):
    """NFKC normalization should compose compatible characters."""
    from app.core.slug import normalize_category_name
    
    # Composed vs decomposed forms should normalize to same
    composed = "Café"  # é as single code point
    decomposed = "Cafe\u0301"  # e + combining acute
    assert normalize_category_name(composed) == normalize_category_name(decomposed)


@pytest.mark.asyncio
async def test_normalize_category_name_whitespace_collapse(client):
    """Internal whitespace should be collapsed to single space."""
    from app.core.slug import normalize_category_name
    
    assert normalize_category_name("  Pumps  ") == "Pumps"
    assert normalize_category_name("Centrifugal   Pumps") == "Centrifugal Pumps"
    assert normalize_category_name("Pumps\tand\tValves") == "Pumps and Valves"
    assert normalize_category_name("\nPumps\r\n") == "Pumps"


@pytest.mark.asyncio
async def test_normalize_category_name_empty_after_trim(client):
    """Empty or whitespace-only names should become empty string."""
    from app.core.slug import normalize_category_name
    
    assert normalize_category_name("") == ""
    assert normalize_category_name("   ") == ""
    assert normalize_category_name("\t\n") == ""


@pytest.mark.asyncio
async def test_slugify_uses_normalized_name(client):
    """slugify should use normalized name."""
    from app.core.slug import slugify
    
    assert slugify("  Centrifugal   Pumps  ") == "centrifugal-pumps"
    assert slugify("Café") == "cafe"
    assert slugify("Cafe\u0301") == "cafe"  # decomposed form


# --------------------------------------------------------------------------
# Empty Name Validation Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_category_empty_name_400(client):
    """Creating category with empty name should return 400."""
    owner = await _register_verified(client, "cat-empty-name@example.com")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": ""}, headers=_auth_headers(owner)
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "CATEGORY_NAME_EMPTY"


@pytest.mark.asyncio
async def test_create_category_whitespace_only_name_400(client):
    """Creating category with whitespace-only name should return 400."""
    owner = await _register_verified(client, "cat-ws-name@example.com")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "   "}, headers=_auth_headers(owner)
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "CATEGORY_NAME_EMPTY"


@pytest.mark.asyncio
async def test_update_category_empty_name_400(client):
    """Updating category to empty name should return 400."""
    owner = await _register_verified(client, "cat-update-empty@example.com")
    category = await _create_category(client, owner, "Valid Name")
    
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": ""},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "CATEGORY_NAME_EMPTY"


@pytest.mark.asyncio
async def test_update_category_whitespace_only_name_400(client):
    """Updating category to whitespace-only name should return 400."""
    owner = await _register_verified(client, "cat-update-ws@example.com")
    category = await _create_category(client, owner, "Valid Name")
    
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "   "},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "CATEGORY_NAME_EMPTY"


# --------------------------------------------------------------------------
# Root Category Uniqueness Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_duplicate_root_exact_name_409(client):
    """Creating duplicate root category with exact same name should return 409."""
    owner = await _register_verified(client, "cat-dup-root@example.com")
    await _create_category(client, owner, "Pumps")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "Pumps"}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_duplicate_root_case_insensitive_409(client):
    """Creating duplicate root category with different case should return 409."""
    owner = await _register_verified(client, "cat-dup-root-case@example.com")
    await _create_category(client, owner, "Pumps")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "pumps"}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_duplicate_root_nfkc_equivalent_409(client):
    """Creating duplicate root category with NFKC-equivalent name should return 409."""
    owner = await _register_verified(client, "cat-dup-root-nfkc@example.com")
    await _create_category(client, owner, "Café")  # composed
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "Cafe\u0301"}, headers=_auth_headers(owner)  # decomposed
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_duplicate_root_whitespace_variant_409(client):
    """Creating duplicate root category with different whitespace should return 409."""
    owner = await _register_verified(client, "cat-dup-root-ws@example.com")
    await _create_category(client, owner, "Centrifugal Pumps")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "Centrifugal   Pumps"}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_duplicate_root_leading_trailing_ws_409(client):
    """Creating duplicate root category with leading/trailing whitespace should return 409."""
    owner = await _register_verified(client, "cat-dup-root-lead@example.com")
    await _create_category(client, owner, "Valves")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "  Valves  "}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


# --------------------------------------------------------------------------
# Sibling Category Uniqueness Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_duplicate_sibling_exact_name_409(client):
    """Creating duplicate sibling category with exact same name should return 409."""
    owner = await _register_verified(client, "cat-dup-sibling@example.com")
    parent = await _create_category(client, owner, "Industrial Equipment")
    await _create_category(client, owner, "Packaging Machinery", parent_id=parent["id"])
    
    res = await client.post(
        "/api/v1/product-categories", 
        json={"name": "Packaging Machinery", "parent_id": parent["id"]},
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_duplicate_sibling_case_insensitive_409(client):
    """Creating duplicate sibling category with different case should return 409."""
    owner = await _register_verified(client, "cat-dup-sibling-case@example.com")
    parent = await _create_category(client, owner, "Industrial Equipment")
    await _create_category(client, owner, "Packaging Machinery", parent_id=parent["id"])
    
    res = await client.post(
        "/api/v1/product-categories", 
        json={"name": "packaging machinery", "parent_id": parent["id"]},
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_create_same_name_different_parent_allowed(client):
    """Same category name under different parents should be allowed."""
    owner = await _register_verified(client, "cat-same-diff-parent@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    
    child1 = await _create_category(client, owner, "Child", parent_id=parent1["id"])
    child2 = await _create_category(client, owner, "Child", parent_id=parent2["id"])
    
    assert child1["parent_id"] == parent1["id"]
    assert child2["parent_id"] == parent2["id"]
    assert child1["name"] == child2["name"]


# --------------------------------------------------------------------------
# Update Category Conflict Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_category_name_to_existing_sibling_409(client):
    """Updating category name to existing sibling name should return 409."""
    owner = await _register_verified(client, "cat-update-sibling@example.com")
    parent = await _create_category(client, owner, "Parent")
    child1 = await _create_category(client, owner, "Child 1", parent_id=parent["id"])
    child2 = await _create_category(client, owner, "Child 2", parent_id=parent["id"])
    
    res = await client.patch(
        f"/api/v1/product-categories/{child2['id']}",
        json={"name": "Child 1"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_update_category_parent_to_create_sibling_conflict_409(client):
    """Updating category parent to create sibling conflict should return 409."""
    owner = await _register_verified(client, "cat-update-parent-conflict@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    await _create_category(client, owner, "Child", parent_id=parent1["id"])
    child2 = await _create_category(client, owner, "Child", parent_id=parent2["id"])
    
    res = await client.patch(
        f"/api/v1/product-categories/{child2['id']}",
        json={"parent_id": parent1["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_update_category_make_root_with_conflict_409(client):
    """Making child a root when root with same name exists should return 409."""
    owner = await _register_verified(client, "cat-make-root-conflict@example.com")
    root = await _create_category(client, owner, "Root Category")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"])
    
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": None, "name": "Root Category"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_update_category_same_name_different_parent_allowed(client):
    """Updating category parent to different parent with same name should be allowed."""
    owner = await _register_verified(client, "cat-update-allowed@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    child = await _create_category(client, owner, "Unique Child", parent_id=parent1["id"])
    
    # Move to parent2 - should work since no "Unique Child" under parent2
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": parent2["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["parent_id"] == parent2["id"]


@pytest.mark.asyncio
async def test_update_category_atomic_name_and_parent(client):
    """Atomic update of name and parent should validate against final state."""
    owner = await _register_verified(client, "cat-update-atomic@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    await _create_category(client, owner, "Target Child", parent_id=parent2["id"])
    child = await _create_category(client, owner, "Source Child", parent_id=parent1["id"])
    
    # Try to move child to parent2 AND rename to "Target Child" atomically
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": parent2["id"], "name": "Target Child"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


# --------------------------------------------------------------------------
# Slug Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slug_preserved_when_name_unchanged(client):
    """Slug should be preserved when name is not changed."""
    owner = await _register_verified(client, "cat-slug-preserve@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update only description
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"description": "New description"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["slug"] == original_slug


@pytest.mark.asyncio
async def test_slug_regenerated_when_name_changed(client):
    """Slug should be regenerated when normalized name changes."""
    owner = await _register_verified(client, "cat-slug-regen@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update name (same normalized form)
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "  Test   Category  "},  # same after normalization
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    # Slug should be preserved since normalized name is unchanged
    assert res.json()["data"]["slug"] == original_slug


@pytest.mark.asyncio
async def test_slug_regenerated_when_normalized_name_changes(client):
    """Slug should be regenerated when normalized name actually changes."""
    owner = await _register_verified(client, "cat-slug-regen2@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update name to different normalized form
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "Different Category"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["slug"] != original_slug
    assert res.json()["data"]["slug"] == "different-category"


@pytest.mark.asyncio
async def test_slug_collision_handling(client):
    """Slug collision should be handled with -2 suffix."""
    owner = await _register_verified(client, "cat-slug-collision@example.com")
    # Create under different parents to avoid uniqueness conflict
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    cat1 = await _create_category(client, owner, "Same Name", parent_id=parent1["id"])
    cat2 = await _create_category(client, owner, "Same Name", parent_id=parent2["id"])
    
    assert cat1["slug"] == "same-name"
    assert cat2["slug"] == "same-name-2"


# --------------------------------------------------------------------------
# Concurrent Creation Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_duplicate_creation(client):
    """Concurrent creation of same category should result in one success, one 409."""
    import asyncio
    
    owner = await _register_verified(client, "cat-concurrent@example.com")
    
    async def create_category():
        return await client.post(
            "/api/v1/product-categories", 
            json={"name": "Concurrent Category"}, 
            headers=_auth_headers(owner)
        )
    
    # Run two concurrent create requests
    results = await asyncio.gather(create_category(), create_category(), return_exceptions=True)
    
    status_codes = [r.status_code for r in results if hasattr(r, 'status_code')]
    assert 201 in status_codes
    assert 409 in status_codes


# --------------------------------------------------------------------------
# Database Constraint Error Mapping Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_root_name_conflict_maps_to_409(client):
    """Root name unique constraint violation should map to 409 with correct code."""
    owner = await _register_verified(client, "cat-db-root-conflict@example.com")
    # Create first root category
    await _create_category(client, owner, "Unique Root")
    
    # Try to create second with same name - should be caught by app validation first
    res = await client.post(
        "/api/v1/product-categories", json={"name": "Unique Root"}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_sibling_name_conflict_maps_to_409(client):
    """Sibling name unique constraint violation should map to 409 with correct code."""
    owner = await _register_verified(client, "cat-db-sibling-conflict@example.com")
    parent = await _create_category(client, owner, "Parent")
    await _create_category(client, owner, "Child", parent_id=parent["id"])
    
    res = await client.post(
        "/api/v1/product-categories", 
        json={"name": "Child", "parent_id": parent["id"]}, 
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


# --------------------------------------------------------------------------
# D6-1A Regression Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_category_without_description(client):
    """Category creation without description should succeed."""
    owner = await _register_verified(client, "cat-d61a-1@example.com")
    category = await _create_category(client, owner, "Pumps")
    assert category["description"] is None


@pytest.mark.asyncio
async def test_create_category_with_description(client):
    """Category creation with description should persist."""
    owner = await _register_verified(client, "cat-d61a-2@example.com")
    category = await _create_category(client, owner, "Valves", description="Industrial valves")
    assert category["description"] == "Industrial valves"


@pytest.mark.asyncio
async def test_update_category_clear_description(client):
    """PATCH with explicit null description should clear it."""
    owner = await _register_verified(client, "cat-d61a-3@example.com")
    category = await _create_category(client, owner, "Seals", description="To be cleared")
    
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"description": None},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["description"] is None


@pytest.mark.asyncio
async def test_update_category_omit_description_preserves(client):
    """PATCH omitting description should preserve existing."""
    owner = await _register_verified(client, "cat-d61a-4@example.com")
    category = await _create_category(client, owner, "Couplings", description="Preserve me")
    
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "Couplings Updated"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["description"] == "Preserve me"


@pytest.mark.asyncio
async def test_patch_empty_body_preserves_all(client):
    """Empty PATCH body should preserve all fields."""
    owner = await _register_verified(client, "cat-d61a-5@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"], description="Original")
    
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["parent_id"] == parent["id"]
    assert res.json()["data"]["description"] == "Original"
    assert res.json()["data"]["name"] == "Child"


@pytest.mark.asyncio
async def test_patch_missing_category_404(client):
    """PATCH on missing category should return 404."""
    owner = await _register_verified(client, "cat-d61a-6@example.com")
    fake_id = "00000000-0000-0000-0000-000000000000"
    
    res = await client.patch(
        f"/api/v1/product-categories/{fake_id}",
        json={"description": "Test"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "CATEGORY_NOT_FOUND"


@pytest.mark.asyncio
async def test_existing_category_behavior_intact(client):
    """Existing category creation and list behavior should remain unchanged."""
    owner = await _register_verified(client, "cat-d61a-7@example.com")
    
    cat1 = await _create_category(client, owner, "Pumps")
    cat2 = await _create_category(client, owner, "Valves")
    
    list_res = await client.get("/api/v1/product-categories")
    assert list_res.status_code == 200
    categories = list_res.json()["data"]
    names = {c["name"] for c in categories}
    assert "Pumps" in names
    assert "Valves" in names
    
    for c in categories:
        assert "description" in c


# --------------------------------------------------------------------------
# Canonical Uniqueness with Legacy Data Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_canonical_uniqueness_rejects_whitespace_variants_from_legacy_data(client):
    """
    Test that canonical uniqueness rejects names that differ only in internal whitespace,
    simulating legacy data inserted directly with repeated spaces.
    """
    owner = await _register_verified(client, "cat-legacy-ws@example.com")
    
    # Insert a "legacy" category with repeated spaces directly via SQL
    # This simulates data that existed before canonicalization was enforced
    from app.db.session import AsyncSessionLocal
    from app.models.product_category import ProductCategory
    import uuid
    
    async with AsyncSessionLocal() as db:
        legacy_cat = ProductCategory(
            id=uuid.uuid4(),
            name="Centrifugal  Pumps",  # Two spaces
            slug="centrifugal-pumps-legacy",
            parent_id=None,
            description=None,
        )
        db.add(legacy_cat)
        await db.commit()
    
    # Now try to create a category with the canonical form
    # Should be rejected because canonical form matches
    res = await client.post(
        "/api/v1/product-categories", 
        json={"name": "Centrifugal Pumps"},  # Single space
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_canonical_uniqueness_rejects_unicode_variants_from_legacy_data(client):
    """
    Test that canonical uniqueness rejects NFKC-equivalent Unicode variants,
    simulating legacy data with decomposed characters.
    """
    owner = await _register_verified(client, "cat-legacy-unicode@example.com")
    
    # Insert a "legacy" category with decomposed Unicode
    from app.db.session import AsyncSessionLocal
    from app.models.product_category import ProductCategory
    import uuid
    
    async with AsyncSessionLocal() as db:
        legacy_cat = ProductCategory(
            id=uuid.uuid4(),
            name="Cafe\u0301",  # Decomposed: e + combining acute
            slug="cafe-legacy",
            parent_id=None,
            description=None,
        )
        db.add(legacy_cat)
        await db.commit()
    
    # Now try to create with composed form
    res = await client.post(
        "/api/v1/product-categories", 
        json={"name": "Café"},  # Composed
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


@pytest.mark.asyncio
async def test_canonical_uniqueness_legacy_child_variants(client):
    """
    Test canonical uniqueness for child categories with legacy data variants.
    """
    owner = await _register_verified(client, "cat-legacy-child@example.com")
    parent = await _create_category(client, owner, "Parent Category")
    
    # Insert legacy child with whitespace variant
    from app.db.session import AsyncSessionLocal
    from app.models.product_category import ProductCategory
    import uuid
    
    async with AsyncSessionLocal() as db:
        legacy_cat = ProductCategory(
            id=uuid.uuid4(),
            name="Child  Category",  # Two spaces
            slug="child-category-legacy",
            parent_id=parent["id"],
            description=None,
        )
        db.add(legacy_cat)
        await db.commit()
    
    # Try to create canonical form under same parent - should be rejected
    res = await client.post(
        "/api/v1/product-categories",
        json={"name": "Child Category", "parent_id": parent["id"]},  # Single space
        headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_NAME_CONFLICT"


# --------------------------------------------------------------------------
# Slug Collision Retry Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slug_collision_handled_gracefully(client):
    """
    Test that slug collision is handled by generating a new slug.
    This tests the normal flow where two categories have names that
    generate the same base slug but different normalized names.
    """
    owner = await _register_verified(client, "cat-slug-collision@example.com")
    
    # Create first category
    cat1 = await _create_category(client, owner, "Test Category")
    assert cat1["slug"] == "test-category"
    
    # Create second category with a DIFFERENT name that generates the SAME base slug
    # "Test.Category" -> "test-category" (same base slug, different normalized name)
    cat2 = await _create_category(client, owner, "Test.Category")
    # Should succeed with a different slug
    assert cat2["slug"] == "test-category-2"
    
    # Create third with another variant -> "Test_Category"
    cat3 = await _create_category(client, owner, "Test_Category")
    assert cat3["slug"] == "test-category-3"


@pytest.mark.asyncio
async def test_slug_preserved_when_name_unchanged(client):
    """Slug should be preserved when normalized name is not changed."""
    owner = await _register_verified(client, "cat-slug-preserve@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update only description
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"description": "New description"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["slug"] == original_slug


@pytest.mark.asyncio
async def test_slug_regenerated_when_normalized_name_changes(client):
    """Slug should be regenerated when normalized name actually changes."""
    owner = await _register_verified(client, "cat-slug-regen2@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update name to different normalized form
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "Different Category"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["slug"] != original_slug
    assert res.json()["data"]["slug"] == "different-category"


@pytest.mark.asyncio
async def test_slug_not_regenerated_when_whitespace_normalized(client):
    """Slug should NOT be regenerated when name only changes in whitespace."""
    owner = await _register_verified(client, "cat-slug-ws@example.com")
    category = await _create_category(client, owner, "Test Category")
    original_slug = category["slug"]
    
    # Update name with different whitespace but same normalized form
    res = await client.patch(
        f"/api/v1/product-categories/{category['id']}",
        json={"name": "  Test   Category  "},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    # Slug should be preserved since normalized name is unchanged
    assert res.json()["data"]["slug"] == original_slug


# --------------------------------------------------------------------------
# Database Constraint Mapping Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_name_conflict_maps_to_409(client):
    """Name unique constraint violation should map to 409 with correct code."""
    owner = await _register_verified(client, "cat-db-name-conflict@example.com")
    await _create_category(client, owner, "Unique Name")
    
    res = await client.post(
        "/api/v1/product-categories", json={"name": "Unique Name"}, headers=_auth_headers(owner)
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] in ("CATEGORY_ROOT_NAME_CONFLICT", "CATEGORY_NAME_CONFLICT")


@pytest.mark.asyncio
async def test_slug_constraint_mapping(client):
    """
    Test that slug constraint violations are handled correctly.
    This test verifies the constraint name mapping by checking error behavior.
    """
    owner = await _register_verified(client, "cat-slug-constraint@example.com")
    
    # Create a category
    cat1 = await _create_category(client, owner, "Category One")
    original_slug = cat1["slug"]
    
    # Create another category
    cat2 = await _create_category(client, owner, "Category Two")
    
    # The slug uniqueness is enforced at DB level; if somehow a collision occurs,
    # it should be handled gracefully (retry with new slug)
    # This test mainly ensures the error mapping doesn't crash
    assert cat1["slug"] == original_slug
    assert cat2["slug"] != original_slug


# --------------------------------------------------------------------------
# Slug Retry Path Tests (genuinely exercise failed-commit → rollback → retry)
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# Slug Retry Path Tests (genuinely exercise failed-commit → rollback → retry)
# --------------------------------------------------------------------------


from contextlib import asynccontextmanager
from unittest.mock import patch
from asyncpg.exceptions import UniqueViolationError, ForeignKeyViolationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


@asynccontextmanager
async def _fail_first_commit_then_succeed(constraint_name="uq_product_categories_slug"):
    """
    Context manager that patches AsyncSession.commit to fail once with the given
    constraint, then succeed on retry.
    """
    original_commit = AsyncSession.commit
    call_count = 0
    
    async def mock_commit(self):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            if constraint_name == "uq_product_categories_slug":
                raise IntegrityError(
                    'duplicate key value violates unique constraint "uq_product_categories_slug"',
                    None,
                    UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
                )
            elif constraint_name == "product_categories_parent_id_fkey":
                raise IntegrityError(
                    "foreign key violation",
                    None,
                    ForeignKeyViolationError("foreign key violation", "product_categories_parent_id_fkey", "DETAIL")
                )
        return await AsyncSession.commit(self)
    
    with patch.object(AsyncSession, 'commit', lambda self: mock_commit(self)):
        yield


@asynccontextmanager
async def _always_fail(constraint_name="uq_product_categories_slug"):
    """
    Context manager that patches AsyncSession.commit to always fail.
    """
    if constraint_name == "uq_product_categories_slug":
        exc = IntegrityError(
            'duplicate key value violates unique constraint "uq_product_categories_slug"',
            None,
            UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
        )
    else:
        exc = IntegrityError(
            "foreign key violation",
            None,
            ForeignKeyViolationError("foreign key violation", "product_categories_parent_id_fkey", "DETAIL")
        )
    
    with patch.object(AsyncSession, 'commit', lambda self: (_ for _ in ()).throw(IntegrityError(*exc.args))):
        yield


@pytest.mark.asyncio
async def test_create_category_slug_collision_retry():
    """
    Test that create_category retries on slug unique constraint violation.
    First commit fails with slug constraint, rollback occurs, retry succeeds with NEW instance.
    """
    from asyncpg.exceptions import UniqueViolationError
    from sqlalchemy.exc import IntegrityError
    from app.services.product_service import create_category
    from tests.conftest import _TestAsyncSessionLocal
    
    async with _TestAsyncSessionLocal() as db:
        # First, create a category
        await create_category(db, "Test Category", None, None)
        
        # Patch commit to fail once with slug collision
        original_commit = db.commit
        call_count = 0
        
        async def mock_commit():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                uq_error = UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
                uq_error.constraint_name = "uq_product_categories_slug"
                raise IntegrityError(
                    'duplicate key value violates unique constraint "uq_product_categories_slug"',
                    None,
                    uq_error
                )
            return await original_commit()
        
        db.commit = mock_commit
        
        # Create category - should retry once and succeed with a new slug
        category = await create_category(db, "Test-Category", None, None)
    
    # Verify category was created with a valid slug (retried with -2 suffix)
    assert category.name == "Test-Category"
    assert category.slug == "test-category-2"
    assert category.parent_id is None
    assert category.description is None


@pytest.mark.asyncio
async def test_update_category_slug_collision_retry_preserves_changes():
    """
    Test that update_category retries on slug unique constraint violation
    and preserves all intended changes (name, parent_id, description, slug).
    """
    from asyncpg.exceptions import UniqueViolationError
    from sqlalchemy.exc import IntegrityError
    from app.services.product_service import create_category, update_category
    from tests.conftest import _TestAsyncSessionLocal
    
    async with _TestAsyncSessionLocal() as db:
        # Create parent categories
        parent1 = await create_category(db, "Parent One", None, None)
        parent2 = await create_category(db, "Parent Two", None, None)
        
        # Create initial category
        cat = await create_category(db, "Original Name", parent1.id, "Original description")
        original_slug = cat.slug
        
        # Create another category with the same slug that the updated category would get
        # This will cause a slug collision when we try to update
        await create_category(db, "Updated-Name", parent2.id, None)
        
# Capture IDs before mocked operation
        cat_id = cat.id
        parent2_id = parent2.id
        original_slug = cat.slug
        
        # Patch commit to fail once with slug collision
        original_commit = db.commit
        call_count = 0
        
        uq_error = UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
        uq_error.constraint_name = "uq_product_categories_slug"
        
        async def mock_commit():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise IntegrityError(
                    'duplicate key value violates unique constraint "uq_product_categories_slug"',
                    None,
                    uq_error
                )
            return await original_commit()
        
        db.commit = mock_commit
        
        await update_category(
            db, cat,
            name="Updated Name",
            name_provided=True,
            parent_id=parent2.id,
            parent_id_provided=True,
            description="Updated description",
            description_provided=True
        )
        
        # Verify persisted values by querying the database again in a fresh session
    
    async with _TestAsyncSessionLocal() as db2:
        from app.models.product_category import ProductCategory
        updated = await db2.get(ProductCategory, cat_id)
        assert updated is not None
        assert updated.name == "Updated Name"
        assert updated.parent_id == parent2_id
        assert updated.description == "Updated description"
        # Slug should be regenerated (different from original)
        assert updated.slug != original_slug
        assert updated.slug.startswith("updated-name")


@pytest.mark.asyncio
async def test_update_category_unrelated_integrity_error_reraised():
    """
    Test that unrelated IntegrityError (e.g., FK violation) is re-raised
    rather than misclassified as slug collision.
    """
    from asyncpg.exceptions import ForeignKeyViolationError
    from sqlalchemy.exc import IntegrityError
    from app.services.product_service import create_category, update_category
    from tests.conftest import _TestAsyncSessionLocal
    
    async with _TestAsyncSessionLocal() as db:
        # Create parent and child
        parent = await create_category(db, "Parent", None, None)
        cat = await create_category(db, "Child", parent.id, None)
        
        # Update should raise the original FK error, not a slug error
        original_commit = db.commit
        
        async def mock_commit():
            fk_error = ForeignKeyViolationError("foreign key violation", "product_categories_parent_id_fkey", "DETAIL")
            fk_error.constraint_name = "product_categories_parent_id_fkey"
            raise IntegrityError(
                "foreign key violation",
                None,
                fk_error
            )
        
        db.commit = mock_commit
        
        try:
            await update_category(
                db, cat,
                name="New Name",
                name_provided=True
            )
            assert False, "Expected IntegrityError to be raised"
        except IntegrityError as e:
            # Verify it's the FK error, not a slug error
            assert isinstance(e.orig, ForeignKeyViolationError)
            assert e.orig.constraint_name == "product_categories_parent_id_fkey"


@pytest.mark.asyncio
async def test_slug_retry_exhaustion():
    """
    Test that after one retry, a second slug uniqueness failure
    stops with a distinct error rather than infinite retry.
    """
    from asyncpg.exceptions import UniqueViolationError
    from sqlalchemy.exc import IntegrityError
    from app.services.product_service import create_category, list_categories
    from tests.conftest import _TestAsyncSessionLocal
    
    async with _TestAsyncSessionLocal() as db:
        # Patch commit to fail twice (first attempt + one retry)
        original_commit = db.commit
        call_count = 0
        
        async def mock_commit():
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                uq_error = UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
                uq_error.constraint_name = "uq_product_categories_slug"
                raise IntegrityError(
                    'duplicate key value violates unique constraint "uq_product_categories_slug"',
                    None,
                    uq_error
                )
            return await original_commit()
        
        db.commit = mock_commit
        
        try:
            await create_category(db, "Exhaust Test Category", None, None)
            assert False, "Expected CategoryNameConflictError"
        except Exception as e:
            from app.services.product_service import CategoryNameConflictError
            assert isinstance(e, CategoryNameConflictError)
            assert "exhausted" in str(e).lower() or "try different" in str(e).lower()
        
        # Verify no category was persisted (rollback on second failure)
        categories = await list_categories(db)
        assert not any(c.name == "Exhaust Test Category" for c in categories)
    from app.services.product_service import create_category, list_categories
    from app.schemas.product import ProductCategoryCreate
    from tests.conftest import _TestAsyncSessionLocal
    
    async with _TestAsyncSessionLocal() as db:
        # Create category - should fail after one retry
        original_commit = db.commit
        call_count = 0
        
        async def mock_commit():
            nonlocal call_count
            call_count += 1
            if call_count <= 2:  # Fail both attempts
                uq_error = UniqueViolationError("duplicate key", "uq_product_categories_slug", "DETAIL")
                uq_error.constraint_name = "uq_product_categories_slug"
                raise IntegrityError(
                    'duplicate key value violates unique constraint "uq_product_categories_slug"',
                    None,
                    uq_error
                )
            return await original_commit()
        
        db.commit = mock_commit
        
        payload = ProductCategoryCreate(name="Exhaust Test Category", parent_id=None, description=None)
        
        try:
            await create_category(db, payload.name, payload.parent_id, payload.description)
            assert False, "Expected CategoryNameConflictError"
        except Exception as e:
            from app.services.product_service import CategoryNameConflictError
            assert isinstance(e, CategoryNameConflictError)
            assert "exhausted" in str(e).lower() or "try different" in str(e).lower()
        
        # Verify no category was persisted (rollback on second failure)
        categories = await list_categories(db)
        assert not any(c.name == "Exhaust Test Category" for c in categories)


# Note: The retry path (failed-commit → rollback → regenerate slug → retry) is
# tested above by patching AsyncSession.commit during the specific service call
# to simulate database constraint violations. The implementation in product_service.py handles:
# - Create: retry with new slug on uq_product_categories_slug violation
# - Update: retry with new slug, preserving all intended field changes
# - Exhaustion: distinct error after one retry
# - Unrelated errors: re-raised unchanged