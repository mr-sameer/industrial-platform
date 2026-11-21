"""
Extraction Job Schemas — Stage 2.5B.

Pydantic models for extraction job API requests and responses.
"""

import uuid
from datetime import datetime
from typing import Any
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.models.extraction_job import ExtractionJobStatus


class ExtractionJobStatusFilter(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"


class ExtractedCompanyBase(BaseModel):
    """Base extracted company fields."""
    name: str | None = None
    legal_name: str | None = None
    description: str | None = None
    website: str | None = None
    domain: str | None = None
    industry: str | None = None
    business_type: str | None = None
    year_established: int | None = None
    employee_count_range: str | None = None
    headquarters_address: str | None = None
    headquarters_city: str | None = None
    headquarters_state: str | None = None
    headquarters_country: str | None = None
    phone: str | None = None
    email: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class ExtractedCompanyResponse(ExtractedCompanyBase):
    """Extracted company response."""
    id: uuid.UUID | None = None


class ExtractedProductSpecBase(BaseModel):
    """Base extracted product specification."""
    spec_id: uuid.UUID | None = None
    spec_name: str | None = None
    value: str | None = None
    unit: str | None = None
    confidence: str = "inferred"
    unit_resolved: bool = False


class ExtractedProductBase(BaseModel):
    """Base extracted product fields."""
    name: str | None = None
    category: str | None = None
    product_family: str | None = None
    description: str | None = None
    model_or_sku: str | None = None
    specifications: list[ExtractedProductSpecBase] = Field(default_factory=list)
    category_id: uuid.UUID | None = None
    confidence: float = 0.0


class ExtractedProductResponse(ExtractedProductBase):
    """Extracted product response."""
    id: uuid.UUID | None = None


class ExtractedRoleBase(BaseModel):
    """Base extracted role fields."""
    product_name: str | None = None
    role: str | None = None
    moq: str | None = None
    lead_time: str | None = None
    capacity: str | None = None
    country: str | None = None
    confidence: float = 0.0


class ExtractedRoleResponse(ExtractedRoleBase):
    """Extracted role response."""
    id: uuid.UUID | None = None


class ExtractedFactoryBase(BaseModel):
    """Base extracted factory fields."""
    name: str | None = None
    address: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    processes: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class ExtractedFactoryResponse(ExtractedFactoryBase):
    """Extracted factory response."""
    id: uuid.UUID | None = None


class ExtractionResultBase(BaseModel):
    """Base extraction result fields."""
    page_type: str
    company: ExtractedCompanyResponse | None = None
    products: list[ExtractedProductResponse] = Field(default_factory=list)
    roles: list[ExtractedRoleResponse] = Field(default_factory=list)
    factories: list[ExtractedFactoryResponse] = Field(default_factory=list)
    overall_confidence: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ExtractionResultResponse(ExtractionResultBase):
    """Extraction result response with metadata."""
    pass


class ExtractionJobStatusFilter(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"


class ExtractionJobBase(BaseModel):
    """Base extraction job fields."""
    raw_observation_id: uuid.UUID
    extraction_version: str
    status: ExtractionJobStatus
    company_count: int = 0
    product_count: int = 0
    spec_count: int = 0
    capability_count: int = 0
    industry_app_count: int = 0
    evidence_created: int = 0
    avg_confidence: float | None = None
    warnings: list[dict[str, Any]] | None = None
    errors: list[dict[str, Any]] | None = None
    retry_count: int = 0
    error_message: str | None = None


class ExtractionJobResponse(ExtractionJobBase):
    """Extraction job response with metadata."""
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    extraction_result: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True)


class ExtractionJobListResponse(BaseModel):
    """Paginated extraction job list response."""
    items: list[ExtractionJobResponse]
    total: int
    page: int
    page_size: int
    total_pages: int