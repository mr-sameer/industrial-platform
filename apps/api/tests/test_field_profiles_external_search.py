"""Unit tests for Serper & Tavily SourceFieldProfiles and ER candidate generation."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.skip_parent_conftest

from app.collectors.field_profiles import (
    UnknownSourceProfileError,
    get_profile,
    has_profile,
    resolve_profile_for_content,
)
from app.entity_resolution.matching import CandidateResult
from app.models.entity_resolution_candidate import ResolutionState
from app.services import entity_resolution_service


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class TestExternalSearchFieldProfiles:
    @pytest.mark.parametrize("collector_type", ["serper", "tavily"])
    def test_profile_registered_and_extracts_identity(self, collector_type: str):
        assert has_profile(collector_type) is True
        profile = get_profile(collector_type)
        assert profile.collector_type == collector_type
        assert profile.direct_fields == ("title", "domain", "snippet")
        assert len(profile.extra_fields) == len(set(profile.extra_fields))

        identity = profile.extract(
            {
                "title": "Acme Industrial Pumps Pvt. Ltd.",
                "domain": "acmepumps.in",
                "url": "https://acmepumps.in/products",
                "snippet": "ISO-9001 centrifugal pump manufacturer",
                "query": "centrifugal pump manufacturer India",
            }
        )
        assert identity.strong_id is None
        assert identity.name is not None and "Acme Industrial Pumps" in identity.name
        assert identity.website == "acmepumps.in"
        assert identity.country == "India"
        # HIGH-04: unstructured web snippet must never be mapped into Company.industry
        assert identity.industry is None

        # Explicit industry field IS mapped cleanly (truncated to <=120 chars)
        with_industry = profile.extract(
            {
                "title": "Acme Industrial Pumps Pvt. Ltd.",
                "domain": "acmepumps.in",
                "snippet": "A" * 250,
                "industry": "Industrial Pumps",
                "query": "fluke calibration usable equipment",
            }
        )
        assert with_industry.industry == "Industrial Pumps"
        # MED-03: word-boundary country detection must not match 'uk' in 'fluke' or 'usa' in 'usable'
        assert with_industry.country is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("source_name", "expected_collector_type"),
        [
            ("Serper Web Search", "serper"),
            ("Tavily Web Search", "tavily"),
        ],
    )
    async def test_resolve_profile_for_content_maps_source_registry_name(
        self, source_name: str, expected_collector_type: str
    ):
        obs_id = uuid.uuid4()
        source_id = uuid.uuid4()

        db = AsyncMock()
        db.execute = AsyncMock(
            side_effect=[
                _ScalarResult(source_id),
                _ScalarResult(source_name),
            ]
        )

        with patch(
            "app.services.acquisition_service.get_collector_type_for_observation",
            new=AsyncMock(return_value=None),
        ):
            profile = await resolve_profile_for_content(
                db, obs_id, {"title": "Pump Co", "url": "https://pump.example"}
            )

        assert profile.collector_type == expected_collector_type

    @pytest.mark.asyncio
    async def test_resolve_profile_logs_warning_and_raises_for_unknown_source(self):
        obs_id = uuid.uuid4()
        source_id = uuid.uuid4()

        db = AsyncMock()
        db.execute = AsyncMock(
            side_effect=[
                _ScalarResult(source_id),
                _ScalarResult("Unrecognized External Feed"),
            ]
        )

        with (
            patch(
                "app.services.acquisition_service.get_collector_type_for_observation",
                new=AsyncMock(return_value=None),
            ),
            patch("app.collectors.field_profiles.logger.warning") as mock_warn,
        ):
            with pytest.raises(UnknownSourceProfileError):
                await resolve_profile_for_content(
                    db, obs_id, {"title": "Unknown Co", "url": "https://unknown.example"}
                )
            mock_warn.assert_called_once()
            assert mock_warn.call_args[0][0] == "source_field_profile_unresolved"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("source_name", ["Serper Web Search", "Tavily Web Search"])
    async def test_external_observation_produces_valid_er_candidate(self, source_name: str):
        obs_id = uuid.uuid4()
        source_id = uuid.uuid4()
        observation = SimpleNamespace(
            id=obs_id,
            source_id=source_id,
            external_reference="https://flowtech-pumps.example/industrial",
            raw_content={
                "title": "FlowTech Pumps Ltd",
                "domain": "flowtech-pumps.example",
                "url": "https://flowtech-pumps.example/industrial",
                "snippet": "API 610 process pump supplier",
                "query": "API 610 pump supplier Germany",
            },
        )

        db = MagicMock()
        # 1st execute: existing ER candidate check -> None
        # 2nd execute: RawObservation.source_id -> source_id
        # 3rd execute: SourceRegistry.name -> source_name
        db.execute = AsyncMock(
            side_effect=[
                _ScalarResult(None),
                _ScalarResult(source_id),
                _ScalarResult(source_name),
            ]
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        match_result = CandidateResult(
            candidate_company_id=None,
            resolution_state=ResolutionState.NO_MATCH,
            signals=[],
            explanation="No canonical match found.",
        )

        with (
            patch(
                "app.services.provenance_service.get_raw_observation",
                new=AsyncMock(return_value=observation),
            ),
            patch(
                "app.services.acquisition_service.get_collector_type_for_observation",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.entity_resolution_service.generate_candidate",
                new=AsyncMock(return_value=match_result),
            ) as mock_match,
        ):
            candidate = await entity_resolution_service.generate_candidate_for_observation(
                db, obs_id
            )

        assert candidate.raw_observation_id == obs_id
        assert candidate.resolution_state == ResolutionState.NO_MATCH
        mock_match.assert_awaited_once()
        match_kwargs = mock_match.call_args.kwargs
        assert match_kwargs["cin"] is None
        assert match_kwargs["company_name"] is not None
        assert match_kwargs["website"] == "flowtech-pumps.example"
        assert match_kwargs["external_identifier"] == "https://flowtech-pumps.example/industrial"
        db.add.assert_called_once()
        db.commit.assert_awaited_once()

    def test_existing_registry_profiles_remain_intact(self):
        for name in ("mca_data_gov_in", "sec_edgar", "manual_entry", "mock"):
            assert has_profile(name) is True
        assert has_profile("census_cbp") is False
        assert has_profile("usitc_dataweb") is False
