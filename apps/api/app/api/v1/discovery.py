"""Public, unified deterministic Discovery endpoint."""

import uuid
from datetime import UTC, datetime
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm.attributes import flag_modified

from app.core.dependencies import CurrentUser
from app.core.logging import get_logger
from app.core.rate_limit import RateLimitExceededError, check_rate_limit
from app.core.responses import ApiSuccess, success_response
from app.db.redis_client import RedisClient
from app.db.session import DbSession
from app.models.company import Company
from app.models.entity_resolution_candidate import (
    EntityResolutionCandidate,
    ResolutionDecision,
    ResolutionState,
)
from app.models.product import Product
from app.models.provenance_record import EntityType, ProvenanceRecord, ProvenanceStatus
from app.models.raw_observation import RawObservation
from app.models.source_registry import SourceRegistry
from app.schemas.discovery import (
    DiscoveryCompanySummary,
    DiscoveryExternalLead,
    DiscoveryOfferingSummary,
    DiscoveryPage,
    DiscoveryProductSummary,
    DiscoveryResult,
    DiscoverySuggestion,
    DiscoverySuggestionsResponse,
    SavedSearchCreate,
    SavedSearchDetail,
    SavedSearchListResponse,
)
from app.schemas.graph import CapabilityPublic
from app.services import (
    discovery_service,
    graph_service,
    requirement_service,
    saved_search_service,
    verification_score_service,
)
from app.services.discovery_service import DiscoveryServiceResult
from app.services.saved_search_service import (
    DuplicateSavedSearchNameError,
    SavedSearchNotFoundError,
)
from app.services.verification_score_service import VerificationScore

logger = get_logger(__name__)

router = APIRouter(prefix="/discovery", tags=["discovery"])

_VERIFICATION_LEVEL_NUMERIC: dict[str, int] = {
    "unverified": 0,
    "email_verified": 1,
    "business_verified": 2,
    "factory_verified": 3,
    "premium_verified": 4,
}

# Only observations originated by approved external search providers may be
# queued via the public external-lead review endpoint (HIGH-01).
_APPROVED_EXTERNAL_LEAD_SOURCES: frozenset[str] = frozenset(
    {"Serper Web Search", "Tavily Web Search"}
)


async def _batch_provenance_counts(
    db,
    company_ids: set[uuid.UUID],
    product_ids: set[uuid.UUID],
) -> tuple[dict[uuid.UUID, tuple[int, int]], dict[uuid.UUID, tuple[int, int]]]:
    """
    Fetch (canonical_attribute_count, verified_attribute_count) for all companies
    and products in a page using at most 2 grouped SQL queries (zero N+1).
    """
    company_counts: dict[uuid.UUID, tuple[int, int]] = {}
    product_counts: dict[uuid.UUID, tuple[int, int]] = {}

    if db is None:
        return company_counts, product_counts

    if company_ids:
        try:
            rows = await db.execute(
                select(
                    ProvenanceRecord.company_id,
                    func.count(func.distinct(ProvenanceRecord.field_name)),
                    func.count(
                        func.distinct(
                            case(
                                (
                                    ProvenanceRecord.status == ProvenanceStatus.VERIFIED,
                                    ProvenanceRecord.field_name,
                                ),
                                else_=None,
                            )
                        )
                    ),
                )
                .where(
                    ProvenanceRecord.company_id.in_(company_ids),
                    ProvenanceRecord.entity_type == EntityType.COMPANY,
                )
                .group_by(ProvenanceRecord.company_id)
            )
            for cid, canon_cnt, verified_cnt in rows.all():
                if cid is not None:
                    company_counts[cid] = (int(canon_cnt or 0), int(verified_cnt or 0))
        except Exception as exc:  # noqa: BLE001
            logger.warning("discovery_batch_company_provenance_failed", error=type(exc).__name__)

    if product_ids:
        try:
            rows = await db.execute(
                select(
                    ProvenanceRecord.product_id,
                    func.count(func.distinct(ProvenanceRecord.field_name)),
                    func.count(
                        func.distinct(
                            case(
                                (
                                    ProvenanceRecord.status == ProvenanceStatus.VERIFIED,
                                    ProvenanceRecord.field_name,
                                ),
                                else_=None,
                            )
                        )
                    ),
                )
                .where(
                    ProvenanceRecord.product_id.in_(product_ids),
                    ProvenanceRecord.entity_type == EntityType.PRODUCT,
                )
                .group_by(ProvenanceRecord.product_id)
            )
            for pid, canon_cnt, verified_cnt in rows.all():
                if pid is not None:
                    product_counts[pid] = (int(canon_cnt or 0), int(verified_cnt or 0))
        except Exception as exc:  # noqa: BLE001
            logger.warning("discovery_batch_product_provenance_failed", error=type(exc).__name__)

    return company_counts, product_counts


async def _batch_er_candidates(
    db,
    er_candidate_ids: set[uuid.UUID],
) -> dict[uuid.UUID, EntityResolutionCandidate]:
    """Batch-fetch EntityResolutionCandidate rows for external leads (zero N+1)."""
    if db is None or not er_candidate_ids:
        return {}
    try:
        result = await db.execute(
            select(EntityResolutionCandidate).where(
                EntityResolutionCandidate.id.in_(er_candidate_ids)
            )
        )
        return {er.id: er for er in result.scalars().all()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("discovery_batch_er_fetch_failed", error=type(exc).__name__)
        return {}


async def _batch_company_slugs(
    db,
    company_ids: set[uuid.UUID],
) -> dict[uuid.UUID, str]:
    """Batch-fetch Company.slug values for matched/linked external leads (zero N+1)."""
    if db is None or not company_ids:
        return {}
    try:
        result = await db.execute(
            select(Company.id, Company.slug).where(Company.id.in_(company_ids))
        )
        return {cid: slug for cid, slug in result.all() if cid is not None and slug}
    except Exception as exc:  # noqa: BLE001
        logger.warning("discovery_batch_company_slug_fetch_failed", error=type(exc).__name__)
        return {}


def _classify_er_reconciliation(
    er_candidate: EntityResolutionCandidate | None,
    company_slugs: dict[uuid.UUID, str] | None = None,
) -> tuple[str, str | None]:
    """
    Derive honest (reconciliation_status, matched_canonical_slug) for an external lead.

    States:
    - "linked_canonical": Admin already decided CONFIRM_MATCH or CREATE_NEW.
    - "review_requested": Review was explicitly requested (never mislabeled as possible_match
      when no candidate company exists).
    - "possible_match": System detected AUTO_MATCH or REVIEW_REQUIRED against a real company.
    - "new_external": No canonical match (NEW, NO_MATCH, REJECT_MATCH, or no ER row).
    """
    if er_candidate is None:
        return "new_external", None

    slug = (
        company_slugs.get(er_candidate.candidate_company_id)
        if (company_slugs and er_candidate.candidate_company_id is not None)
        else None
    )

    if er_candidate.decision in (
        ResolutionDecision.CONFIRM_MATCH,
        ResolutionDecision.CREATE_NEW,
    ):
        return "linked_canonical", slug

    if er_candidate.decision == ResolutionDecision.REJECT_MATCH:
        return "new_external", None

    if er_candidate.resolution_state == ResolutionState.REVIEW_REQUESTED:
        return "review_requested", slug

    if er_candidate.resolution_state in (
        ResolutionState.AUTO_MATCH,
        ResolutionState.REVIEW_REQUIRED,
    ):
        return "possible_match", slug

    return "new_external", None


async def _company_summary(
    company: Company,
    db=None,
    *,
    precomputed_score: VerificationScore | None = None,
    precomputed_provenance_counts: tuple[int, int] | None = None,
    score_lookup_performed: bool = False,
) -> DiscoveryCompanySummary:
    verification_level = 0
    verification_percentage = 0
    if company.verification_status.value == "verified":
        verification_level = 2
        verification_percentage = 100
    elif company.verification_status.value == "pending":
        verification_level = 1
        verification_percentage = 25

    score = precomputed_score
    if score is None and not score_lookup_performed and db is not None:
        try:
            score = await verification_score_service.calculate(db, company)
        except Exception:
            score = None

    if score is not None:
        verification_percentage = score.percentage
        verification_level = _VERIFICATION_LEVEL_NUMERIC.get(score.level.value, 0)

    canonical_attribute_count = 0
    verified_attribute_count = 0
    if precomputed_provenance_counts is not None:
        canonical_attribute_count, verified_attribute_count = precomputed_provenance_counts
    elif db is not None:
        try:
            canon_result = await db.execute(
                select(func.count(func.distinct(ProvenanceRecord.field_name))).where(
                    ProvenanceRecord.company_id == company.id,
                    ProvenanceRecord.entity_type == EntityType.COMPANY,
                )
            )
            canonical_attribute_count = canon_result.scalar() or 0

            verified_result = await db.execute(
                select(func.count(func.distinct(ProvenanceRecord.field_name))).where(
                    ProvenanceRecord.company_id == company.id,
                    ProvenanceRecord.entity_type == EntityType.COMPANY,
                    ProvenanceRecord.status == ProvenanceStatus.VERIFIED,
                )
            )
            verified_attribute_count = verified_result.scalar() or 0
        except Exception:
            pass

    return DiscoveryCompanySummary(
        id=company.id,
        name=company.name,
        slug=company.slug,
        industry=company.industry,
        country=company.country,
        city=company.city,
        verification_status=company.verification_status,
        verification_level=verification_level,
        verification_percentage=verification_percentage,
        canonical_attribute_count=canonical_attribute_count,
        verified_attribute_count=verified_attribute_count,
    )


async def _product_summary(
    product: Product,
    offering_count: int,
    db=None,
    *,
    precomputed_provenance_counts: tuple[int, int] | None = None,
) -> DiscoveryProductSummary:
    canonical_attribute_count = 0
    verified_attribute_count = 0
    if precomputed_provenance_counts is not None:
        canonical_attribute_count, verified_attribute_count = precomputed_provenance_counts
    elif db is not None:
        try:
            canon_result = await db.execute(
                select(func.count(func.distinct(ProvenanceRecord.field_name))).where(
                    ProvenanceRecord.product_id == product.id,
                    ProvenanceRecord.entity_type == EntityType.PRODUCT,
                )
            )
            canonical_attribute_count = canon_result.scalar() or 0

            verified_result = await db.execute(
                select(func.count(func.distinct(ProvenanceRecord.field_name))).where(
                    ProvenanceRecord.product_id == product.id,
                    ProvenanceRecord.entity_type == EntityType.PRODUCT,
                    ProvenanceRecord.status == ProvenanceStatus.VERIFIED,
                )
            )
            verified_attribute_count = verified_result.scalar() or 0
        except Exception:
            pass

    return DiscoveryProductSummary(
        id=product.id,
        name=product.name,
        slug=product.slug,
        industry=product.industry,
        product_family=product.product_family,
        offering_count=offering_count,
        canonical_attribute_count=canonical_attribute_count,
        verified_attribute_count=verified_attribute_count,
    )


async def _candidate_to_result(
    candidate,
    db=None,
    *,
    scores_by_company: dict[uuid.UUID, VerificationScore] | None = None,
    company_prov_counts: dict[uuid.UUID, tuple[int, int]] | None = None,
    product_prov_counts: dict[uuid.UUID, tuple[int, int]] | None = None,
    score_lookup_performed: bool = False,
) -> DiscoveryResult:
    """Convert a DiscoveryCandidate to a DiscoveryResult using batch-prefetched metadata when available."""
    product = candidate.product
    offering = candidate.offering

    product_summary = (
        await _product_summary(
            product,
            candidate.offering_count,
            db,
            precomputed_provenance_counts=(
                product_prov_counts.get(product.id, (0, 0))
                if product_prov_counts is not None
                else None
            ),
        )
        if product is not None
        else None
    )

    offering_summary = (
        DiscoveryOfferingSummary(
            id=offering.id,
            role=offering.role,
            country=offering.country,
            verification_status=offering.verification_status,
            company=await _company_summary(
                offering.company,
                db,
                precomputed_score=(
                    scores_by_company.get(offering.company.id)
                    if scores_by_company is not None
                    else None
                ),
                precomputed_provenance_counts=(
                    company_prov_counts.get(offering.company.id, (0, 0))
                    if company_prov_counts is not None
                    else None
                ),
                score_lookup_performed=score_lookup_performed,
            ),
            product=await _product_summary(
                offering.product,
                candidate.offering_count,
                db,
                precomputed_provenance_counts=(
                    product_prov_counts.get(offering.product.id, (0, 0))
                    if product_prov_counts is not None
                    else None
                ),
            ),
        )
        if offering is not None
        else None
    )

    company_summary = (
        await _company_summary(
            candidate.company,
            db,
            precomputed_score=(
                scores_by_company.get(candidate.company.id)
                if scores_by_company is not None
                else None
            ),
            precomputed_provenance_counts=(
                company_prov_counts.get(candidate.company.id, (0, 0))
                if company_prov_counts is not None
                else None
            ),
            score_lookup_performed=score_lookup_performed,
        )
        if candidate.company is not None
        else None
    )

    return DiscoveryResult(
        result_type=candidate.result_type,
        id=candidate.id,
        display_name=candidate.display_name,
        matched_fields=candidate.matched_fields,
        relevance_score=candidate.relevance_score,
        score_breakdown=getattr(candidate, "score_breakdown", {}),
        trust_score=getattr(candidate, "trust_score", 0),
        trust_level=getattr(candidate, "trust_level", 0),
        explanation=getattr(candidate, "explanation", None),
        company=company_summary,
        product=product_summary,
        offering=offering_summary,
        source_type=candidate.source_type,
        source_provider=candidate.source_provider,
        source_url=candidate.source_url,
        retrieved_at=candidate.retrieved_at,
        match_preview=getattr(candidate, "match_preview", None),
    )


async def _serialize_candidates_batch(candidates: list, db) -> list[DiscoveryResult]:
    """Batch-load verification scores & provenance counts for a page of candidates (no N+1)."""
    if not candidates:
        return []

    unique_companies: dict[uuid.UUID, Company] = {}
    product_ids: set[uuid.UUID] = set()

    for c in candidates:
        if c.company is not None:
            unique_companies[c.company.id] = c.company
        if c.product is not None:
            product_ids.add(c.product.id)
        if c.offering is not None:
            if c.offering.company is not None:
                unique_companies[c.offering.company.id] = c.offering.company
            if c.offering.product is not None:
                product_ids.add(c.offering.product.id)

    scores_by_company: dict[uuid.UUID, VerificationScore] | None = None
    company_prov_counts: dict[uuid.UUID, tuple[int, int]] | None = None
    product_prov_counts: dict[uuid.UUID, tuple[int, int]] | None = None

    score_lookup_performed = False
    if db is not None:
        score_lookup_performed = True
        if unique_companies:
            try:
                scores_by_company = await verification_score_service.calculate_batch(
                    db, list(unique_companies.values())
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("discovery_batch_verification_score_failed", error=type(exc).__name__)
                scores_by_company = {}
        else:
            scores_by_company = {}

        company_prov_counts, product_prov_counts = await _batch_provenance_counts(
            db, set(unique_companies.keys()), product_ids
        )

    return [
        await _candidate_to_result(
            c,
            db,
            scores_by_company=scores_by_company,
            company_prov_counts=company_prov_counts,
            product_prov_counts=product_prov_counts,
            score_lookup_performed=score_lookup_performed,
        )
        for c in candidates
    ]


async def _external_candidate_to_lead(
    candidate,
    db=None,
    *,
    precomputed_er_candidate: EntityResolutionCandidate | None = None,
    precomputed_company_slugs: dict[uuid.UUID, str] | None = None,
    er_lookup_performed: bool = False,
) -> DiscoveryExternalLead:
    """Convert an external DiscoveryCandidate to a DiscoveryExternalLead."""
    source_domain = getattr(candidate, "domain", None) or ""
    source_name = None
    if candidate.source_url:
        try:
            parsed = urlparse(candidate.source_url)
            if not source_domain:
                source_domain = parsed.netloc
        except Exception:
            pass
    if source_domain:
        cleaned_host = source_domain[4:] if source_domain.startswith("www.") else source_domain
        first_seg = cleaned_host.split(".")[0] if cleaned_host else ""
        source_name = first_seg.capitalize() if first_seg else None

    # Determine entity_kind from title/snippet (check document first to avoid shadowing)
    entity_kind = "unknown"
    display_lower = candidate.display_name.lower()
    snippet_lower = (getattr(candidate, "snippet", None) or "").lower()
    combined_text = f"{display_lower} {snippet_lower}"
    if any(
        term in combined_text
        for term in ("pdf", "datasheet", "brochure", "catalog", "manual", "whitepaper")
    ):
        entity_kind = "document"
    elif any(
        term in combined_text
        for term in ("manufacturer", "supplier", "factory", "company", "corp", "inc", "ltd", "gmbh")
    ):
        entity_kind = "company"
    elif any(
        term in combined_text
        for term in ("model", "series", "spec", "specification", "product", "part")
    ):
        entity_kind = "product"

    er_id = getattr(candidate, "entity_resolution_candidate_id", None)
    obs_id = getattr(candidate, "raw_observation_id", None)

    er_candidate = precomputed_er_candidate
    if not er_lookup_performed and er_id and db is not None:
        try:
            result = await db.execute(
                select(EntityResolutionCandidate).where(EntityResolutionCandidate.id == er_id)
            )
            er_candidate = result.scalar_one_or_none()
        except Exception:
            er_candidate = None

    slugs = precomputed_company_slugs
    if (
        slugs is None
        and not er_lookup_performed
        and er_candidate is not None
        and er_candidate.candidate_company_id is not None
        and db is not None
    ):
        slugs = await _batch_company_slugs(db, {er_candidate.candidate_company_id})

    reconciliation_status, matched_canonical_slug = _classify_er_reconciliation(
        er_candidate, slugs
    )

    confidence = None
    if candidate.relevance_score > 0:
        confidence = min(candidate.relevance_score / 100.0, 1.0)

    return DiscoveryExternalLead(
        id=candidate.id,
        display_name=candidate.display_name,
        matched_fields=candidate.matched_fields,
        relevance_score=candidate.relevance_score,
        snippet=getattr(candidate, "snippet", None),
        source_domain=source_domain,
        source_name=source_name,
        source_provider=getattr(candidate, "source_provider", None),
        entity_kind=entity_kind,
        confidence=confidence,
        reconciliation_status=reconciliation_status,
        matched_canonical_slug=matched_canonical_slug,
        raw_observation_id=obs_id,
        entity_resolution_candidate_id=er_id,
        source_url=candidate.source_url or "",
        retrieved_at=candidate.retrieved_at or "",
    )


async def _serialize_external_leads_batch(
    external_candidates: list, db
) -> list[DiscoveryExternalLead]:
    """Batch-load ER candidate states and canonical company slugs for external leads (zero N+1)."""
    if not external_candidates:
        return []
    er_ids = {
        c.entity_resolution_candidate_id
        for c in external_candidates
        if getattr(c, "entity_resolution_candidate_id", None) is not None
    }
    er_map = await _batch_er_candidates(db, er_ids)
    matched_company_ids = {
        er.candidate_company_id
        for er in er_map.values()
        if er.candidate_company_id is not None
    }
    company_slugs = await _batch_company_slugs(db, matched_company_ids)
    return [
        await _external_candidate_to_lead(
            c,
            db,
            precomputed_er_candidate=er_map.get(
                getattr(c, "entity_resolution_candidate_id", None)
            ),
            precomputed_company_slugs=company_slugs,
            er_lookup_performed=True,
        )
        for c in external_candidates
    ]


def parse_roles(request: Request) -> list[str] | None:
    """Parse roles from query parameters, supporting both repeated params and comma-separated values."""
    roles_param = request.query_params.getlist("roles")
    if not roles_param:
        return None

    role_list: list[str] = []
    for r in roles_param:
        parts = [part.strip() for part in r.split(",") if part.strip()]
        role_list.extend(parts)

    valid_roles = {"manufacturer", "supplier", "distributor", "exporter", "service_provider"}
    for r in role_list:
        if r not in valid_roles:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INVALID_ROLE",
                    "message": f"Invalid role: {r}. Must be one of: {', '.join(sorted(valid_roles))}",
                },
            )

    seen: set[str] = set()
    return [r for r in role_list if not (r in seen or seen.add(r))]


def parse_roles_compat(
    request: Request, role: str | None = Query(None, description="Single role filter (legacy)")
) -> list[str] | None:
    """Parse roles from query parameters, supporting repeated params, comma-separated values, and legacy singular role."""
    role_list: list[str] = []
    if role:
        role_list.append(role)

    for r in request.query_params.getlist("roles"):
        parts = [part.strip() for part in r.split(",") if part.strip()]
        role_list.extend(parts)

    if not role_list:
        return None

    valid_roles = {"manufacturer", "supplier", "distributor", "exporter", "service_provider"}
    for r in role_list:
        if r not in valid_roles:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INVALID_ROLE",
                    "message": f"Invalid role: {r}. Must be one of: {', '.join(sorted(valid_roles))}",
                },
            )

    seen: set[str] = set()
    return [r for r in role_list if not (r in seen or seen.add(r))]


@router.get("", response_model=ApiSuccess[DiscoveryPage])
async def discover(
    q: str = Query(..., min_length=2, description="Search query"),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    request: Request = None,
    roles: list[str] | None = Depends(parse_roles_compat),
    country: str | None = Query(None, description="Country filter"),
    state: str | None = Query(None, description="State filter"),
    city: str | None = Query(None, description="City filter"),
    category_id: uuid.UUID | None = Query(None, description="Category filter"),
    capability_ids: list[uuid.UUID] | None = Query(None, description="Capability filters"),
    verified_only: bool = Query(False),
    sort: str = Query("relevance", pattern="^(relevance|name|trust|newest)$"),
    include_external: bool = Query(False),
    db: DbSession = None,
) -> ApiSuccess[DiscoveryPage]:
    result: DiscoveryServiceResult = await discovery_service.discover(
        db=db,
        query=q,
        page=page,
        page_size=page_size,
        country=country,
        state=state,
        city=city,
        category_id=category_id,
        roles=roles,
        capability_ids=capability_ids,
        verified_only=verified_only,
        sort=sort,
        include_external=include_external,
    )

    results = await _serialize_candidates_batch(result.candidates, db)
    external_leads = (
        await _serialize_external_leads_batch(result.external_candidates, db)
        if include_external
        else []
    )

    applied_filters = {**result.applied_filters, "q": q}

    page_obj = DiscoveryPage(
        query=q,
        results=results,
        total=result.total_internal,
        page=page,
        page_size=page_size,
        total_pages=discovery_service.total_pages(result.total_internal, page_size),
        more_results_may_exist=result.more_results_may_exist,
        applied_filters=applied_filters,
        external_leads=external_leads,
        internal_coverage_status=result.coverage.status.value,
        internal_coverage_reason=result.coverage.reason,
        external_search_status=result.external_search.status.value,
        external_search_error=result.external_search.error,
        external_search_provider=result.external_search.provider,
    )
    return success_response(page_obj)


@router.get("/from-requirement/{requirement_id}", response_model=ApiSuccess[DiscoveryPage])
async def discover_from_requirement(
    requirement_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    verified_only: bool = Query(False),
    sort: str = Query("relevance", pattern="^(relevance|name|trust|newest)$"),
    include_external: bool = Query(False),
) -> ApiSuccess[DiscoveryPage]:
    """Discover suppliers from a persisted requirement (requirement-aware discovery)."""
    requirement = await requirement_service.get_requirement_for_user(
        db=db, requirement_id=requirement_id, user_id=current_user.id
    )
    if not requirement:
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUIREMENT_NOT_FOUND", "message": "Requirement not found"},
        )

    result: DiscoveryServiceResult = await discovery_service.discover_from_requirement(
        db=db,
        requirement=requirement,
        page=page,
        page_size=page_size,
        include_external=include_external,
        verified_only=verified_only,
        sort=sort,
    )

    internal_candidates = [c for c in result.candidates if c.source_type == "internal"]
    results = await _serialize_candidates_batch(internal_candidates, db)
    external_leads = (
        await _serialize_external_leads_batch(result.external_candidates, db)
        if include_external
        else []
    )

    applied_filters = {**result.applied_filters, "q": requirement.raw_query or ""}

    page_obj = DiscoveryPage(
        query=requirement.raw_query or "",
        results=results,
        total=result.total_internal,
        page=page,
        page_size=page_size,
        total_pages=max(1, (result.total_internal + page_size - 1) // page_size),
        applied_filters=applied_filters,
        external_leads=external_leads,
        more_results_may_exist=result.more_results_may_exist,
        internal_coverage_status=result.coverage.status.value,
        internal_coverage_reason=result.coverage.reason,
        external_search_status=result.external_search.status.value,
        external_search_error=result.external_search.error,
        external_search_provider=result.external_search.provider,
    )
    return success_response(page_obj)


@router.get("/suggestions", response_model=ApiSuccess[DiscoverySuggestionsResponse])
async def get_suggestions(
    q: str = Query(..., min_length=2, max_length=200),
    limit: int = Query(5, ge=1, le=20),
    request: Request = None,
    roles: list[str] | None = Depends(parse_roles),
    categories: list[str] | None = Query(None),
    countries: list[str] | None = Query(None),
    db: DbSession = None,
) -> ApiSuccess[DiscoverySuggestionsResponse]:
    suggestions = await discovery_service.get_suggestions(
        db=db,
        query=q,
        max_results=limit,
    )

    suggestion_objects = [
        DiscoverySuggestion(
            text=s["text"],
            type=s["type"],
            metadata=s.get("metadata"),
        )
        for s in suggestions
    ]

    response = DiscoverySuggestionsResponse(
        query=q, suggestions=suggestion_objects, total=len(suggestion_objects)
    )
    return success_response(response)


@router.post(
    "/saved", response_model=ApiSuccess[SavedSearchDetail], status_code=status.HTTP_201_CREATED
)
async def create_saved_search(
    payload: SavedSearchCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    try:
        saved_search = await saved_search_service.create_saved_search(
            db=db,
            payload=payload,
            created_by=current_user.id,
        )
        return success_response(SavedSearchDetail.model_validate(saved_search))
    except DuplicateSavedSearchNameError as e:
        raise HTTPException(
            status_code=409, detail={"code": e.code, "message": str(e)}
        ) from e
    except ValueError as e:
        raise HTTPException(
            status_code=422, detail={"code": "INVALID_SAVED_SEARCH", "message": str(e)}
        ) from e


@router.get("/saved", response_model=ApiSuccess[SavedSearchListResponse])
async def list_saved_searches(
    current_user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiSuccess[SavedSearchListResponse]:
    searches, total = await saved_search_service.list_saved_searches_for_user(
        db=db, user_id=current_user.id, page=page, page_size=page_size
    )
    total_pages = discovery_service.total_pages(total, page_size)
    return success_response(
        SavedSearchListResponse(
            items=[SavedSearchDetail.model_validate(s) for s in searches],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
    )


@router.get("/saved/{search_id}", response_model=ApiSuccess[SavedSearchDetail])
async def get_saved_search(
    search_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    saved_search = await saved_search_service.get_saved_search_for_user(
        db=db, saved_search_id=search_id, user_id=current_user.id
    )
    if saved_search is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "SAVED_SEARCH_NOT_FOUND",
                "message": f"Saved search {search_id} not found",
            },
        )
    return success_response(SavedSearchDetail.model_validate(saved_search))


@router.patch("/saved/{search_id}", response_model=ApiSuccess[SavedSearchDetail])
async def update_saved_search(
    search_id: uuid.UUID,
    payload: SavedSearchCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    try:
        saved_search = await saved_search_service.update_saved_search_for_user(
            db=db,
            saved_search_id=search_id,
            user_id=current_user.id,
            payload=payload,
        )
    except DuplicateSavedSearchNameError as e:
        raise HTTPException(
            status_code=409, detail={"code": e.code, "message": str(e)}
        ) from e
    except ValueError as e:
        raise HTTPException(
            status_code=422, detail={"code": "INVALID_SAVED_SEARCH", "message": str(e)}
        ) from e

    if saved_search is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "SAVED_SEARCH_NOT_FOUND",
                "message": f"Saved search {search_id} not found",
            },
        )
    return success_response(SavedSearchDetail.model_validate(saved_search))


@router.delete("/saved/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_search(
    search_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> None:
    deleted = await saved_search_service.delete_saved_search_for_user(
        db=db, saved_search_id=search_id, user_id=current_user.id
    )
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "SAVED_SEARCH_NOT_FOUND",
                "message": "Saved search not found or not owned by user",
            },
        )


@router.post("/saved/{search_id}/run", response_model=ApiSuccess[DiscoveryPage])
async def run_saved_search(
    search_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    verified_only: bool = Query(False),
    sort: str = Query("relevance", pattern="^(relevance|name|trust|newest)$"),
    include_external: bool = Query(False),
) -> ApiSuccess[DiscoveryPage]:
    saved_search = await saved_search_service.get_saved_search_for_user(
        db=db, saved_search_id=search_id, user_id=current_user.id
    )
    if saved_search is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "SAVED_SEARCH_NOT_FOUND",
                "message": f"Saved search {search_id} not found",
            },
        )

    filters = saved_search.filters or {}
    q = saved_search.query or filters.get("q", "")

    roles_val = filters.get("roles")
    if not roles_val and filters.get("role"):
        roles_val = [filters["role"]]

    category_raw = filters.get("category_id")
    category_uuid = uuid.UUID(str(category_raw)) if category_raw else None

    cap_raw = filters.get("capability_ids") or []
    cap_uuids = [uuid.UUID(str(cid)) for cid in cap_raw] if cap_raw else None

    result: DiscoveryServiceResult = await discovery_service.discover(
        db=db,
        query=q,
        page=page,
        page_size=page_size,
        country=filters.get("country"),
        state=filters.get("state"),
        city=filters.get("city"),
        category_id=category_uuid,
        roles=roles_val,
        capability_ids=cap_uuids,
        verified_only=verified_only,
        sort=sort,
        include_external=include_external,
    )

    results = await _serialize_candidates_batch(result.candidates, db)
    external_leads = (
        await _serialize_external_leads_batch(result.external_candidates, db)
        if include_external
        else []
    )

    applied_filters = {**result.applied_filters, "q": q}

    page_obj = DiscoveryPage(
        query=q,
        results=results,
        total=result.total_internal,
        page=page,
        page_size=page_size,
        total_pages=discovery_service.total_pages(result.total_internal, page_size),
        more_results_may_exist=result.more_results_may_exist,
        applied_filters=applied_filters,
        external_leads=external_leads,
        internal_coverage_status=result.coverage.status.value,
        internal_coverage_reason=result.coverage.reason,
        external_search_status=result.external_search.status.value,
        external_search_error=result.external_search.error,
        external_search_provider=result.external_search.provider,
    )
    return success_response(page_obj)


@router.get("/capabilities", response_model=ApiSuccess[list[CapabilityPublic]])
async def list_capabilities(
    db: DbSession,
    q: str | None = Query(None),
) -> ApiSuccess[list[CapabilityPublic]]:
    capabilities = await graph_service.list_capabilities_with_verified_companies(db=db, q=q)
    return success_response([CapabilityPublic.model_validate(c) for c in capabilities])


@router.get(
    "/capabilities/{capability_id}/companies",
    response_model=ApiSuccess[list[DiscoveryCompanySummary]],
)
async def list_companies_by_capability(
    capability_id: uuid.UUID,
    db: DbSession,
    limit: int = Query(20, ge=1, le=100),
) -> ApiSuccess[list[DiscoveryCompanySummary]]:
    companies = await graph_service.list_companies_by_capability(
        db=db, capability_id=capability_id, limit=limit
    )
    if not companies:
        return success_response([])
    try:
        scores = await verification_score_service.calculate_batch(db, companies)
    except Exception as exc:  # noqa: BLE001
        logger.warning("discovery_capability_batch_score_failed", error=type(exc).__name__)
        scores = {}
    company_prov_counts, _ = await _batch_provenance_counts(db, {c.id for c in companies}, set())
    summaries = [
        await _company_summary(
            c,
            db,
            precomputed_score=scores.get(c.id),
            precomputed_provenance_counts=company_prov_counts.get(c.id, (0, 0)),
            score_lookup_performed=True,
        )
        for c in companies
    ]
    return success_response(summaries)


@router.post(
    "/leads/{candidate_id}/request-review",
    response_model=ApiSuccess[dict],
    status_code=status.HTTP_200_OK,
)
async def request_external_lead_review(
    candidate_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
    redis_client: RedisClient,
    payload: dict | None = None,
) -> ApiSuccess[dict]:
    """
    Request review of an external search lead by the verification team.

    Security & data-integrity guarantees (CRIT-01, HIGH-01, LOW-06):
    - Authenticated users only (`CurrentUser`), rate-limited to 10 requests/user/hour
      via Redis-namespaced keys (`check_rate_limit` applies `REDIS_KEY_PREFIX`).
    - Resolves either `EntityResolutionCandidate.id` or `raw_observation_id`.
    - Strictly scoped to external search leads from approved providers
      ("Serper Web Search", "Tavily Web Search"); internal MCA/SEC/acquisition
      candidates are rejected with 404 (IDOR-safe, no existence leak).
    - Never overwrites already-decided or `AUTO_MATCH` states.
    - Appends `MatchSignalPublic`-compliant entries to `match_signals` so admin
      Entity Resolution list/detail/decide endpoints serialize cleanly.
    """
    try:
        await check_rate_limit(
            redis_client,
            f"discovery:review_request:{current_user.id}",
            max_attempts=10,
            window_seconds=3600,
        )
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": f"Rate limit exceeded. Try again in {exc.retry_after_seconds} seconds.",
            },
        ) from exc

    note_raw = payload.get("note") if isinstance(payload, dict) else None
    note = str(note_raw).strip() if note_raw is not None and str(note_raw).strip() else None
    if note is not None and len(note) > 2000:
        raise HTTPException(
            status_code=422,
            detail={"code": "NOTE_TOO_LONG", "message": "Note must be 2000 characters or less"},
        )

    candidate_result = await db.execute(
        select(EntityResolutionCandidate)
        .join(RawObservation, EntityResolutionCandidate.raw_observation_id == RawObservation.id)
        .join(SourceRegistry, RawObservation.source_id == SourceRegistry.id)
        .where(
            or_(
                EntityResolutionCandidate.id == candidate_id,
                EntityResolutionCandidate.raw_observation_id == candidate_id,
            ),
            SourceRegistry.name.in_(_APPROVED_EXTERNAL_LEAD_SOURCES),
        )
        .order_by(EntityResolutionCandidate.created_at.desc())
        .limit(1)
    )
    candidate = candidate_result.scalars().first()

    if candidate is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "CANDIDATE_NOT_FOUND",
                "message": "No external lead candidate found for this identifier",
            },
        )

    if candidate.decision is not None:
        return success_response(
            {"status": "decided", "message": "This lead has already been reviewed"}
        )

    if candidate.resolution_state == ResolutionState.REVIEW_REQUESTED:
        return success_response(
            {"status": "review_requested", "message": "Review already requested"}
        )

    previous_state = candidate.resolution_state.value
    requested_at = datetime.now(UTC).isoformat()
    signals = list(candidate.match_signals or [])

    if candidate.resolution_state == ResolutionState.AUTO_MATCH:
        # Preserve AUTO_MATCH state (never downgrade to REVIEW_REQUESTED); record audit once.
        already_noted = any(
            isinstance(s, dict) and s.get("signal") == "review_requested" for s in signals
        )
        if not already_noted:
            detail_msg = (
                f"Review requested by user {current_user.id} at {requested_at} "
                f"(preserved_state={previous_state})"
            )
            if note:
                detail_msg = f"{detail_msg}; note={note}"
            signals.append(
                {
                    "signal": "review_requested",
                    "matched": True,
                    "strength": "weak",
                    "detail": detail_msg,
                    "requested_by": str(current_user.id),
                    "requested_at": requested_at,
                    "previous_state": previous_state,
                }
            )
            if note:
                signals.append(
                    {
                        "signal": "review_note",
                        "matched": True,
                        "strength": "weak",
                        "detail": note,
                        "added_by": str(current_user.id),
                        "added_at": requested_at,
                    }
                )
            candidate.match_signals = signals
            flag_modified(candidate, "match_signals")
            await db.commit()
        return success_response(
            {
                "status": "auto_match",
                "message": "This lead already has an automatic match queued for admin review",
            }
        )

    candidate.resolution_state = ResolutionState.REVIEW_REQUESTED

    audit_detail = (
        f"Review requested by user {current_user.id} at {requested_at} "
        f"(previous_state={previous_state})"
    )
    if note:
        audit_detail = f"{audit_detail}; note={note}"

    audit_entry: dict[str, object] = {
        "signal": "review_requested",
        "matched": True,
        "strength": "weak",
        "detail": audit_detail,
        "requested_by": str(current_user.id),
        "requested_at": requested_at,
        "previous_state": previous_state,
    }
    if note:
        audit_entry["note"] = note
        signals.append(
            {
                "signal": "review_note",
                "matched": True,
                "strength": "weak",
                "detail": note,
                "added_by": str(current_user.id),
                "added_at": requested_at,
            }
        )
    signals.append(audit_entry)
    candidate.match_signals = signals
    flag_modified(candidate, "match_signals")

    await db.commit()

    return success_response(
        {"status": "review_requested", "message": "Review requested successfully"}
    )
