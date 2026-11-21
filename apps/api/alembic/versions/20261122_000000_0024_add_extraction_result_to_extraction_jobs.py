"""Add extraction_result field to extraction_jobs

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-22

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add extraction_result column to extraction_jobs
    op.add_column(
        "extraction_jobs",
        sa.Column(
            "extraction_result",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    # Remove extraction_result column from extraction_jobs
    op.drop_column("extraction_jobs", "extraction_result")