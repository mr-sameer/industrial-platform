"""Add product entity resolution support to entity_resolution_candidates

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-22

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add entity_type enum
    entity_type_enum = postgresql.ENUM(
        "company", "product", name="entity_type", create_type=True
    )
    entity_type_enum.create(op.get_bind(), checkfirst=True)

    # Add entity_type column with default 'company' for backward compatibility
    op.add_column(
        "entity_resolution_candidates",
        sa.Column(
            "entity_type",
            entity_type_enum,
            nullable=False,
            server_default="company",
        ),
    )

    # Add candidate_product_id column
    op.add_column(
        "entity_resolution_candidates",
        sa.Column(
            "candidate_product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("products.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    # Remove server_default after adding column
    op.alter_column(
        "entity_resolution_candidates",
        "entity_type",
        server_default=None,
    )


def downgrade() -> None:
    # Drop candidate_product_id column
    op.drop_column("entity_resolution_candidates", "candidate_product_id")

    # Drop entity_type column
    op.drop_column("entity_resolution_candidates", "entity_type")

    # Drop enum type
    entity_type_enum = postgresql.ENUM(
        "company", "product", name="entity_type", create_type=False
    )
    entity_type_enum.drop(op.get_bind(), checkfirst=True)