"""Public, unified Discovery response contracts.

Discovery is deliberately a read-only view over the existing Company,
Product, and Offering domain records.  These schemas introduce no new
canonical entity and leave room for evidence summaries in a later milestone.
"""

import enum
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.company import VerificationStatus
from app.models.offering import OfferingRole, OfferingVerificationStatus


class DiscoveryResultType(str, enum.Enum):
    COMPANY = "company"
    PRODUCT = "product"
    OFFERING = "offering"


class DiscoveryMatchedField(str, enum.Enum):
    NAME = "name"
    INDUSTRY = "industry"
    CITY = "city"
    STATE = "state"
    COUNTRY = "country"
    PRODUCT = "product"


# ---- Match Preview (P0-3B) ----

class DiscoveryCriteriaPreview(BaseModel):
    """Preview of how a supplier matches against requirement criteria."""
    criteria_pass: list[dict] = []      # [{"specification_name": str, "candidate_value": str}]
    criteria_fail: list[dict] = []      # [{"specification_name": str, "reason": "missing_evidence" | "value_mismatch"}]
    criteria_unknown: list[dict] = []   # [{"specification_name": str, "reason": "no_product_attribute"}]


class DiscoveryLocationPreview(BaseModel):
    """Preview of location match."""
    country_match: bool = False
    state_match: bool = False
    city_match: bool = False
    requested_country: str | None = None
    requested_state: str | None = None
    requested_city: str | None = None
    candidate_country: str | None = None
    candidate_state: str | None = None
    candidate_city: str | None = None


class DiscoveryCertificationPreview(BaseModel):
    """Preview of certification match."""
    requested: list[str] = []
    evidence_found: list[str] = []
    expired: list[str] = []


class DiscoveryTrustPreview(BaseModel):
    """Preview of trust level."""
    level: str
    percentage: int


class DiscoveryEvidencePreview(BaseModel):
    """Evidence summary for a supplier."""
    location: list[dict] = []
    certifications: list[dict] = []


class DiscoveryMatchPreview(BaseModel):
    """Complete match preview for a discovered supplier."""
    criteria: DiscoveryCriteriaPreview
    location: DiscoveryLocationPreview
    certifications: DiscoveryCertificationPreview
    trust: DiscoveryTrustPreview
    evidence: DiscoveryEvidencePreview


class DiscoveryCompanySummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    industry: str | None
    country: str | None
    city: str | None
    verification_status: VerificationStatus
    verification_level: int = 0
    verification_percentage: int = 0
    canonical_attribute_count: int = 0
    verified_attribute_count: int = 0


class DiscoveryProductSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    industry: str | None
    product_family: str | None
    offering_count: int
    canonical_attribute_count: int = 0
    verified_attribute_count: int = 0


class DiscoveryOfferingSummary(BaseModel):
    id: uuid.UUID
    role: OfferingRole
    country: str | None
    verification_status: OfferingVerificationStatus
    company: DiscoveryCompanySummary
    product: DiscoveryProductSummary


class ExplanationTermFieldContribution(BaseModel):
    term: str
    field: str
    match_type: str
    points: int


class ExplanationTrustInfo(BaseModel):
    score: int
    level: str
    role_in_ranking: str = "tie_breaker_only"
    note: str = "Trust score used only as tie-breaker when relevance scores are equal; never compensates for lower textual relevance"


class ExplanationRankingFactors(BaseModel):
    relevance_score: int
    type_priority: int
    trust_level: int
    external_position: int | None = None


class ExplanationSourceMatch(BaseModel):
    field: str  # "title" or "snippet"
    matched_terms: list[str]


class Explanation(BaseModel):
    term_field_contributions: list[ExplanationTermFieldContribution] = Field(default_factory=list)
    trust: ExplanationTrustInfo
    ranking_factors: ExplanationRankingFactors
    source_matches: list[ExplanationSourceMatch] | None = None


class DiscoveryResult(BaseModel):
    result_type: DiscoveryResultType
    id: uuid.UUID
    display_name: str
    matched_fields: list[DiscoveryMatchedField]
    relevance_score: int
    score_breakdown: dict[str, int] = Field(default_factory=dict)
    # D4 Phase 4.2: Trust information (tie-breaker only, never compensates for relevance)
    trust_score: int = 0  # 0-8, derived from verification_status (0=unverified, 8=verified)
    trust_level: int = 0  # 1=verified, 0=unverified, -1=no company
    # D4 Phase 4.3: Explainability
    explanation: Explanation | None = None
    company: DiscoveryCompanySummary | None = None
    product: DiscoveryProductSummary | None = None
    offering: DiscoveryOfferingSummary | None = None
    # External search provenance (Gate 3)
    source_type: str = "internal"  # "internal" | "external"
    source_provider: str | None = None  # e.g., "serper"
    source_url: str | None = None
    retrieved_at: str | None = None
    # Match preview (P0-3B) - only populated for internal companies with match-preview endpoint
    match_preview: DiscoveryMatchPreview | None = None


class DiscoveryExternalLead(BaseModel):
    """External search lead — supplementary, unverified, not a canonical record."""
    id: uuid.UUID
    display_name: str
    matched_fields: list[DiscoveryMatchedField]
    relevance_score: int
    snippet: str | None = None
    source_domain: str = ""
    source_name: str | None = None
    source_provider: str | None = None
    entity_kind: str = "unknown"  # "company" | "product" | "document" | "unknown"
    confidence: float | None = None
    reconciliation_status: str = "new_external"  # "new_external" | "possible_match" | "review_requested" | "linked_canonical"
    matched_canonical_slug: str | None = None
    raw_observation_id: uuid.UUID | None = None
    entity_resolution_candidate_id: uuid.UUID | None = None
    source_url: str
    retrieved_at: str


class DiscoveryPage(BaseModel):
    query: str
    results: list[DiscoveryResult]
    total: int
    page: int
    page_size: int
    total_pages: int
    more_results_may_exist: bool = False
    # External web search leads (supplementary, unverified, capped at 10)
    external_leads: list[DiscoveryExternalLead] = []
    # D2: Internal-first orchestration explainability
    internal_coverage_status: str | None = None  # "sufficient" | "insufficient" | "none"
    internal_coverage_reason: str | None = None
    external_search_status: str | None = None   # "success" | "skipped" | "failed" | "disabled"
    external_search_error: str | None = None
    external_search_provider: str | None = None
    # D4: Applied structured filters (for transparency)
    applied_filters: dict[str, str | list[str] | None] | None = None


# ---- Discovery Suggestions (D4 Phase 2) ----

class DiscoverySuggestionType(str, enum.Enum):
    COMPANY = "company"
    PRODUCT = "product"
    INDUSTRY = "industry"
    CATEGORY = "category"
    PHRASE = "phrase"


class DiscoverySuggestionMetadata(BaseModel):
    company_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    industry: str | None = None
    category_id: uuid.UUID | None = None


class DiscoverySuggestion(BaseModel):
    text: str
    type: DiscoverySuggestionType
    source: str = "internal"
    metadata: DiscoverySuggestionMetadata | None = None


class DiscoverySuggestionsResponse(BaseModel):
    query: str
    suggestions: list[DiscoverySuggestion]
    total: int


# ---- Saved Searches (D4 Phase 3) ----

class SavedSearchFilters(BaseModel):
    model_config = ConfigDict(extra="allow")

    country: str | None = None
    state: str | None = None
    city: str | None = None
    category_id: str | uuid.UUID | None = None
    role: str | None = None
    roles: list[str] | None = None
    capability_ids: list[str] | None = None


class SavedSearchCreate(BaseModel):
    name: str
    query: str
    filters: SavedSearchFilters | None = None


class SavedSearchDetail(BaseModel):
    id: uuid.UUID
    name: str
    query: str
    filters: SavedSearchFilters
    created_at: datetime
    updated_at: datetime
    # D6-1D: Category hierarchy info for frontend tree expansion
    category_path: str | None = None
    category_ancestors: list[uuid.UUID] | None = None

    model_config = {"from_attributes": True}


class SavedSearchListResponse(BaseModel):
    items: list[SavedSearchDetail]
    total: int
    page: int
    page_size: int
    total_pages: int