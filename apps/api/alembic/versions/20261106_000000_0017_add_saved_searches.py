"""add saved searches

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-06 00:00:00 UTC

D4 Phase 3: Saved Searches. One new table: saved_searches.
Zero changes to any existing table.

created_by references users.id with ON DELETE CASCADE.
Unique constraint on (created_by, name) prevents duplicate names per user.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_searches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column(
            "filters",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_saved_searches_created_by", "saved_searches", ["created_by"])
    op.create_unique_constraint(
        "uq_saved_search_user_name", "saved_searches", ["created_by", "name"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_saved_search_user_name", "saved_searches", type_="unique")
    op.drop_index("ix_saved_searches_created_by", table_name="saved_searches")
    op.drop_table("saved_searches")