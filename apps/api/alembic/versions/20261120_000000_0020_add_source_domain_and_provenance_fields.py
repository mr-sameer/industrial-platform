"""add source_domain to source_registry and provenance fields to raw_observations

Revision ID: a204e5085654
Revises: 0019
Create Date: 2026-11-20 09:46:49.545492

P0-4: Explicit source_domain column for rate limiting, robots.txt, and legal policy
P0-5: Provenance fields — source_type, fetch_method, source_url, crawl_depth
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0020'
down_revision: Union[str, None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create new enum types for provenance fields
    source_type_enum = postgresql.ENUM(
        'web', 'api', 'structured_file', 'user_submission', 'manual',
        name='source_type',
        create_type=True,
    )
    source_type_enum.create(op.get_bind(), checkfirst=True)

    fetch_method_enum = postgresql.ENUM(
        'http_get', 'api_call', 'file_upload', 'manual_entry', 'webhook', 'scheduled_pull',
        name='fetch_method',
        create_type=True,
    )
    fetch_method_enum.create(op.get_bind(), checkfirst=True)

    # Add source_domain to source_registry
    op.add_column(
        'source_registry',
        sa.Column('source_domain', sa.String(255), nullable=True)
    )
    op.create_index('ix_source_registry_source_domain', 'source_registry', ['source_domain'])

    # Populate source_domain from base_url for existing records
    op.execute("""
        UPDATE source_registry
        SET source_domain = lower(regexp_replace(base_url, '^https?://([^/]+)/?.*$', '\\1'))
        WHERE base_url IS NOT NULL AND base_url != ''
    """)

    # Add provenance fields to raw_observations
    op.add_column(
        'raw_observations',
        sa.Column(
            'source_type',
            postgresql.ENUM(
                'web', 'api', 'structured_file', 'user_submission', 'manual',
                name='source_type',
                create_type=False,
            ),
            nullable=False,
            server_default='web',
        )
    )
    op.add_column(
        'raw_observations',
        sa.Column(
            'fetch_method',
            postgresql.ENUM(
                'http_get', 'api_call', 'file_upload', 'manual_entry', 'webhook', 'scheduled_pull',
                name='fetch_method',
                create_type=False,
            ),
            nullable=False,
            server_default='http_get',
        )
    )
    op.add_column(
        'raw_observations',
        sa.Column('source_url', sa.String(2048), nullable=True)
    )
    op.add_column(
        'raw_observations',
        sa.Column('crawl_depth', sa.Integer(), nullable=False, server_default='0')
    )

    # Add indexes for provenance fields
    op.create_index('ix_raw_observations_source_type', 'raw_observations', ['source_type'])
    op.create_index('ix_raw_observations_crawl_depth', 'raw_observations', ['crawl_depth'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_raw_observations_crawl_depth', table_name='raw_observations')
    op.drop_index('ix_raw_observations_source_type', table_name='raw_observations')
    op.drop_index('ix_source_registry_source_domain', table_name='source_registry')

    # Drop columns from raw_observations
    op.drop_column('raw_observations', 'crawl_depth')
    op.drop_column('raw_observations', 'source_url')
    op.drop_column('raw_observations', 'fetch_method')
    op.drop_column('raw_observations', 'source_type')

    # Drop column from source_registry
    op.drop_column('source_registry', 'source_domain')

    # Drop enum types
    postgresql.ENUM(name='fetch_method').drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name='source_type').drop(op.get_bind(), checkfirst=True)