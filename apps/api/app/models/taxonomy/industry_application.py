"""
IndustryApplication — Stage 2.5A. Canonical taxonomy of industries and
applications served. Aligned with NAICS codes where applicable.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class IndustryApplication(Base):
    __tablename__ = "industry_applications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)

    # NAICS code (3-6 digit, e.g., "332", "332911")
    naics_code: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)

    # SIC code (legacy, e.g., "3561")
    sic_code: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Self-referential hierarchy (e.g., "Manufacturing" -> "Industrial Machinery")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("industry_applications.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Aliases for extraction normalization
    aliases: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    parent: Mapped["IndustryApplication | None"] = relationship(remote_side=[id], backref="children")


class IndustryApplicationAlias(Base):
    """Separate alias table for many-to-many alias mapping with source tracking."""
    __tablename__ = "industry_application_aliases"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    industry_application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("industry_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source: Mapped[str | None] = mapped_column(String(50), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("uq_industry_alias", "industry_application_id", "alias", unique=True),)