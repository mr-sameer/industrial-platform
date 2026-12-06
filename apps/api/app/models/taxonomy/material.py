"""
Material — Stage 2.5A. Canonical taxonomy of industrial materials.
Supports base material + grade + standard identification and alias mapping.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)

    # Base material category (e.g., "Aluminum", "Steel", "Plastic")
    base_material: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)

    # Specific grade (e.g., "6061", "316L", "ABS")
    grade: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)

    # Governing standard (e.g., "ASTM B221", "AISI 316L")
    standard: Mapped[str | None] = mapped_column(String(80), nullable=True)

    # Aliases for extraction normalization
    aliases: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Category tags for grouping (e.g., ["METAL", "NON_FERROUS", "ALUMINUM_ALLOY"])
    category_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Composite index for grade lookup within base material
    __table_args__ = (Index("ix_materials_base_grade", "base_material", "grade"),)


class MaterialAlias(Base):
    """
    Separate alias table for many-to-many alias mapping.
    Allows multiple aliases to map to the same material and tracks source.
    """
    __tablename__ = "material_aliases"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source: Mapped[str | None] = mapped_column(String(50), nullable=True)  # e.g., "extraction", "manual", "standard"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("uq_material_alias", "material_id", "alias", unique=True),)