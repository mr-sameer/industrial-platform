"""
Razemind V2.3-A2.1 — Mandatory Real PostgreSQL & Redis Integration Tests.

Runs against the isolated local PostgreSQL test database (`industrial_platform_test`)
and Redis DB 15 (`redis://localhost:6379/15`) via the real `client` fixture and
real SQLAlchemy `AsyncSessionLocal` sessions — NO mocked database sessions.
External HTTP search providers are mocked only at the adapter protocol boundary.

Covers all 12 mandatory remediation verification scenarios:
 1. External lead request-review -> admin ER queue -> detail -> decision (CRIT-01, MED-02)
 2. Rejecting request-review on internal MCA/SEC observations & preserving AUTO_MATCH/decided (HIGH-01)
 3. Lookup by both EntityResolutionCandidate.id and raw_observation_id (HIGH-01)
 4. Repeated external lead persistence across differing retrieved_at + missing-candidate recovery + MED-07 + LOW-04
 5. Concurrent provider SourceRegistry creation across independent DB sessions (HIGH-03)
 6. External lead CREATE_NEW promotion with >120-char snippet & word-boundary country check (HIGH-04, MED-03)
 7. verification_score_service.calculate_batch() across VERIFIED/PENDING/REJECTED/expired/soft-deleted docs
 8. Saved-search create, list, get, update, execute, delete, and cross-user isolation (Scope F, LOW-06)
 9. Capability lookup (filtering inactive companies) and company listing against real SQL (Scope F, LOW-05)
10. Admin document approval immediately synchronizing Company.verification_status into verified discovery (MED-06)
11. Multi-country conversational discovery issuing at most ONE external provider call + verified PRODUCT preservation (HIGH-05, MED-05)
12. Redis rate-limit and cache namespace isolation against real Redis DB 15 (A1.1, LOW-06)
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import func, select

from app.api.v1.discovery import _serialize_external_leads_batch
from app.core.config import get_settings
from app.db.redis_client import get_redis_client
from app.db.session import AsyncSessionLocal
from app.models.capability import Capability
from app.models.company import Company, CompanyStatus, VerificationStatus
from app.models.entity_resolution_candidate import (
    EntityResolutionCandidate,
    ResolutionDecision,
    ResolutionState,
)
from app.models.graph_relationship import GraphEntityType, GraphRelationship, RelationshipType
from app.models.offering import Offering, OfferingRole, OfferingStatus
from app.models.product import Product, ProductStatus
from app.models.product_category import ProductCategory
from app.models.provenance_record import EntityType, ProvenanceRecord, ProvenanceStatus
from app.models.raw_observation import FetchMethod, RawObservation, SourceType
from app.models.source_registry import (
    CollectionMethod,
    CollectionPolicyStatus,
    SourceClass,
    SourceRegistry,
)
from app.models.verification_document import (
    DocumentFileType,
    DocumentStatus,
    DocumentType,
    VerificationDocument,
)
from app.schemas.discovery import DiscoveryMatchedField, DiscoveryResultType
from app.services import discovery_service, verification_score_service
from app.services.discovery_service import (
    DiscoveryCandidate,
    _build_external_cache_key,
    _cache_external_results,
    _ensure_provider_source,
    _get_cached_external_results,
    _persist_external_lead,
    _persist_external_leads,
)
from app.services.external_search import (
    SearchResponse,
    SearchResult,
    register_provider,
    reset_global_registry,
)
from app.services.intelligence_router import IntentPlan, execute_intelligence_plan
from tests.test_acquisition import _register_admin
from tests.test_companies import _auth_headers, _company_payload, _register_verified
from tests.test_company_verification import _create_verified_owner_company, _make_test_pdf_bytes


async def _create_allowed_provider_source(provider: str = "tavily") -> SourceRegistry:
    async with AsyncSessionLocal() as db:
        source = await _ensure_provider_source(db, provider)
        source.collection_policy_status = CollectionPolicyStatus.ALLOWED
        await db.commit()
        await db.refresh(source)
        return source


def _make_external_candidate(
    *,
    title: str = "HydroFlow Industrial Pumps Pvt Ltd",
    url: str = "https://hydroflow-pumps.example/industrial",
    snippet: str = "API 610 chemical process centrifugal pump manufacturer in Pune",
    provider: str = "tavily",
    domain: str = "hydroflow-pumps.example",
    retrieved_at: str | None = None,
) -> DiscoveryCandidate:
    return DiscoveryCandidate(
        result_type=DiscoveryResultType.COMPANY,
        id=uuid.uuid5(uuid.NAMESPACE_URL, url),
        display_name=title,
        matched_fields=[DiscoveryMatchedField.NAME],
        source_type="external",
        source_provider=provider,
        source_url=url,
        retrieved_at=retrieved_at or datetime.now(UTC).isoformat(),
        relevance_score=1,
        snippet=snippet,
        domain=domain,
    )


# ---------------------------------------------------------------------------
# 1. External lead request-review -> admin ER queue -> detail -> decision
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_1_request_review_to_admin_er_queue_detail_and_decision(client):
    """CRIT-01 + MED-02: request-review writes MatchSignalPublic-compliant entries so admin ER endpoints return 200."""
    viewer = await _register_verified(client, "c4-viewer@example.com")
    admin = await _register_admin(client, "c4-admin@example.com")
    await _create_allowed_provider_source("tavily")

    cand = _make_external_candidate(
        title="Titan Valves Engineering Ltd",
        url="https://titanvalves.example/ball-valves",
        snippet="API 6D industrial ball and gate valve manufacturer in Pune India",
        domain="titanvalves.example",
    )

    async with AsyncSessionLocal() as db:
        obs_cnt, er_cnt, persisted = await _persist_external_leads(
            db, [cand], "ball valve manufacturer India"
        )
        assert obs_cnt == 1 and er_cnt == 1
        persisted_cand = persisted[0]
        assert persisted_cand.raw_observation_id is not None
        assert persisted_cand.entity_resolution_candidate_id is not None
        er_id = persisted_cand.entity_resolution_candidate_id

    # Viewer requests review with note
    req_res = await client.post(
        f"/api/v1/discovery/leads/{er_id}/request-review",
        json={"note": "Strong ball valve candidate for Q4 RFQ"},
        headers=_auth_headers(viewer),
    )
    assert req_res.status_code == 200, req_res.text
    assert req_res.json()["data"]["status"] == "review_requested"

    # Admin lists review_requested queue -> MUST return 200 (no ValidationError 500!)
    list_res = await client.get(
        "/api/v1/entity-resolution/candidates?resolution_state=review_requested",
        headers=_auth_headers(admin),
    )
    assert list_res.status_code == 200, list_res.text
    items = list_res.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["id"] == str(er_id)
    signal_names = {s["signal"] for s in items[0]["match_signals"]}
    assert "review_requested" in signal_names
    assert "review_note" in signal_names

    # Admin fetches candidate detail -> 200
    detail_res = await client.get(
        f"/api/v1/entity-resolution/candidates/{er_id}",
        headers=_auth_headers(admin),
    )
    assert detail_res.status_code == 200, detail_res.text
    assert detail_res.json()["data"]["resolution_state"] == "review_requested"

    # MED-02: unmatched REVIEW_REQUESTED lead serializes as 'review_requested', NOT 'possible_match'
    async with AsyncSessionLocal() as db:
        leads = await _serialize_external_leads_batch([persisted_cand], db)
        assert len(leads) == 1
        assert leads[0].reconciliation_status == "review_requested"
        assert leads[0].matched_canonical_slug is None

    # Admin decides REJECT_MATCH -> 200 and lead becomes 'new_external'
    decide_res = await client.post(
        f"/api/v1/entity-resolution/candidates/{er_id}/decide",
        json={"decision": "reject_match", "note": "Not an industrial manufacturer"},
        headers=_auth_headers(admin),
    )
    assert decide_res.status_code == 200, decide_res.text
    assert decide_res.json()["data"]["decision"] == "reject_match"

    async with AsyncSessionLocal() as db:
        leads_after = await _serialize_external_leads_batch([persisted_cand], db)
        assert leads_after[0].reconciliation_status == "new_external"


# ---------------------------------------------------------------------------
# 2. Rejecting internal MCA/SEC candidates + preserving AUTO_MATCH & decided
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_2_rejects_internal_mca_sec_candidates_and_preserves_auto_match(client):
    """HIGH-01: Non-external (MCA/SEC) observations are rejected with 404; AUTO_MATCH & decided are never overwritten."""
    viewer = await _register_verified(client, "c4-authz-viewer@example.com")
    admin = await _register_admin(client, "c4-authz-admin@example.com")

    async with AsyncSessionLocal() as db:
        # Seed internal MCA source + observation + AUTO_MATCH ER candidate
        mca_source = SourceRegistry(
            name="MCA Company Master Data (data.gov.in)",
            source_class=SourceClass.PUBLIC_GOVERNMENT,
            collection_method=CollectionMethod.API,
            collection_policy_status=CollectionPolicyStatus.ALLOWED,
            reliability_weight=0.9,
            is_active=True,
        )
        sec_source = SourceRegistry(
            name="SEC EDGAR",
            source_class=SourceClass.PUBLIC_GOVERNMENT,
            collection_method=CollectionMethod.API,
            collection_policy_status=CollectionPolicyStatus.ALLOWED,
            reliability_weight=0.9,
            is_active=True,
        )
        db.add_all([mca_source, sec_source])
        await db.commit()
        await db.refresh(mca_source)
        await db.refresh(sec_source)

        mca_obs = RawObservation(
            source_id=mca_source.id,
            external_reference="U12345MH2020PTC123456",
            raw_content={"cin": "U12345MH2020PTC123456", "company_name": "Internal MCA Co"},
            content_hash="mca-hash-1",
            collection_method_used=CollectionMethod.API,
            collected_at=datetime.now(UTC),
        )
        sec_obs = RawObservation(
            source_id=sec_source.id,
            external_reference="0000123456",
            raw_content={"cik": "0000123456", "name": "Internal SEC Corp"},
            content_hash="sec-hash-1",
            collection_method_used=CollectionMethod.API,
            collected_at=datetime.now(UTC),
        )
        db.add_all([mca_obs, sec_obs])
        await db.commit()
        await db.refresh(mca_obs)
        await db.refresh(sec_obs)

        mca_er = EntityResolutionCandidate(
            raw_observation_id=mca_obs.id,
            resolution_state=ResolutionState.AUTO_MATCH,
            match_signals=[
                {"signal": "cin", "matched": True, "strength": "strong", "detail": "Exact CIN match"}
            ],
            explanation="MCA exact CIN match",
        )
        sec_er = EntityResolutionCandidate(
            raw_observation_id=sec_obs.id,
            resolution_state=ResolutionState.REVIEW_REQUIRED,
            match_signals=[],
            explanation="SEC fuzzy match",
        )
        db.add_all([mca_er, sec_er])
        await db.commit()
        await db.refresh(mca_er)
        await db.refresh(sec_er)

        # Also seed an external Tavily candidate in AUTO_MATCH state
        tavily_source = await _ensure_provider_source(db, "tavily")
        tavily_source.collection_policy_status = CollectionPolicyStatus.ALLOWED
        await db.commit()
        ext_obs = RawObservation(
            source_id=tavily_source.id,
            external_reference="https://automatch-ext.example",
            raw_content={"title": "AutoMatch Ext Co", "url": "https://automatch-ext.example", "source_type": "external_lead"},
            content_hash="ext-auto-hash-1",
            collection_method_used=CollectionMethod.API,
            source_type=SourceType.API,
            fetch_method=FetchMethod.API_CALL,
            collected_at=datetime.now(UTC),
        )
        db.add(ext_obs)
        await db.commit()
        await db.refresh(ext_obs)

        ext_auto_er = EntityResolutionCandidate(
            raw_observation_id=ext_obs.id,
            resolution_state=ResolutionState.AUTO_MATCH,
            match_signals=[
                {"signal": "website_domain", "matched": True, "strength": "strong", "detail": "Domain match"}
            ],
            explanation="Exact domain match",
        )
        db.add(ext_auto_er)
        await db.commit()
        await db.refresh(ext_auto_er)

    # Attempt to mutate internal MCA candidate by candidate.id and by raw_observation_id -> 404
    for target_id in (mca_er.id, mca_obs.id, sec_er.id, sec_obs.id):
        res = await client.post(
            f"/api/v1/discovery/leads/{target_id}/request-review",
            json={"note": "Attempted internal mutation"},
            headers=_auth_headers(viewer),
        )
        assert res.status_code == 404, f"Expected 404 for internal id {target_id}, got {res.status_code}"

    # Verify MCA candidate was completely untouched in DB
    async with AsyncSessionLocal() as db:
        reloaded_mca = await db.get(EntityResolutionCandidate, mca_er.id)
        assert reloaded_mca.resolution_state == ResolutionState.AUTO_MATCH
        assert len(reloaded_mca.match_signals) == 1

    # Requesting review on an external AUTO_MATCH candidate preserves AUTO_MATCH state
    auto_res = await client.post(
        f"/api/v1/discovery/leads/{ext_auto_er.id}/request-review",
        json={"note": "Please prioritize this match"},
        headers=_auth_headers(viewer),
    )
    assert auto_res.status_code == 200, auto_res.text
    assert auto_res.json()["data"]["status"] == "auto_match"

    # Admin ER detail still returns 200 and state remains AUTO_MATCH
    detail_auto = await client.get(
        f"/api/v1/entity-resolution/candidates/{ext_auto_er.id}",
        headers=_auth_headers(admin),
    )
    assert detail_auto.status_code == 200, detail_auto.text
    assert detail_auto.json()["data"]["resolution_state"] == "auto_match"
    assert any(s["signal"] == "review_requested" for s in detail_auto.json()["data"]["match_signals"])

    # Decide candidate, then ensure request-review returns 'decided' without modifying state
    decide_res = await client.post(
        f"/api/v1/entity-resolution/candidates/{ext_auto_er.id}/decide",
        json={"decision": "reject_match"},
        headers=_auth_headers(admin),
    )
    assert decide_res.status_code == 200
    after_decide = await client.post(
        f"/api/v1/discovery/leads/{ext_auto_er.id}/request-review",
        headers=_auth_headers(viewer),
    )
    assert after_decide.status_code == 200
    assert after_decide.json()["data"]["status"] == "decided"


# ---------------------------------------------------------------------------
# 3. Lookup by both EntityResolutionCandidate.id and raw_observation_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_3_request_review_supports_candidate_id_and_raw_observation_id(client):
    """HIGH-01: Endpoint resolves both EntityResolutionCandidate.id and raw_observation_id."""
    viewer = await _register_verified(client, "c4-dual-lookup@example.com")
    admin = await _register_admin(client, "c4-dual-admin@example.com")
    await _create_allowed_provider_source("serper")

    c1 = _make_external_candidate(
        title="Dual Lookup Co One",
        url="https://duallookup1.example",
        provider="serper",
        domain="duallookup1.example",
    )
    c2 = _make_external_candidate(
        title="Dual Lookup Co Two",
        url="https://duallookup2.example",
        provider="serper",
        domain="duallookup2.example",
    )

    async with AsyncSessionLocal() as db:
        _, _, persisted = await _persist_external_leads(db, [c1, c2], "pump supplier")
        er1_id = persisted[0].entity_resolution_candidate_id
        obs2_id = persisted[1].raw_observation_id
        er2_id = persisted[1].entity_resolution_candidate_id
        assert er1_id is not None and obs2_id is not None and er2_id is not None

    # Lead 1 by EntityResolutionCandidate.id
    r1 = await client.post(
        f"/api/v1/discovery/leads/{er1_id}/request-review",
        headers=_auth_headers(viewer),
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["data"]["status"] == "review_requested"

    # Lead 2 by RawObservation.id
    r2 = await client.post(
        f"/api/v1/discovery/leads/{obs2_id}/request-review",
        headers=_auth_headers(viewer),
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["status"] == "review_requested"

    # Both visible and valid via admin ER queue
    q_res = await client.get(
        "/api/v1/entity-resolution/candidates?resolution_state=review_requested",
        headers=_auth_headers(admin),
    )
    assert q_res.status_code == 200, q_res.text
    returned_ids = {item["id"] for item in q_res.json()["data"]["items"]}
    assert {str(er1_id), str(er2_id)}.issubset(returned_ids)


# ---------------------------------------------------------------------------
# 4. Stable idempotency across differing retrieved_at + missing-candidate recovery + MED-07 + LOW-04
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_4_external_lead_idempotency_recovery_metadata_and_unknown_provider_isolation():
    """HIGH-02 + MED-07 + LOW-04: Stable content hash across timestamps, ER recovery, API metadata, batch isolation."""
    source = await _create_allowed_provider_source("tavily")

    cand_t1 = _make_external_candidate(
        title="Precision Hydraulics GmbH",
        url="https://precision-hydraulics.de/pumps",
        snippet="High-pressure axial piston pumps for industrial plants",
        provider="tavily",
        domain="precision-hydraulics.de",
        retrieved_at="2026-12-07T01:00:00+00:00",
    )
    cand_t2 = _make_external_candidate(
        title="Precision Hydraulics GmbH",
        url="https://precision-hydraulics.de/pumps",
        snippet="High-pressure axial piston pumps for industrial plants",
        provider="tavily",
        domain="precision-hydraulics.de",
        retrieved_at="2026-12-07T04:45:12.987654+00:00",
    )

    async with AsyncSessionLocal() as db:
        obs1, er1, upd1 = await _persist_external_lead(db, source, cand_t1, "piston pump Germany")
        assert obs1 is not None and er1 is not None
        # LOW-04: accurate API provenance metadata
        assert obs1.source_type == SourceType.API
        assert obs1.fetch_method == FetchMethod.API_CALL

        # Second call with DIFFERENT retrieved_at and DIFFERENT query -> exact same rows!
        obs2, er2, upd2 = await _persist_external_lead(db, source, cand_t2, "hydraulic pumps")
        assert obs2 is not None and er2 is not None
        assert obs2.id == obs1.id
        assert er2.id == er1.id
        assert upd2.raw_observation_id == obs1.id
        assert upd2.entity_resolution_candidate_id == er1.id

        obs_count = await db.scalar(select(func.count()).select_from(RawObservation))
        er_count = await db.scalar(select(func.count()).select_from(EntityResolutionCandidate))
        assert obs_count == 1
        assert er_count == 1

        # Simulate observation persisted without an ER candidate -> verify safe recovery!
        await db.delete(er1)
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(EntityResolutionCandidate)) == 0

        obs3, er3, upd3 = await _persist_external_lead(db, source, cand_t2, "hydraulic pumps retry")
        assert obs3 is not None and obs3.id == obs1.id
        assert er3 is not None
        assert upd3.entity_resolution_candidate_id == er3.id
        assert await db.scalar(select(func.count()).select_from(RawObservation)) == 1
        assert await db.scalar(select(func.count()).select_from(EntityResolutionCandidate)) == 1

        # MED-07: unknown provider lead in batch must NOT abort persistence of valid lead
        bad_provider_lead = _make_external_candidate(
            title="Mystery Feed Co",
            url="https://mystery.example",
            provider="unknown_vendor_xyz",
            domain="mystery.example",
        )
        good_lead = _make_external_candidate(
            title="Valid Followup Co",
            url="https://validfollowup.example",
            provider="tavily",
            domain="validfollowup.example",
        )
        o_cnt, e_cnt, batch_out = await _persist_external_leads(
            db, [bad_provider_lead, good_lead], "valves"
        )
        assert o_cnt == 1 and e_cnt == 1
        assert batch_out[0].raw_observation_id is None
        assert batch_out[1].raw_observation_id is not None
        assert batch_out[1].entity_resolution_candidate_id is not None


# ---------------------------------------------------------------------------
# 5. Concurrent provider SourceRegistry creation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_5_concurrent_provider_source_creation_and_duplicate_tolerance():
    """HIGH-03: Concurrent independent sessions create exactly 1 SourceRegistry row; pre-existing duplicates never crash."""

    async def _worker() -> uuid.UUID:
        async with AsyncSessionLocal() as session:
            src = await _ensure_provider_source(session, "tavily")
            return src.id

    ids = await asyncio.gather(*(_worker() for _ in range(6)))
    assert len(set(ids)) == 1, f"Expected all concurrent callers to get 1 source ID, got {ids}"

    async with AsyncSessionLocal() as db:
        cnt = await db.scalar(
            select(func.count())
            .select_from(SourceRegistry)
            .where(SourceRegistry.name == "Tavily Web Search")
        )
        assert cnt == 1

        # Simulate pre-existing duplicate Serper rows and ensure lookup never throws MultipleResultsFound
        dup1 = SourceRegistry(
            name="Serper Web Search",
            source_class=SourceClass.THIRD_PARTY_STRUCTURED,
            collection_method=CollectionMethod.API,
            reliability_weight=0.4,
            is_active=True,
        )
        dup2 = SourceRegistry(
            name="Serper Web Search",
            source_class=SourceClass.THIRD_PARTY_STRUCTURED,
            collection_method=CollectionMethod.API,
            reliability_weight=0.4,
            is_active=True,
        )
        db.add_all([dup1, dup2])
        await db.commit()

        chosen = await _ensure_provider_source(db, "serper")
        assert chosen.name == "Serper Web Search"


# ---------------------------------------------------------------------------
# 6. External lead CREATE_NEW promotion with long (>120 char) snippet + MED-03
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_6_external_lead_create_new_promotion_with_long_snippet(client):
    """HIGH-04 + MED-03 + MED-02: Long (>120 char) snippet promotes cleanly via CREATE_NEW and preserves snippet provenance."""
    viewer = await _register_verified(client, "c4-promote-viewer@example.com")
    admin = await _register_admin(client, "c4-promote-admin@example.com")
    await _create_allowed_provider_source("tavily")

    long_snippet = (
        "Global leader in precision API 610 centrifugal pumps, cryogenic valves, "
        "custom CNC machined alloys, and ASME Section VIII pressure vessels serving "
        "petrochemical, pharmaceutical, and power generation plants worldwide since 1984 "
        "with ISO 9001:2015 certification."
    )
    assert len(long_snippet) > 200

    cand = _make_external_candidate(
        title="Apex Calibration Systems Pvt Ltd",
        url="https://apex-calibration.example",
        snippet=long_snippet,
        provider="tavily",
        domain="apex-calibration.example",
    )

    async with AsyncSessionLocal() as db:
        # Query contains 'fluke' (contains 'uk') and 'usable' (contains 'usa') — MED-03 word-boundary test
        _, _, persisted = await _persist_external_leads(
            db, [cand], "fluke calibration usable instruments"
        )
        er_id = persisted[0].entity_resolution_candidate_id
        assert er_id is not None

    # Viewer requests review
    req_res = await client.post(
        f"/api/v1/discovery/leads/{er_id}/request-review",
        json={"note": "Promote to catalog"},
        headers=_auth_headers(viewer),
    )
    assert req_res.status_code == 200, req_res.text

    # Admin promotes via CREATE_NEW -> MUST return 200 (no 500 CompanyCreate industry max_length ValidationError!)
    decide_res = await client.post(
        f"/api/v1/entity-resolution/candidates/{er_id}/decide",
        json={"decision": "create_new", "note": "Verified external lead"},
        headers=_auth_headers(admin),
    )
    assert decide_res.status_code == 200, decide_res.text
    decided_data = decide_res.json()["data"]
    assert decided_data["decision"] == "create_new"
    promoted_company_id = uuid.UUID(decided_data["candidate_company_id"])

    async with AsyncSessionLocal() as db:
        company = await db.get(Company, promoted_company_id)
        assert company is not None
        # HIGH-04: snippet was NOT stuffed into Company.industry
        assert company.industry is None
        # MED-03: 'fluke'/'usable' did NOT false-match UK/USA
        assert company.country is None
        assert company.website == "apex-calibration.example"

        # Full snippet IS preserved in ProvenanceRecord
        prov_res = await db.execute(
            select(ProvenanceRecord).where(
                ProvenanceRecord.company_id == promoted_company_id,
                ProvenanceRecord.field_name == "snippet",
            )
        )
        snippet_prov = prov_res.scalar_one_or_none()
        assert snippet_prov is not None
        assert snippet_prov.value_observed == long_snippet

        # MED-02: lead now serializes as linked_canonical with real matched_canonical_slug
        leads = await _serialize_external_leads_batch([persisted[0]], db)
        assert leads[0].reconciliation_status == "linked_canonical"
        assert leads[0].matched_canonical_slug == company.slug


# ---------------------------------------------------------------------------
# 7. calculate_batch() across VERIFIED, PENDING, REJECTED, expired, soft-deleted docs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_7_calculate_batch_document_status_matrix(client):
    """Scope D: calculate_batch matches calculate() across VERIFIED/PENDING/REJECTED/expired/soft-deleted docs."""
    companies_data = []
    for idx, label in enumerate(("verified", "pending", "rejected", "expired", "deleted")):
        _, comp_dict = await _create_verified_owner_company(
            client, f"batch-{label}@example.com", f"Batch {label.title()} Co {idx}"
        )
        companies_data.append((label, uuid.UUID(comp_dict["id"])))

    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    next_year = datetime.now(UTC).date() + timedelta(days=365)

    async with AsyncSessionLocal() as db:
        by_label: dict[str, Company] = {}
        for label, cid in companies_data:
            comp = await db.get(Company, cid)
            assert comp is not None
            by_label[label] = comp

        db.add_all(
            [
                # Verified, non-expired -> COUNTS
                VerificationDocument(
                    company_id=by_label["verified"].id,
                    document_type=DocumentType.BUSINESS_REGISTRATION,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/v1.pdf",
                    status=DocumentStatus.VERIFIED,
                    expiry_date=next_year,
                    is_deleted=False,
                ),
                VerificationDocument(
                    company_id=by_label["verified"].id,
                    document_type=DocumentType.ISO,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/v2.pdf",
                    status=DocumentStatus.VERIFIED,
                    expiry_date=None,
                    is_deleted=False,
                ),
                # PENDING -> MUST NOT COUNT
                VerificationDocument(
                    company_id=by_label["pending"].id,
                    document_type=DocumentType.BUSINESS_REGISTRATION,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/p1.pdf",
                    status=DocumentStatus.PENDING,
                    is_deleted=False,
                ),
                # REJECTED -> MUST NOT COUNT
                VerificationDocument(
                    company_id=by_label["rejected"].id,
                    document_type=DocumentType.BUSINESS_REGISTRATION,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/r1.pdf",
                    status=DocumentStatus.REJECTED,
                    is_deleted=False,
                ),
                # VERIFIED but expired yesterday -> MUST NOT COUNT
                VerificationDocument(
                    company_id=by_label["expired"].id,
                    document_type=DocumentType.BUSINESS_REGISTRATION,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/e1.pdf",
                    status=DocumentStatus.VERIFIED,
                    expiry_date=yesterday,
                    is_deleted=False,
                ),
                # VERIFIED but soft-deleted -> MUST NOT COUNT
                VerificationDocument(
                    company_id=by_label["deleted"].id,
                    document_type=DocumentType.BUSINESS_REGISTRATION,
                    file_type=DocumentFileType.PDF,
                    file_url="documents/d1.pdf",
                    status=DocumentStatus.VERIFIED,
                    expiry_date=next_year,
                    is_deleted=True,
                ),
            ]
        )
        await db.commit()

        comp_list = list(by_label.values())
        batch_scores = await verification_score_service.calculate_batch(db, comp_list)

        for label, comp in by_label.items():
            single = await verification_score_service.calculate(db, comp)
            batched = batch_scores[comp.id]
            assert batched == single, f"Mismatch for {label}: {batched} != {single}"

        assert "business_registration_document_uploaded" in batch_scores[by_label["verified"].id].satisfied_requirement_keys
        assert "quality_certificate_uploaded" in batch_scores[by_label["verified"].id].satisfied_requirement_keys

        for non_counting in ("pending", "rejected", "expired", "deleted"):
            assert (
                "business_registration_document_uploaded"
                not in batch_scores[by_label[non_counting].id].satisfied_requirement_keys
            )


# ---------------------------------------------------------------------------
# 8. Saved-search CRUD, execute, pagination consistency, and ownership isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_8_saved_search_full_lifecycle_real_db(client):
    """Scope F + LOW-06: Saved-search create/list/get/patch/run/delete against real PostgreSQL."""
    owner = await _register_verified(client, "saved-owner@example.com")
    other = await _register_verified(client, "saved-other@example.com")

    # Seed searchable company
    c_res = await client.post(
        "/api/v1/companies",
        json={**_company_payload("Omega Centrifugal Pumps"), "country": "India"},
        headers=_auth_headers(owner),
    )
    assert c_res.status_code == 201

    # Create
    create_res = await client.post(
        "/api/v1/discovery/saved",
        json={
            "name": "India Pump Vendors",
            "query": "Omega Centrifugal",
            "filters": {"country": "India"},
        },
        headers=_auth_headers(owner),
    )
    assert create_res.status_code == 201, create_res.text
    saved = create_res.json()["data"]
    search_id = saved["id"]

    # Duplicate name -> 409
    dup_res = await client.post(
        "/api/v1/discovery/saved",
        json={"name": "India Pump Vendors", "query": "pumps"},
        headers=_auth_headers(owner),
    )
    assert dup_res.status_code == 409

    # List & Get
    list_res = await client.get("/api/v1/discovery/saved", headers=_auth_headers(owner))
    assert list_res.status_code == 200
    assert list_res.json()["data"]["total"] == 1
    assert list_res.json()["data"]["total_pages"] == 1

    get_res = await client.get(f"/api/v1/discovery/saved/{search_id}", headers=_auth_headers(owner))
    assert get_res.status_code == 200
    assert get_res.json()["data"]["query"] == "Omega Centrifugal"

    # Cross-user isolation -> 404 (and empty list has consistent total_pages == 1 per LOW-06)
    other_list = await client.get("/api/v1/discovery/saved", headers=_auth_headers(other))
    assert other_list.status_code == 200
    assert other_list.json()["data"]["total"] == 0
    assert other_list.json()["data"]["total_pages"] == 1
    other_get = await client.get(f"/api/v1/discovery/saved/{search_id}", headers=_auth_headers(other))
    assert other_get.status_code == 404

    # Update (PATCH)
    patch_res = await client.patch(
        f"/api/v1/discovery/saved/{search_id}",
        json={
            "name": "India Pump Vendors Updated",
            "query": "Omega Centrifugal",
            "filters": {"country": "India", "roles": ["manufacturer"]},
        },
        headers=_auth_headers(owner),
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["data"]["name"] == "India Pump Vendors Updated"

    # Execute (POST /run)
    run_res = await client.post(
        f"/api/v1/discovery/saved/{search_id}/run",
        headers=_auth_headers(owner),
    )
    assert run_res.status_code == 200, run_res.text
    run_data = run_res.json()["data"]
    assert run_data["query"] == "Omega Centrifugal"
    assert run_data["total"] >= 1
    assert run_data["total_pages"] >= 1

    # Delete -> 204, subsequent GET -> 404
    del_res = await client.delete(f"/api/v1/discovery/saved/{search_id}", headers=_auth_headers(owner))
    assert del_res.status_code == 204
    gone_res = await client.get(f"/api/v1/discovery/saved/{search_id}", headers=_auth_headers(owner))
    assert gone_res.status_code == 404


# ---------------------------------------------------------------------------
# 9. Capability lookup (filtering inactive companies) and company listing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_9_capability_lookup_and_company_listing_real_sql(client):
    """Scope F + LOW-05: Capabilities exclude inactive companies and unverified edges; company listing returns active verified."""
    _, active_co = await _create_verified_owner_company(
        client, "cap-active@example.com", "Precision CNC Works"
    )
    _, suspended_co = await _create_verified_owner_company(
        client, "cap-suspended@example.com", "Suspended Laser Works"
    )

    async with AsyncSessionLocal() as db:
        susp = await db.get(Company, uuid.UUID(suspended_co["id"]))
        assert susp is not None
        susp.status = CompanyStatus.SUSPENDED

        cap_cnc = Capability(name="5-Axis CNC Machining")
        cap_laser = Capability(name="Fiber Laser Cutting")
        db.add_all([cap_cnc, cap_laser])
        await db.flush()

        # Active company + VERIFIED edge -> included
        rel_active_verified = GraphRelationship(
            relationship_type=RelationshipType.HAS_CAPABILITY,
            subject_type=GraphEntityType.COMPANY,
            company_subject_id=uuid.UUID(active_co["id"]),
            object_type=GraphEntityType.CAPABILITY,
            capability_object_id=cap_cnc.id,
            status=ProvenanceStatus.VERIFIED,
        )
        # Suspended company + VERIFIED edge -> excluded by LOW-05
        rel_suspended_verified = GraphRelationship(
            relationship_type=RelationshipType.HAS_CAPABILITY,
            subject_type=GraphEntityType.COMPANY,
            company_subject_id=uuid.UUID(suspended_co["id"]),
            object_type=GraphEntityType.CAPABILITY,
            capability_object_id=cap_laser.id,
            status=ProvenanceStatus.VERIFIED,
        )
        # Active company + OBSERVED (unverified) edge -> excluded
        rel_unverified = GraphRelationship(
            relationship_type=RelationshipType.HAS_CAPABILITY,
            subject_type=GraphEntityType.COMPANY,
            company_subject_id=uuid.UUID(active_co["id"]),
            object_type=GraphEntityType.CAPABILITY,
            capability_object_id=cap_laser.id,
            status=ProvenanceStatus.OBSERVED,
        )
        db.add_all([rel_active_verified, rel_suspended_verified, rel_unverified])
        await db.commit()
        cnc_id = cap_cnc.id
        laser_id = cap_laser.id

    caps_res = await client.get("/api/v1/discovery/capabilities")
    assert caps_res.status_code == 200, caps_res.text
    cap_names = [c["name"] for c in caps_res.json()["data"]]
    assert "5-Axis CNC Machining" in cap_names
    assert "Fiber Laser Cutting" not in cap_names

    q_res = await client.get("/api/v1/discovery/capabilities?q=cnc")
    assert q_res.status_code == 200
    assert [c["name"] for c in q_res.json()["data"]] == ["5-Axis CNC Machining"]

    cos_res = await client.get(f"/api/v1/discovery/capabilities/{cnc_id}/companies")
    assert cos_res.status_code == 200, cos_res.text
    cos = cos_res.json()["data"]
    assert len(cos) == 1
    assert cos[0]["id"] == active_co["id"]
    assert cos[0]["verification_percentage"] == 20  # email_verified owner

    laser_cos = await client.get(f"/api/v1/discovery/capabilities/{laser_id}/companies")
    assert laser_cos.status_code == 200
    assert laser_cos.json()["data"] == []


# ---------------------------------------------------------------------------
# 10. Admin document approval immediately syncs Company.verification_status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_10_admin_document_approval_immediately_syncs_verified_discovery(client):
    """MED-06: Admin approving business_registration doc immediately makes company discoverable with verified_only=true."""
    owner, company = await _create_verified_owner_company(
        client, "med06-owner@example.com", "Zenith Turbines India"
    )
    admin = await _register_admin(client, "med06-admin@example.com")

    # Complete business info required for Business Verified threshold
    bi_res = await client.patch(
        f"/api/v1/companies/{company['id']}/business-info",
        json={
            "legal_entity_type": "private_limited",
            "gst_number": "27AAACZ1234A1Z5",
            "business_registration_date": "2018-04-01",
        },
        headers=_auth_headers(owner),
    )
    assert bi_res.status_code == 200, bi_res.text

    # Upload business registration document (starts PENDING)
    up_res = await client.post(
        f"/api/v1/companies/{company['id']}/documents",
        data={"document_type": "business_registration"},
        files={"file": ("reg.pdf", _make_test_pdf_bytes(), "application/pdf")},
        headers=_auth_headers(owner),
    )
    assert up_res.status_code == 201, up_res.text
    doc_id = up_res.json()["data"]["id"]

    # BEFORE admin approval: verified_only discovery must NOT return this company (Scope D)
    disc_before = await client.get("/api/v1/discovery?q=Zenith%20Turbines&verified_only=true")
    assert disc_before.status_code == 200
    assert disc_before.json()["data"]["total"] == 0
    assert disc_before.json()["data"]["total_pages"] == 1  # LOW-06 consistent empty total_pages

    # Admin approves document — WITHOUT calling GET /companies/{id}/verification
    rev_res = await client.post(
        f"/api/v1/companies/{company['id']}/documents/{doc_id}/review",
        json={"decision": "approve"},
        headers=_auth_headers(admin),
    )
    assert rev_res.status_code == 200, rev_res.text
    assert rev_res.json()["data"]["status"] == "verified"

    # IMMEDIATELY discoverable under verified_only=true (MED-06)
    disc_after = await client.get("/api/v1/discovery?q=Zenith%20Turbines&verified_only=true")
    assert disc_after.status_code == 200, disc_after.text
    results = disc_after.json()["data"]["results"]
    assert len(results) == 1
    assert results[0]["id"] == company["id"]
    assert results[0]["company"]["verification_status"] == "verified"
    assert results[0]["company"]["verification_level"] >= 2


# ---------------------------------------------------------------------------
# 11. Multi-country conversational discovery -> <=1 external provider call + verified PRODUCT
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_11_multicountry_conversational_discovery_single_external_call_and_verified_products(
    client, monkeypatch: pytest.MonkeyPatch
):
    """HIGH-05 + MED-05: Multi-country conversational discovery makes at most 1 external search call and preserves verified products."""
    reset_global_registry()
    await _create_allowed_provider_source("tavily")

    tavily_response = SearchResponse(
        query="cryogenic pumps",
        results=(
            SearchResult(
                title="CryoFlow Systems GmbH",
                url="https://cryoflow.de/pumps",
                snippet="Cryogenic LNG pump manufacturer in Germany",
                position=1,
                provider="tavily",
                domain="cryoflow.de",
            ),
        ),
        total_results=1,
        search_time_ms=35,
        provider="tavily",
    )
    mock_tavily = MagicMock()
    mock_tavily.provider_name = "tavily"
    mock_tavily.search = AsyncMock(return_value=tavily_response)
    mock_tavily.close = AsyncMock()
    register_provider(mock_tavily, enabled=True, priority=10)

    settings = get_settings()
    monkeypatch.setattr(settings, "enable_external_search", True)

    try:
        plan = IntentPlan(
            intent="discovery",
            search_query="cryogenic turbine pumps",
            country="India",
            countries=("India", "Germany", "Japan"),
            roles=("manufacturer",),
            verified_only=False,
            confidence=0.9,
        )
        async with AsyncSessionLocal() as db:
            exec_res = await execute_intelligence_plan(
                db,
                raw_text="Find cryogenic turbine pump manufacturers in India, Germany, and Japan",
                plan=plan,
            )

        # HIGH-05: Exactly ONE external search call despite 3 countries + 3 term expansions!
        assert mock_tavily.search.await_count == 1
        mock_tavily.close.assert_not_awaited()

        payload = exec_res.blocks[0]["payload"]
        assert payload["external_search_status"] == "success"
        assert len(payload["external_leads"]) == 1
        lead = payload["external_leads"][0]
        assert lead["domain"] == "cryoflow.de"
        assert lead["snippet"] == "Cryogenic LNG pump manufacturer in Germany"
        assert lead["raw_observation_id"] is not None
        assert lead["entity_resolution_candidate_id"] is not None
        assert lead["reconciliation_status"] == "new_external"

        # MED-05: verified_only=True preserves verified PRODUCT candidates alongside verified companies
        async with AsyncSessionLocal() as db:
            verified_co = Company(
                name="Verified Rotor Corp",
                legal_name="Verified Rotor Corp",
                slug="verified-rotor-corp",
                country="Germany",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            )
            cat = ProductCategory(name="Industrial Rotors", slug="industrial-rotors")
            db.add_all([verified_co, cat])
            await db.flush()
            prod = Product(
                name="Titanium CryoRotor XR-9",
                slug="titanium-cryorotor-xr-9",
                category_id=cat.id,
                status=ProductStatus.PUBLISHED,
            )
            db.add(prod)
            await db.flush()
            off = Offering(
                company_id=verified_co.id,
                product_id=prod.id,
                role=OfferingRole.MANUFACTURER,
                country="Germany",
                status=OfferingStatus.ACTIVE,
            )
            db.add(off)
            await db.commit()

            verified_plan = IntentPlan(
                intent="discovery",
                search_query="CryoRotor",
                country="Germany",
                countries=("Germany",),
                verified_only=True,
                confidence=0.9,
            )
            monkeypatch.setattr(settings, "enable_external_search", False)
            v_exec = await execute_intelligence_plan(
                db,
                raw_text="Find verified CryoRotor products in Germany",
                plan=verified_plan,
            )

        internal_types = {r["result_type"] for r in v_exec.blocks[0]["payload"]["internal_results"]}
        assert "product" in internal_types, f"Expected verified PRODUCT to be preserved, got {internal_types}"
    finally:
        reset_global_registry()


# ---------------------------------------------------------------------------
# 12. Real Redis DB 15 rate-limit and cache namespace isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_12_redis_rate_limit_and_cache_namespace_isolation_real_redis(
    client, monkeypatch: pytest.MonkeyPatch
):
    """A1.1 + LOW-06: Real Redis DB 15 enforces prefixed review rate limit and provider-scoped cache isolation."""
    viewer = await _register_verified(client, "rl-viewer@example.com")
    user_id = viewer["user"]["id"]
    await _create_allowed_provider_source("tavily")

    cand = _make_external_candidate(
        title="Redis Isolation Valves Co",
        url="https://redis-valves.example",
        provider="tavily",
        domain="redis-valves.example",
    )
    async with AsyncSessionLocal() as db:
        _, _, persisted = await _persist_external_leads(db, [cand], "valves")
        er_id = persisted[0].entity_resolution_candidate_id
        assert er_id is not None

    settings = get_settings()
    redis_client = get_redis_client()

    # Set A1 prefix -> 10 review requests allowed, 11th rate-limited
    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    for _ in range(10):
        resp = await client.post(
            f"/api/v1/discovery/leads/{er_id}/request-review",
            headers=_auth_headers(viewer),
        )
        assert resp.status_code == 200

    limited = await client.post(
        f"/api/v1/discovery/leads/{er_id}/request-review",
        headers=_auth_headers(viewer),
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"

    prefixed_rl_key = f"v23a1:discovery:review_request:{user_id}"
    unprefixed_rl_key = f"discovery:review_request:{user_id}"
    assert await redis_client.exists(prefixed_rl_key) == 1
    assert await redis_client.ttl(prefixed_rl_key) > 0
    assert await redis_client.exists(unprefixed_rl_key) == 0

    # Switching to unprefixed V2.2 namespace is completely isolated (succeeds 200)
    monkeypatch.setattr(settings, "redis_key_prefix", "")
    v22_resp = await client.post(
        f"/api/v1/discovery/leads/{er_id}/request-review",
        headers=_auth_headers(viewer),
    )
    assert v22_resp.status_code == 200

    # Provider-aware + prefix-aware discovery cache isolation on real Redis DB 15
    monkeypatch.setattr(settings, "redis_key_prefix", "")
    k_v22_tavily = _build_external_cache_key("ball valves", {"country": "IN"}, ["tavily"])
    await _cache_external_results(k_v22_tavily, [cand])

    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    k_a1_tavily = _build_external_cache_key("ball valves", {"country": "IN"}, ["tavily"])
    k_a1_serper = _build_external_cache_key("ball valves", {"country": "IN"}, ["serper"])

    assert k_a1_tavily == f"v23a1:{k_v22_tavily}"
    assert k_a1_tavily != k_a1_serper
    assert await _get_cached_external_results(k_a1_tavily) is None
    assert await _get_cached_external_results(k_a1_serper) is None

    serper_cand = _make_external_candidate(
        title="Serper Isolation Valves Co",
        url="https://serper-valves.example",
        provider="serper",
        domain="serper-valves.example",
    )
    await _cache_external_results(k_a1_serper, [serper_cand])
    raw_serper = await redis_client.get(k_a1_serper)
    assert raw_serper is not None and not raw_serper.startswith("v23a1:")
    assert json.loads(raw_serper)[0]["display_name"] == "Serper Isolation Valves Co"

    # V2.2 cached entry remains intact and readable
    v22_loaded = await _get_cached_external_results(k_v22_tavily)
    assert v22_loaded is not None
    assert v22_loaded[0].display_name == "Redis Isolation Valves Co"
