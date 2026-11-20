"""add acquisition_outbox table for transactional outbox pattern

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-20 10:00:00 UTC

P0-3: Transactional Outbox — Job and outbox event committed in one
database transaction. ARQ dispatch with bounded retry and backoff.
Idempotency and duplicate-side-effect protection. Outbox reconciler.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0021'
down_revision: Union[str, None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types
    outbox_event_type_enum = postgresql.ENUM(
        'acquisition_job_created', 'acquisition_job_retry',
        name='outbox_event_type',
        create_type=True,
    )
    outbox_event_type_enum.create(op.get_bind(), checkfirst=True)

    outbox_event_status_enum = postgresql.ENUM(
        'pending', 'processing', 'completed', 'failed', 'dead_letter',
        name='outbox_event_status',
        create_type=True,
    )
    outbox_event_status_enum.create(op.get_bind(), checkfirst=True)

    # Create acquisition_outbox table
    op.create_table(
        'acquisition_outbox',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'event_type',
            postgresql.ENUM(
                'acquisition_job_created', 'acquisition_job_retry',
                name='outbox_event_type',
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column('correlation_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('idempotency_key', sa.String(255), nullable=False, unique=True),
        sa.Column('payload', postgresql.JSONB(), nullable=False),
        sa.Column(
            'status',
            postgresql.ENUM(
                'pending', 'processing', 'completed', 'failed', 'dead_letter',
                name='outbox_event_status',
                create_type=False,
            ),
            nullable=False,
            server_default='pending',
        ),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('max_retries', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('next_retry_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['job_id'], ['acquisition_jobs.id'], ondelete='SET NULL'),
    )
    
    # Indexes
    op.create_index('ix_acquisition_outbox_event_type', 'acquisition_outbox', ['event_type'])
    op.create_index('ix_acquisition_outbox_correlation_id', 'acquisition_outbox', ['correlation_id'])
    op.create_index('ix_acquisition_outbox_idempotency_key', 'acquisition_outbox', ['idempotency_key'], unique=True)
    op.create_index('ix_acquisition_outbox_status', 'acquisition_outbox', ['status'])
    op.create_index('ix_acquisition_outbox_job_id', 'acquisition_outbox', ['job_id'])
    op.create_index('ix_acquisition_outbox_pending_retry', 'acquisition_outbox', ['status', 'next_retry_at'])
    op.create_index('ix_acquisition_outbox_correlation_status', 'acquisition_outbox', ['correlation_id', 'status'])


def downgrade() -> None:
    op.drop_table('acquisition_outbox')
    postgresql.ENUM(name='outbox_event_status').drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name='outbox_event_type').drop(op.get_bind(), checkfirst=True)