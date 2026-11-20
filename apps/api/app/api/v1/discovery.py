"""Public, unified deterministic Discovery endpoint."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.core.dependencies import CurrentUser
from app.core.responses import ApiSuccess, success_response
from app.db.session import DbSession
from app.models.company import Company
from app.models.product import Product
from app.models.requirement import Requirement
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
    SavedSearchFilters,
    SavedSearchListResponse,
)
from app.schemas.graph import CapabilityPublic
from app.services import discovery_service, graph_service, requirement_service, saved_search_service
from app.services.discovery_service import DiscoveryServiceResult
from app.services.saved_search_service import (
    DuplicateSavedSearchNameError,
    SavedSearchNotFoundError,
)

router = APIRouter(prefix="/discovery", tags=["discovery"])


def _company_summary(company: Company) -> DiscoveryCompanySummary:
    return DiscoveryCompanySummary(
        id=company.id,
        name=company.name,
        slug=company.slug,
        industry=company.industry,
        country=company.country,
        city=company.city,
        verification_status=company.verification_status,
    )


def _product_summary(product: Product, offering_count: int) -> DiscoveryProductSummary:
    return DiscoveryProductSummary(
        id=product.id,
        name=product.name,
        slug=product.slug,
        industry=product.industry,
        product_family=product.product_family,
        offering_count=offering_count,
    )


def _candidate_to_result(candidate) -> DiscoveryResult:
    """Convert a DiscoveryCandidate to a DiscoveryResult, preserving external provenance."""
    product = candidate.product
    offering = candidate.offering
    product_summary = (
        _product_summary(product, candidate.offering_count) if product is not None else None
    )
    offering_summary = (
        DiscoveryOfferingSummary(
            id=offering.id,
            role=offering.role,
            country=offering.country,
            verification_status=offering.verification_status,
            company=_company_summary(offering.company),
            product=_product_summary(offering.product, candidate.offering_count),
        )
        if offering is not None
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
        company=_company_summary(candidate.company) if candidate.company is not None else None,
        product=product_summary,
        offering=offering_summary,
        source_type=candidate.source_type,
        source_provider=candidate.source_provider,
        source_url=candidate.source_url,
        retrieved_at=candidate.retrieved_at,
        match_preview=getattr(candidate, "match_preview", None),
    )


def _external_candidate_to_lead(candidate) -> DiscoveryExternalLead:
    """Convert an external DiscoveryCandidate to a DiscoveryExternalLead."""
    return DiscoveryExternalLead(
        id=candidate.id,
        display_name=candidate.display_name,
        matched_fields=candidate.matched_fields,
        relevance_score=candidate.relevance_score,
        source_provider=candidate.source_provider or "serper",
        source_url=candidate.source_url or "",
        retrieved_at=candidate.retrieved_at or "",
    )


def parse_roles(request: Request) -> list[str] | None:
    """Parse roles from query parameters, supporting both repeated params and comma-separated values."""
    roles_param = request.query_params.getlist("roles")
    if not roles_param:
        return None

    role_list: list[str] = []
    for r in request.query_params.getlist("roles"):
        parts = [part.strip() for part in r.split(",") if part.strip()]
        for part in parts:
            if part:
                role_list.append(part)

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

    seen = set()
    return [r for r in role_list if not (r in seen or seen.add(r))]


def parse_roles_compat(request: Request, role: str | None = Query(None, description="Single role filter (legacy)")) -> list[str] | None:
    """Parse roles from query parameters, supporting both repeated params, comma-separated values, and legacy singular role.
    
    Singular 'role' parameter takes precedence (appears first) for backward compatibility.
    """
    role_list: list[str] = []
    
    # Parse legacy singular role parameter FIRST (precedence for backward compat)
    if role:
        role_list.append(role)
    
    # Parse repeated/comma-separated roles parameter
    for r in request.query_params.getlist("roles"):
        parts = [part.strip() for part in r.split(",") if part.strip()]
        for part in parts:
            if part:
                role_list.append(part)
    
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

    seen = set()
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
    )

    results = [_candidate_to_result(c) for c in result.candidates]
    external_leads = [_external_candidate_to_lead(c) for c in result.external_candidates] if include_external else []

    # Use service's applied_filters and add query
    applied_filters = {**result.applied_filters, "q": q}

    page_obj = DiscoveryPage(
        query=q,
        results=results,
        total=result.total_internal,
        page=page,
        page_size=page_size,
        total_pages=(result.total_internal + page_size - 1) // page_size,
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
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    include_external: bool = Query(False),
    current_user: CurrentUser = None,
    db: DbSession = None,
) -> ApiSuccess[DiscoveryPage]:
    """Discover suppliers from a persisted requirement (requirement-aware discovery)."""
    # Verify requirement exists and user owns it
    requirement = await requirement_service.get_requirement_for_user(db=db, requirement_id=requirement_id, user_id=current_user.id)
    if not requirement:
        raise HTTPException(status_code=404, detail={"code": "REQUIREMENT_NOT_FOUND", "message": "Requirement not found"})

    # Use the service's discover_from_requirement which builds query from requirement
    # Returns tuple: (candidates, total_internal, more_results_may_exist, external_candidates)
    # candidates includes both internal and external (merged), so we need to separate them
    candidates, total_internal, more_results_may_exist, external_candidates = await discovery_service.discover_from_requirement(
        db=db,
        requirement=requirement,
        page=page,
        page_size=page_size,
    )

    # Separate internal and external candidates
    internal_candidates = [c for c in candidates if c.source_type == "internal"]
    external_candidates_filtered = [c for c in candidates if c.source_type == "external"]

    results = [_candidate_to_result(c) for c in internal_candidates]
    external_leads = [_external_candidate_to_lead(c) for c in external_candidates] if include_external else []

    applied_filters = {"q": requirement.raw_query or ""}

    page_obj = DiscoveryPage(
        query=requirement.raw_query or "",
        results=results,
        total=total_internal,
        page=page,
        page_size=page_size,
        total_pages=max(1, (total_internal + page_size - 1) // page_size),
        applied_filters=applied_filters,
        external_leads=external_leads,
        more_results_may_exist=more_results_may_exist,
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
            count=1,
            metadata=s.get("metadata"),
        )
        for s in suggestions
    ]

    response = DiscoverySuggestionsResponse(query=q, suggestions=suggestion_objects, total=len(suggestion_objects))
    return success_response(response)


@router.post("/searches", response_model=ApiSuccess[SavedSearchDetail], status_code=status.HTTP_201_CREATED)
async def create_saved_search(
    payload: SavedSearchCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    try:
        saved_search = await saved_search_service.create_saved_search(
            user_id=current_user.id,
            name=payload.name,
            filters=payload.filters,
        )
        return success_response(saved_search)
    except DuplicateSavedSearchNameError as e:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_NAME", "message": str(e)})


@router.get("/searches", response_model=ApiSuccess[SavedSearchListResponse])
async def list_saved_searches(
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchListResponse]:
    searches = await saved_search_service.list_saved_searches(user_id=current_user.id)
    return success_response(SavedSearchListResponse(saved_searches=searches))


@router.get("/searches/{search_id}", response_model=ApiSuccess[SavedSearchDetail])
async def get_saved_search(
    search_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    try:
        saved_search = await saved_search_service.get_saved_search(search_id=search_id, user_id=current_user.id)
        return success_response(saved_search)
    except SavedSearchNotFoundError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})


@router.patch("/searches/{search_id}", response_model=ApiSuccess[SavedSearchDetail])
async def update_saved_search(
    search_id: uuid.UUID,
    payload: SavedSearchCreate,
    current_user: CurrentUser,
    db: DbSession,
) -> ApiSuccess[SavedSearchDetail]:
    try:
        saved_search = await saved_search_service.update_saved_search(
            search_id=search_id,
            user_id=current_user.id,
            name=payload.name,
            filters=payload.filters,
        )
        return success_response(saved_search)
    except SavedSearchNotFoundError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})
    except DuplicateSavedSearchNameError as e:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_NAME", "message": str(e)})


@router.delete("/searches/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_search(
    search_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> None:
    try:
        await saved_search_service.delete_saved_search(search_id=search_id, user_id=current_user.id)
    except SavedSearchNotFoundError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})


@router.post("/searches/{search_id}/run", response_model=ApiSuccess[DiscoveryPage])
async def run_saved_search(
    search_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    include_external: bool = Query(False),
    current_user: CurrentUser = None,
    db: DbSession = None,
) -> ApiSuccess[DiscoveryPage]:
    try:
        saved_search = await saved_search_service.get_saved_search(search_id=search_id, user_id=current_user.id)
    except SavedSearchNotFoundError as e:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(e)})

    filters = saved_search.filters
    result: DiscoveryServiceResult = await discovery_service.discover(
        db=db,
        query=filters.get("q", ""),
        page=page,
        page_size=page_size,
        roles=filters.get("roles"),
    )

    results = [_candidate_to_result(c) for c in result.candidates]
    external_leads = [_external_candidate_to_lead(c) for c in result.external_candidates] if include_external else []

    q = filters.get("q", "")
    # Use service's applied_filters and add query
    applied_filters = {**result.applied_filters, "q": q}

    page_obj = DiscoveryPage(
        query=q,
        results=results,
        total=result.total_internal,
        page=page,
        page_size=page_size,
        total_pages=(result.total_internal + page_size - 1) // page_size,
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
    q: str | None = Query(None),
    db: DbSession = None,
) -> ApiSuccess[list[CapabilityPublic]]:
    capabilities = await graph_service.list_capabilities_with_verified_companies(db=db, q=q)
    return success_response([CapabilityPublic.model_validate(c) for c in capabilities])


@router.get("/capabilities/{capability_id}/companies", response_model=ApiSuccess[list[DiscoveryCompanySummary]])
async def list_companies_by_capability(
    capability_id: uuid.UUID,
    limit: int = Query(20, ge=1, le=100),
    db: DbSession = None,
) -> ApiSuccess[list[DiscoveryCompanySummary]]:
    companies = await graph_service.list_companies_by_capability(capability_id=capability_id, limit=limit)
    return success_response([_company_summary(c) for c in companies])