"""add_review_requested_to_resolution_state

Revision ID: ef57332cda58
Revises: 0026
Create Date: 2026-12-06 14:16:12.492034
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ef57332cda58'
down_revision: Union[str, None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add 'review_requested' to the existing resolution_state enum
    op.execute("ALTER TYPE resolution_state ADD VALUE IF NOT EXISTS 'review_requested'")


def downgrade() -> None:
    # Note: PostgreSQL does not support removing enum values
    # This would require recreating the enum type
    pass
