"""add extraction_job and taxonomy tables for Stage 2.5

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-21 00:00:00 UTC

Stage 2.5A: Extraction pipeline foundation tables.
- extraction_jobs: job lifecycle for extraction runs
- manufacturing_processes: canonical process taxonomy
- materials: canonical material taxonomy
- material_aliases: alias mapping for materials
- industry_applications: canonical industry/application taxonomy (NAICS-aligned)
- industry_application_aliases: alias mapping for industries
- certification_types: canonical certification taxonomy
- certification_type_aliases: alias mapping for certifications
- taxonomy_candidates: staging table for new terms discovered during extraction
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0022'
down_revision: Union[str, None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=True)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def upgrade() -> None:
    # --- Create enum types ---
    extraction_job_status_enum = _create_enum(
        'extraction_job_status',
        ['pending', 'running', 'succeeded', 'failed', 'partial', 'cancelled']
    )

    taxonomy_type_enum = _create_enum(
        'taxonomy_type',
        ['process', 'material', 'industry', 'certification']
    )

    taxonomy_candidate_status_enum = _create_enum(
        'taxonomy_candidate_status',
        ['pending', 'approved', 'rejected', 'merged']
    )

    # --- extraction_jobs table ---
    op.create_table(
        'extraction_jobs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'raw_observation_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('raw_observations.id', ondelete='RESTRICT'),
            nullable=False,
            index=True,
        ),
        sa.Column('extraction_version', sa.String(50), nullable=False),
        sa.Column(
            'status',
            postgresql.ENUM(
                'pending', 'running', 'succeeded', 'failed', 'partial', 'cancelled',
                name='extraction_job_status',
                create_type=False,
            ),
            nullable=False,
            default='pending',
            server_default='pending',
        ),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('company_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('product_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('spec_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('capability_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('industry_app_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('evidence_created', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('avg_confidence', sa.Float(), nullable=True),
        sa.Column('warnings', postgresql.JSONB(), nullable=True),
        sa.Column('errors', postgresql.JSONB(), nullable=True),
        sa.Column('retry_count', sa.Integer(), nullable=False, default=0, server_default='0'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )

    op.create_index(
        'uq_extraction_job_raw_obs_version',
        'extraction_jobs',
        ['raw_observation_id', 'extraction_version'],
        unique=True,
    )
    op.create_index('ix_extraction_job_status_created', 'extraction_jobs', ['status', 'created_at'])

    # --- manufacturing_processes table ---
    op.create_table(
        'manufacturing_processes',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('slug', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column(
            'parent_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('manufacturing_processes.id', ondelete='SET NULL'),
            nullable=True,
            index=True,
        ),
        sa.Column('aliases', postgresql.JSONB(), nullable=True),
        sa.Column('category_tags', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )

    # --- materials table ---
    op.create_table(
        'materials',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('slug', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('base_material', sa.String(80), nullable=True, index=True),
        sa.Column('grade', sa.String(80), nullable=True, index=True),
        sa.Column('standard', sa.String(80), nullable=True),
        sa.Column('aliases', postgresql.JSONB(), nullable=True),
        sa.Column('category_tags', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    op.create_index('ix_materials_base_grade', 'materials', ['base_material', 'grade'])

    # --- material_aliases table ---
    op.create_table(
        'material_aliases',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'material_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('materials.id', ondelete='CASCADE'),
            nullable=False,
            index=True,
        ),
        sa.Column('alias', sa.String(120), nullable=False, index=True),
        sa.Column('source', sa.String(50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('uq_material_alias', 'material_aliases', ['material_id', 'alias'], unique=True)

    # --- industry_applications table ---
    op.create_table(
        'industry_applications',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('slug', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('naics_code', sa.String(16), nullable=True, index=True),
        sa.Column('sic_code', sa.String(16), nullable=True, index=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column(
            'parent_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('industry_applications.id', ondelete='SET NULL'),
            nullable=True,
            index=True,
        ),
        sa.Column('aliases', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )

    # --- industry_application_aliases table ---
    op.create_table(
        'industry_application_aliases',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'industry_application_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('industry_applications.id', ondelete='CASCADE'),
            nullable=False,
            index=True,
        ),
        sa.Column('alias', sa.String(120), nullable=False, index=True),
        sa.Column('source', sa.String(50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('uq_industry_alias', 'industry_application_aliases', ['industry_application_id', 'alias'], unique=True)

    # --- certification_types table ---
    op.create_table(
        'certification_types',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False, unique=True, index=True),
        sa.Column('short_name', sa.String(40), nullable=False, unique=True, index=True),
        sa.Column('issuing_body', sa.String(80), nullable=True, index=True),
        sa.Column('scope_template', sa.Text(), nullable=True),
        sa.Column('document_type_enum', sa.String(40), nullable=True, index=True),
        sa.Column('aliases', postgresql.JSONB(), nullable=True),
        sa.Column('category_tags', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    op.create_index('ix_cert_type_issuing_body', 'certification_types', ['issuing_body'])

    # --- certification_type_aliases table ---
    op.create_table(
        'certification_type_aliases',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'certification_type_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('certification_types.id', ondelete='CASCADE'),
            nullable=False,
            index=True,
        ),
        sa.Column('alias', sa.String(120), nullable=False, index=True),
        sa.Column('source', sa.String(50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('uq_cert_type_alias', 'certification_type_aliases', ['certification_type_id', 'alias'], unique=True)

    # --- taxonomy_candidates table ---
    op.create_table(
        'taxonomy_candidates',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            'taxonomy_type',
            postgresql.ENUM(
                'process', 'material', 'industry', 'certification',
                name='taxonomy_type',
                create_type=False,
            ),
            nullable=False,
            index=True,
        ),
        sa.Column('proposed_name', sa.String(120), nullable=False),
        sa.Column('proposed_aliases', postgresql.JSONB(), nullable=True),
        sa.Column(
            'source_raw_observation_id',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('raw_observations.id', ondelete='RESTRICT'),
            nullable=False,
            index=True,
        ),
        sa.Column('extraction_context', postgresql.JSONB(), nullable=True),
        sa.Column(
            'status',
            postgresql.ENUM(
                'pending', 'approved', 'rejected', 'merged',
                name='taxonomy_candidate_status',
                create_type=False,
            ),
            nullable=False,
            default='pending',
            server_default='pending',
        ),
        sa.Column(
            'reviewed_by',
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey('users.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('merged_into_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('proposed_parent_name', sa.String(120), nullable=True),
        sa.Column('proposed_category_tags', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    op.create_index('ix_taxonomy_candidate_type_status', 'taxonomy_candidates', ['taxonomy_type', 'status'])
    op.create_index('ix_taxonomy_candidate_source_obs', 'taxonomy_candidates', ['source_raw_observation_id'])


def downgrade() -> None:
    # Drop tables in reverse order of creation (respecting FKs)
    op.drop_table('taxonomy_candidates')
    op.drop_table('certification_type_aliases')
    op.drop_table('certification_types')
    op.drop_table('industry_application_aliases')
    op.drop_table('industry_applications')
    op.drop_table('material_aliases')
    op.drop_table('materials')
    op.drop_table('manufacturing_processes')
    op.drop_table('extraction_jobs')

    # Drop enum types
    postgresql.ENUM(name='taxonomy_candidate_status').drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name='taxonomy_type').drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name='extraction_job_status').drop(op.get_bind(), checkfirst=True)