"""Razemind V2.2 automated tests: cloud portability, intent routing, ForgeX intelligence reuse,
SSE structured blocks, anti-fabrication degradation, idempotency, and V2.1 AI provider guarantees."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import anyio
import pytest
from pydantic import BaseModel
from sqlalchemy import select

from app.ai.nemotron_provider import NemotronProvider, NemotronProviderConfig
from app.ai.protocol import (
    AIProviderError,
    LLMMessage,
    LLMResponse,
    LLMStreamChunk,
    LLMUsage,
)
from app.core.config import Settings
from app.db.session import AsyncSessionLocal
from app.db.url_utils import (
    normalize_asyncpg_url,
    normalize_psycopg_url,
    parse_database_url_components,
    resolve_sync_database_url,
)
from app.models.company import Company, CompanyStatus, VerificationStatus
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.models.factory import Factory
from app.models.offering import Offering, OfferingRole, OfferingStatus
from app.models.product import Product, ProductStatus
from app.models.product_attribute import ProductAttribute
from app.models.product_category import ProductCategory
from app.models.product_specification import ProductSpecification, SpecificationDataType
from app.db.redis_client import get_redis_client
from app.services import conversation_service
from app.services.intelligence_router import (
    GROUNDED_INTELLIGENCE_SYSTEM_PROMPT,
    IntentPlan,
    _has_internal_catalog_matches,
    _normalize_confidence_ratio,
    _normalize_requirement_certifications,
    build_grounded_synthesis_messages,
    classify_intent,
    classify_intent_deterministic,
)


class _SampleSchema(BaseModel):
    intent: str
    confidence: float


class _FakeProvider:
    """Deterministic fake LLMProvider for verifying SSE streams, grounding, and retries."""

    def __init__(
        self,
        *,
        stream_chunks: list[str] | None = None,
        complete_content: str | None = None,
        stream_error: AIProviderError | None = None,
        complete_error: AIProviderError | None = None,
    ) -> None:
        self.stream_chunks = stream_chunks or ["Grounded ", "Razemind ", "analysis."]
        self.complete_content = complete_content
        self.stream_error = stream_error
        self.complete_error = complete_error
        self.stream_calls: list[list[LLMMessage]] = []
        self.complete_calls: list[list[LLMMessage]] = []

    @property
    def provider_name(self) -> str:
        return "fake_nemotron"

    @property
    def model_name(self) -> str:
        return "fake-nemotron-v2"

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        response_model=None,
    ) -> LLMResponse:
        self.complete_calls.append(messages)
        if self.complete_error is not None:
            raise self.complete_error
        return LLMResponse(
            content=self.complete_content or '{"intent": "general_qa", "confidence": 0.9}',
            model=self.model_name,
            provider=self.provider_name,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
            latency_ms=12,
            finish_reason="stop",
        )

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        self.stream_calls.append(messages)
        if self.stream_error is not None:
            raise self.stream_error
        for chunk in self.stream_chunks:
            yield LLMStreamChunk(delta=chunk)
        yield LLMStreamChunk(
            delta="",
            finish_reason="stop",
            usage=LLMUsage(prompt_tokens=30, completion_tokens=18, total_tokens=48),
        )

    async def close(self) -> None:
        return None


def _parse_sse(raw_text: str) -> list[tuple[int, str, dict]]:
    events: list[tuple[int, str, dict]] = []
    for frame in raw_text.strip().split("\n\n"):
        if not frame.strip():
            continue
        seq = 0
        event_name = "message"
        data_str = ""
        for line in frame.splitlines():
            if line.startswith("id:"):
                seq = int(line.split(":", 1)[1].strip())
            elif line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_str = line.split(":", 1)[1].strip()
        events.append((seq, event_name, json.loads(data_str)))
    return events


async def _seed_industrial_catalog():
    """Seed clean cross-industry catalog records in the isolated test DB."""
    async with AsyncSessionLocal() as db:
        cat_pumps = ProductCategory(name="Centrifugal Pumps", slug="centrifugal-pumps")
        cat_valves = ProductCategory(name="Hydraulic Valves", slug="hydraulic-valves")
        db.add_all([cat_pumps, cat_valves])
        await db.flush()

        spec_flow = ProductSpecification(
            category_id=cat_pumps.id,
            name="Flow Rate",
            datatype=SpecificationDataType.NUMBER,
            unit="m3/h",
        )
        spec_head = ProductSpecification(
            category_id=cat_pumps.id,
            name="Max Head",
            datatype=SpecificationDataType.NUMBER,
            unit="m",
        )
        db.add_all([spec_flow, spec_head])
        await db.flush()

        alpha = Company(
            name="Alpha Process Pumps",
            legal_name="Alpha Process Pumps Inc.",
            slug="alpha-process-pumps",
            industry="Industrial Pumps",
            country="USA",
            city="Houston",
            website="https://alphapumps.example.com",
            description="Heavy-duty chemical process pump manufacturer.",
            gst_number="SECRET-TAX-123",
            pan="ABCDE1234F",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
            export_capable=True,
        )
        bravo = Company(
            name="Bravo Hydraulics GmbH",
            legal_name="Bravo Hydraulics GmbH",
            slug="bravo-hydraulics-gmbh",
            industry="Hydraulic Systems",
            country="Germany",
            city="Stuttgart",
            description="Precision industrial hydraulic valve manufacturer.",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.UNVERIFIED,
            export_capable=True,
        )
        db.add_all([alpha, bravo])
        await db.flush()

        factory_alpha = Factory(
            company_id=alpha.id,
            name="Houston Plant 1",
            city="Houston",
            state="TX",
            country="USA",
        )
        db.add(factory_alpha)

        cp100 = Product(
            name="CP100 Centrifugal Pump",
            slug="cp100-centrifugal-pump",
            category_id=cat_pumps.id,
            industry="Industrial Pumps",
            status=ProductStatus.PUBLISHED,
        )
        cp200 = Product(
            name="CP200 Industrial Pump",
            slug="cp200-industrial-pump",
            category_id=cat_pumps.id,
            industry="Industrial Pumps",
            status=ProductStatus.PUBLISHED,
        )
        hv50 = Product(
            name="HV50 Hydraulic Valve",
            slug="hv50-hydraulic-valve",
            category_id=cat_valves.id,
            industry="Hydraulic Systems",
            status=ProductStatus.PUBLISHED,
        )
        db.add_all([cp100, cp200, hv50])
        await db.flush()

        db.add_all(
            [
                ProductAttribute(
                    product_id=cp100.id,
                    specification_id=spec_flow.id,
                    value="100",
                ),
                ProductAttribute(
                    product_id=cp100.id,
                    specification_id=spec_head.id,
                    value="65",
                ),
                ProductAttribute(
                    product_id=cp200.id,
                    specification_id=spec_flow.id,
                    value="220",
                ),
            ]
        )

        db.add_all(
            [
                Offering(
                    company_id=alpha.id,
                    product_id=cp100.id,
                    role=OfferingRole.MANUFACTURER,
                    country="USA",
                    status=OfferingStatus.ACTIVE,
                ),
                Offering(
                    company_id=alpha.id,
                    product_id=cp200.id,
                    role=OfferingRole.MANUFACTURER,
                    country="USA",
                    status=OfferingStatus.ACTIVE,
                ),
                Offering(
                    company_id=bravo.id,
                    product_id=hv50.id,
                    role=OfferingRole.MANUFACTURER,
                    country="Germany",
                    status=OfferingStatus.ACTIVE,
                ),
            ]
        )
        await db.commit()
        return {"alpha": alpha, "bravo": bravo, "cp100": cp100, "cp200": cp200, "hv50": hv50}


# ---- 1. Cloud-Portability URL & SSL Normalization Tests ----


def test_normalize_asyncpg_url_preserves_local_docker():
    url = "postgresql+asyncpg://platform_user:secret@localhost:5432/industrial_platform"
    norm, connect_args = normalize_asyncpg_url(url, for_sqlalchemy=True)
    assert norm == url
    assert connect_args == {}


def test_normalize_asyncpg_url_handles_neon_and_rds_sslmode():
    neon = (
        "postgresql://neondb_owner:pw@ep-calm-hill-1234.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    sa_url, sa_args = normalize_asyncpg_url(neon, for_sqlalchemy=True)
    assert sa_url == "postgresql+asyncpg://neondb_owner:pw@ep-calm-hill-1234.ap-southeast-1.aws.neon.tech/neondb"
    assert sa_args == {"ssl": "require"}

    neon_pooler = (
        "postgresql://neondb_owner:pw@ep-calm-hill-1234-pooler.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    _, pooler_args = normalize_asyncpg_url(neon_pooler, for_sqlalchemy=True)
    assert pooler_args == {"ssl": "require", "statement_cache_size": 0}

    raw_dsn, raw_args = normalize_asyncpg_url(neon, for_sqlalchemy=False)
    assert raw_dsn.startswith("postgresql://")
    assert "sslmode" not in raw_dsn
    assert raw_args == {"ssl": "require"}

    parsed = parse_database_url_components(neon)
    assert parsed["host"] == "ep-calm-hill-1234.ap-southeast-1.aws.neon.tech"
    assert parsed["port"] == "5432"
    assert parsed["dbname"] == "neondb"


# ---- 2. Intent Routing & Non-Bypass Validation Unit Tests ----


def test_deterministic_intent_routing_covers_core_v2_2_workflows():
    assert classify_intent_deterministic(
        "What is the difference between ISO 5199 and API 610 centrifugal pumps?"
    ).intent == "general_qa"

    disc = classify_intent_deterministic("Find hydraulic valve manufacturers in Germany")
    assert disc.intent == "discovery"
    assert "Germany" in disc.countries
    assert "manufacturer" in disc.roles
    assert "hydraulic" in disc.search_query.lower()

    comp = classify_intent_deterministic("Research Alpha Process Pumps — verification and offerings")
    assert comp.intent == "company_intelligence"
    assert comp.entity_names == ("Alpha Process Pumps",)

    cmp_plan = classify_intent_deterministic("Compare CP100 Centrifugal Pump vs CP200 Industrial Pump")
    assert cmp_plan.intent == "comparison"
    assert len(cmp_plan.entity_names) == 2

    req = classify_intent_deterministic("I need a centrifugal pump 50 m3/h 10 bar in Germany")
    assert req.intent == "requirement_analysis"
    assert "Germany" in req.countries


@pytest.mark.asyncio
async def test_llm_intent_classifier_enforces_role_allowlist_and_falls_back_on_error():
    bad_roles_provider = _FakeProvider(
        complete_content=json.dumps(
            {
                "intent": "discovery",
                "search_query": "hydraulic valves",
                "entity_names": [],
                "country": "Germany",
                "roles": ["manufacturer", "admin_override", "drop_table"],
                "verified_only": False,
                "use_prior_context": False,
                "confidence": 0.91,
            }
        )
    )
    plan = await classify_intent("Hydraulic valve options in Germany?", provider=bad_roles_provider)
    assert plan.intent == "discovery"
    assert plan.classifier_source == "llm_validated"
    # Non-bypass invariant: invalid LLM roles stripped deterministically
    assert plan.roles == ("manufacturer",)

    failing_provider = _FakeProvider(
        complete_error=AIProviderError("Timeout", code="AI_TIMEOUT", retryable=True)
    )
    fb_plan = await classify_intent("Hydraulic valve options?", provider=failing_provider)
    assert isinstance(fb_plan, IntentPlan)
    assert fb_plan.classifier_source == "deterministic"


# ---- 3. V2.1 AI Provider Reliability Regression Tests ----


@pytest.mark.asyncio
async def test_nemotron_provider_budget_retries_and_schema_repair():
    provider = NemotronProvider(NemotronProviderConfig(api_key="test-key", max_input_tokens=10))
    with pytest.raises(AIProviderError) as exc_info:
        await provider.complete([LLMMessage(role="user", content="x" * 200)])
    assert exc_info.value.code == "AI_INPUT_TOO_LARGE"
    await provider.close()

    provider2 = NemotronProvider(NemotronProviderConfig(api_key="test-key", max_retries=2))
    resp_429 = MagicMock(status_code=429)
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {
        "choices": [{"message": {"content": '{"intent": "general_qa", "confidence": 0.9}'}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
    }
    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=[resp_429, resp_200])
    mock_client.aclose = AsyncMock()
    provider2._client = mock_client

    with patch.object(provider2, "_backoff_sleep", new_callable=AsyncMock):
        res = await provider2.complete(
            [LLMMessage(role="user", content="Explain IE4")], response_model=_SampleSchema
        )
    assert res.retry_count == 1
    assert json.loads(res.content)["intent"] == "general_qa"
    await provider2.close()


# ---- 4. End-to-End V2.2 Conversational Intelligence Integration Tests ----


@pytest.mark.asyncio
async def test_discovery_stream_emits_block_persists_and_replays_idempotently(client):
    await _seed_industrial_catalog()
    fake_provider = _FakeProvider(
        stream_chunks=["Found Bravo Hydraulics GmbH in Germany ", "supplying HV50 Hydraulic Valve."]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    assert create_resp.status_code == 201
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]
    idem_id = str(uuid.uuid4())

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token, "Idempotency-Key": idem_id},
            json={"content": "Find hydraulic valve manufacturers in Germany"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)

        # Monotonic seq ordering
        seqs = [s for s, _, _ in events]
        assert seqs == list(range(1, len(events) + 1))

        event_names = [name for _, name, _ in events]
        assert "block" in event_names
        assert event_names[-1] == "done"

        block_evt = next(data for _, name, data in events if name == "block")
        assert block_evt["type"] == "discovery"
        internal_names = [i["name"] for i in block_evt["payload"]["internal_results"]]
        assert any("Bravo Hydraulics" in n for n in internal_names)
        assert block_evt["payload"]["external_leads"] == []

        done_evt = events[-1][2]
        assert done_evt["intent"] == "discovery"
        assert done_evt["replayed"] is False

        # Verify persisted structured_blocks survive reload
        get_resp = await client.get(
            f"/api/v1/conversations/{conv_id}",
            headers={"X-Razemind-Guest-Token": guest_token},
        )
        assert get_resp.status_code == 200
        msgs = get_resp.json()["data"]["messages"]
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"
        assert msgs[1]["intent_type"] == "discovery"
        assert len(msgs[1]["structured_blocks"]) == 1
        assert msgs[1]["structured_blocks"][0]["type"] == "discovery"

        # Verify idempotent replay does NOT call LLM again
        calls_before = len(fake_provider.stream_calls)
        replay = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token, "Idempotency-Key": idem_id},
            json={"content": "Find hydraulic valve manufacturers in Germany"},
        )
        replay_events = _parse_sse(replay.text)
        assert replay_events[-1][2]["replayed"] is True
        assert any(name == "block" for _, name, _ in replay_events)
        assert len(fake_provider.stream_calls) == calls_before


@pytest.mark.asyncio
async def test_no_silent_fabrication_when_internal_empty_and_external_disabled(client):
    await _seed_industrial_catalog()
    fake_provider = _FakeProvider(
        stream_chunks=["No matching verified suppliers were found in the internal catalog."]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Find cryogenic turbine manufacturers in Antarctica"},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    block_evt = next(data for _, name, data in events if name == "block")
    assert block_evt["type"] == "discovery"
    assert block_evt["payload"]["coverage_status"] == "none"
    assert block_evt["payload"]["external_search_status"] == "disabled"
    assert block_evt["payload"]["internal_results"] == []
    assert block_evt["payload"]["external_leads"] == []
    assert "disabled" in (block_evt["payload"]["external_notice"] or "").lower()


@pytest.mark.asyncio
async def test_company_intelligence_dossier_reuses_forgex_and_hides_private_tax_fields(client):
    await _seed_industrial_catalog()
    fake_provider = _FakeProvider(
        stream_chunks=["Alpha Process Pumps is a verified USA manufacturer of CP100 and CP200 pumps."]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Research Alpha Process Pumps — verification status and offerings"},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    block_evt = next(data for _, name, data in events if name == "block")
    assert block_evt["type"] == "company_dossier"
    payload = block_evt["payload"]
    assert payload["found"] is True
    assert payload["company"]["name"] == "Alpha Process Pumps"
    assert payload["company"]["verification_status"] == "verified"
    assert len(payload["offerings"]) == 2
    assert len(payload["factories"]) == 1
    assert payload["factories"][0]["name"] == "Houston Plant 1"
    # Strict public-field boundary: private tax IDs never leaked in conversational payloads
    raw_payload = json.dumps(payload)
    assert "SECRET-TAX-123" not in raw_payload
    assert "ABCDE1234F" not in raw_payload


@pytest.mark.asyncio
async def test_product_comparison_matrix_and_missing_evidence_honesty(client):
    await _seed_industrial_catalog()
    fake_provider = _FakeProvider(
        stream_chunks=["CP200 offers higher flow (220 m3/h vs 100 m3/h); CP200 head has no verified evidence yet."]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Compare CP100 Centrifugal Pump vs CP200 Industrial Pump"},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    block_evt = next(data for _, name, data in events if name == "block")
    assert block_evt["type"] == "comparison"
    payload = block_evt["payload"]
    assert payload["entity_kind"] == "product"
    assert len(payload["entities"]) == 2

    head_row = next(r for r in payload["rows"] if r["criterion"] == "Max Head")
    # CP100 has 65 m, CP200 has no Max Head attribute -> must state "No verified evidence"
    values = list(head_row["values"].values())
    assert "65 m" in values
    assert "No verified evidence" in values


@pytest.mark.asyncio
async def test_requirement_analysis_reuses_extractor_and_gracefully_degrades_when_ai_offline(client):
    await _seed_industrial_catalog()

    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    # AI provider unavailable (None) -> catalog intelligence STILL returns structured blocks + deterministic summary!
    with patch("app.services.conversation_service.get_llm_provider", return_value=None):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "I need a centrifugal pump 100 m3/h 10 bar in USA"},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    block_types = [data["type"] for _, name, data in events if name == "block"]
    assert "requirement_summary" in block_types
    assert "discovery" in block_types
    assert events[-1][1] == "done"
    assert events[-1][2]["status"] == "completed"

    # Pure general_qa with AI offline STILL emits recoverable AI_PROVIDER_UNAVAILABLE error (V2.1 contract)
    with patch("app.services.conversation_service.get_llm_provider", return_value=None):
        qa_resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "What is the difference between ISO 5199 and API 610 pumps?"},
        )
    qa_events = _parse_sse(qa_resp.text)
    assert qa_events[-1][1] == "error"
    assert qa_events[-1][2]["code"] == "AI_PROVIDER_UNAVAILABLE"


@pytest.mark.asyncio
async def test_guest_ownership_isolation_enforced(client):
    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]

    wrong = await client.get(
        f"/api/v1/conversations/{conv_id}",
        headers={"X-Razemind-Guest-Token": "wrong-token"},
    )
    assert wrong.status_code == 404


# ---- 5. V2.2.1 Deployment Readiness: Sync URL, Redis TLS, Health Probes & Auth Rotation ----


def test_psycopg_url_normalization_and_sync_fallback():
    neon_url = (
        "postgresql://neondb_owner:pw@ep-test-1234.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    assert normalize_psycopg_url(neon_url).startswith("postgresql+psycopg://")
    assert "sslmode=require" in normalize_psycopg_url(neon_url)

    default_sync = Settings.model_fields["database_url_sync"].default
    derived = resolve_sync_database_url(
        neon_url, default_sync, default_sync_url=default_sync
    )
    assert derived.startswith("postgresql+psycopg://neondb_owner:pw@ep-test-1234")


def test_upstash_rediss_tls_compatibility_for_redis_and_arq():
    import redis.asyncio as aioredis
    from arq.connections import RedisSettings

    upstash_dsn = "rediss://default:test_token@us1-example-12345.upstash.io:6379"
    pool = aioredis.ConnectionPool.from_url(upstash_dsn, decode_responses=True)
    assert pool.connection_class.__name__ == "SSLConnection"

    arq_rs = RedisSettings.from_dsn(upstash_dsn)
    assert arq_rs.ssl is True
    assert arq_rs.host == "us1-example-12345.upstash.io"
    assert arq_rs.port == 6379


def test_production_settings_guards_reject_insecure_defaults():
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(
            environment="production",
            jwt_secret_key="dev-only-insecure-secret-change-me",
            api_cors_origins="https://razemind.vercel.app",
        )
    with pytest.raises(ValueError, match="API_CORS_ORIGINS"):
        Settings(
            environment="production",
            jwt_secret_key="a-real-random-production-secret-string-for-test-only",
            api_cors_origins="*",
        )


@pytest.mark.asyncio
async def test_health_live_and_ready_endpoints(client):
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json() == {"status": "ok"}

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"
    assert body["data"]["dependencies"]["database"]["status"] == "ok"
    assert body["data"]["dependencies"]["redis"]["status"] == "ok"

    # Simulated DB failure -> 503 Service Unavailable
    with patch(
        "app.api.v1.health.check_database",
        new=AsyncMock(return_value=("down", None, "Database unreachable")),
    ):
        degraded = await client.get("/api/v1/health/ready")
        assert degraded.status_code == 503
        assert degraded.json()["data"]["dependencies"]["database"]["status"] == "down"


@pytest.mark.asyncio
async def test_auth_register_login_refresh_rotation_and_authenticated_conversations(client):
    email = f"razemind-v221-{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongPassword123!"

    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Razemind Tester"},
    )
    assert reg.status_code == 201
    reg_data = reg.json()["data"]
    assert reg_data["access_token"]
    assert reg_data["refresh_token"]

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    refresh_tok_1 = login.json()["data"]["refresh_token"]

    # Rotate refresh token
    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_tok_1},
    )
    assert refreshed.status_code == 200
    access_tok_2 = refreshed.json()["data"]["access_token"]
    refresh_tok_2 = refreshed.json()["data"]["refresh_token"]
    assert refresh_tok_2 != refresh_tok_1

    # Reusing rotated token fails cleanly (replay protection)
    replay = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_tok_1},
    )
    assert replay.status_code == 401

    # Authenticated conversation create & history list
    conv = await client.post(
        "/api/v1/conversations",
        headers={"Authorization": f"Bearer {access_tok_2}"},
        json={"title": "Auth Cloud Readiness Check"},
    )
    assert conv.status_code == 201
    assert conv.json()["data"]["is_guest"] is False

    listed = await client.get(
        "/api/v1/conversations",
        headers={"Authorization": f"Bearer {access_tok_2}"},
    )
    assert listed.status_code == 200
    assert any(c["title"] == "Auth Cloud Readiness Check" for c in listed.json()["data"])

    # Logout revokes session
    logout = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh_tok_2},
    )
    assert logout.status_code in (200, 204)


# ---- 6. V2.2 Pre-Production Polish Regression Tests ----


class _CancellableStreamProvider(_FakeProvider):
    """Fake provider that yields partial tokens, signals readiness, and pauses until cancelled."""

    def __init__(self, chunks: list[str], reached_pause: asyncio.Event) -> None:
        super().__init__(stream_chunks=chunks)
        self.reached_pause = reached_pause
        self.closed = False

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        self.stream_calls.append(messages)
        for chunk in self.stream_chunks:
            yield LLMStreamChunk(delta=chunk)
        self.reached_pause.set()
        await asyncio.Future()  # Wait indefinitely until cancelled

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_sse_stream_cancellation_persists_interrupted_and_preserves_cancelled_error():
    """Mid-stream asyncio.CancelledError must persist INTERRUPTED status, preserve partial text,
    release the Redis idempotency lock, and re-raise CancelledError."""
    reached_pause = asyncio.Event()
    provider = _CancellableStreamProvider(
        chunks=["Partial pump ", "guidance before stop."],
        reached_pause=reached_pause,
    )
    client_msg_id = uuid.uuid4()

    async with AsyncSessionLocal() as setup_db:
        conv, _ = await conversation_service.create_conversation(setup_db)
        conv_id = conv.id

    received_frames: list[str] = []

    async def _consume_stream() -> None:
        async with AsyncSessionLocal() as stream_db:
            conv_row = (
                await stream_db.execute(
                    select(Conversation).where(Conversation.id == conv_id)
                )
            ).scalar_one()
            async for frame in conversation_service.stream_conversation_turn(
                stream_db,
                conversation=conv_row,
                content="Explain ISO 5199 cavitation margin in detail",
                client_message_id=client_msg_id,
                provider=provider,
            ):
                received_frames.append(frame)

    task = asyncio.create_task(_consume_stream())
    await asyncio.wait_for(reached_pause.wait(), timeout=5.0)
    # Give event loop one turn so yielded chunks are received by consumer
    await asyncio.sleep(0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert any("event: token" in f for f in received_frames)

    # Verify DB state from a completely fresh session
    async with AsyncSessionLocal() as verify_db:
        rows = list(
            (
                await verify_db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == conv_id,
                        ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assistant_row = rows[0]
        assert assistant_row.status == ConversationMessageStatus.INTERRUPTED
        assert assistant_row.content == "Partial pump guidance before stop."
        assert assistant_row.tool_trace.get("interrupted") is True
        assert assistant_row.tool_trace.get("cancelled") is True
        assert assistant_row.last_event_seq >= 2

    # Verify Redis idempotency lock was cleanly released on cancellation
    lock_key = f"conv:idem:{conv_id}:{client_msg_id}"
    assert await get_redis_client().get(lock_key) is None


@pytest.mark.asyncio
async def test_sse_stream_anyio_cancel_scope_and_aclose_persist_interrupted():
    """Verify both Starlette-style AnyIO task-group cancellation and generator aclose() persist INTERRUPTED."""
    # Case A: AnyIO CancelScope cancellation (exact mechanism used by Starlette StreamingResponse)
    reached_pause = asyncio.Event()
    provider_a = _CancellableStreamProvider(
        chunks=["AnyIO partial ", "chunk."],
        reached_pause=reached_pause,
    )
    async with AsyncSessionLocal() as setup_db:
        conv_a, _ = await conversation_service.create_conversation(setup_db)
        conv_a_id = conv_a.id

    async def _run_in_anyio_group() -> None:
        async with anyio.create_task_group() as tg:
            async def _stream_worker() -> None:
                async with AsyncSessionLocal() as sdb:
                    c_row = (
                        await sdb.execute(
                            select(Conversation).where(Conversation.id == conv_a_id)
                        )
                    ).scalar_one()
                    async for _frame in conversation_service.stream_conversation_turn(
                        sdb,
                        conversation=c_row,
                        content="Explain API 610 seal plans",
                        provider=provider_a,
                    ):
                        pass

            async def _disconnect_watcher() -> None:
                await reached_pause.wait()
                tg.cancel_scope.cancel()

            tg.start_soon(_stream_worker)
            tg.start_soon(_disconnect_watcher)

    await _run_in_anyio_group()

    async with AsyncSessionLocal() as verify_db:
        msg_a = (
            await verify_db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv_a_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert msg_a.status == ConversationMessageStatus.INTERRUPTED
        assert msg_a.content == "AnyIO partial chunk."
        assert msg_a.tool_trace.get("cancelled") is True

    # Case B: Early async generator aclose() (GeneratorExit at yield point)
    provider_b = _FakeProvider(stream_chunks=["First chunk ", "second chunk"])
    async with AsyncSessionLocal() as setup_db:
        conv_b, _ = await conversation_service.create_conversation(setup_db)
        conv_b_id = conv_b.id

    async with AsyncSessionLocal() as sdb:
        c_row = (
            await sdb.execute(select(Conversation).where(Conversation.id == conv_b_id))
        ).scalar_one()
        agen = conversation_service.stream_conversation_turn(
            sdb,
            conversation=c_row,
            content="Explain NPSHr vs NPSHa",
            provider=provider_b,
        )
        # Consume until first token frame, then close early
        seen_token = False
        async for frame in agen:
            if "event: token" in frame:
                seen_token = True
                break
        await agen.aclose()
        assert seen_token is True

    async with AsyncSessionLocal() as verify_db:
        msg_b = (
            await verify_db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv_b_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert msg_b.status == ConversationMessageStatus.INTERRUPTED
        assert msg_b.content == "First chunk "


def test_empty_catalog_grounding_prompt_forbids_implying_other_catalog_entries():
    """Verify grounding prompt & dynamic EMPTY CATALOG CONSTRAINT activate whenever
    internal_results=[] or found=False, and stay inactive when internal records exist."""
    assert "internal_results" in GROUNDED_INTELLIGENCE_SYSTEM_PROMPT
    assert "found" in GROUNDED_INTELLIGENCE_SYSTEM_PROMPT
    assert "in the catalog" in GROUNDED_INTELLIGENCE_SYSTEM_PROMPT

    history = [LLMMessage(role="user", content="Research Alpha Process Pumps")]

    empty_discovery = {
        "intent": "discovery",
        "discovery": {
            "query": "hydraulic valve",
            "coverage_status": "none",
            "internal_results": [],
            "external_leads": [],
        },
    }
    assert _has_internal_catalog_matches(empty_discovery) is False
    msgs_disc = build_grounded_synthesis_messages(history, empty_discovery)
    sys_disc = msgs_disc[0].content
    assert '"catalog_has_internal_matches": false' in sys_disc
    assert "EMPTY CATALOG CONSTRAINT" in sys_disc
    assert "MUST NOT claim, suggest, or imply" in sys_disc

    empty_company = {
        "intent": "company_intelligence",
        "company_dossier": {
            "found": False,
            "queried_name": "Alpha Process Pumps",
            "related_internal": [],
            "external_leads": [],
        },
    }
    assert _has_internal_catalog_matches(empty_company) is False
    msgs_comp = build_grounded_synthesis_messages(history, empty_company)
    sys_comp = msgs_comp[0].content
    assert '"catalog_has_internal_matches": false' in sys_comp
    assert "EMPTY CATALOG CONSTRAINT" in sys_comp

    found_company = {
        "intent": "company_intelligence",
        "company_dossier": {
            "found": True,
            "company": {"id": "c-1", "name": "Alpha Process Pumps"},
        },
    }
    assert _has_internal_catalog_matches(found_company) is True
    msgs_found = build_grounded_synthesis_messages(history, found_company)
    sys_found = msgs_found[0].content
    assert '"catalog_has_internal_matches": true' in sys_found
    assert "EMPTY CATALOG CONSTRAINT" not in sys_found


@pytest.mark.asyncio
async def test_empty_catalog_streams_inject_empty_catalog_constraint_into_llm_messages(client):
    """End-to-end check on an empty catalog DB: both discovery (internal_results=[]) and
    company_intelligence (found=False) must inject the empty-catalog directive into the LLM prompt."""
    fake_provider = _FakeProvider(
        stream_chunks=["No matching records currently exist in Razemind's internal catalog."]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        disc_resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Find hydraulic valve manufacturers in Germany"},
        )
        assert disc_resp.status_code == 200

        comp_resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Research Alpha Process Pumps"},
        )
        assert comp_resp.status_code == 200

    assert len(fake_provider.stream_calls) == 2
    for call_messages in fake_provider.stream_calls:
        system_msg = call_messages[0]
        assert system_msg.role == "system"
        assert '"catalog_has_internal_matches": false' in system_msg.content
        assert "EMPTY CATALOG CONSTRAINT" in system_msg.content
        assert "MUST NOT advise the user to look up specific named companies or products in the catalog" in system_msg.content


def test_requirement_summary_normalization_unwraps_requirement_fields():
    """Wrapped RequirementExtractionService dicts must normalize to flat primitives/lists and 0..1 confidence."""
    assert _normalize_requirement_certifications({"value": None, "confidence": "missing"}) == []
    assert _normalize_requirement_certifications({"value": ["ISO 9001", "API 610"], "confidence": "explicit"}) == [
        "ISO 9001",
        "API 610",
    ]
    assert _normalize_requirement_certifications({"value": "ATEX", "confidence": "explicit"}) == ["ATEX"]
    assert _normalize_requirement_certifications(["CE", "PED"]) == ["CE", "PED"]
    assert _normalize_requirement_certifications(None) == []

    assert _normalize_confidence_ratio(55) == 0.55
    assert _normalize_confidence_ratio(0.55) == 0.55
    assert _normalize_confidence_ratio(100) == 1.0
    assert _normalize_confidence_ratio(0) == 0.0


@pytest.mark.asyncio
async def test_long_procurement_prompt_emits_flat_requirement_summary_schema(client):
    """Regression test for the live client-side crash on long industrial procurement prompts:
    requirement_summary must never emit wrapped {value, confidence} dicts for certifications or 0-100 confidence."""
    founder_prompt = (
        "I need to procure an industrial centrifugal pump for a chemical processing plant.\n\n"
        "Required:\n"
        "- Flow rate: 100 m³/hr\n"
        "- Head: 65 metres\n"
        "- Fluid: corrosive chemical\n"
        "- Operating temperature: 80°C\n\n"
        "Analyse the technical requirements, identify missing specifications,\n"
        "explain suitable pump configurations, and prepare a procurement\n"
        "evaluation checklist.\n\n"
        "Clearly distinguish verified information from general engineering guidance.\n"
        "Do not invent manufacturers, products, prices or certifications."
    )
    fake_provider = _FakeProvider(
        stream_chunks=[
            "> **Note:** No verified internal catalog records matched.\n\n",
            "## General Engineering Guidance\nEvaluate ISO 5199 / API 610 metallic or lined pumps.",
        ]
    )

    create_resp = await client.post("/api/v1/conversations", json={})
    assert create_resp.status_code == 201
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    with patch("app.services.conversation_service.get_llm_provider", return_value=fake_provider):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": founder_prompt},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    req_block = next(
        data for _, name, data in events if name == "block" and data.get("type") == "requirement_summary"
    )
    payload = req_block["payload"]

    # Certifications MUST be a flat list[str], NEVER a wrapped {value, confidence} dict
    assert isinstance(payload["certifications"], list)
    assert all(isinstance(c, str) for c in payload["certifications"])

    # Confidence MUST be normalized into [0.0, 1.0] (not 55 -> 5500%)
    assert isinstance(payload["overall_confidence"], float)
    assert 0.0 <= payload["overall_confidence"] <= 1.0

    # Product type / location / category must be clean single-line strings or None (never dicts)
    for scalar_key in ("category", "product_type", "location"):
        val = payload[scalar_key]
        assert val is None or (isinstance(val, str) and "\n" not in val)

    # Explicit bullet specs from the prompt must be extracted cleanly as flat strings
    assert payload["specifications"]["Flow rate"] == "100 m³/hr"
    assert payload["specifications"]["Head"] == "65 metres"
    assert payload["specifications"]["Fluid"] == "corrosive chemical"
    assert payload["specifications"]["Operating temperature"] == "80°C"
    assert events[-1][1] == "done"

