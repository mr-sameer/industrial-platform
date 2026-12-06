"""
AcquisitionOutbox — Transactional Outbox Pattern for ARQ Job Dispatch

Implements the transactional outbox pattern per P0-3 requirements:
- Job and outbox event committed in one database transaction
- ARQ dispatch from outbox processor
- Redis enqueue failure recovery with bounded retry and backoff
- Idempotency and duplicate-side-effect protection
- Outbox reconciler for stuck events
"""

import enum
import uuid
from datetime import UTC, datetime, timedelta
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.enum_utils import str_enum_values
from app.db.session import Base


class OutboxEventType(str, enum.Enum):
    """Types of outbox events."""

    ACQUISITION_JOB_CREATED = "acquisition_job_created"
    ACQUISITION_JOB_RETRY = "acquisition_job_retry"


class OutboxEventStatus(str, enum.Enum):
    """Status of an outbox event."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


class AcquisitionOutbox(Base):
    """
    Transactional outbox for reliable ARQ job dispatch.
    
    Each row represents an event that needs to be published to ARQ/Redis.
    The event is written in the same transaction as the business operation,
    guaranteeing at-least-once delivery.
    """
    __tablename__ = "acquisition_outbox"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Event identification
    event_type: Mapped[OutboxEventType] = mapped_column(
        Enum(OutboxEventType, name="outbox_event_type", native_enum=True, values_callable=str_enum_values),
        nullable=False,
        index=True,
    )
    # Correlation ID for idempotency (e.g., job_id for job_created events)
    correlation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    # Idempotency key to prevent duplicate processing
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    
    # Event payload (JSONB for flexibility)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    
    # Processing status
    status: Mapped[OutboxEventStatus] = mapped_column(
        Enum(OutboxEventStatus, name="outbox_event_status", native_enum=True, values_callable=str_enum_values),
        nullable=False,
        default=OutboxEventStatus.PENDING,
        server_default=OutboxEventStatus.PENDING.value,
        index=True,
    )
    
    # Retry tracking
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    
    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # Optional link to acquisition job
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("acquisition_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )

    __table_args__ = (
        Index("ix_acquisition_outbox_pending_retry", "status", "next_retry_at"),
        Index("ix_acquisition_outbox_correlation_status", "correlation_id", "status"),
    )


class OutboxConfig:
    """Configuration for outbox processing."""
    
    def __init__(
        self,
        max_retries: int = 5,
        base_backoff_seconds: float = 2.0,
        max_backoff_seconds: float = 300.0,
        batch_size: int = 100,
        poll_interval_seconds: float = 5.0,
    ):
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.batch_size = batch_size
        self.poll_interval_seconds = poll_interval_seconds
    
    def calculate_backoff(self, retry_count: int) -> float:
        """Exponential backoff with jitter."""
        import random
        backoff = min(
            self.base_backoff_seconds * (2 ** retry_count),
            self.max_backoff_seconds
        )
        # Add jitter (±25%)
        jitter = backoff * 0.25 * (random.random() * 2 - 1)
        return max(0, backoff + jitter)


async def create_outbox_event(
    db,
    event_type: OutboxEventType,
    correlation_id: uuid.UUID,
    idempotency_key: str,
    payload: dict[str, object],
    job_id: uuid.UUID | None = None,
    max_retries: int = 5,
) -> "AcquisitionOutbox":
    """
    Create an outbox event in the same transaction as the business operation.
    
    Args:
        db: Database session
        event_type: Type of event
        correlation_id: Business entity ID (e.g., job_id)
        idempotency_key: Unique key for deduplication
        payload: Event payload for ARQ
        job_id: Optional link to acquisition job
        max_retries: Maximum retry attempts
        
    Returns:
        Created AcquisitionOutbox row
    """
    event = AcquisitionOutbox(
        event_type=event_type,
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
        payload=payload,
        job_id=job_id,
        max_retries=max_retries,
        status=OutboxEventStatus.PENDING,
    )
    db.add(event)
    await db.flush()
    return event


async def get_pending_outbox_events(db, config: OutboxConfig, limit: int | None = None) -> list[AcquisitionOutbox]:
    """
    Get pending outbox events ready for processing.
    
    Args:
        db: Database session
        config: Outbox configuration
        limit: Maximum number of events to fetch
        
    Returns:
        List of pending outbox events
    """
    from sqlalchemy import select, or_
    
    limit = limit or config.batch_size
    now = datetime.now(UTC)
    
    stmt = select(AcquisitionOutbox).where(
        AcquisitionOutbox.status.in_([OutboxEventStatus.PENDING, OutboxEventStatus.FAILED]),
        or_(
            AcquisitionOutbox.next_retry_at.is_(None),
            AcquisitionOutbox.next_retry_at <= now,
        ),
        AcquisitionOutbox.retry_count < AcquisitionOutbox.max_retries,
    ).order_by(
        AcquisitionOutbox.created_at.asc()
    ).limit(limit).with_for_update(skip_locked=True)
    
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def mark_outbox_processing(db, event: AcquisitionOutbox) -> None:
    """Mark event as processing."""
    event.status = OutboxEventStatus.PROCESSING
    event.updated_at = datetime.now(UTC)
    await db.flush()


async def mark_outbox_completed(db, event: AcquisitionOutbox) -> None:
    """Mark event as completed."""
    event.status = OutboxEventStatus.COMPLETED
    event.processed_at = datetime.now(UTC)
    event.updated_at = datetime.now(UTC)
    await db.flush()


async def mark_outbox_failed(
    db, event: AcquisitionOutbox, error: str, config: OutboxConfig
) -> None:
    """
    Mark event as failed and schedule retry.
    
    Args:
        db: Database session
        event: Outbox event
        error: Error message
        config: Outbox configuration for backoff calculation
    """
    event.retry_count += 1
    event.last_error = error
    event.updated_at = datetime.now(UTC)
    
    if event.retry_count >= event.max_retries:
        event.status = OutboxEventStatus.DEAD_LETTER
        event.next_retry_at = None
    else:
        event.status = OutboxEventStatus.FAILED
        backoff = config.calculate_backoff(event.retry_count)
        event.next_retry_at = datetime.now(UTC) + timedelta(seconds=backoff)
    
    await db.flush()


async def reconcile_outbox(db, config: OutboxConfig) -> dict[str, int]:
    """
    Reconcile stuck outbox events.
    
    Finds events stuck in PROCESSING state for too long and resets them to PENDING.
    
    Returns:
        Dict with counts of reconciled events
    """
    from sqlalchemy import select, update
    from datetime import timedelta
    
    # Events stuck in PROCESSING for more than max_backoff_seconds
    stuck_threshold = datetime.now(UTC) - timedelta(seconds=config.max_backoff_seconds)
    
    stmt = (
        update(AcquisitionOutbox)
        .where(
            AcquisitionOutbox.status == OutboxEventStatus.PROCESSING,
            AcquisitionOutbox.updated_at < stuck_threshold,
            AcquisitionOutbox.retry_count < AcquisitionOutbox.max_retries,
        )
        .values(
            status=OutboxEventStatus.PENDING,
            next_retry_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        .execution_options(synchronize_session=False)
    )
    
    result = await db.execute(stmt)
    reconciled_count = result.rowcount
    
    # Also reset FAILED events that have passed their retry time
    stmt2 = (
        update(AcquisitionOutbox)
        .where(
            AcquisitionOutbox.status == OutboxEventStatus.FAILED,
            AcquisitionOutbox.next_retry_at.is_not(None),
            AcquisitionOutbox.next_retry_at <= datetime.now(UTC),
            AcquisitionOutbox.retry_count < AcquisitionOutbox.max_retries,
        )
        .values(
            status=OutboxEventStatus.PENDING,
            updated_at=datetime.now(UTC),
        )
        .execution_options(synchronize_session=False)
    )
    
    result2 = await db.execute(stmt2)
    reset_count = result2.rowcount
    
    await db.commit()
    
    return {"reconciled": reconciled_count, "reset": reset_count}


__all__ = [
    "AcquisitionOutbox",
    "OutboxEventType",
    "OutboxEventStatus",
    "OutboxConfig",
    "create_outbox_event",
    "get_pending_outbox_events",
    "mark_outbox_processing",
    "mark_outbox_completed",
    "mark_outbox_failed",
    "reconcile_outbox",
]