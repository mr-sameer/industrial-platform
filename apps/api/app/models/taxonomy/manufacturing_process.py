"""
ManufacturingProcess — Stage 2.5A. Canonical taxonomy of manufacturing
processes. Supports hierarchical categorization and alias mapping for
extraction normalization.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ManufacturingProcess(Base):
    __tablename__ = "manufacturing_processes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Self-referential hierarchy (e.g., "Machining" -> "CNC Machining")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manufacturing_processes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Aliases for extraction normalization (e.g., ["cnc", "computer numerical control"])
    aliases: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Category tags for grouping (e.g., ["METALWORKING", "SUBTRACTIVE"])
    category_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    parent: Mapped["ManufacturingProcess | None"] = relationship(remote_side=[id], backref="children")