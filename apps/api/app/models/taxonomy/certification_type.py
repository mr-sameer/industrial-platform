"""
CertificationType — Stage 2.5A. Canonical taxonomy of certifications and
standards. Maps to VerificationDocument.document_type enum values.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class CertificationType(Base):
    __tablename__ = "certification_types"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Full formal name (e.g., "ISO 9001:2015 Quality Management Systems")
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)

    # Short commonly-used name (e.g., "ISO 9001")
    short_name: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)

    # Issuing body (e.g., "ISO", "BIS", "CE", "UL", "ASME")
    issuing_body: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)

    # Typical scope description template
    scope_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Maps to VerificationDocument.DocumentType enum value
    document_type_enum: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)

    # Aliases for extraction normalization (e.g., ["iso 9001", "iso9001", "quality management"])
    aliases: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Category tags (e.g., ["QUALITY", "MANAGEMENT_SYSTEM", "INTERNATIONAL"])
    category_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (Index("ix_cert_type_issuing_body", "issuing_body"),)


class CertificationTypeAlias(Base):
    """Separate alias table for many-to-many alias mapping with source tracking."""
    __tablename__ = "certification_type_aliases"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    certification_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("certification_types.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source: Mapped[str | None] = mapped_column(String(50), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("uq_cert_type_alias", "certification_type_id", "alias", unique=True),)