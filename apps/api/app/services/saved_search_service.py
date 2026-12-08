"""
Saved Search service — D4 Phase 3. Persistence and validation only.

Ownership is enforced at the query level (matching the Requirement pattern:
404 for non-owners, no existence leak).
"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.saved_search import SavedSearch
from app.schemas.discovery import SavedSearchCreate, SavedSearchFilters

if TYPE_CHECKING:
    from app.models.user import User


class DuplicateSavedSearchNameError(Exception):
    """Raised when a user tries to create a saved search with a name they already used."""

    def __init__(self, name: str):
        self.name = name
        super().__init__(f"Saved search with name '{name}' already exists")

    @property
    def code(self) -> str:
        return "DUPLICATE_SAVED_SEARCH_NAME"


class SavedSearchNotFoundError(Exception):
    def __init__(self, search_id: uuid.UUID):
        self.search_id = search_id
        super().__init__(f"Saved search {search_id} not found")

    @property
    def code(self) -> str:
        return "SAVED_SEARCH_NOT_FOUND"


_VALID_FILTER_KEYS = frozenset(
    {"country", "state", "city", "category_id", "role", "roles", "capability_ids"}
)
_MAX_NAME_LENGTH = 255
_MAX_QUERY_LENGTH = 255


def _validate_filters(
    filters: dict[str, str | None] | SavedSearchFilters | None,
) -> dict[str, str | list[str] | None]:
    """
    Validate and sanitize filters. Only allow known keys from Discovery endpoint.
    Returns cleaned filters dict.
    """
    if not filters:
        return {}

    if isinstance(filters, SavedSearchFilters):
        filters = filters.model_dump(mode="json", exclude_none=False)
    elif isinstance(filters, dict):
        filters = {
            k: str(v) if isinstance(v, uuid.UUID) else v
            for k, v in filters.items()
        }

    cleaned: dict[str, str | list[str] | None] = {}
    for key, value in filters.items():
        if key not in _VALID_FILTER_KEYS:
            raise ValueError(f"Unknown filter key: {key!r}. Valid keys: {sorted(_VALID_FILTER_KEYS)}")
        if value is not None:
            if key == "capability_ids":
                if not isinstance(value, list):
                    raise ValueError(f"Filter {key!r} must be a list of UUID strings or null")
                for item in value:
                    if not isinstance(item, str):
                        raise ValueError(f"Filter {key!r} must contain only strings")
                    try:
                        uuid.UUID(item)
                    except ValueError:
                        raise ValueError(f"capability_ids must be valid UUIDs: {item!r}")
                cleaned[key] = value
            elif key == "roles":
                if not isinstance(value, list):
                    raise ValueError(f"Filter {key!r} must be a list of strings or null")
                for item in value:
                    if not isinstance(item, str):
                        raise ValueError(f"Filter {key!r} must contain only strings")
                    if item not in {
                        "manufacturer",
                        "supplier",
                        "distributor",
                        "exporter",
                        "service_provider",
                    }:
                        raise ValueError(f"Invalid role value in roles: {item!r}")
                cleaned[key] = value
            else:
                if not isinstance(value, str):
                    raise ValueError(f"Filter {key!r} must be a string or null")
                if key in {"country", "state", "city"} and len(value) > 120:
                    raise ValueError(f"Filter {key!r} exceeds max length of 120")
                if key == "role" and value not in {
                    "manufacturer", "supplier", "distributor", "exporter", "service_provider"
                }:
                    raise ValueError(f"Invalid role value: {value!r}")
                if key == "category_id":
                    try:
                        uuid.UUID(value)
                    except ValueError:
                        raise ValueError(f"category_id must be a valid UUID: {value!r}")
                cleaned[key] = value
    return cleaned


def _validate_name(name: str) -> str:
    """Validate and trim saved search name."""
    trimmed = name.strip()
    if not trimmed:
        raise ValueError("Name cannot be empty or whitespace")
    if len(trimmed) > _MAX_NAME_LENGTH:
        raise ValueError(f"Name exceeds maximum length of {_MAX_NAME_LENGTH}")
    return trimmed


def _validate_query(query: str) -> str:
    """Validate and trim query."""
    trimmed = query.strip()
    if len(trimmed) < 2:
        raise ValueError("Query must be at least 2 characters")
    if len(trimmed) > _MAX_QUERY_LENGTH:
        raise ValueError(f"Query exceeds maximum length of {_MAX_QUERY_LENGTH}")
    return trimmed


async def create_saved_search(
    db: AsyncSession,
    payload: SavedSearchCreate,
    *,
    created_by: uuid.UUID,
) -> SavedSearch:
    """Create a new saved search for the given user."""
    name = _validate_name(payload.name)
    query = _validate_query(payload.query)
    filters = _validate_filters(payload.filters)

    saved = SavedSearch(
        created_by=created_by,
        name=name,
        query=query,
        filters=filters,
    )
    db.add(saved)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # Check if it's the unique constraint on (created_by, name)
        if "uq_saved_search_user_name" in str(exc.orig):
            raise DuplicateSavedSearchNameError(name) from exc
        raise
    await db.refresh(saved)
    return saved


async def get_saved_search_for_user(
    db: AsyncSession, saved_search_id: uuid.UUID, user_id: uuid.UUID
) -> SavedSearch | None:
    """
    Ownership-scoped — returns None (never the row) if the saved search
    exists but belongs to someone else, matching the Requirement pattern.
    """
    result = await db.execute(
        select(SavedSearch).where(
            SavedSearch.id == saved_search_id, SavedSearch.created_by == user_id
        )
    )
    return result.scalar_one_or_none()


async def list_saved_searches_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[SavedSearch], int]:
    """List saved searches for a user, most recent first."""
    query = select(SavedSearch).where(SavedSearch.created_by == user_id)

    count_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = int(count_result.scalar_one())

    query = (
        query.order_by(SavedSearch.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await db.execute(query)
    return list(result.scalars().all()), total


async def update_saved_search_for_user(
    db: AsyncSession,
    saved_search_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: SavedSearchCreate,
) -> SavedSearch | None:
    """Update a saved search owned by the user. Returns None if not found/not owned."""
    saved = await get_saved_search_for_user(db, saved_search_id, user_id)
    if saved is None:
        return None

    saved.name = _validate_name(payload.name)
    saved.query = _validate_query(payload.query)
    saved.filters = _validate_filters(payload.filters)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_saved_search_user_name" in str(exc.orig):
            raise DuplicateSavedSearchNameError(saved.name) from exc
        raise
    await db.refresh(saved)
    return saved


async def delete_saved_search_for_user(
    db: AsyncSession, saved_search_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """
    Delete a saved search owned by the user.
    Returns True if deleted, False if not found (or not owned).
    """
    result = await db.execute(
        select(SavedSearch).where(
            SavedSearch.id == saved_search_id, SavedSearch.created_by == user_id
        )
    )
    saved = result.scalar_one_or_none()
    if saved is None:
        return False
    await db.delete(saved)
    await db.commit()
    return True