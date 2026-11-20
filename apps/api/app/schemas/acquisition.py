"""Pydantic schemas — Module 5B (Industrial Data Acquisition Foundation)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.acquisition_job import AcquisitionJobStatus
from app.models.acquisition_job_event import AcquisitionEventOutcome


class AcquisitionJobCreate(BaseModel):
    source_id: uuid.UUID
    collector_type: str = Field(min_length=1, max_length=64)
    requested_scope: dict[str, object] = Field(default_factory=dict)


class AcquisitionJobPublic(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    collector_type: str
    status: AcquisitionJobStatus
    requested_scope: dict[str, object] | None
    result_count: int
    skipped_count: int
    failed_count: int
    retry_count: int
    error_message: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class AcquisitionJobPage(BaseModel):
    items: list[AcquisitionJobPublic]
    total: int
    page: int
    page_size: int
    total_pages: int


class AcquisitionJobEventPublic(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    outcome: AcquisitionEventOutcome
    external_identifier: str | None
    raw_observation_id: uuid.UUID | None
    error_message: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class AcquisitionJobEventPage(BaseModel):
    items: list[AcquisitionJobEventPublic]
    total: int
    page: int
    page_size: int
    total_pages: int


# --- Crawl API schemas (Stage 2.3) ---


class WebsiteCrawlCreate(BaseModel):
    """Submit URLs for website crawling."""
    urls: list[str] = Field(min_length=1, max_length=50)
    max_depth: int = Field(default=0, ge=0, le=3)
    respect_robots_txt: bool = True
    rate_limit: dict[str, object] | None = None
    extraction_config: dict[str, object] | None = None


class WebsiteCrawlJobPublic(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    status: AcquisitionJobStatus
    urls_total: int
    urls_succeeded: int
    urls_failed: int
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class WebsiteCrawlEventPublic(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    url: str
    outcome: AcquisitionEventOutcome
    status_code: int | None
    error_message: str | None
    raw_observation_id: uuid.UUID | None
    created_at: datetime

    model_config = {"from_attributes": True}


class WebsiteCrawlEventPage(BaseModel):
    items: list[WebsiteCrawlEventPublic]
    total: int
    page: int
    page_size: int
    total_pages: int
