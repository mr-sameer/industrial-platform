"""
ARQ worker for async acquisition job execution.

This module contains the job function that runs acquisition jobs in the background.
It reuses the core logic from acquisition_service but runs asynchronously via ARQ.
"""

import uuid
from datetime import UTC, datetime

from arq import Retry
from sqlalchemy import select

from app.collectors.base import NonRetryableCollectorError, RetryableCollectorError
from app.collectors.registry import UnknownCollectorTypeError, get_adapter
from app.collectors.secrets import redact_config
from app.db.session import AsyncSessionLocal
from app.models.acquisition_job import AcquisitionJob, AcquisitionJobStatus
from app.models.acquisition_job_event import AcquisitionEventOutcome, AcquisitionJobEvent
from app.models.raw_observation import RawObservation
from app.models.source_registry import CollectionPolicyStatus
from app.services import provenance_service
from app.schemas.provenance import RawObservationCreate


MAX_RETRIES = 3


def _content_hash_of(raw_content: dict[str, object]) -> str:
    import hashlib
    import json
    canonical = json.dumps(raw_content, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_existing_observation(
    db, source_id: uuid.UUID, item
) -> RawObservation | None:
    """The idempotency check — scoped to source_id + external_identifier + content_hash."""
    if item.external_identifier is not None:
        result = await db.execute(
            select(RawObservation).where(
                RawObservation.source_id == source_id,
                RawObservation.external_reference == item.external_identifier,
                RawObservation.content_hash == item.content_hash,
            )
        )
    else:
        result = await db.execute(
            select(RawObservation).where(
                RawObservation.source_id == source_id,
                RawObservation.content_hash == item.content_hash,
            )
        )
    return result.scalar_one_or_none()


def _safe_error_message(exc: Exception | None, config: dict[str, object]) -> str:
    """
    Never includes raw config (which may contain credential-shaped values).
    Always routes through redact_config first.
    """
    redacted = redact_config(config)
    base = str(exc) if exc is not None else "Unknown error"
    return f"{base} (config: {redacted})" if redacted else base


async def execute_acquisition_job(ctx, job_id: uuid.UUID) -> dict:
    """
    ARQ job function: executes a single acquisition job.

    This is the background worker entry point. It runs the same logic as
    the synchronous create_and_run_job but in an async ARQ job context.

    Returns a dict with job status for ARQ result tracking.
    """
    async with AsyncSessionLocal() as db:
        # Load job with source relationship
        job = await db.get(AcquisitionJob, job_id)
        if not job or job.status != AcquisitionJobStatus.PENDING:
            return {"status": "skipped", "reason": "Job not found or not pending"}

        job.status = AcquisitionJobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        await db.flush()

        try:
            adapter = get_adapter(job.collector_type)
        except UnknownCollectorTypeError as exc:
            job.status = AcquisitionJobStatus.FAILED
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
            await db.commit()
            return {"status": "failed", "error": str(exc)}

        # Validate config (non-retryable)
        try:
            adapter.validate_config(job.requested_scope)
        except NonRetryableCollectorError as exc:
            job.status = AcquisitionJobStatus.FAILED
            job.error_message = _safe_error_message(exc, job.requested_scope)
            job.completed_at = datetime.now(UTC)
            await db.commit()
            return {"status": "failed", "error": str(exc)}

        # Load source to get collection_method
        from app.models.source_registry import SourceRegistry
        source = await db.get(SourceRegistry, job.source_id)
        if source is None:
            job.status = AcquisitionJobStatus.FAILED
            job.error_message = f"Source {job.source_id} not found"
            job.completed_at = datetime.now(UTC)
            await db.commit()
            return {"status": "failed", "error": f"Source {job.source_id} not found"}

        # P0-6: Legal policy enforcement — double-check before network access
        if source.collection_policy_status != CollectionPolicyStatus.ALLOWED:
            job.status = AcquisitionJobStatus.FAILED
            job.error_message = (
                f"Source {job.source_id} has collection_policy_status='{source.collection_policy_status.value}' — "
                "only 'allowed' sources can be acquired. Legal review required before crawling."
            )
            job.completed_at = datetime.now(UTC)
            await db.commit()
            return {"status": "failed", "error": job.error_message}

        # Collect with retries
        items = None
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                items = adapter.collect(job.requested_scope)
                break
            except RetryableCollectorError as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    job.retry_count += 1
                    await db.flush()
                    # In ARQ worker, this would raise Retry to trigger ARQ's retry mechanism.
                    # In test environment (direct call), we just continue to next attempt.
                    # For actual ARQ worker, the Retry would be raised and ARQ would requeue.
                    # We simulate this by continuing the loop.
                    import asyncio
                    await asyncio.sleep(0.1)  # Small delay before retry
                    continue
                # Retries exhausted — falls through to the FAILED branch below.
            except NonRetryableCollectorError as exc:
                last_error = exc
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                break

        if items is None:
            job.status = AcquisitionJobStatus.FAILED
            job.error_message = _safe_error_message(last_error, job.requested_scope)
            job.completed_at = datetime.now(UTC)
            await db.commit()
            return {"status": "failed", "error": _safe_error_message(last_error, job.requested_scope)}

        created = 0
        skipped = 0
        failed = 0
        for item in items:
            try:
                existing = await _find_existing_observation(db, job.source_id, item)
                if existing is not None:
                    db.add(
                        AcquisitionJobEvent(
                            job_id=job.id,
                            outcome=AcquisitionEventOutcome.SKIPPED_DUPLICATE,
                            external_identifier=item.external_identifier,
                            raw_observation_id=existing.id,
                        )
                    )
                    skipped += 1
                    continue

                observation = await provenance_service.create_raw_observation(
                    db,
                    RawObservationCreate(
                        source_id=job.source_id,
                        external_reference=item.external_identifier,
                        raw_content=item.raw_content,
                        content_hash=item.content_hash,
                        collection_method_used=source.collection_method,
                        collected_at=datetime.now(UTC),
                        source_type=item.source_type,
                        fetch_method=item.fetch_method,
                        source_url=item.source_url,
                        crawl_depth=item.crawl_depth,
                    ),
                )
                db.add(
                    AcquisitionJobEvent(
                        job_id=job.id,
                        outcome=AcquisitionEventOutcome.CREATED,
                        external_identifier=item.external_identifier,
                        raw_observation_id=observation.id,
                    )
                )
                created += 1
            except Exception as exc:  # noqa: BLE001
                db.add(
                    AcquisitionJobEvent(
                        job_id=job.id,
                        outcome=AcquisitionEventOutcome.FAILED,
                        external_identifier=item.external_identifier,
                        error_message=_safe_error_message(exc, job.requested_scope),
                    )
                )
                failed += 1

        job.result_count = created
        job.skipped_count = skipped
        job.failed_count = failed
        job.status = (
            AcquisitionJobStatus.FAILED
            if created == 0 and failed > 0 and skipped == 0
            else AcquisitionJobStatus.SUCCEEDED
        )
        if job.status == AcquisitionJobStatus.FAILED:
            job.error_message = f"All {failed} collected item(s) failed to process — see job events for detail."
        job.completed_at = datetime.now(UTC)
        await db.commit()

        return {"status": job.status.value, "created": created, "skipped": skipped, "failed": failed}


# Re-export the WorkerSettings for main.py to use
from .settings import WorkerSettings

__all__ = ["execute_acquisition_job", "WorkerSettings"]