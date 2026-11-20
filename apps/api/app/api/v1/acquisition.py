"""
Acquisition routes — Module 5B. Deliberately restricted to
Role.ADMIN for anything that creates or runs a job — per this module's
own security instruction ("do not allow arbitrary users to execute
arbitrary collectors"), this is a stricter bar than the "any
authenticated user" pattern Modules 4B/5A used for Product/Provenance
creation, chosen because job creation is the one action in this whole
subsystem that actually *executes code* (an adapter's collect()) on
the server, not just writes a row.

Read routes (job status, job events) use the same Role.ADMIN
restriction — this is an internal operations surface, not a public
dataset, matching "do not expose dangerous public ingestion
endpoints."
"""

import uuid
from typing import Annotated

from arq import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.dependencies import CurrentUser, require_role
from app.core.responses import ApiSuccess, success_response
from app.db.session import DbSession
from app.models.acquisition_job import AcquisitionJobStatus
from app.models.user import Role
from app.schemas.acquisition import (
    AcquisitionJobCreate,
    AcquisitionJobEventPage,
    AcquisitionJobEventPublic,
    AcquisitionJobPage,
    AcquisitionJobPublic,
    WebsiteCrawlCreate,
    WebsiteCrawlJobPublic,
    WebsiteCrawlEventPage,
)
from app.services import acquisition_service
from app.services.acquisition_service import InvalidJobConfigurationError, LegalPolicyViolationError
from app.services.provenance_service import SourceNotFoundError

router = APIRouter(prefix="/acquisition", tags=["acquisition"])

RequireAdmin = Annotated[object, Depends(require_role(Role.ADMIN))]


async def get_arq_redis(request: Request) -> ArqRedis:
    """Get ARQ Redis connection pool for job enqueueing."""
    return request.app.state.arq_redis


@router.post(
    "/jobs", response_model=ApiSuccess[AcquisitionJobPublic], status_code=status.HTTP_202_ACCEPTED
)
async def create_job(
    payload: AcquisitionJobCreate,
    db: DbSession,
    current_user: CurrentUser,
    _admin: RequireAdmin,
    request: Request,
) -> ApiSuccess[AcquisitionJobPublic]:
    """
    Creates a job with PENDING status and returns 202 Accepted with job_id immediately.
    The job is enqueued via the transactional outbox pattern (P0-3) for reliable
    async execution by the ARQ worker. Poll GET /acquisition/jobs/{job_id} for status updates.
    """
    try:
        job = await acquisition_service.create_job(db, payload, created_by=current_user.id)
    except SourceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SOURCE_NOT_FOUND", "message": "No source with that ID exists."},
        ) from exc
    except InvalidJobConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_COLLECTOR_TYPE", "message": str(exc)},
        ) from exc
    except LegalPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "LEGAL_POLICY_VIOLATION", "message": str(exc)},
        ) from exc

    # Job is enqueued via transactional outbox (P0-3) — no direct ARQ enqueue here
    # The outbox processor will dispatch to ARQ reliably

    return success_response(AcquisitionJobPublic.model_validate(job))


@router.get("/jobs/{job_id}", response_model=ApiSuccess[AcquisitionJobPublic])
async def get_job(
    job_id: uuid.UUID, db: DbSession, _admin: RequireAdmin
) -> ApiSuccess[AcquisitionJobPublic]:
    job = await acquisition_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "JOB_NOT_FOUND", "message": "No acquisition job with that ID exists."},
        )
    return success_response(AcquisitionJobPublic.model_validate(job))


@router.get("/jobs", response_model=ApiSuccess[AcquisitionJobPage])
async def list_jobs(
    db: DbSession,
    _admin: RequireAdmin,
    source_id: Annotated[uuid.UUID | None, Query()] = None,
    status_filter: Annotated[AcquisitionJobStatus | None, Query(alias="status")] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> ApiSuccess[AcquisitionJobPage]:
    jobs, total = await acquisition_service.list_jobs(
        db, source_id=source_id, status_filter=status_filter, page=page, page_size=page_size
    )
    return success_response(
        AcquisitionJobPage(
            items=[AcquisitionJobPublic.model_validate(j) for j in jobs],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=acquisition_service.total_pages(total, page_size),
        )
    )


@router.get("/jobs/{job_id}/events", response_model=ApiSuccess[AcquisitionJobEventPage])
async def list_job_events(
    job_id: uuid.UUID,
    db: DbSession,
    _admin: RequireAdmin,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> ApiSuccess[AcquisitionJobEventPage]:
    job = await acquisition_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "JOB_NOT_FOUND", "message": "No acquisition job with that ID exists."},
        )
    events, total = await acquisition_service.list_job_events(
        db, job_id, page=page, page_size=page_size
    )
    return success_response(
        AcquisitionJobEventPage(
            items=[AcquisitionJobEventPublic.model_validate(e) for e in events],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=acquisition_service.total_pages(total, page_size),
        )
    )


# --- Crawl API endpoints (Stage 2.3) ---


@router.post(
    "/crawl", response_model=ApiSuccess[WebsiteCrawlJobPublic], status_code=status.HTTP_202_ACCEPTED
)
async def create_crawl_job(
    payload: WebsiteCrawlCreate,
    db: DbSession,
    current_user: CurrentUser,
    _admin: RequireAdmin,
    request: Request,
) -> ApiSuccess[WebsiteCrawlJobPublic]:
    """
    Creates a crawl job with PENDING status and returns 202 Accepted with job_id immediately.
    The job is enqueued via the transactional outbox pattern (P0-3) for reliable
    async execution by the ARQ worker. Poll GET /acquisition/crawl/{job_id} for status updates.
    """
    from app.services import acquisition_service
    from app.services.acquisition_service import InvalidJobConfigurationError
    from app.services.provenance_service import SourceNotFoundError
    from app.models.source_registry import CollectionPolicyStatus
    from app.schemas.acquisition import AcquisitionJobCreate
    from app.models.source_registry import SourceRegistry
    from sqlalchemy import select
    
    # Create or find a website source for crawling
    # For crawl jobs, we create/find a source with collection_method=API
    source_name = "Website Crawl Source"
    source = await db.execute(
        select(SourceRegistry).where(
            SourceRegistry.name == source_name,
            SourceRegistry.collection_method == "api"
        )
    )
    source = source.scalar_one_or_none()
    
    if source is None:
        # Create a default website crawl source
        source = SourceRegistry(
            name=source_name,
            source_class="third_party_structured",
            collection_method="api",
            reliability_weight=0.7,
            collection_policy_status=CollectionPolicyStatus.ALLOWED,
            is_active=True,
        )
        db.add(source)
        await db.flush()
    
    # Verify source is approved for crawling
    if source.collection_policy_status != CollectionPolicyStatus.ALLOWED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "LEGAL_POLICY_VIOLATION", "message": f"Source {source.name} not approved for crawling"},
        )
    
    # Prepare requested scope for the website adapter
    requested_scope = {
        "urls": [str(url) for url in payload.urls],
        "max_depth": payload.max_depth,
        "respect_robots_txt": payload.respect_robots_txt,
        "rate_limit": payload.rate_limit,
        "extraction_config": payload.extraction_config,
    }
    
    # Create acquisition job with website collector
    job_payload = AcquisitionJobCreate(
        source_id=source.id,
        collector_type="website",
        requested_scope=requested_scope,
    )
    
    job = await acquisition_service.create_job(db, job_payload, created_by=current_user.id)
    
    # Build response with crawl-specific fields
    job_data = WebsiteCrawlJobPublic(
        id=job.id,
        source_id=job.source_id,
        status=job.status,
        urls_total=len(payload.urls),
        urls_succeeded=0,
        urls_failed=0,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )
    
    return success_response(job_data)


@router.get("/crawl/{job_id}", response_model=ApiSuccess[WebsiteCrawlJobPublic])
async def get_crawl_job(
    job_id: uuid.UUID, db: DbSession, _admin: RequireAdmin
) -> ApiSuccess[WebsiteCrawlJobPublic]:
    job = await acquisition_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "JOB_NOT_FOUND", "message": "No acquisition job with that ID exists."},
        )
    if job.collector_type != "website":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_JOB_TYPE", "message": "Job is not a website crawl job"},
        )
    
    # Count events to get success/failed counts
    from app.models.acquisition_job_event import AcquisitionEventOutcome
    from sqlalchemy import func, select
    from app.models.acquisition_job_event import AcquisitionJobEvent
    
    counts = await db.execute(
        select(
            func.count().filter(AcquisitionJobEvent.outcome == AcquisitionEventOutcome.CREATED).label("succeeded"),
            func.count().filter(AcquisitionJobEvent.outcome == AcquisitionEventOutcome.FAILED).label("failed"),
        ).where(AcquisitionJobEvent.job_id == job_id)
    )
    counts_row = counts.one()
    
    job_data = WebsiteCrawlJobPublic(
        id=job.id,
        source_id=job.source_id,
        status=job.status,
        urls_total=len(job.requested_scope.get("urls", [])) if job.requested_scope else 0,
        urls_succeeded=counts_row.succeeded or 0,
        urls_failed=counts_row.failed or 0,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )
    
    return success_response(job_data)


@router.get("/crawl/{job_id}/events", response_model=ApiSuccess[WebsiteCrawlEventPage])
async def list_crawl_job_events(
    job_id: uuid.UUID,
    db: DbSession,
    _admin: RequireAdmin,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> ApiSuccess[WebsiteCrawlEventPage]:
    job = await acquisition_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "JOB_NOT_FOUND", "message": "No acquisition job with that ID exists."},
        )
    if job.collector_type != "website":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_JOB_TYPE", "message": "Job is not a website crawl job"},
        )
    
    from app.models.acquisition_job_event import AcquisitionJobEvent
    from sqlalchemy import select, func
    
    # Get total count
    count_result = await db.execute(
        select(func.count()).select_from(
            select(AcquisitionJobEvent).where(AcquisitionJobEvent.job_id == job_id).subquery()
        )
    )
    total = count_result.scalar_one()
    
    # Get paginated events
    events_result = await db.execute(
        select(AcquisitionJobEvent)
        .where(AcquisitionJobEvent.job_id == job_id)
        .order_by(AcquisitionJobEvent.created_at.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    events = list(events_result.scalars().all())
    
    event_items = [
        WebsiteCrawlEventPublic(
            id=e.id,
            job_id=e.job_id,
            url=e.external_identifier or "",
            outcome=e.outcome,
            status_code=None,  # Not stored in current model
            error_message=e.error_message,
            raw_observation_id=e.raw_observation_id,
            created_at=e.created_at,
        )
        for e in events
    ]
    
    from app.services.acquisition_service import total_pages
    
    return success_response(
        WebsiteCrawlEventPage(
            items=event_items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages(total, page_size),
        )
    )
