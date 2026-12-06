"""Allow Factory as subject in GraphRelationship

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-21

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add factory_subject_id column to graph_relationships
    op.add_column(
        "graph_relationships",
        sa.Column(
            "factory_subject_id",
            sa.UUID(as_uuid=True),
            sa.ForeignKey("factories.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )

    # Drop the existing check constraint that only allows company as subject
    op.drop_constraint(
        "ck_graph_relationship_subject_is_company",
        "graph_relationships",
        type_="check",
    )

    # Add new check constraint allowing both company and factory as subjects
    op.create_check_constraint(
        "ck_graph_relationship_subject_type_valid",
        "graph_relationships",
        "((subject_type = 'company' AND company_subject_id IS NOT NULL AND factory_subject_id IS NULL) OR "
        "(subject_type = 'factory' AND factory_subject_id IS NOT NULL AND company_subject_id IS NULL))",
    )


def downgrade() -> None:
    # Drop the new check constraint
    op.drop_constraint(
        "ck_graph_relationship_subject_type_valid",
        "graph_relationships",
        type_="check",
    )

    # Recreate the original check constraint
    op.create_check_constraint(
        "ck_graph_relationship_subject_is_company",
        "graph_relationships",
        "(subject_type = 'company' AND company_subject_id IS NOT NULL)",
    )

    # Drop the factory_subject_id column
    op.drop_column("graph_relationships", "factory_subject_id")