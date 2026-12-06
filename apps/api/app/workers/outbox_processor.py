"""
Outbox Processor — Transactional Outbox Pattern (P0-3)

Background worker that reads pending events from the acquisition_outbox table
and dispatches them to ARQ for reliable job execution.

Features:
- Polls outbox for pending events
- Atomic claim with SELECT FOR UPDATE SKIP LOCKED
- ARQ enqueue with idempotency protection
- Bounded retry with exponential backoff
- Dead letter handling
- Reconciliation of stuck events
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Optional

from arq import ArqRedis
from sqlalchemy import select, update

from app.db.redis_client import get_redis_key_prefix, prefix_redis_key
from app.db.session import AsyncSessionLocal
from app.workers.settings import get_arq_queue_name
from app.models.acquisition_outbox import (
    AcquisitionOutbox,
    OutboxConfig,
    OutboxEventStatus,
    OutboxEventType,
    get_pending_outbox_events,
    mark_outbox_processing,
    mark_outbox_completed,
    mark_outbox_failed,
    reconcile_outbox,
)


class OutboxProcessor:
    """
    Processes acquisition outbox events and dispatches to ARQ.
    
    Runs as a background task, polling the outbox table for pending events
    and enqueueing them to ARQ with proper error handling and retry logic.
    """
    
    def __init__(
        self,
        arq_redis: ArqRedis,
        config: Optional[OutboxConfig] = None,
        poll_interval: float = 5.0,
    ):
        self._arq_redis = arq_redis
        self._config = config or OutboxConfig()
        self._poll_interval = poll_interval
        self._running = False
        self._reconcile_interval = 300.0  # 5 minutes
        self._last_reconcile = datetime.now(UTC)
    
    async def start(self) -> None:
        """Start the outbox processor loop."""
        self._running = True
        while self._running:
            try:
                await self._process_batch()
                
                # Periodic reconciliation
                now = datetime.now(UTC)
                if (now - self._last_reconcile).total_seconds() >= self._reconcile_interval:
                    await self._reconcile()
                    self._last_reconcile = now
                    
            except Exception as e:
                # Log but don't crash the processor
                from app.core.logging import get_logger
                logger = get_logger(__name__)
                logger.error("outbox_processor_error", error=str(e))
            
            await asyncio.sleep(self._poll_interval)
    
    def stop(self) -> None:
        """Stop the outbox processor loop."""
        self._running = False
    
    async def _process_batch(self) -> int:
        """
        Process a batch of pending outbox events.
        
        Returns:
            Number of events processed
        """
        processed = 0
        
        async with AsyncSessionLocal() as db:
            events = await get_pending_outbox_events(db, self._config)
            
            for event in events:
                try:
                    await self._process_event(db, event)
                    processed += 1
                except Exception as e:
                    from app.core.logging import get_logger
                    logger = get_logger(__name__)
                    logger.error(
                        "outbox_event_processing_failed",
                        event_id=str(event.id),
                        event_type=event.event_type.value,
                        correlation_id=str(event.correlation_id),
                        error=str(e),
                    )
                    # Event will be retried on next poll
        
        return processed
    
    async def _process_event(self, db, event: AcquisitionOutbox) -> None:
        """
        Process a single outbox event.
        
        Args:
            db: Database session
            event: Outbox event to process
        """
        # Mark as processing (atomic claim)
        await mark_outbox_processing(db, event)
        await db.commit()
        
        try:
            if event.event_type == OutboxEventType.ACQUISITION_JOB_CREATED:
                await self._dispatch_job_created(event)
            else:
                raise ValueError(f"Unknown event type: {event.event_type}")
            
            # Mark as completed
            await mark_outbox_completed(db, event)
            await db.commit()
            
        except Exception as e:
            # Mark as failed with retry
            await mark_outbox_failed(db, event, str(e), self._config)
            await db.commit()
            raise
    
    async def _dispatch_job_created(self, event: AcquisitionOutbox) -> None:
        """
        Dispatch job creation event to ARQ.
        
        Uses idempotency key to prevent duplicate enqueueing.
        """
        job_id = uuid.UUID(event.payload["job_id"])
        idempotency_key = event.idempotency_key
        
        # Check if already enqueued (idempotency)
        # We use a Redis key to track enqueued jobs (namespaced by REDIS_KEY_PREFIX)
        enqueued_key = prefix_redis_key(f"outbox:enqueued:{idempotency_key}")
        was_enqueued = await self._arq_redis.set(
            enqueued_key,
            "1",
            nx=True,  # Only set if not exists
            ex=86400,  # Expire after 24 hours
        )
        
        if not was_enqueued:
            # Already enqueued, skip
            from app.core.logging import get_logger
            logger = get_logger(__name__)
            logger.info("outbox_event_already_enqueued", event_id=str(event.id), job_id=str(job_id))
            return
        
        # Enqueue to ARQ
        try:
            enqueue_kwargs: dict[str, object] = {"_queue_name": get_arq_queue_name()}
            if get_redis_key_prefix():
                enqueue_kwargs["_job_id"] = prefix_redis_key(f"outbox-job:{idempotency_key}")
            await self._arq_redis.enqueue_job(
                "execute_acquisition_job", job_id, **enqueue_kwargs
            )
            from app.core.logging import get_logger
            logger = get_logger(__name__)
            logger.info("outbox_event_enqueued", event_id=str(event.id), job_id=str(job_id))
        except Exception as e:
            # Clean up idempotency key on enqueue failure so we can retry
            await self._arq_redis.delete(enqueued_key)
            raise
    
    async def _reconcile(self) -> None:
        """Reconcile stuck outbox events."""
        async with AsyncSessionLocal() as db:
            result = await reconcile_outbox(db, self._config)
            if result["reconciled"] > 0 or result["reset"] > 0:
                from app.core.logging import get_logger
                logger = get_logger(__name__)
                logger.info("outbox_reconciled", **result)


async def create_outbox_processor(
    arq_redis: ArqRedis,
    config: Optional[OutboxConfig] = None,
    poll_interval: float = 5.0,
) -> OutboxProcessor:
    """Factory function to create an OutboxProcessor."""
    return OutboxProcessor(arq_redis=arq_redis, config=config, poll_interval=poll_interval)


async def run_outbox_processor(arq_redis: ArqRedis) -> None:
    """
    Entry point for running the outbox processor as a standalone task.
    
    This can be run as a separate process or as an ARQ cron job.
    """
    processor = await create_outbox_processor(arq_redis)
    await processor.start()


__all__ = [
    "OutboxProcessor",
    "create_outbox_processor",
    "run_outbox_processor",
]