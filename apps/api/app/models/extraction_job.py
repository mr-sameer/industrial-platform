"""
ExtractionJob — Stage 2.5A. The controlled job lifecycle for one
extraction run against one RawObservation. Follows the same pattern
as AcquisitionJob (Module 5B) but for the extraction pipeline.

Idempotency: (raw_observation_id, extraction_version) unique constraint
ensures same observation + same version = skip.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.enum_utils import str_enum_values
from app.db.session import Base


class ExtractionJobStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"


class ExtractionJob(Base):
    __tablename__ = "extraction_jobs"
    __table_args__ = (
        Index(
            "uq_extraction_job_raw_obs_version",
            "raw_observation_id",
            "extraction_version",
            unique=True,
        ),
        Index("ix_extraction_job_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # The raw observation this extraction job processes
    raw_observation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("raw_observations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Version of the extraction pipeline (e.g., "2.5.0-deterministic-v1")
    # Allows re-running with new logic without losing history
    extraction_version: Mapped[str] = mapped_column(String(50), nullable=False)

    status: Mapped[ExtractionJobStatus] = mapped_column(
        Enum(
            ExtractionJobStatus,
            name="extraction_job_status",
            native_enum=True,
            values_callable=str_enum_values,
        ),
        nullable=False,
        default=ExtractionJobStatus.PENDING,
        server_default=ExtractionJobStatus.PENDING.value,
    )

    # Timing
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Result summary counts
    company_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    product_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    spec_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    capability_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    industry_app_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    evidence_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    # Quality metrics
    avg_confidence: Mapped[float | None] = mapped_column(nullable=True)

    # Warnings and errors (structured for observability)
    warnings: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    errors: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)

    # Detailed extraction results (Stage 2.5B+)
    extraction_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Retry handling
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )