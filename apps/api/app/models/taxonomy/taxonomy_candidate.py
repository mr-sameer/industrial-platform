"""
TaxonomyCandidate — Stage 2.5A. Staging table for new taxonomy terms
discovered during extraction. Human review required before promotion
to canonical taxonomy tables.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.enum_utils import str_enum_values
from app.db.session import Base


class TaxonomyType(str, enum.Enum):
    PROCESS = "process"
    MATERIAL = "material"
    INDUSTRY = "industry"
    CERTIFICATION = "certification"


class TaxonomyCandidateStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    MERGED = "merged"


class TaxonomyCandidate(Base):
    __tablename__ = "taxonomy_candidates"
    __table_args__ = (
        Index("ix_taxonomy_candidate_type_status", "taxonomy_type", "status"),
        Index("ix_taxonomy_candidate_source_obs", "source_raw_observation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    taxonomy_type: Mapped[TaxonomyType] = mapped_column(
        Enum(
            TaxonomyType,
            name="taxonomy_type",
            native_enum=True,
            values_callable=str_enum_values,
        ),
        nullable=False,
        index=True,
    )

    # Proposed canonical name
    proposed_name: Mapped[str] = mapped_column(String(120), nullable=False)

    # Proposed aliases (alternative names, abbreviations, common typos)
    proposed_aliases: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Source RawObservation where this term was discovered
    source_raw_observation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("raw_observations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Extraction context: where in the source this was found
    extraction_context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Review status
    status: Mapped[TaxonomyCandidateStatus] = mapped_column(
        Enum(
            TaxonomyCandidateStatus,
            name="taxonomy_candidate_status",
            native_enum=True,
            values_callable=str_enum_values,
        ),
        nullable=False,
        default=TaxonomyCandidateStatus.PENDING,
        server_default=TaxonomyCandidateStatus.PENDING.value,
    )

    # Reviewer who made the decision
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # If merged, the target canonical taxonomy entry ID
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # Optional: proposed parent for hierarchical taxonomies
    proposed_parent_name: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Optional: category tags for the proposed entry
    proposed_category_tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )