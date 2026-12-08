"""
V2.3-A2.1 IntelligenceRouter Discovery Integration Tests (Scope E):
- Passes verified_only and include_external (from settings) to discovery_service.discover()
- Serializes external lead snippets, domains, reconciliation_status, raw_observation_id,
  and entity_resolution_candidate_id
- Preserves multi-turn context_state and disabled-external anti-fabrication semantics
- Preserves company, product, comparison, and requirement workflows without TaskOrchestrator
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.skip_parent_conftest

from app.models.company import VerificationStatus
from app.models.entity_resolution_candidate import ResolutionState
from app.schemas.discovery import DiscoveryMatchedField, DiscoveryResultType
from app.services.discovery_service import (
    CoverageAssessment,
    DiscoveryCandidate,
    DiscoveryServiceResult,
    ExternalSearchResult,
    ExternalSearchStatus,
    InternalCoverageStatus,
)
from app.services.intelligence_router import (
    IntentPlan,
    classify_intent_deterministic,
    execute_intelligence_plan,
)


class _RowsResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class TestIntelligenceRouterDiscoveryIntegration:
    @pytest.mark.asyncio
    async def test_passes_verified_only_and_include_external_true_and_serializes_leads(self):
        """When ENABLE_EXTERNAL_SEARCH=True, forwards verified_only & include_external and serializes lead evidence."""
        obs_id = uuid.uuid4()
        er_match_id = uuid.uuid4()
        er_new_id = uuid.uuid4()

        ext_possible_match = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Vortex Centrifugal Pumps GmbH",
            matched_fields=[DiscoveryMatchedField.NAME],
            source_type="external",
            source_provider="tavily",
            source_url="https://vortexpumps.de/industrial",
            retrieved_at="2026-12-07T05:00:00Z",
            relevance_score=1,
            snippet="ISO 5199 chemical centrifugal pump manufacturer in Munich",
            domain="vortexpumps.de",
            raw_observation_id=obs_id,
            entity_resolution_candidate_id=er_match_id,
        )
        ext_new = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name="Nordic Flow Systems",
            matched_fields=[DiscoveryMatchedField.PRODUCT],
            source_type="external",
            source_provider="serper",
            source_url="https://nordicflow.example/pumps",
            retrieved_at="2026-12-07T05:00:00Z",
            relevance_score=1,
            snippet="Heavy duty process pumps",
            domain=None,  # Tests fallback URL domain extraction
            raw_observation_id=uuid.uuid4(),
            entity_resolution_candidate_id=er_new_id,
        )

        mock_disc_res = DiscoveryServiceResult(
            candidates=[],
            total_internal=0,
            more_results_may_exist=False,
            external_candidates=[ext_possible_match, ext_new],
            coverage=CoverageAssessment(
                status=InternalCoverageStatus.NONE,
                internal_result_count=0,
                max_relevance_score=0,
                has_high_relevance_results=False,
                missing_entity_types=["company"],
                reason="No internal matches",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SUCCESS,
                candidates=[ext_possible_match, ext_new],
                provider="tavily",
            ),
            applied_filters={"country": "Germany"},
        )

        db = MagicMock()
        db.execute = AsyncMock(
            return_value=_RowsResult(
                [
                    (er_match_id, ResolutionState.REVIEW_REQUIRED),
                    (er_new_id, ResolutionState.NO_MATCH),
                ]
            )
        )

        plan = classify_intent_deterministic("Find verified centrifugal pump manufacturers in Germany")
        assert plan.intent == "discovery"
        assert plan.verified_only is True

        with (
            patch("app.services.intelligence_router.get_settings") as mock_settings,
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=mock_disc_res),
            ) as mock_discover,
        ):
            mock_settings.return_value.enable_external_search = True
            exec_res = await execute_intelligence_plan(
                db,
                raw_text="Find verified centrifugal pump manufacturers in Germany",
                plan=plan,
            )

        # Phase 1 internal expansion uses include_external=False; Phase 2 invokes external AT MOST ONCE
        external_calls = [c for c in mock_discover.call_args_list if c.kwargs.get("include_external")]
        assert len(external_calls) == 1
        assert all(c.kwargs["verified_only"] is True for c in mock_discover.call_args_list)
        ext_kwargs = external_calls[0].kwargs
        assert ext_kwargs["country"] == "Germany"
        assert ext_kwargs["roles"] == ["manufacturer"]

        assert exec_res.intent == "discovery"
        assert len(exec_res.blocks) == 1
        payload = exec_res.blocks[0]["payload"]
        assert payload["external_search_status"] == "success"
        assert len(payload["external_leads"]) == 2

        lead0 = payload["external_leads"][0]
        assert lead0["snippet"] == "ISO 5199 chemical centrifugal pump manufacturer in Munich"
        assert lead0["domain"] == "vortexpumps.de"
        assert lead0["source_domain"] == "vortexpumps.de"
        assert lead0["source_provider"] == "tavily"
        assert lead0["reconciliation_status"] == "possible_match"
        assert lead0["raw_observation_id"] == str(obs_id)
        assert lead0["entity_resolution_candidate_id"] == str(er_match_id)

        lead1 = payload["external_leads"][1]
        assert lead1["domain"] == "nordicflow.example"
        assert lead1["source_domain"] == "nordicflow.example"
        assert lead1["reconciliation_status"] == "new_external"

        # Single batch ER lookup (no N+1)
        db.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_external_search_disabled_passes_false_and_preserves_honest_disabled_status(self):
        """When ENABLE_EXTERNAL_SEARCH=False, passes include_external=False and reports 'disabled'."""
        mock_disc_res = DiscoveryServiceResult(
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
                reason="No internal matches",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SKIPPED,
                candidates=[],
                error="External search not requested (include_external=false)",
            ),
            applied_filters={},
        )

        plan = IntentPlan(intent="discovery", search_query="cryogenic turbine", countries=("Antarctica",))

        with (
            patch("app.services.intelligence_router.get_settings") as mock_settings,
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=mock_disc_res),
            ) as mock_discover,
        ):
            mock_settings.return_value.enable_external_search = False
            exec_res = await execute_intelligence_plan(
                MagicMock(),
                raw_text="Find cryogenic turbine manufacturers in Antarctica",
                plan=plan,
            )

        assert all(c.kwargs["include_external"] is False for c in mock_discover.call_args_list)
        payload = exec_res.blocks[0]["payload"]
        assert payload["coverage_status"] == "none"
        assert payload["external_search_status"] == "disabled"
        assert "disabled" in (payload["external_notice"] or "").lower()
        assert payload["external_leads"] == []

    @pytest.mark.asyncio
    async def test_multi_turn_follow_up_preserves_context_and_verified_only_filtering(self):
        """Multi-turn 'Only verified suppliers in Germany' inherits prior query and passes verified_only=True."""
        prior_ctx = {
            "last_intent": "discovery",
            "last_query": "centrifugal pumps",
            "last_roles": ["manufacturer"],
            "last_countries": [],
            "last_verified_only": False,
        }
        plan = classify_intent_deterministic("Only verified in Germany", context_state=prior_ctx)
        assert plan.intent == "discovery"
        assert plan.search_query == "centrifugal pumps"
        assert plan.verified_only is True
        assert plan.countries == ("Germany",)
        assert plan.roles == ("manufacturer",)
        assert plan.use_prior_context is True

        comp = SimpleNamespace(
            id=uuid.uuid4(),
            name="Rhein Pumps GmbH",
            slug="rhein-pumps-gmbh",
            industry="Industrial Pumps",
            country="Germany",
            city="Dusseldorf",
            verification_status=VerificationStatus.VERIFIED,
        )
        cand = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=comp.id,
            display_name=comp.name,
            matched_fields=[DiscoveryMatchedField.NAME],
            company=comp,
            relevance_score=30,
            trust_score=8,
            trust_level=1,
        )
        mock_res = DiscoveryServiceResult(
            candidates=[cand],
            total_internal=1,
            more_results_may_exist=False,
            external_candidates=[],
            coverage=CoverageAssessment(
                status=InternalCoverageStatus.INSUFFICIENT,
                internal_result_count=1,
                max_relevance_score=30,
                has_high_relevance_results=True,
                missing_entity_types=[],
                reason="1 result",
            ),
            external_search=ExternalSearchResult(
                status=ExternalSearchStatus.SKIPPED,
                candidates=[],
                error="Not requested",
            ),
            applied_filters={"country": "Germany"},
        )

        with (
            patch("app.services.intelligence_router.get_settings") as mock_settings,
            patch(
                "app.services.discovery_service.discover",
                new=AsyncMock(return_value=mock_res),
            ) as mock_discover,
        ):
            mock_settings.return_value.enable_external_search = False
            exec_res = await execute_intelligence_plan(
                MagicMock(),
                raw_text="Only verified in Germany",
                plan=plan,
                context_state=prior_ctx,
            )

        assert mock_discover.call_args.kwargs["verified_only"] is True
        assert exec_res.context_state_update["last_verified_only"] is True
        assert exec_res.context_state_update["last_countries"] == ["Germany"]
        assert exec_res.context_state_update["referenced_company_ids"] == [str(comp.id)]

    def test_legacy_task_orchestrator_not_present_in_razemind(self):
        """Confirm ForgeX's stubbed TaskOrchestrator was NOT imported into Razemind."""
        from app.main import app

        route_paths = {route.path for route in app.routes}
        assert "/api/v1/intelligence" not in route_paths
        assert "/api/v1/discovery" in route_paths
        assert "/api/v1/discovery/leads/{candidate_id}/request-review" in route_paths
