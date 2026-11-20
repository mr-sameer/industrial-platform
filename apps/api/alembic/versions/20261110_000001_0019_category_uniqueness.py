"""add category uniqueness constraints

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-10 00:00:00 UTC

D6-1B: Add case-insensitive uniqueness constraints on category names.
- Root categories: unique lower(trim(name)) where parent_id IS NULL
- Child categories: unique (parent_id, lower(trim(name))) where parent_id IS NOT NULL
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Root categories: unique lower(trim(name)) where parent_id IS NULL
    op.create_index(
        "uq_category_root_name",
        "product_categories",
        [sa.text("lower(trim(name))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NULL"),
    )
    # Child categories: unique (parent_id, lower(trim(name))) where parent_id IS NOT NULL
    op.create_index(
        "uq_category_parent_name",
        "product_categories",
        ["parent_id", sa.text("lower(trim(name))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_category_parent_name", table_name="product_categories")
    op.drop_index("uq_category_root_name", table_name="product_categories")