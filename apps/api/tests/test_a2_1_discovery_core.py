"""
V2.3-A2.1 Discovery Core Integration Tests (Stage 1 Mocked Verification):
- Shared HTTP client concurrency & no per-request .close()
- Redis namespace isolation (REDIS_KEY_PREFIX) + provider-scoped cache keys
- External lead persistence before cache, real snippet persistence, idempotency,
  collection policy enforcement, and structured logging of profile errors
- C1 verified_only + sort modes + anti-N+1 batch verification/provenance + A1 doc URL privacy
- C3 discover_from_requirement DiscoveryServiceResult contract + empty-capability false() guard
- C4 request-review endpoint auth, Redis-prefixed 10/hr rate limit, flag_modified + audit trail
- Scope F saved-search & capability routes DB-argument wiring
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.skip_parent_conftest

from app.collectors.field_profiles import UnknownSourceProfileError
from app.core.dependencies import get_current_user
from app.core.verification_rules import VerificationLevel
from app.db.redis_client import get_redis
from app.db.session import get_db
from app.main import app
from app.models.company import VerificationStatus
from app.models.entity_resolution_candidate import (
    EntityResolutionCandidate,
    ResolutionDecision,
    ResolutionState,
)
from app.models.source_registry import CollectionMethod, CollectionPolicyStatus
from app.models.user import Role
from app.schemas.discovery import DiscoveryMatchedField, DiscoveryResultType
from app.schemas.entity_resolution import EntityResolutionCandidatePublic
from app.services import discovery_service
from app.services.discovery_service import (
    CoverageAssessment,
    DiscoveryCandidate,
    DiscoveryServiceResult,
    ExternalSearchResult,
    ExternalSearchStatus,
    InternalCoverageStatus,
    _build_external_cache_key,
    _cache_external_results,
    _fetch_certification_evidence,
    _get_cached_external_results,
    _invoke_external_search,
    _persist_external_lead,
    _persist_external_leads,
    _sort_candidates,
)
from app.services.external_search import (
    SearchResponse,
    SearchResult,
    register_provider,
    reset_global_registry,
)
from app.services.verification_score_service import VerificationScore


class _FakeRedis:
    """In-memory async Redis stub tracking exact prefixed keys."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.counters: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key: str):
        return self.store.get(key)

    async def setex(self, key: str, ttl: int, value: str):
        self.store[key] = value
        self.ttls[key] = ttl

    async def incr(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expire(self, key: str, seconds: int):
        self.ttls[key] = seconds

    async def ttl(self, key: str) -> int:
        return self.ttls.get(key, 3600)

    async def eval(self, _script: str, numkeys: int, *keys_and_args):
        key = str(keys_and_args[0])
        window_seconds = int(keys_and_args[numkeys])
        current = self.counters.get(key, 0) + 1
        self.counters[key] = current
        ttl = self.ttls.get(key, -1)
        if current == 1 or ttl == -1:
            self.ttls[key] = window_seconds
            ttl = window_seconds
        return [current, ttl]


class _ScalarResult:
    def __init__(self, value=None, items=None):
        self._value = value
        self._items = items if items is not None else ([] if value is None else [value])

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def first(self):
        return self._items[0] if self._items else None

    def all(self):
        return list(self._items)


@pytest.fixture
def _override_db():
    async def _mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = _mock_db
    yield
    app.dependency_overrides.clear()


class TestExternalSearchLifecycleAndCaching:
    def setup_method(self):
        reset_global_registry()

    def teardown_method(self):
        reset_global_registry()

    @pytest.mark.asyncio
    async def test_invoke_external_search_reuses_shared_client_without_closing_per_request(self):
        """Concurrent _invoke_external_search calls must NEVER call adapter.close()."""
        response = SearchResponse(
            query="valve manufacturer",
            results=(
                SearchResult(
                    title="Apex Valves Ltd",
                    url="https://apexvalves.example",
                    snippet="Industrial ball valve manufacturer",
                    position=1,
                    provider="tavily",
                    domain="apexvalves.example",
                ),
            ),
            total_results=1,
            search_time_ms=42,
            provider="tavily",
        )
        adapter = MagicMock()
        adapter.provider_name = "tavily"
        adapter.search = AsyncMock(return_value=response)
        adapter.close = AsyncMock()
        register_provider(adapter, enabled=True, priority=10)

        with (
            patch("app.services.discovery_service.get_settings") as mock_settings,
            patch(
                "app.services.discovery_service._get_cached_external_results",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.discovery_service._cache_external_results",
                new=AsyncMock(),
            ),
            patch(
                "app.services.discovery_service._persist_external_leads",
                new=AsyncMock(side_effect=lambda db, cands, q: (len(cands), len(cands), cands)),
            ),
        ):
            mock_settings.return_value.enable_external_search = True
            results = await asyncio.gather(
                *(_invoke_external_search(MagicMock(), f"valve manufacturer {i}") for i in range(5))
            )

        assert all(r.status == ExternalSearchStatus.SUCCESS for r in results)
        assert adapter.search.await_count == 5
        adapter.close.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_cache_key_includes_provider_order_and_redis_prefix(self):
        """Different provider orders & prefixes produce isolated Redis cache keys."""
        with patch("app.db.redis_client.get_redis_key_prefix", return_value="v23a1:"):
            k_tavily_first = _build_external_cache_key("industrial pumps", {"country": "India"}, ["tavily", "serper"])
            k_serper_first = _build_external_cache_key("industrial pumps", {"country": "India"}, ["serper", "tavily"])
            k_tavily_only = _build_external_cache_key("industrial pumps", {"country": "India"}, ["tavily"])

        assert k_tavily_first.startswith("v23a1:discovery:external:")
        assert k_serper_first.startswith("v23a1:discovery:external:")
        assert k_tavily_first != k_serper_first
        assert k_tavily_first != k_tavily_only

        with patch("app.db.redis_client.get_redis_key_prefix", return_value=""):
            k_unprefixed = _build_external_cache_key("industrial pumps", {"country": "India"}, ["tavily", "serper"])
        assert not k_unprefixed.startswith("v23a1:")
        assert k_tavily_first == f"v23a1:{k_unprefixed}"

        # Round-trip cache preserves snippet, domain, raw_observation_id, er_candidate_id
        fake_redis = _FakeRedis()
        obs_id = uuid.uuid4()
        er_id = uuid.uuid4()
        cand = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Apex Valves Ltd",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="tavily",
            source_url="https://apexvalves.example",
            retrieved_at=datetime.now(UTC).isoformat(),
            snippet="API 6D ball valve manufacturer in Pune",
            domain="apexvalves.example",
            raw_observation_id=obs_id,
            entity_resolution_candidate_id=er_id,
        )

        with (
            patch("app.db.redis_client.get_redis_key_prefix", return_value="v23a1:"),
            patch("app.services.discovery_service.get_redis_client", return_value=fake_redis),
        ):
            await _cache_external_results(k_tavily_first, [cand])
            assert k_tavily_first in fake_redis.store
            loaded = await _get_cached_external_results(k_tavily_first)

        assert loaded is not None and len(loaded) == 1
        assert loaded[0].snippet == "API 6D ball valve manufacturer in Pune"
        assert loaded[0].domain == "apexvalves.example"
        assert loaded[0].raw_observation_id == obs_id
        assert loaded[0].entity_resolution_candidate_id == er_id


class TestExternalLeadPersistence:
    @pytest.mark.asyncio
    async def test_persist_external_lead_saves_real_snippet_and_is_idempotent(self):
        """Real candidate.snippet (not matched_fields) is persisted; duplicates reuse existing IDs."""
        source = SimpleNamespace(
            id=uuid.uuid4(),
            name="Tavily Web Search",
            collection_method=CollectionMethod.API,
            collection_policy_status=CollectionPolicyStatus.ALLOWED,
        )
        candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Precision Pumps Pvt Ltd",
            matched_fields=[DiscoveryMatchedField.NAME, DiscoveryMatchedField.PRODUCT],
            source_type="external",
            source_provider="tavily",
            source_url="https://precisionpumps.in",
            retrieved_at="2026-12-07T00:00:00Z",
            snippet="Centrifugal and multistage process pump manufacturer in Coimbatore",
            domain="precisionpumps.in",
        )

        created_obs_id = uuid.uuid4()
        created_er_id = uuid.uuid4()
        captured_payloads = []

        async def _fake_create_obs(db, payload):
            captured_payloads.append(payload)
            return SimpleNamespace(id=created_obs_id)

        db_first = MagicMock()
        db_first.execute = AsyncMock(return_value=_ScalarResult(None))

        with (
            patch("app.services.discovery_service.create_raw_observation", side_effect=_fake_create_obs),
            patch(
                "app.services.discovery_service.generate_candidate_for_observation",
                new=AsyncMock(return_value=SimpleNamespace(id=created_er_id)),
            ),
        ):
            obs, er, updated = await _persist_external_lead(db_first, source, candidate, "centrifugal pumps")

        assert obs.id == created_obs_id
        assert er.id == created_er_id
        assert updated.raw_observation_id == created_obs_id
        assert updated.entity_resolution_candidate_id == created_er_id
        assert len(captured_payloads) == 1
        assert (
            captured_payloads[0].raw_content["snippet"]
            == "Centrifugal and multistage process pump manufacturer in Coimbatore"
        )
        assert captured_payloads[0].source_url == "https://precisionpumps.in"

        # Second persistence of identical lead returns existing rows without creating duplicates
        db_second = MagicMock()
        db_second.execute = AsyncMock(
            side_effect=[
                _ScalarResult(SimpleNamespace(id=created_obs_id)),
                _ScalarResult(SimpleNamespace(id=created_er_id)),
            ]
        )
        with patch(
            "app.services.discovery_service.create_raw_observation",
            new=AsyncMock(),
        ) as mock_create_again:
            obs2, er2, updated2 = await _persist_external_lead(
                db_second, source, candidate, "centrifugal pumps"
            )

        mock_create_again.assert_not_awaited()
        assert obs2.id == created_obs_id
        assert er2.id == created_er_id
        assert updated2.raw_observation_id == created_obs_id
        assert updated2.entity_resolution_candidate_id == created_er_id

    @pytest.mark.asyncio
    async def test_persist_external_leads_respects_pending_legal_review_policy(self):
        """Sources in PENDING_LEGAL_REVIEW must not persist external leads to DB."""
        source = SimpleNamespace(
            id=uuid.uuid4(),
            name="Tavily Web Search",
            collection_method=CollectionMethod.API,
            collection_policy_status=CollectionPolicyStatus.PENDING_LEGAL_REVIEW,
        )
        candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Policy Test Co",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="tavily",
            source_url="https://policytest.example",
            snippet="Test snippet",
            domain="policytest.example",
        )

        with (
            patch(
                "app.services.discovery_service._ensure_provider_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "app.services.discovery_service._persist_external_lead",
                new=AsyncMock(),
            ) as mock_persist_one,
        ):
            obs_cnt, er_cnt, updated = await _persist_external_leads(
                MagicMock(), [candidate], "pump"
            )

        assert obs_cnt == 0
        assert er_cnt == 0
        assert len(updated) == 1
        assert updated[0].raw_observation_id is None
        mock_persist_one.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_persist_external_lead_logs_profile_generation_error(self):
        """UnknownSourceProfileError during ER generation is logged, never silently swallowed."""
        source = SimpleNamespace(
            id=uuid.uuid4(),
            name="Unknown Feed",
            collection_method=CollectionMethod.API,
            collection_policy_status=CollectionPolicyStatus.ALLOWED,
        )
        candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Unmapped Co",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="tavily",
            source_url="https://unmapped.example",
            snippet="Unmapped snippet",
            domain="unmapped.example",
        )
        obs_id = uuid.uuid4()
        db = MagicMock()
        db.execute = AsyncMock(return_value=_ScalarResult(None))

        with (
            patch(
                "app.services.discovery_service.create_raw_observation",
                new=AsyncMock(return_value=SimpleNamespace(id=obs_id)),
            ),
            patch(
                "app.services.discovery_service.generate_candidate_for_observation",
                new=AsyncMock(side_effect=UnknownSourceProfileError("no profile")),
            ),
            patch("app.services.discovery_service.logger.warning") as mock_warn,
        ):
            obs, er, updated = await _persist_external_lead(db, source, candidate, "pump")

        assert obs.id == obs_id
        assert er is None
        assert updated.raw_observation_id == obs_id
        assert updated.entity_resolution_candidate_id is None
        mock_warn.assert_called_once()
        assert mock_warn.call_args[0][0] == "external_lead_profile_generation_failed"


class TestC1C3C4AndSavedSearchRoutes:
    def test_sort_candidates_all_four_modes(self):
        now = datetime(2026, 12, 7, tzinfo=UTC)
        older = datetime(2025, 1, 1, tzinfo=UTC)
        c1 = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Zeta Pumps",
            matched_fields=[DiscoveryMatchedField.NAME],
            company=SimpleNamespace(created_at=now),
            relevance_score=10,
            trust_level=1,
        )
        c2 = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Alpha Pumps",
            matched_fields=[DiscoveryMatchedField.NAME],
            company=SimpleNamespace(created_at=older),
            relevance_score=30,
            trust_level=0,
        )

        assert [c.display_name for c in _sort_candidates([c1, c2], "relevance")] == [
            "Alpha Pumps",
            "Zeta Pumps",
        ]
        assert [c.display_name for c in _sort_candidates([c1, c2], "name")] == [
            "Alpha Pumps",
            "Zeta Pumps",
        ]
        assert [c.display_name for c in _sort_candidates([c1, c2], "trust")] == [
            "Zeta Pumps",
            "Alpha Pumps",
        ]
        assert [c.display_name for c in _sort_candidates([c1, c2], "newest")] == [
            "Zeta Pumps",
            "Alpha Pumps",
        ]

    @pytest.mark.asyncio
    async def test_a1_certification_evidence_never_exposes_file_url(self):
        """V2.3-A1 security invariant: _fetch_certification_evidence returns source_url=None."""
        cid = uuid.uuid4()
        fake_doc = SimpleNamespace(
            company_id=cid,
            document_type=SimpleNamespace(value="iso"),
            status=SimpleNamespace(value="verified"),
            file_url="documents/private-secret-cert.pdf",
            verified_at=datetime.now(UTC),
            is_expired=False,
        )
        db = MagicMock()
        db.execute = AsyncMock(return_value=_ScalarResult(items=[fake_doc]))

        evidence = await _fetch_certification_evidence(db, {cid})
        assert cid in evidence
        assert evidence[cid][0]["source_url"] is None

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_c1_discover_endpoint_wires_params_and_avoids_n_plus_1(self):
        """GET /api/v1/discovery wires verified_only/sort/include_external and batches DB lookups."""
        companies = [
            SimpleNamespace(
                id=uuid.uuid4(),
                name=f"Verified Pump Co {i}",
                slug=f"verified-pump-co-{i}",
                industry="Industrial Machinery",
                country="India",
                city="Pune",
                verification_status=VerificationStatus.VERIFIED,
                created_at=datetime.now(UTC),
            )
            for i in range(4)
        ]
        candidates = [
            DiscoveryCandidate(
                result_type=DiscoveryResultType.COMPANY,
                id=c.id,
                display_name=c.name,
                matched_fields=[DiscoveryMatchedField.NAME],
                company=c,
                relevance_score=30 - i,
                trust_score=8,
                trust_level=1,
            )
            for i, c in enumerate(companies)
        ]
        ext_obs_id = uuid.uuid4()
        ext_er_id = uuid.uuid4()
        ext_candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Global Pump Supplier Ltd",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="tavily",
            source_url="https://globalpump.example",
            retrieved_at="2026-12-07T00:00:00Z",
            relevance_score=1,
            snippet="High-pressure centrifugal pump manufacturer",
            domain="globalpump.example",
            raw_observation_id=ext_obs_id,
            entity_resolution_candidate_id=ext_er_id,
        )
        service_result = DiscoveryServiceResult(
            candidates=candidates,
            total_internal=4,
            more_results_may_exist=False,
            external_candidates=[ext_candidate],
            coverage=CoverageAssessment(
                status=InternalCoverageStatus.INSUFFICIENT,
                internal_result_count=4,
                max_relevance_score=30,
                has_high_relevance_results=True,
                missing_entity_types=[],
                reason="Test",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SUCCESS,
                candidates=[ext_candidate],
                provider="tavily",
            ),
            applied_filters={"country": None},
        )
        batch_scores = {
            c.id: VerificationScore(
                percentage=80,
                level=VerificationLevel.FACTORY_VERIFIED,
                readiness_score=80,
                missing_requirements=[],
                satisfied_requirement_keys=[],
            )
            for c in companies
        }
        prov_counts = {c.id: (6, 4) for c in companies}
        er_obj = EntityResolutionCandidate(
            id=ext_er_id,
            raw_observation_id=ext_obs_id,
            resolution_state=ResolutionState.REVIEW_REQUIRED,
            match_signals=[],
            explanation="Fuzzy match",
        )

        with (
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=service_result),
            ) as mock_discover,
            patch(
                "app.services.verification_score_service.calculate_batch",
                new=AsyncMock(return_value=batch_scores),
            ) as mock_calc_batch,
            patch(
                "app.services.verification_score_service.calculate",
                new=AsyncMock(),
            ) as mock_calc_single,
            patch(
                "app.api.v1.discovery._batch_provenance_counts",
                new=AsyncMock(return_value=(prov_counts, {})),
            ) as mock_batch_prov,
            patch(
                "app.api.v1.discovery._batch_er_candidates",
                new=AsyncMock(return_value={ext_er_id: er_obj}),
            ) as mock_batch_er,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.get(
                    "/api/v1/discovery?q=pump&verified_only=true&sort=trust&include_external=true"
                )

        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        # Service received exact C1 flags
        call_kwargs = mock_discover.call_args.kwargs
        assert call_kwargs["verified_only"] is True
        assert call_kwargs["sort"] == "trust"
        assert call_kwargs["include_external"] is True
        # Anti-N+1: batch helpers called once, single calculate never called
        mock_calc_batch.assert_awaited_once()
        mock_calc_single.assert_not_awaited()
        mock_batch_prov.assert_awaited_once()
        mock_batch_er.assert_awaited_once()
        # C1 summary enrichment
        assert len(data["results"]) == 4
        assert data["results"][0]["company"]["verification_percentage"] == 80
        assert data["results"][0]["company"]["verification_level"] == 3
        assert data["results"][0]["company"]["canonical_attribute_count"] == 6
        assert data["results"][0]["company"]["verified_attribute_count"] == 4
        # C2 enriched external lead
        assert len(data["external_leads"]) == 1
        lead = data["external_leads"][0]
        assert lead["snippet"] == "High-pressure centrifugal pump manufacturer"
        assert lead["source_domain"] == "globalpump.example"
        assert lead["source_provider"] == "tavily"
        assert lead["reconciliation_status"] == "possible_match"
        assert lead["raw_observation_id"] == str(ext_obs_id)
        assert lead["entity_resolution_candidate_id"] == str(ext_er_id)

    @pytest.mark.asyncio
    async def test_c3_empty_capability_match_enforces_false_filter(self):
        """Requesting a capability_id with 0 verified companies must NOT drop the filter."""
        captured_sqls: list[str] = []

        class _CapturingDB:
            async def execute(self, stmt):
                captured_sqls.append(str(stmt))
                return _ScalarResult(items=[])

        with patch(
            "app.services.discovery_service.find_companies_by_capability",
            new=AsyncMock(return_value=[]),
        ):
            res = await discovery_service.discover(
                _CapturingDB(),
                query="cnc machining",
                page=1,
                page_size=10,
                capability_ids=[uuid.uuid4()],
                include_external=False,
            )

        assert res.total_internal == 0
        # Both Company and Offering queries must contain SQL false predicate
        assert any("false" in sql.lower() for sql in captured_sqls)

    @pytest.mark.asyncio
    async def test_c3_discover_from_requirement_returns_service_result(self):
        """discover_from_requirement returns DiscoveryServiceResult with and without category."""
        req_with_cat = SimpleNamespace(
            raw_query="industrial pump",
            country="India",
            state=None,
            city=None,
            certifications=["ISO 9001"],
            criteria=[],
            product_category_id=uuid.uuid4(),
        )

        class _StubDB:
            async def execute(self, stmt):
                return _ScalarResult(items=[])

        res_cat = await discovery_service.discover_from_requirement(
            _StubDB(), req_with_cat, page=1, page_size=10, include_external=False
        )
        assert isinstance(res_cat, DiscoveryServiceResult)
        assert res_cat.applied_filters["category_id"] == str(req_with_cat.product_category_id)
        # Default ENABLE_EXTERNAL_SEARCH=false honestly reports DISABLED
        assert res_cat.external_search.status == ExternalSearchStatus.DISABLED

        # When ENABLE_EXTERNAL_SEARCH=true but caller passes include_external=False -> SKIPPED
        with patch("app.services.discovery_service.get_settings") as mock_settings:
            mock_settings.return_value.enable_external_search = True
            res_cat_skipped = await discovery_service.discover_from_requirement(
                _StubDB(), req_with_cat, page=1, page_size=10, include_external=False
            )
        assert res_cat_skipped.external_search.status == ExternalSearchStatus.SKIPPED

        req_no_cat = SimpleNamespace(
            raw_query="industrial pump",
            country=None,
            state=None,
            city=None,
            certifications=[],
            criteria=[],
            product_category_id=None,
        )
        res_plain = await discovery_service.discover_from_requirement(
            _StubDB(), req_no_cat, page=1, page_size=10, include_external=False
        )
        assert isinstance(res_plain, DiscoveryServiceResult)

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_c4_request_review_auth_rate_limit_prefix_and_state_transition(self):
        """C4 endpoint enforces auth, Redis-prefixed 10/hr limit, state transition, and flag_modified."""
        obs_id = uuid.uuid4()

        # 1. Unauthenticated -> 401
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            unauth = await ac.post(f"/api/v1/discovery/leads/{obs_id}/request-review")
        assert unauth.status_code == 401

        # 2. Authenticated user -> transitions candidate + records audit & note + respects REDIS_KEY_PREFIX
        user = SimpleNamespace(id=uuid.uuid4(), email="buyer@example.com", role=Role.VIEWER, is_active=True)
        app.dependency_overrides[get_current_user] = lambda: user

        candidate = EntityResolutionCandidate(
            id=uuid.uuid4(),
            raw_observation_id=obs_id,
            resolution_state=ResolutionState.NO_MATCH,
            match_signals=[],
            explanation="External web lead",
            decision=None,
            created_at=datetime.now(UTC),
        )
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=_ScalarResult(items=[candidate]))
        mock_db.commit = AsyncMock()

        async def _db_override():
            yield mock_db

        fake_redis = _FakeRedis()

        async def _redis_override():
            yield fake_redis

        app.dependency_overrides[get_db] = _db_override
        app.dependency_overrides[get_redis] = _redis_override

        with (
            patch("app.db.redis_client.get_redis_key_prefix", return_value="v23a1:"),
            patch("app.api.v1.discovery.flag_modified") as mock_flag_modified,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.post(
                    f"/api/v1/discovery/leads/{obs_id}/request-review",
                    json={"note": "Potential supplier for Q3 pump RFQ"},
                )

                assert resp.status_code == 200, resp.text
                assert resp.json()["data"]["status"] == "review_requested"
                assert candidate.resolution_state == ResolutionState.REVIEW_REQUESTED
                assert any(s.get("signal") == "review_note" for s in candidate.match_signals)
                assert any(s.get("signal") == "review_requested" for s in candidate.match_signals)
                # CRIT-01: mutated candidate MUST validate against EntityResolutionCandidatePublic
                validated = EntityResolutionCandidatePublic.model_validate(candidate)
                assert validated.resolution_state == ResolutionState.REVIEW_REQUESTED
                assert len(validated.match_signals) == 2
                mock_flag_modified.assert_called_once_with(candidate, "match_signals")
                mock_db.commit.assert_awaited_once()

                expected_rl_key = f"v23a1:discovery:review_request:{user.id}"
                assert fake_redis.counters[expected_rl_key] == 1

                # Requests 2..10 succeed (already review_requested); 11th hits 429 rate limit
                for _ in range(9):
                    r_again = await ac.post(f"/api/v1/discovery/leads/{obs_id}/request-review")
                    assert r_again.status_code == 200
                    assert r_again.json()["data"]["status"] == "review_requested"

                r_limited = await ac.post(f"/api/v1/discovery/leads/{obs_id}/request-review")
                assert r_limited.status_code == 429
                assert r_limited.json()["error"]["code"] == "RATE_LIMITED"

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_scope_f_saved_search_and_capability_routes_pass_db(self):
        """Saved-search CRUD/run and capability routes pass db=db properly."""
        user = SimpleNamespace(id=uuid.uuid4(), email="buyer@example.com", role=Role.VIEWER, is_active=True)
        app.dependency_overrides[get_current_user] = lambda: user

        search_id = uuid.uuid4()
        now = datetime.now(UTC)
        saved_obj = SimpleNamespace(
            id=search_id,
            name="India Pump Suppliers",
            query="centrifugal pumps",
            filters={"country": "India", "roles": ["manufacturer"]},
            created_at=now,
            updated_at=now,
            category_path=None,
            category_ancestors=None,
        )
        empty_service_res = DiscoveryServiceResult(
            candidates=[],
            total_internal=0,
            more_results_may_exist=False,
            external_candidates=[],
            coverage=CoverageAssessment(
                status=InternalCoverageStatus.NONE,
                internal_result_count=0,
                max_relevance_score=0,
                has_high_relevance_results=False,
                missing_entity_types=["company"],
                reason="None",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SKIPPED,
                candidates=[],
                error="Not requested",
            ),
            applied_filters={"country": "India"},
        )

        with (
            patch(
                "app.services.saved_search_service.create_saved_search",
                new=AsyncMock(return_value=saved_obj),
            ) as mock_create,
            patch(
                "app.services.saved_search_service.list_saved_searches_for_user",
                new=AsyncMock(return_value=([saved_obj], 1)),
            ) as mock_list,
            patch(
                "app.services.saved_search_service.get_saved_search_for_user",
                new=AsyncMock(return_value=saved_obj),
            ) as mock_get,
            patch(
                "app.services.saved_search_service.update_saved_search_for_user",
                new=AsyncMock(return_value=saved_obj),
            ) as mock_update,
            patch(
                "app.services.saved_search_service.delete_saved_search_for_user",
                new=AsyncMock(return_value=True),
            ) as mock_delete,
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=empty_service_res),
            ) as mock_discover,
            patch(
                "app.services.graph_service.list_capabilities_with_verified_companies",
                new=AsyncMock(return_value=[]),
            ) as mock_caps,
            patch(
                "app.services.graph_service.list_companies_by_capability",
                new=AsyncMock(return_value=[]),
            ) as mock_cap_cos,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                r_create = await ac.post(
                    "/api/v1/discovery/saved",
                    json={"name": "India Pump Suppliers", "query": "centrifugal pumps", "filters": {"country": "India"}},
                )
                r_list = await ac.get("/api/v1/discovery/saved")
                r_get = await ac.get(f"/api/v1/discovery/saved/{search_id}")
                r_patch = await ac.patch(
                    f"/api/v1/discovery/saved/{search_id}",
                    json={"name": "India Pump Suppliers v2", "query": "centrifugal pumps", "filters": {"country": "India"}},
                )
                r_run = await ac.post(f"/api/v1/discovery/saved/{search_id}/run?include_external=true")
                r_del = await ac.delete(f"/api/v1/discovery/saved/{search_id}")
                r_caps = await ac.get("/api/v1/discovery/capabilities?q=cnc")
                r_cap_cos = await ac.get(f"/api/v1/discovery/capabilities/{uuid.uuid4()}/companies")

        assert r_create.status_code == 201
        assert r_list.status_code == 200
        assert r_get.status_code == 200
        assert r_patch.status_code == 200
        assert r_run.status_code == 200
        assert r_del.status_code == 204
        assert r_caps.status_code == 200
        assert r_cap_cos.status_code == 200

        # Verify db was passed on every call and run_saved_search forwarded query + filters
        assert mock_create.call_args.kwargs["db"] is not None
        assert mock_list.call_args.kwargs["db"] is not None
        assert mock_get.call_args.kwargs["db"] is not None
        assert mock_update.call_args.kwargs["db"] is not None
        assert mock_delete.call_args.kwargs["db"] is not None
        assert mock_discover.call_args.kwargs["query"] == "centrifugal pumps"
        assert mock_discover.call_args.kwargs["country"] == "India"
        assert mock_discover.call_args.kwargs["roles"] == ["manufacturer"]
        assert mock_discover.call_args.kwargs["include_external"] is True
        assert mock_caps.call_args.kwargs["db"] is not None
        assert mock_cap_cos.call_args.kwargs["db"] is not None

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_med04_batch_score_failure_never_falls_back_to_n_plus_1(self):
        """MED-04: If calculate_batch raises, _serialize_candidates_batch must NOT fall back to per-company calculate()."""
        companies = [
            SimpleNamespace(
                id=uuid.uuid4(),
                name=f"Batch Fail Co {i}",
                slug=f"batch-fail-co-{i}",
                industry="Pumps",
                country="India",
                city="Pune",
                verification_status=VerificationStatus.VERIFIED,
                created_at=datetime.now(UTC),
            )
            for i in range(3)
        ]
        cands = [
            DiscoveryCandidate(
                result_type=DiscoveryResultType.COMPANY,
                id=c.id,
                display_name=c.name,
                matched_fields=[DiscoveryMatchedField.NAME],
                company=c,
                relevance_score=20,
                trust_score=8,
                trust_level=1,
            )
            for c in companies
        ]
        service_res = DiscoveryServiceResult(
            candidates=cands,
            total_internal=3,
            more_results_may_exist=False,
            external_candidates=[],
            coverage=CoverageAssessment(
                status=InternalCoverageStatus.SUFFICIENT,
                internal_result_count=3,
                max_relevance_score=20,
                has_high_relevance_results=True,
                missing_entity_types=[],
                reason="Sufficient",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SKIPPED,
                candidates=[],
                error="Sufficient",
            ),
            applied_filters={},
        )

        with (
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=service_res),
            ),
            patch(
                "app.services.verification_score_service.calculate_batch",
                new=AsyncMock(side_effect=RuntimeError("simulated batch failure")),
            ) as mock_batch,
            patch(
                "app.services.verification_score_service.calculate",
                new=AsyncMock(),
            ) as mock_single,
            patch(
                "app.api.v1.discovery._batch_provenance_counts",
                new=AsyncMock(return_value=({}, {})),
            ),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                resp = await ac.get("/api/v1/discovery?q=batch+fail")

        assert resp.status_code == 200, resp.text
        mock_batch.assert_awaited_once()
        mock_single.assert_not_awaited()
