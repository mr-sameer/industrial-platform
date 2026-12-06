"""
Add document scan status table for malware scanning pipeline.

Revision ID: 0026
Revises: 0025
Create Date: 2024-12-05 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM


# revision identifiers, used by Alembic.
revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum type for document scan status
    op.execute("""
        CREATE TYPE doc_scan_status_enum AS ENUM (
            'uploaded', 'quarantined', 'scanning', 'clean',
            'infected', 'scan_failed', 'released', 'rejected'
        )
    """)

    # Create table using the enum type
    op.execute("""
        CREATE TABLE document_scan_status (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            storage_key VARCHAR(512) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            file_size_bytes INTEGER NOT NULL DEFAULT 0,
            content_type VARCHAR(100) NOT NULL,
            file_sha256 VARCHAR(64) NOT NULL,
            scan_status doc_scan_status_enum NOT NULL DEFAULT 'uploaded',
            scanner_version VARCHAR(100),
            signatures_version VARCHAR(100),
            threat_name VARCHAR(255),
            scan_duration_ms INTEGER NOT NULL DEFAULT 0,
            scan_error TEXT,
            scanned_at TIMESTAMP WITH TIME ZONE,
            scanned_by VARCHAR(100) NOT NULL DEFAULT 'clamav',
            scan_result_details JSONB,
            disposition VARCHAR(50),
            disposition_at TIMESTAMP WITH TIME ZONE,
            disposition_by UUID REFERENCES users(id) ON DELETE SET NULL,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            released_at TIMESTAMP WITH TIME ZONE,
            rejected_at TIMESTAMP WITH TIME ZONE
        )
    """)
    
    # Create indexes
    op.execute("CREATE INDEX ix_document_scan_status_storage_key ON document_scan_status (storage_key)")
    op.execute("CREATE INDEX ix_document_scan_status_file_sha256 ON document_scan_status (file_sha256)")
    op.execute("CREATE INDEX ix_document_scan_status_scan_status ON document_scan_status (scan_status)")
    op.execute("CREATE INDEX ix_document_scan_status_uploaded_by ON document_scan_status (uploaded_by)")


def downgrade() -> None:
    op.drop_table('document_scan_status')
    op.execute("DROP TYPE IF EXISTS doc_scan_status_enum")

