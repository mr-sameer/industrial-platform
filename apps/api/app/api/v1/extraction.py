"""
Extraction Job API — Stage 2.5A.

REST endpoints for monitoring and managing extraction jobs.
"""

import math
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.extraction_job import ExtractionJob, ExtractionJobStatus
from app.models.user import User
from app.schemas.extraction import (
    ExtractionJobListResponse,
    ExtractionJobResponse,
    ExtractionJobStatusFilter,
)

router = APIRouter(prefix="/extraction", tags=["extraction"])


def total_pages(total: int, page_size: int) -> int:
    return max(1, math.ceil(total / page_size))


@router.get(
    "/jobs",
    response_model=ExtractionJobListResponse,
    summary="List extraction jobs",
)
async def list_extraction_jobs(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    status_filter: ExtractionJobStatusFilter = Query(None, description="Filter by job status"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
) -> ExtractionJobListResponse:
    """
    List extraction jobs with pagination and optional status filter.
    """
    query = select(ExtractionJob)

    if status_filter is not None:
        query = query.where(ExtractionJob.status == status_filter)

    # Count total
    count_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = int(count_result.scalar_one())

    # Paginate
    query = (
        query.order_by(ExtractionJob.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await db.execute(query)
    jobs = list(result.scalars().all())

    return ExtractionJobListResponse(
        items=jobs,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages(total, page_size),
    )


@router.get(
    "/jobs/{job_id}",
    response_model=ExtractionJobResponse,
    summary="Get extraction job by ID",
)
async def get_extraction_job(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    job_id: uuid.UUID,
) -> ExtractionJobResponse:
    """
    Get detailed information about a specific extraction job.
    """
    result = await db.execute(
        select(ExtractionJob).where(ExtractionJob.id == job_id)
    )
    job = result.scalar_one_or_none()

    if job is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extraction job not found")

    return ExtractionJobResponse.model_validate(job)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=ExtractionJobResponse,
    summary="Retry a failed extraction job",
)
async def retry_extraction_job(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    job_id: uuid.UUID,
) -> ExtractionJobResponse:
    """
    Retry a failed or partial extraction job by resetting to PENDING.
    Increments retry_count and creates new outbox event.
    """
    from app.models.acquisition_outbox import OutboxEventType, create_outbox_event

    result = await db.execute(
        select(ExtractionJob).where(ExtractionJob.id == job_id)
    )
    job = result.scalar_one_or_none()

    if job is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extraction job not found")

    if job.status not in (ExtractionJobStatus.FAILED, ExtractionJobStatus.PARTIAL):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Can only retry FAILED or PARTIAL jobs, current status: {job.status.value}",
        )

    # Reset job for retry
    job.status = ExtractionJobStatus.PENDING
    job.retry_count += 1
    job.error_message = None
    job.started_at = None
    job.completed_at = None
    job.warnings = None
    job.errors = None

    await db.flush()

    # Create outbox event for ARQ dispatch
    await create_outbox_event(
        db=db,
        event_type="extraction_job_retry",
        correlation_id=job.id,
        idempotency_key=f"extraction_job_retry:{job.id}:{job.retry_count}",
        payload={
            "job_id": str(job.id),
            "action": "execute_extraction_job",
            "raw_observation_id": str(job.raw_observation_id),
            "retry_count": job.retry_count,
        },
        job_id=None,
    )

    await db.commit()
    await db.refresh(job)

    return ExtractionJobResponse.model_validate(job)