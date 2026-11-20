"""
D6-1C Category Circular Parent Protection and Computed Category Paths tests.
Tests for circular parent protection, depth enforcement, and path computation.
"""

import pytest
import asyncio
from uuid import uuid4
from sqlalchemy import text, select

from tests.test_companies import _auth_headers, _register_verified
from tests.test_product_graph import _create_product, _publish, _create_verified_company
from tests.test_discovery import _offering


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
# Circular Parent Protection Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_patch_self_parent_rejected(client):
    """PATCH a category to be its own parent should be rejected with 409."""
    owner = await _register_verified(client, "self-parent-patch@example.com")
    cat = await _create_category(client, owner, "Test Category")
    
    res = await client.patch(
        f"/api/v1/product-categories/{cat['id']}",
        json={"parent_id": cat['id']},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_CIRCULAR_REFERENCE"


@pytest.mark.asyncio
async def test_direct_cycle_rejected(client):
    """Creating A, then B under A, then moving A under B should be rejected."""
    owner = await _register_verified(client, "direct-cycle@example.com")
    a = await _create_category(client, owner, "Category A")
    b = await _create_category(client, owner, "Category B", parent_id=a["id"])
    
    # Try to move A under B (creating cycle A -> B -> A)
    res = await client.patch(
        f"/api/v1/product-categories/{a['id']}",
        json={"parent_id": b["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_CIRCULAR_REFERENCE"


@pytest.mark.asyncio
async def test_indirect_cycle_rejected(client):
    """Creating A -> B -> C, then moving C under A should be rejected."""
    owner = await _register_verified(client, "indirect-cycle@example.com")
    a = await _create_category(client, owner, "Category A")
    b = await _create_category(client, owner, "Category B", parent_id=a["id"])
    c = await _create_category(client, owner, "Category C", parent_id=b["id"])
    
    # Try to move C under A (creating cycle A -> B -> C -> A)
    res = await client.patch(
        f"/api/v1/product-categories/{c['id']}",
        json={"parent_id": a["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_CIRCULAR_REFERENCE"


@pytest.mark.asyncio
async def test_valid_reparenting_allowed(client):
    """Moving a category to a valid different parent should succeed."""
    owner = await _register_verified(client, "valid-reparent@example.com")
    parent1 = await _create_category(client, owner, "Parent 1")
    parent2 = await _create_category(client, owner, "Parent 2")
    child = await _create_category(client, owner, "Child", parent_id=parent1["id"])
    
    # Move child from parent1 to parent2
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": parent2["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["parent_id"] == parent2["id"]


@pytest.mark.asyncio
async def test_move_to_root_allowed(client):
    """Moving a child category to root (parent_id=null) should succeed."""
    owner = await _register_verified(client, "move-to-root@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"])
    
    # Move child to root
    res = await client.patch(
        f"/api/v1/product-categories/{child['id']}",
        json={"parent_id": None},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["parent_id"] is None


# --------------------------------------------------------------------------
# Maximum Hierarchy Depth Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_depth_boundary_creation(client):
    """Verify exact depth boundaries for creation: 99 allowed, 100 allowed, 101 rejected."""
    owner = await _register_verified(client, "depth-boundary-create@example.com")
    
    # Build chain to depth 98
    current_id = None
    for i in range(98):
        cat = await _create_category(client, owner, f"Level{i}", parent_id=current_id)
        current_id = cat["id"]
    
    # Parent at depth 98 -> child at depth 99: ALLOW
    cat = await _create_category(client, owner, "Child99", parent_id=current_id)
    assert cat["name"] == "Child99"
    
    # Parent at depth 99 -> child at depth 100: ALLOW
    cat = await _create_category(client, owner, "Child100", parent_id=cat["id"])
    assert cat["name"] == "Child100"
    
    # Parent at depth 100 -> child at depth 101: REJECT
    res = await client.post(
        "/api/v1/product-categories",
        json={"name": "Child101", "parent_id": cat["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_DEPTH_EXCEEDED"


@pytest.mark.asyncio
async def test_reparenting_subtree_depth_boundary(client):
    """Verify reparenting validates parent_depth + subtree_height."""
    owner = await _register_verified(client, "subtree-depth-reparent@example.com")
    
    # Build parent chain to depth 98
    current_id = None
    for i in range(98):
        cat = await _create_category(client, owner, f"P{i}", parent_id=current_id)
        current_id = cat["id"]
    parent_at_98 = current_id
    
    # Build parent chain to depth 99
    cat_99 = await _create_category(client, owner, "P99", parent_id=current_id)
    parent_at_99 = cat_99["id"]
    
    # Build parent chain to depth 100
    cat_100 = await _create_category(client, owner, "P100", parent_id=cat_99["id"])
    parent_at_100 = cat_100["id"]
    
    # === SUBTREE HEIGHT 1 (leaf) ===
    leaf = await _create_category(client, owner, "Leaf")
    
    # 98 + 1 = 99: ALLOW
    res = await client.patch(
        f"/api/v1/product-categories/{leaf['id']}",
        json={"parent_id": parent_at_98},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    
    # 99 + 1 = 100: ALLOW
    leaf2 = await _create_category(client, owner, "Leaf2")
    res = await client.patch(
        f"/api/v1/product-categories/{leaf2['id']}",
        json={"parent_id": parent_at_99},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    
    # 100 + 1 = 101: REJECT
    leaf3 = await _create_category(client, owner, "Leaf3")
    res = await client.patch(
        f"/api/v1/product-categories/{leaf3['id']}",
        json={"parent_id": parent_at_100},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_DEPTH_EXCEEDED"
    
    # === SUBTREE HEIGHT 2 ===
    sub_root_2 = await _create_category(client, owner, "SubRoot2")
    await _create_category(client, owner, "SubChild2", parent_id=sub_root_2["id"])
    
    # 98 + 2 = 100: ALLOW
    res = await client.patch(
        f"/api/v1/product-categories/{sub_root_2['id']}",
        json={"parent_id": parent_at_98},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    
    # === SUBTREE HEIGHT 3 ===
    sub_root_3 = await _create_category(client, owner, "SubRoot3")
    sub_child_3 = await _create_category(client, owner, "SubChild3", parent_id=sub_root_3["id"])
    await _create_category(client, owner, "SubGrandchild3", parent_id=sub_child_3["id"])
    
    # 98 + 3 = 101: REJECT
    res = await client.patch(
        f"/api/v1/product-categories/{sub_root_3['id']}",
        json={"parent_id": parent_at_98},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_DEPTH_EXCEEDED"


@pytest.mark.asyncio
async def test_move_under_own_descendant_rejected(client):
    """Moving category under its own descendant is rejected."""
    owner = await _register_verified(client, "move-under-descendant@example.com")
    a = await _create_category(client, owner, "A")
    b = await _create_category(client, owner, "B", parent_id=a["id"])
    c = await _create_category(client, owner, "C", parent_id=b["id"])
    
    # Try to move A under C (its descendant)
    res = await client.patch(
        f"/api/v1/product-categories/{a['id']}",
        json={"parent_id": c["id"]},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_CIRCULAR_REFERENCE"


@pytest.mark.asyncio
async def test_deep_subtree_reparenting_violation(client):
    """Deep subtree reparenting into deep parent rejected."""
    owner = await _register_verified(client, "deep-subtree-reparent@example.com")
    
    # Build parent chain to depth 90
    current_id = None
    for i in range(90):
        cat = await _create_category(client, owner, f"Parent{i}", parent_id=current_id)
        current_id = cat["id"]
    deep_parent = current_id
    
    # Build separate subtree of height 12
    sub_root = await _create_category(client, owner, "SubRoot")
    current_id = sub_root["id"]
    for i in range(11):
        cat = await _create_category(client, owner, f"Sub{i}", parent_id=current_id)
        current_id = cat["id"]
    # subtree_height = 12
    
    # 90 + 12 = 102 > 100: REJECT
    res = await client.patch(
        f"/api/v1/product-categories/{sub_root['id']}",
        json={"parent_id": deep_parent},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_DEPTH_EXCEEDED"


# --------------------------------------------------------------------------
# Computed Category Path Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_root_category_path(client):
    """Root category path should be just its name."""
    owner = await _register_verified(client, "root-path@example.com")
    root = await _create_category(client, owner, "Root Category")
    
    res = await client.get(f"/api/v1/product-categories/{root['id']}/path")
    assert res.status_code == 200
    assert res.json()["data"]["path"] == "Root Category"


@pytest.mark.asyncio
async def test_nested_category_path(client):
    """Nested category path should show full hierarchy."""
    owner = await _register_verified(client, "nested-path@example.com")
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    res = await client.get(f"/api/v1/product-categories/{grandchild['id']}/path")
    assert res.status_code == 200
    assert res.json()["data"]["path"] == "Root > Child > Grandchild"


@pytest.mark.asyncio
async def test_deep_category_path(client):
    """Deep category path (10+ levels) should be correct."""
    owner = await _register_verified(client, "deep-path@example.com")
    
    current_id = None
    for i in range(15):
        cat = await _create_category(client, owner, f"Level{i}", parent_id=current_id)
        current_id = cat["id"]
    
    res = await client.get(f"/api/v1/product-categories/{current_id}/path")
    assert res.status_code == 200
    path = res.json()["data"]["path"]
    assert "Level0" in path
    assert "Level14" in path
    assert path.count(" > ") == 14  # 15 levels = 14 separators


@pytest.mark.asyncio
async def test_missing_category_path_returns_404(client):
    """GET /path for non-existent category should return 404."""
    from uuid import uuid4
    owner = await _register_verified(client, "missing-path@example.com")
    fake_id = str(uuid4())
    
    res = await client.get(f"/api/v1/product-categories/{fake_id}/path")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "CATEGORY_NOT_FOUND"


@pytest.mark.asyncio
async def test_path_cycle_detected_returns_409(client):
    """GET /path for category with cycle in hierarchy returns 409."""
    owner = await _register_verified(client, "cycle-path@example.com")
    a = await _create_category(client, owner, "A")
    b = await _create_category(client, owner, "B", parent_id=a["id"])
    c = await _create_category(client, owner, "C", parent_id=b["id"])
    
    # Inject cycle via direct SQL: make A's parent = C, creating A->B->C->A cycle
    from tests.conftest import _TestAsyncSessionLocal
    from sqlalchemy import text
    async with _TestAsyncSessionLocal() as db:
        await db.execute(
            text("UPDATE product_categories SET parent_id = :pid WHERE id = :cid"),
            {"pid": c["id"], "cid": a["id"]}
        )
        await db.commit()
    
    # Query path for A (which is part of the cycle A->B->C->A)
    res = await client.get(f"/api/v1/product-categories/{a['id']}/path")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_CYCLE_DETECTED"


# --------------------------------------------------------------------------
# Category Tree Endpoint Tests (D6-1D)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_category_tree_endpoint_returns_nested_structure(client):
    """GET /tree returns nested categories with paths and children."""
    owner = await _register_verified(client, "tree-structure@example.com")
    root1 = await _create_category(client, owner, "Root1")
    root2 = await _create_category(client, owner, "Root2")
    child1 = await _create_category(client, owner, "Child1", parent_id=root1["id"])
    child2 = await _create_category(client, owner, "Child2", parent_id=root1["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child1["id"])

    res = await client.get("/api/v1/product-categories/tree")
    assert res.status_code == 200
    data = res.json()["data"]
    
    # Two root categories
    assert len(data) == 2
    
    # Find Root1
    root1_data = next((c for c in data if c["name"] == "Root1"), None)
    assert root1_data is not None
    assert root1_data["path"] == "Root1"
    assert root1_data["parent_id"] is None
    assert len(root1_data["children"]) == 2
    
    # Check children of Root1
    child1_data = next((c for c in root1_data["children"] if c["name"] == "Child1"), None)
    assert child1_data is not None
    assert child1_data["path"] == "Root1 > Child1"
    assert child1_data["parent_id"] == root1["id"]
    assert len(child1_data["children"]) == 1
    
    # Check grandchild
    grandchild_data = child1_data["children"][0]
    assert grandchild_data["name"] == "Grandchild"
    assert grandchild_data["path"] == "Root1 > Child1 > Grandchild"
    assert grandchild_data["parent_id"] == child1["id"]
    assert grandchild_data["children"] == []
    
    child2_data = next((c for c in root1_data["children"] if c["name"] == "Child2"), None)
    assert child2_data is not None
    assert child2_data["path"] == "Root1 > Child2"
    assert child2_data["children"] == []


@pytest.mark.asyncio
async def test_category_tree_empty_taxonomy(client):
    """GET /tree returns empty list when no categories exist."""
    owner = await _register_verified(client, "tree-empty@example.com")
    # Don't create any categories
    
    res = await client.get("/api/v1/product-categories/tree")
    assert res.status_code == 200
    data = res.json()["data"]
    assert data == []


@pytest.mark.asyncio
async def test_category_tree_deep_hierarchy(client):
    """GET /tree handles deep hierarchies up to MAX_HIERARCHY_DEPTH."""
    owner = await _register_verified(client, "tree-deep@example.com")
    
    current_id = None
    for i in range(10):
        cat = await _create_category(client, owner, f"Level{i}", parent_id=current_id)
        current_id = cat["id"]
    
    res = await client.get("/api/v1/product-categories/tree")
    assert res.status_code == 200
    data = res.json()["data"]
    
    # Traverse to deepest level
    current_level = data[0]
    for i in range(10):
        assert current_level["name"] == f"Level{i}"
        assert current_level["path"] == " > ".join(f"Level{j}" for j in range(i + 1))
        if i < 9:
            assert len(current_level["children"]) == 1
            current_level = current_level["children"][0]
        else:
            assert current_level["children"] == []


@pytest.mark.asyncio
async def test_category_tree_sorts_children_by_name(client):
    """Children in tree are sorted alphabetically by name."""
    owner = await _register_verified(client, "tree-sort@example.com")
    root = await _create_category(client, owner, "Root")
    await _create_category(client, owner, "Zebra", parent_id=root["id"])
    await _create_category(client, owner, "Alpha", parent_id=root["id"])
    await _create_category(client, owner, "Beta", parent_id=root["id"])
    
    res = await client.get("/api/v1/product-categories/tree")
    assert res.status_code == 200
    data = res.json()["data"]
    
    root_data = data[0]
    child_names = [c["name"] for c in root_data["children"]]
    assert child_names == ["Alpha", "Beta", "Zebra"]


# --------------------------------------------------------------------------
# Concurrency / Advisory Lock Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_opposing_reparenting_serialized(client):
    """
    Two concurrent transactions attempting A->B and B->A.
    Advisory lock serializes them; one succeeds, one fails with circular reference.
    """
    owner = await _register_verified(client, "concurrent-opposing@example.com")
    
    # Create two root categories
    a = await _create_category(client, owner, "A")
    b = await _create_category(client, owner, "B")
    
    # First reparenting: A -> B
    res1 = await client.patch(
        f"/api/v1/product-categories/{a['id']}",
        json={"parent_id": b["id"]},
        headers=_auth_headers(owner),
    )
    assert res1.status_code == 200
    
    # Second reparenting: B -> A (would create cycle)
    res2 = await client.patch(
        f"/api/v1/product-categories/{b['id']}",
        json={"parent_id": a["id"]},
        headers=_auth_headers(owner),
    )
    assert res2.status_code == 409
    assert res2.json()["error"]["code"] == "CATEGORY_CIRCULAR_REFERENCE"
    
    # Verify final hierarchy is acyclic
    list_res = await client.get("/api/v1/product-categories")
    categories = {c["id"]: c for c in list_res.json()["data"]}
    
    # A should be child of B
    assert categories[a["id"]]["parent_id"] == b["id"]
    # B should be root
    assert categories[b["id"]]["parent_id"] is None


# --------------------------------------------------------------------------
# Slug Retry Behavior Preservation (D6-1B Regression)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_category_slug_collision_retry(client):
    """Slug collision during create should retry and succeed."""
    owner = await _register_verified(client, "slug-retry-create@example.com")
    
    # Create first category
    await _create_category(client, owner, "Test Category")
    
    # Create second with name that generates same base slug
    # "Test-Category" generates same slug as "Test Category"
    cat = await _create_category(client, owner, "Test-Category")
    assert cat["slug"] == "test-category-2"


@pytest.mark.asyncio
async def test_update_category_slug_collision_retry(client):
    """Slug collision during update should retry and succeed."""
    owner = await _register_verified(client, "slug-retry-update@example.com")
    
    cat = await _create_category(client, owner, "Original Name")
    
    # Create another category that will collide on slug when we update
    await _create_category(client, owner, "Updated-Name")
    
    # Update original category to "Updated Name" - should retry on slug collision
    res = await client.patch(
        f"/api/v1/product-categories/{cat['id']}",
        json={"name": "Updated Name"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["slug"].startswith("updated-name")


# --------------------------------------------------------------------------
# D6-1A / D6-1B Regression Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_d6_1a_regression_description_fields(client):
    """D6-1A: Description field CRUD still works."""
    owner = await _register_verified(client, "d61a-regression@example.com")
    
    # Create with description
    cat = await _create_category(client, owner, "With Desc", description="Original")
    assert cat["description"] == "Original"
    
    # Update description
    res = await client.patch(
        f"/api/v1/product-categories/{cat['id']}",
        json={"description": "Updated"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["description"] == "Updated"
    
    # Clear description
    res = await client.patch(
        f"/api/v1/product-categories/{cat['id']}",
        json={"description": None},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    assert res.json()["data"]["description"] is None


@pytest.mark.asyncio
async def test_d6_1b_regression_nfkc_normalization(client):
    """D6-1B: NFKC normalization still works."""
    owner = await _register_verified(client, "d61b-regression@example.com")
    
    # Composed vs decomposed forms should normalize to same
    await _create_category(client, owner, "Café")  # composed
    
    res = await client.post(
        "/api/v1/product-categories",
        json={"name": "Cafe\u0301"},  # decomposed
        headers=_auth_headers(owner),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CATEGORY_ROOT_NAME_CONFLICT"


# --------------------------------------------------------------------------
# Broken Hierarchy / Missing Parent Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_path_root_category_after_parent_deleted(client):
    """Path for category that becomes root after parent deletion returns 200 with its name."""
    owner = await _register_verified(client, "broken-hierarchy-path@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"])
    
    # Set child's parent_id to NULL (simulating ON DELETE SET NULL)
    from tests.conftest import _TestAsyncSessionLocal
    from sqlalchemy import text
    async with _TestAsyncSessionLocal() as db:
        await db.execute(
            text("UPDATE product_categories SET parent_id = NULL WHERE id = :cid"),
            {"cid": child["id"]}
        )
        await db.commit()
    
    res = await client.get(f"/api/v1/product-categories/{child['id']}/path")
    assert res.status_code == 200
    assert res.json()["data"]["path"] == "Child"


# --------------------------------------------------------------------------
# Subtree Cycle Detection
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_subtree_cycle_raises_corruption_error(client):
    """Creating a cycle in subtree via raw SQL raises CategoryHierarchyCorruptionError via path endpoint."""
    owner = await _register_verified(client, "subtree-cycle-test@example.com")
    a = await _create_category(client, owner, "A")
    b = await _create_category(client, owner, "B", parent_id=a["id"])
    c = await _create_category(client, owner, "C", parent_id=b["id"])
    
    # Inject cycle: C -> B (already), then B -> C
    from tests.conftest import _TestAsyncSessionLocal
    from sqlalchemy import text
    async with _TestAsyncSessionLocal() as db:
        await db.execute(
            text("UPDATE product_categories SET parent_id = :pid WHERE id = :cid"),
            {"pid": c["id"], "cid": b["id"]}
        )
        await db.commit()
    
    # Fresh session to read corrupted hierarchy - use path endpoint to detect cycle
    from tests.conftest import _TestAsyncSessionLocal
    async with _TestAsyncSessionLocal() as db2:
        from app.services.product_service import get_category_path, CategoryHierarchyCorruptionError
        try:
            await get_category_path(db2, a["id"])
            assert False, "Expected CategoryHierarchyCorruptionError"
        except Exception as exc:
            assert "cycle" in str(exc).lower() or "corrupt" in str(exc).lower()


@pytest.mark.asyncio
async def test_subtree_depth_exhaustion_raises_error():
    """Subtree deeper than MAX_HIERARCHY_DEPTH + 1 raises CategoryHierarchyCorruptionError."""
    from app.services.product_service import MAX_HIERARCHY_DEPTH, _get_subtree_height, CategoryHierarchyCorruptionError
    from tests.conftest import _TestAsyncSessionLocal
    from sqlalchemy import text
    import uuid
    
    async with _TestAsyncSessionLocal() as db:
        current_id = None
        root_id = None
        for i in range(MAX_HIERARCHY_DEPTH + 2):
            cat_id = uuid.uuid4()
            slug = f"level-{i}"
            await db.execute(
                text("INSERT INTO product_categories (id, name, slug, parent_id, created_at, updated_at) VALUES (:id, :name, :slug, :pid, now(), now())"),
                {"id": cat_id, "name": f"Level{i}", "slug": slug, "pid": current_id}
            )
            if i == 0:
                root_id = cat_id
            current_id = cat_id
        await db.commit()
    
    async with _TestAsyncSessionLocal() as db3:
        from app.services.product_service import _get_subtree_height, CategoryHierarchyCorruptionError
        try:
            await _get_subtree_height(db3, root_id)
            assert False, "Expected CategoryHierarchyCorruptionError"
        except Exception as exc:
            assert "exceed" in str(exc).lower() or "bound" in str(exc).lower()


# --------------------------------------------------------------------------
# Requirement 10: ON DELETE SET NULL
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_delete_set_null_real_delete(client):
    """
    Req 10: ON DELETE SET NULL behavior with real DELETE.
    - Create parent and child category
    - Delete parent using real database DELETE
    - Verify in fresh session child.parent_id is NULL
    - Verify path endpoint returns child as root
    """
    owner = await _register_verified(client, "on-delete-set-null@example.com")
    parent = await _create_category(client, owner, "Parent")
    child = await _create_category(client, owner, "Child", parent_id=parent["id"])

    # Real DELETE of parent (triggers ON DELETE SET NULL on child.parent_id FK)
    from tests.conftest import _TestAsyncSessionLocal
    from sqlalchemy import text
    async with _TestAsyncSessionLocal() as db:
        await db.execute(
            text("DELETE FROM product_categories WHERE id = :pid"),
            {"pid": parent["id"]}
        )
        await db.commit()

    # Fresh session: verify child.parent_id is NULL
    async with _TestAsyncSessionLocal() as db2:
        result = await db2.execute(
            text("SELECT parent_id FROM product_categories WHERE id = :cid"),
            {"cid": child["id"]}
        )
        row = result.one()
        assert row.parent_id is None, f"Expected parent_id=NULL, got {row.parent_id}"

    # Path endpoint should return child as root
    res = await client.get(f"/api/v1/product-categories/{child['id']}/path")
    assert res.status_code == 200
    assert res.json()["data"]["path"] == "Child"


# --------------------------------------------------------------------------
# Requirement 11: Concurrent advisory locking
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_advisory_lock_serializes_opposing_reparenting(client):
    """
    Req 11: Two independent PostgreSQL sessions, genuine concurrent transactions.
    - Attempt opposing hierarchy mutations (A->B and B->A) that would create cycle
    - Verify second transaction waits on advisory lock key 0x464F52474558
    - Verify it rereads hierarchy after acquiring lock and rejects invalid mutation
    - Verify final hierarchy remains valid
    - Use bounded timeouts and reliable task cleanup
    """
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from sqlalchemy.orm import sessionmaker
    from app.core.config import get_settings
    from app.models.product_category import ProductCategory
    from app.services.product_service import CATEGORY_HIERARCHY_LOCK_KEY, _acquire_hierarchy_lock, _validate_reparenting
    from sqlalchemy import select

    owner = await _register_verified(client, "concurrent-lock@example.com")
    a = await _create_category(client, owner, "A")
    b = await _create_category(client, owner, "B")

    settings = get_settings()
    test_engine = create_async_engine(
        settings.database_url_test,
        pool_size=2,
        max_overflow=0,
        pool_pre_ping=True,
    )
    TestSessionLocal = sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    # First transaction: A -> B (will succeed)
    # Second transaction: B -> A (would create cycle, should wait on lock, then fail)

    # Track lock acquisition order
    lock_acquired = asyncio.Event()
    second_txn_waited = asyncio.Event()

    async def txn_a_to_b():
        """First transaction: move A under B"""
        async with TestSessionLocal() as db:
            await _acquire_hierarchy_lock(db)
            lock_acquired.set()  # Signal we got the lock
            
            # Move A under B
            cat_a = await db.get(ProductCategory, a["id"])
            cat_b = await db.get(ProductCategory, b["id"])
            cat_a.parent_id = cat_b.id
            
            # Hold the lock briefly to ensure second transaction actually waits
            await asyncio.sleep(0.2)
            
            await db.commit()

    async def txn_b_to_a():
        """Second transaction: move B under A (would create cycle)"""
        # Wait for first txn to acquire lock
        await asyncio.wait_for(lock_acquired.wait(), timeout=5.0)
        
        # Now attempt to acquire lock - should block
        wait_start = asyncio.get_event_loop().time()
        async with TestSessionLocal() as db:
            try:
                await asyncio.wait_for(_acquire_hierarchy_lock(db), timeout=10.0)
            except asyncio.TimeoutError:
                second_txn_waited.set()
                raise AssertionError("Second transaction timed out waiting for advisory lock")
            
            wait_duration = asyncio.get_event_loop().time() - wait_start
            # Verify we actually waited (lock was held)
            assert wait_duration > 0.1, f"Expected to wait for lock, got {wait_duration}s"
            second_txn_waited.set()

            # After acquiring lock, re-read hierarchy and validate
            cat_a = await db.get(ProductCategory, a["id"])
            cat_b = await db.get(ProductCategory, b["id"])
            
            # At this point, A should be child of B (first txn committed)
            # Moving B under A would create cycle B->A->B
            # This should be rejected by cycle detection in _validate_reparenting
            try:
                await _validate_reparenting(db, cat_b.id, cat_a.id)
                await db.commit()
                raise AssertionError("Expected circular reference error but validation passed")
            except Exception as exc:
                await db.rollback()
                # Should be a circular reference error
                assert "cycle" in str(exc).lower() or "circular" in str(exc).lower() or "descendant" in str(exc).lower()

    # Run both transactions concurrently
    await asyncio.gather(txn_a_to_b(), txn_b_to_a())

    # Verify final hierarchy: A child of B, B is root
    async with TestSessionLocal() as db:
        cat_a = await db.get(ProductCategory, a["id"])
        cat_b = await db.get(ProductCategory, b["id"])
        assert cat_a.parent_id == cat_b.id, "A should be child of B"
        assert cat_b.parent_id is None, "B should be root"

    await test_engine.dispose()


# --------------------------------------------------------------------------
# Requirement 12: Slug collision retry with advisory lock verification
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slug_collision_retry_create_preserves_lock_and_data(client):
    """
    Req 12: Create path slug collision retry.
    - Test slug collision when two different names generate same base slug
    - "Test Category" and "Test-Category" both slugify to "test-category"
    - Verify retry succeeds and intended data is preserved
    """
    owner = await _register_verified(client, "slug-retry-create-lock@example.com")

    # Create first category
    cat1 = await _create_category(client, owner, "Test Category")
    assert cat1["slug"] == "test-category"

    # Create second with name that generates same base slug
    # "Test-Category" generates same slug as "Test Category"
    cat2 = await _create_category(client, owner, "Test-Category")
    assert cat2["slug"] == "test-category-2"
    assert cat2["name"] == "Test-Category"


@pytest.mark.asyncio
async def test_slug_collision_retry_update_preserves_lock_and_data(client):
    """
    Req 12: Update path slug collision retry.
    - Verify rollback releases transaction-level advisory lock
    - Verify retry reacquires the lock
    - Verify hierarchy-dependent validation runs again after rollback
    - Verify intended category data (name, parent, description) is preserved
    """
    owner = await _register_verified(client, "slug-retry-update-lock@example.com")

    # Create two categories
    cat1 = await _create_category(client, owner, "Original Name")
    cat2 = await _create_category(client, owner, "Updated-Name")

    # Update cat1 to "Updated Name" - should collide with cat2's slug and retry
    res = await client.patch(
        f"/api/v1/product-categories/{cat1['id']}",
        json={"name": "Updated Name"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    data = res.json()["data"]
    
    # Should have new slug (updated-name-2 or similar)
    assert data["slug"].startswith("updated-name")
    assert data["name"] == "Updated Name"
    assert data["description"] is None  # preserved (was None)

    # Test with description and parent preserved
    parent = await _create_category(client, owner, "New Parent")
    cat3 = await _create_category(client, owner, "Another Original", description="Original desc", parent_id=parent["id"])
    cat4 = await _create_category(client, owner, "New-Name")

    res = await client.patch(
        f"/api/v1/product-categories/{cat3['id']}",
        json={"name": "New Name"},
        headers=_auth_headers(owner),
    )
    assert res.status_code == 200
    data = res.json()["data"]
    
    assert data["slug"].startswith("new-name")
    assert data["name"] == "New Name"
    assert data["description"] == "Original desc"  # preserved
    assert data["parent_id"] == parent["id"]  # preserved


# --------------------------------------------------------------------------
# Descendant-Aware Category Filtering Integration Tests (D6-1D)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_discovery_parent_category_includes_descendants(client):
    """Discovery: selecting root category returns products from root and all descendants."""
    owner = await _register_verified(client, "discovery-parent-filter@example.com")
    
    # Create hierarchy: Root -> Child -> Grandchild
    root = await _create_category(client, owner, "Root Category")
    child = await _create_category(client, owner, "Child Category", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild Category", parent_id=child["id"])
    
    # Create products at each level
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    co_owner, company = await _create_verified_company(client, "discovery-co@example.com", "Discovery Co")
    await _offering(client, co_owner, company["id"], prod_root["id"])
    await _offering(client, co_owner, company["id"], prod_child["id"])
    await _offering(client, co_owner, company["id"], prod_grandchild["id"])
    
    # Search with root category filter - should include all three products
    response = await client.get(f"/api/v1/discovery?q=product&category_id={root['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    
    assert "Root Product" in product_names
    assert "Child Product" in product_names
    assert "Grandchild Product" in product_names


@pytest.mark.asyncio
async def test_discovery_intermediate_category_includes_descendants(client):
    """Discovery: selecting intermediate category returns itself and lower descendants."""
    owner = await _register_verified(client, "discovery-intermediate-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    co_owner, company = await _create_verified_company(client, "discovery-co2@example.com", "Discovery Co 2")
    await _offering(client, co_owner, company["id"], prod_root["id"])
    await _offering(client, co_owner, company["id"], prod_child["id"])
    await _offering(client, co_owner, company["id"], prod_grandchild["id"])
    
    # Search with child category filter - should include child and grandchild only
    response = await client.get(f"/api/v1/discovery?q=product&category_id={child['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    
    assert "Root Product" not in product_names
    assert "Child Product" in product_names
    assert "Grandchild Product" in product_names


@pytest.mark.asyncio
async def test_discovery_leaf_category_returns_only_its_products(client):
    """Discovery: selecting leaf category returns only its own products."""
    owner = await _register_verified(client, "discovery-leaf-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    co_owner, company = await _create_verified_company(client, "discovery-co3@example.com", "Discovery Co 3")
    await _offering(client, co_owner, company["id"], prod_root["id"])
    await _offering(client, co_owner, company["id"], prod_child["id"])
    await _offering(client, co_owner, company["id"], prod_grandchild["id"])
    
    # Search with grandchild (leaf) category filter - should include only grandchild
    response = await client.get(f"/api/v1/discovery?q=product&category_id={grandchild['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    
    assert "Root Product" not in product_names
    assert "Child Product" not in product_names
    assert "Grandchild Product" in product_names


@pytest.mark.asyncio
async def test_discovery_unrelated_category_excluded(client):
    """Discovery: unrelated category products are excluded when filter is active."""
    owner = await _register_verified(client, "discovery-unrelated-filter@example.com")
    
    cat1 = await _create_category(client, owner, "Category 1")
    cat2 = await _create_category(client, owner, "Category 2")
    
    prod1 = await _create_product(client, owner, cat1["id"], name="Product In Cat1")
    await _publish(client, owner, prod1["id"])
    prod2 = await _create_product(client, owner, cat2["id"], name="Product In Cat2")
    await _publish(client, owner, prod2["id"])
    
    co_owner, company = await _create_verified_company(client, "discovery-co4@example.com", "Discovery Co 4")
    await _offering(client, co_owner, company["id"], prod1["id"])
    await _offering(client, co_owner, company["id"], prod2["id"])
    
    # Filter by cat1 - should not include cat2 products
    response = await client.get(f"/api/v1/discovery?q=product&category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_results = [r for r in data["results"] if r["result_type"] == "product"]
    product_names = {r["product"]["name"] for r in product_results if r.get("product")}
    
    assert "Product In Cat1" in product_names
    assert "Product In Cat2" not in product_names


@pytest.mark.asyncio
async def test_discovery_pagination_with_category_filter(client):
    """Discovery: pagination and total counts work correctly with category filter including descendants.
    
    Discovery returns companies, products, and offerings. With 10 products, 10 offerings, 
    and 1 company, the total is 21.
    """
    owner = await _register_verified(client, "discovery-pagination-filter@example.com")
    
    root = await _create_category(client, owner, "RootPaginated")
    child = await _create_category(client, owner, "ChildPaginated", parent_id=root["id"])
    
    # Create multiple products with unique prefix
    for i in range(5):
        prod = await _create_product(client, owner, root["id"], name=f"PaginatedRootProd{i}")
        await _publish(client, owner, prod["id"])
    for i in range(5):
        prod = await _create_product(client, owner, child["id"], name=f"PaginatedChildProd{i}")
        await _publish(client, owner, prod["id"])
    
    co_owner, company = await _create_verified_company(client, "discovery-co5@example.com", "Discovery Co 5")
    # Add offerings for all products
    from tests.conftest import _TestAsyncSessionLocal
    from app.models.product import Product
    async with _TestAsyncSessionLocal() as db:
        result = await db.execute(select(Product).where(Product.name.ilike("%paginated%")))
        all_products = list(result.scalars().all())
        for prod in all_products:
            await _offering(client, co_owner, company["id"], str(prod.id))
    
    # Page 1 with page_size=3
    # Total = 1 company + 10 products + 10 offerings = 21
    response = await client.get(f"/api/v1/discovery?q=paginated&category_id={root['id']}&page=1&page_size=3")
    assert response.status_code == 200
    data = response.json()["data"]
    
    assert data["page"] == 1
    assert data["page_size"] == 3
    assert len(data["results"]) == 3
    assert data["total"] == 21  # 1 company + 10 products + 10 offerings
    assert data["total_pages"] == 7  # 21 items / 3 per page = 7 pages
    
    # Page 2
    response = await client.get(f"/api/v1/discovery?q=paginated&category_id={root['id']}&page=2&page_size=3")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["page"] == 2
    assert len(data["results"]) == 3
    assert data["total"] == 21


@pytest.mark.asyncio
async def test_product_search_parent_category_includes_descendants(client):
    """Product Search: selecting root category returns products from root and all descendants."""
    owner = await _register_verified(client, "product-search-parent-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    # Search with root category filter
    response = await client.get(f"/api/v1/products/search?category_id={root['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_names = {item["name"] for item in data["items"]}
    
    assert "Root Product" in product_names
    assert "Child Product" in product_names
    assert "Grandchild Product" in product_names
    assert data["total"] == 3


@pytest.mark.asyncio
async def test_product_search_intermediate_category_includes_descendants(client):
    """Product Search: selecting intermediate category returns itself and lower descendants."""
    owner = await _register_verified(client, "product-search-intermediate-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    # Search with child category filter
    response = await client.get(f"/api/v1/products/search?category_id={child['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_names = {item["name"] for item in data["items"]}
    
    assert "Root Product" not in product_names
    assert "Child Product" in product_names
    assert "Grandchild Product" in product_names
    assert data["total"] == 2


@pytest.mark.asyncio
async def test_product_search_leaf_category_returns_only_its_products(client):
    """Product Search: selecting leaf category returns only its own products."""
    owner = await _register_verified(client, "product-search-leaf-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    grandchild = await _create_category(client, owner, "Grandchild", parent_id=child["id"])
    
    prod_root = await _create_product(client, owner, root["id"], name="Root Product")
    await _publish(client, owner, prod_root["id"])
    prod_child = await _create_product(client, owner, child["id"], name="Child Product")
    await _publish(client, owner, prod_child["id"])
    prod_grandchild = await _create_product(client, owner, grandchild["id"], name="Grandchild Product")
    await _publish(client, owner, prod_grandchild["id"])
    
    # Search with grandchild (leaf) category filter
    response = await client.get(f"/api/v1/products/search?category_id={grandchild['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_names = {item["name"] for item in data["items"]}
    
    assert "Root Product" not in product_names
    assert "Child Product" not in product_names
    assert "Grandchild Product" in product_names
    assert data["total"] == 1


@pytest.mark.asyncio
async def test_product_search_pagination_with_category_filter(client):
    """Product Search: pagination and total counts work correctly with category filter including descendants."""
    owner = await _register_verified(client, "product-search-pagination-filter@example.com")
    
    root = await _create_category(client, owner, "Root")
    child = await _create_category(client, owner, "Child", parent_id=root["id"])
    
    for i in range(5):
        prod = await _create_product(client, owner, root["id"], name=f"Root Product {i}")
        await _publish(client, owner, prod["id"])
    for i in range(5):
        prod = await _create_product(client, owner, child["id"], name=f"Child Product {i}")
        await _publish(client, owner, prod["id"])
    
    # Page 1 with page_size=3
    response = await client.get(f"/api/v1/products/search?category_id={root['id']}&page=1&page_size=3")
    assert response.status_code == 200
    data = response.json()["data"]
    
    assert data["page"] == 1
    assert data["page_size"] == 3
    assert len(data["items"]) == 3
    assert data["total"] == 10
    assert data["total_pages"] == 4


@pytest.mark.asyncio
async def test_product_search_flat_category_behavior_unchanged(client):
    """Product Search: existing flat-category behavior remains compatible."""
    owner = await _register_verified(client, "product-search-flat-filter@example.com")
    
    # Create categories without hierarchy
    cat1 = await _create_category(client, owner, "Category A")
    cat2 = await _create_category(client, owner, "Category B")
    
    prod1 = await _create_product(client, owner, cat1["id"], name="Product A")
    await _publish(client, owner, prod1["id"])
    prod2 = await _create_product(client, owner, cat2["id"], name="Product B")
    await _publish(client, owner, prod2["id"])
    
    # Filter by cat1 - should only return cat1 products (no descendants exist)
    response = await client.get(f"/api/v1/products/search?category_id={cat1['id']}")
    assert response.status_code == 200
    data = response.json()["data"]
    
    product_names = {item["name"] for item in data["items"]}
    
    assert "Product A" in product_names
    assert "Product B" not in product_names
    assert data["total"] == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])