"""Razemind V2.3 M2 — Capability-Tiered Model Selection & Provider Reliability Tests."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select

from app.ai.factory import (
    close_shared_ai_http_client,
    get_llm_provider,
    get_shared_ai_http_client,
    init_shared_ai_http_client,
    resolve_model_for_tier,
)
from app.ai.model_selector import ModelSelector
from app.ai.nemotron_provider import NemotronProvider, NemotronProviderConfig
from app.ai.protocol import AIProviderError, LLMMessage, LLMResponse, LLMStreamChunk, LLMUsage
from app.core.config import Settings
from app.db.session import AsyncSessionLocal
from app.main import app
from app.models.conversation import Conversation, ConversationMessage, ConversationMessageRole, ConversationMessageStatus
from app.services import conversation_service
from app.services.intelligence_router import classify_intent
from app.core.config import Settings
from app.main import app


@pytest.mark.skip_parent_conftest
def test_m2_1_optional_tier_config_defaults_collapse_to_nemotron_model():
    """Optional M2 tier overrides default to None and collapse cleanly to nemotron_model."""
    cfg = Settings(_env_file=None, nemotron_api_key="test-key")  # type: ignore[call-arg]
    assert cfg.enable_external_search is False
    assert cfg.ai_classifier_model is None
    assert cfg.ai_general_model is None
    assert resolve_model_for_tier(cfg, tier="lightweight") == cfg.nemotron_model
    assert resolve_model_for_tier(cfg, tier="general") == cfg.nemotron_model
    assert resolve_model_for_tier(cfg, tier="reasoning") == cfg.nemotron_model

    cfg_tiered = Settings(
        _env_file=None,  # type: ignore[call-arg]
        nemotron_api_key="test-key",
        ai_classifier_model="meta/llama-3.1-8b-instruct",
        ai_general_model="nvidia/llama-3.3-nemotron-super-49b-v1",
    )
    assert resolve_model_for_tier(cfg_tiered, tier="lightweight") == "meta/llama-3.1-8b-instruct"
    assert resolve_model_for_tier(cfg_tiered, tier="general") == "nvidia/llama-3.3-nemotron-super-49b-v1"
    assert resolve_model_for_tier(cfg_tiered, tier="reasoning") == cfg_tiered.nemotron_model


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_1_shared_httpx_pool_ownership_and_reuse():
    """Shared pool is reused across providers, preserved across provider.close(), and closed on shutdown."""
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        nemotron_api_key="test-key",
        ai_classifier_model="meta/llama-3.1-8b-instruct",
    )
    shared = init_shared_ai_http_client(cfg)
    try:
        assert get_shared_ai_http_client() is shared
        assert not shared.is_closed

        p1 = get_llm_provider(cfg, tier="lightweight", max_retries=0)
        p2 = get_llm_provider(cfg)  # backward-compatible single-arg call
        assert isinstance(p1, NemotronProvider)
        assert isinstance(p2, NemotronProvider)
        assert p1.model_name == "meta/llama-3.1-8b-instruct"
        assert p2.model_name == cfg.nemotron_model
        assert p1._get_client() is shared
        assert p2._get_client() is shared
        assert p1._owns_client is False
        assert p2._owns_client is False

        await p1.close()
        await p2.close()
        assert not shared.is_closed
    finally:
        await close_shared_ai_http_client()

    assert shared.is_closed
    assert get_shared_ai_http_client() is None

    # Without shared pool initialized, standalone provider owns and closes its client cleanly
    p_owned = get_llm_provider(cfg)
    assert isinstance(p_owned, NemotronProvider)
    assert p_owned._owns_client is True
    owned_client = p_owned._get_client()
    assert not owned_client.is_closed
    await p_owned.close()
    assert owned_client.is_closed


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_1_shared_client_sends_full_url_and_per_request_auth_headers():
    """Injected shared HTTPX client works for both complete() and stream() with per-request headers."""
    seen_requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((str(request.url), request.headers.get("Authorization", "")))
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = (
                'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            },
        )

    shared_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        provider = NemotronProvider(
            NemotronProviderConfig(
                api_key="tier-secret-key",
                base_url="https://integrate.api.nvidia.com/v1",
                model="meta/llama-3.1-8b-instruct",
            ),
            http_client=shared_client,
        )
        resp = await provider.complete([LLMMessage(role="user", content="ping")])
        assert resp.content == "pong"

        chunks = [c.delta async for c in provider.stream([LLMMessage(role="user", content="ping")])]
        assert "".join(chunks) == "OK"

        await provider.close()
        assert not shared_client.is_closed
        assert seen_requests == [
            ("https://integrate.api.nvidia.com/v1/chat/completions", "Bearer tier-secret-key"),
            ("https://integrate.api.nvidia.com/v1/chat/completions", "Bearer tier-secret-key"),
        ]
    finally:
        await shared_client.aclose()


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_1_fastapi_lifespan_initializes_and_closes_shared_ai_http_client():
    """FastAPI app lifespan initializes shared AI HTTPX client on startup and closes it on shutdown."""
    import app.main as main_mod

    assert get_shared_ai_http_client() is None
    with (
        patch.object(main_mod, "_verify_database_connection", new=AsyncMock()),
        patch.object(main_mod.settings, "enable_arq_pool", False),
        patch.object(main_mod.settings, "enable_outbox_processor", False),
    ):
        async with app.router.lifespan_context(app):
            client = get_shared_ai_http_client()
            assert client is not None
            assert not client.is_closed
    assert client.is_closed
    assert get_shared_ai_http_client() is None


# =============================================================================
# M2.2 Reliability: Bounded Retry-After for 429 / 503 & Deadline Enforcement
# =============================================================================


@pytest.mark.skip_parent_conftest
def test_m2_2_retry_after_parsing_formats_bounds_and_invalid_values():
    """Parses numeric seconds & HTTP-date, clamps negative/oversized, and ignores malformed/missing."""
    provider = NemotronProvider(
        NemotronProviderConfig(api_key="test-key", retry_after_max_seconds=10.0)
    )

    assert provider._parse_retry_after_seconds({"Retry-After": "3"}) == 3.0
    assert provider._parse_retry_after_seconds({"retry-after": "2.5"}) == 2.5
    assert provider._parse_retry_after_seconds({"Retry-After": "-5"}) == 0.0
    assert provider._parse_retry_after_seconds({"Retry-After": "120"}) == 10.0

    assert provider._parse_retry_after_seconds(None) is None
    assert provider._parse_retry_after_seconds({}) is None
    assert provider._parse_retry_after_seconds({"Retry-After": ""}) is None
    assert provider._parse_retry_after_seconds({"Retry-After": "not-a-date"}) is None
    assert provider._parse_retry_after_seconds({"Retry-After": "nan"}) is None
    assert provider._parse_retry_after_seconds({"Retry-After": "inf"}) is None

    future_4s = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=4), usegmt=True)
    parsed_future = provider._parse_retry_after_seconds({"Retry-After": future_4s})
    assert parsed_future is not None
    assert 2.0 <= parsed_future <= 5.0

    past_dt = format_datetime(datetime.now(timezone.utc) - timedelta(seconds=30), usegmt=True)
    assert provider._parse_retry_after_seconds({"Retry-After": past_dt}) == 0.0

    far_future = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=300), usegmt=True)
    assert provider._parse_retry_after_seconds({"Retry-After": far_future}) == 10.0


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_2_http_429_and_503_retry_within_deadline_honors_retry_after():
    """HTTP 429 and 503 with Retry-After fitting deadline sleep >= Retry-After and succeed on retry."""
    for status_code in (429, 503):
        calls = 0

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(status_code, headers={"Retry-After": "3"})
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": f"ok-{status_code}"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        sleep_calls: list[float] = []

        async def fake_sleep(delay: float) -> None:
            sleep_calls.append(delay)

        try:
            provider = NemotronProvider(
                NemotronProviderConfig(
                    api_key="test-key",
                    max_retries=1,
                    total_timeout_seconds=10.0,
                    retry_after_max_seconds=10.0,
                ),
                http_client=client,
            )
            with patch("app.ai.nemotron_provider.asyncio.sleep", side_effect=fake_sleep):
                resp = await provider.complete([LLMMessage(role="user", content="ping")])
            assert resp.content == f"ok-{status_code}"
            assert resp.retry_count == 1
            assert calls == 2
            assert len(sleep_calls) == 1
            assert sleep_calls[0] >= 3.0
            assert provider.last_complete_metrics is not None
            assert provider.last_complete_metrics.retry_count == 1
        finally:
            await client.aclose()


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_2_retry_after_exceeding_deadline_fails_fast_without_sleeping():
    """When Retry-After exceeds remaining deadline, provider fails fast without sleeping (complete & stream)."""
    for status_code, expected_code in ((429, "AI_RATE_LIMITED"), (503, "AI_PROVIDER_UNAVAILABLE")):
        calls = 0

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(status_code, headers={"Retry-After": "8"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        sleep_calls: list[float] = []

        async def fake_sleep(delay: float) -> None:
            sleep_calls.append(delay)

        try:
            provider = NemotronProvider(
                NemotronProviderConfig(
                    api_key="test-key",
                    max_retries=1,
                    total_timeout_seconds=4.0,
                    retry_after_max_seconds=10.0,
                ),
                http_client=client,
            )
            with patch("app.ai.nemotron_provider.asyncio.sleep", side_effect=fake_sleep):
                with pytest.raises(AIProviderError) as exc_info:
                    await provider.complete([LLMMessage(role="user", content="ping")])
            assert exc_info.value.code == expected_code
            assert exc_info.value.status_code == status_code
            assert exc_info.value.retry_after_seconds == 8.0
            assert calls == 1
            assert sleep_calls == []

            calls = 0
            with patch("app.ai.nemotron_provider.asyncio.sleep", side_effect=fake_sleep):
                with pytest.raises(AIProviderError) as stream_exc:
                    async for _ in provider.stream([LLMMessage(role="user", content="ping")]):
                        pass
            assert stream_exc.value.code == expected_code
            assert stream_exc.value.retry_after_seconds == 8.0
            assert calls == 1
            assert sleep_calls == []
        finally:
            await client.aclose()


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_2_cancellation_during_retry_wait_propagates_cleanly():
    """asyncio.CancelledError during Retry-After sleep propagates immediately and keeps retry metrics."""
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        provider = NemotronProvider(
            NemotronProviderConfig(
                api_key="test-key",
                max_retries=1,
                total_timeout_seconds=15.0,
            ),
            http_client=client,
        )

        async def cancel_sleep(_delay: float) -> None:
            raise asyncio.CancelledError()

        with patch("app.ai.nemotron_provider.asyncio.sleep", side_effect=cancel_sleep):
            with pytest.raises(asyncio.CancelledError):
                await provider.complete([LLMMessage(role="user", content="ping")])
        assert provider.last_complete_metrics is not None
        assert provider.last_complete_metrics.retry_count == 0
        assert provider.last_complete_metrics.attempts_made == 1
    finally:
        await client.aclose()


# =============================================================================
# M2.3 Usage Telemetry: stream_options, Stage-1 & Stage-2 Capture, No Fabrication
# =============================================================================


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_3_stream_options_payload_and_final_chunk_usage_parsing():
    """stream_options={'include_usage': True} sent iff enabled; final SSE chunk usage parsed; malformed ignored."""
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(body)
        sse = (
            'data: {"choices":[{"delta":{"content":"Hello "},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"world"},"finish_reason":"stop"}],"usage":{"prompt_tokens":12,"completion_tokens":4,"total_tokens":16}}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":4,"total_tokens":16}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        # 1. Enabled (default)
        p_on = NemotronProvider(
            NemotronProviderConfig(api_key="test-key", include_stream_usage=True),
            http_client=client,
        )
        chunks = [c async for c in p_on.stream([LLMMessage(role="user", content="hi")])]
        assert seen_payloads[0]["stream_options"] == {"include_usage": True}
        assert chunks[-1].usage == LLMUsage(prompt_tokens=12, completion_tokens=4, total_tokens=16)

        # 2. Disabled
        p_off = NemotronProvider(
            NemotronProviderConfig(api_key="test-key", include_stream_usage=False),
            http_client=client,
        )
        _ = [c async for c in p_off.stream([LLMMessage(role="user", content="hi")])]
        assert "stream_options" not in seen_payloads[1]

        # 3. Malformed usage does not break streaming and yields None usage
        assert NemotronProvider._parse_usage_obj({"prompt_tokens": "not-an-int"}) is None
        assert NemotronProvider._parse_usage_obj({"prompt_tokens": -1, "completion_tokens": 2, "total_tokens": 1}) is None
        assert NemotronProvider._parse_usage_obj({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}) is None
        assert NemotronProvider._parse_usage_obj(None) is None
    finally:
        await client.aclose()


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_m2_3_stage1_completion_usage_captured_or_explicitly_none():
    """classify_intent exposes actual Stage-1 LLMUsage on IntentPlan and keeps missing usage as None."""
    class _UsageSpy:
        def __init__(self, usage: LLMUsage) -> None:
            self._usage = usage
        async def complete(self, messages, **_kw) -> LLMResponse:
            return LLMResponse(
                content='{"intent":"discovery","search_query":"valves","confidence":0.9}',
                model="mock-model",
                provider="nemotron",
                usage=self._usage,
            )

    plan_with = await classify_intent(
        "Hydraulic valve options in Germany?",
        provider=_UsageSpy(LLMUsage(prompt_tokens=45, completion_tokens=18, total_tokens=63)),
    )
    assert plan_with.classifier_usage == LLMUsage(prompt_tokens=45, completion_tokens=18, total_tokens=63)

    plan_missing = await classify_intent(
        "Hydraulic valve options in Germany?",
        provider=_UsageSpy(LLMUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)),
    )
    assert plan_missing.classifier_usage is None


@pytest.mark.asyncio
async def test_m2_3_stage1_and_stage2_usage_persisted_without_double_counting_or_fabrication():
    """Persists Stage-1 + Stage-2 separately & combined in tool_trace['usage']; retains on cancel; never fabricates."""
    class _DualUsageProvider:
        def __init__(self, *, emit_usage: bool = True, cancel_after_first: bool = False) -> None:
            self.emit_usage = emit_usage
            self.cancel_after_first = cancel_after_first
        @property
        def provider_name(self) -> str:
            return "nemotron"
        @property
        def model_name(self) -> str:
            return "nvidia/nemotron-3-ultra-550b-a55b"
        async def complete(self, messages, **_kw) -> LLMResponse:
            return LLMResponse(
                content='{"intent":"general_qa","search_query":"contract","confidence":0.9}',
                model=self.model_name,
                provider=self.provider_name,
                usage=LLMUsage(prompt_tokens=40, completion_tokens=12, total_tokens=52)
                if self.emit_usage
                else LLMUsage(),
            )
        async def stream(self, messages, **_kw) -> AsyncIterator[LLMStreamChunk]:
            if self.emit_usage:
                # Cumulative usage repeated across chunks must NOT double-count Stage-2
                yield LLMStreamChunk(delta="Part 1. ", usage=LLMUsage(prompt_tokens=100, completion_tokens=5, total_tokens=105))
                yield LLMStreamChunk(delta="Part 2.", finish_reason="stop", usage=LLMUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120))
            else:
                yield LLMStreamChunk(delta="No usage.", finish_reason="stop")
        async def close(self) -> None:
            return None

    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M2.3 Usage Test")
        conv_id = conv.id

    # 1. Both Stage-1 & Stage-2 report usage -> combined without double-counting
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        async for _ in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="How should I evaluate a vendor contract?",
            provider=_DualUsageProvider(emit_usage=True),
        ):
            pass

    async with AsyncSessionLocal() as db:
        msg1 = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg1.status == ConversationMessageStatus.COMPLETED
    assert msg1.tool_trace["usage"] == {
        "prompt_tokens": 140,
        "completion_tokens": 32,
        "total_tokens": 172,
        "stages": {
            "classification": {"prompt_tokens": 40, "completion_tokens": 12, "total_tokens": 52},
            "synthesis": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        },
    }

    # 2. Missing usage -> stays empty {} (never fabricated)
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        async for _ in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="How should I evaluate a vendor contract?",
            provider=_DualUsageProvider(emit_usage=False),
        ):
            pass

    async with AsyncSessionLocal() as db:
        msg2 = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg2.status == ConversationMessageStatus.COMPLETED
    assert msg2.tool_trace["usage"] == {}

    # 3. Cancelled mid-stream retains Stage-1 + partial Stage-2 usage reported before cancel
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        gen = conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="How should I evaluate a vendor contract?",
            provider=_DualUsageProvider(emit_usage=True),
        )
        try:
            async for frame in gen:
                if "event: token" in frame:
                    await gen.athrow(asyncio.CancelledError())
        except asyncio.CancelledError:
            pass

    async with AsyncSessionLocal() as db:
        msg3 = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg3.status == ConversationMessageStatus.INTERRUPTED
    assert msg3.tool_trace["usage"] == {
        "prompt_tokens": 140,
        "completion_tokens": 17,
        "total_tokens": 157,
        "stages": {
            "classification": {"prompt_tokens": 40, "completion_tokens": 12, "total_tokens": 52},
            "synthesis": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105},
        },
    }


# =============================================================================
# M2.4 Model Selection: ModelSelector Policy, Tier 1-3, Pre-Token Fallback
# =============================================================================


@pytest.mark.skip_parent_conftest
def test_m2_4_model_selector_policy_and_single_model_collapse():
    """ModelSelector routes by complexity, evidence & deadline and collapses cleanly in single-model mode."""
    cfg_single = Settings(_env_file=None, nemotron_api_key="test-key")  # type: ignore[call-arg]
    cls_single = ModelSelector.select_classifier_policy(cfg_single)
    assert cls_single.tier == "lightweight"
    assert cls_single.tier_number == 1
    assert cls_single.max_retries == 0
    assert cls_single.mode == "single_model"
    assert cls_single.model == cfg_single.nemotron_model

    syn_single = ModelSelector.select_synthesis_policy(
        cfg_single, intent="general_qa", raw_text="What is a steam generator?"
    )
    assert syn_single.mode == "single_model"
    assert syn_single.model == cfg_single.nemotron_model
    assert syn_single.allow_fallback is False

    # Capability-tiered config
    cfg_tiered = Settings(
        _env_file=None,  # type: ignore[call-arg]
        nemotron_api_key="test-key",
        ai_classifier_model="meta/llama-3.1-8b-instruct",
        ai_general_model="nvidia/llama-3.3-nemotron-super-49b-v1",
    )
    cls_tiered = ModelSelector.select_classifier_policy(cfg_tiered)
    assert cls_tiered.mode == "capability_tiered"
    assert cls_tiered.tier == "lightweight"
    assert cls_tiered.tier_number == 1
    assert cls_tiered.max_retries == 0
    assert cls_tiered.model == "meta/llama-3.1-8b-instruct"

    # Straightforward general_qa & simple grounded lookup -> Tier 2 (NOT hardcoded to Tier 3)
    d_qa = ModelSelector.select_synthesis_policy(
        cfg_tiered, intent="general_qa", raw_text="What is cavitation?"
    )
    assert d_qa.tier == "general"
    assert d_qa.tier_number == 2
    assert d_qa.mode == "capability_tiered"
    assert d_qa.model == "nvidia/llama-3.3-nemotron-super-49b-v1"

    d_simple_company = ModelSelector.select_synthesis_policy(
        cfg_tiered,
        intent="company_intelligence",
        raw_text="Where is Alpha Process Pumps located?",
        has_grounded_blocks=True,
        evidence_count=2,
    )
    assert d_simple_company.tier == "general"
    assert d_simple_company.tier_number == 2

    # Dense evidence synthesis (>=4 items) -> discretionary Tier 3 (allows Tier 2 fallback)
    d_dense = ModelSelector.select_synthesis_policy(
        cfg_tiered,
        intent="discovery",
        raw_text="Find verified pump suppliers in Germany",
        has_grounded_blocks=True,
        evidence_count=5,
    )
    assert d_dense.tier == "reasoning"
    assert d_dense.tier_number == 3
    assert d_dense.requires_tier3 is False
    assert d_dense.allow_fallback is True
    assert d_dense.fallback_tier == "general"

    # Tight remaining deadline (<8s) on discretionary dense synthesis -> selects Tier 2 directly
    d_tight = ModelSelector.select_synthesis_policy(
        cfg_tiered,
        intent="discovery",
        raw_text="Find verified pump suppliers in Germany",
        has_grounded_blocks=True,
        evidence_count=5,
        remaining_deadline_seconds=4.0,
    )
    assert d_tight.tier == "general"
    assert d_tight.tier_number == 2
    assert d_tight.reason == "tight_deadline_tier2"

    # Mandatory Tier 3: requirement_analysis / complex trade-offs -> never silently downgraded
    d_req = ModelSelector.select_synthesis_policy(
        cfg_tiered,
        intent="requirement_analysis",
        raw_text="Need API 610 centrifugal pump 120 m3/h at 80m head",
        has_grounded_blocks=True,
        evidence_count=3,
    )
    assert d_req.tier == "reasoning"
    assert d_req.tier_number == 3
    assert d_req.requires_tier3 is True
    assert d_req.allow_fallback is False


@pytest.mark.asyncio
async def test_m2_4_stage1_tier1_zero_retries_stage2_tier2_and_tier0_preserved():
    """Factory path uses Tier 1 (max_retries=0) for Stage-1, Tier 2 for ordinary Stage-2, and Tier 0 untouched."""
    cfg_tiered = Settings(
        _env_file=None,  # type: ignore[call-arg]
        nemotron_api_key="test-key",
        ai_classifier_model="meta/llama-3.1-8b-instruct",
        ai_general_model="nvidia/llama-3.3-nemotron-super-49b-v1",
        nemotron_model="nvidia/nemotron-3-ultra-550b-a55b",
    )

    class _FakeTierProvider:
        def __init__(self, tier: str, max_retries: int | None) -> None:
            self.tier = tier
            self.max_retries = max_retries
        @property
        def provider_name(self) -> str:
            return "nemotron"
        @property
        def model_name(self) -> str:
            return {
                "lightweight": "meta/llama-3.1-8b-instruct",
                "general": "nvidia/llama-3.3-nemotron-super-49b-v1",
                "reasoning": "nvidia/nemotron-3-ultra-550b-a55b",
            }[self.tier]
        async def complete(self, messages, **_kw) -> LLMResponse:
            return LLMResponse(
                content='{"intent":"general_qa","search_query":"vendor contract","confidence":0.9}',
                model=self.model_name,
                provider=self.provider_name,
                usage=LLMUsage(prompt_tokens=20, completion_tokens=8, total_tokens=28),
            )
        async def stream(self, messages, **_kw) -> AsyncIterator[LLMStreamChunk]:
            yield LLMStreamChunk(delta="Tier 2 guidance.", finish_reason="stop", usage=LLMUsage(prompt_tokens=50, completion_tokens=10, total_tokens=60))
        async def close(self) -> None:
            return None

    created_calls: list[tuple[str, int | None]] = []

    def fake_factory(_settings=None, *, tier="reasoning", max_retries=None):
        created_calls.append((tier, max_retries))
        return _FakeTierProvider(tier, max_retries)

    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M2.4 Tiered Flow")
        conv_id = conv.id

    # 1. Tier 0 fast-path ("Hi") makes zero factory/LLM calls
    with (
        patch("app.services.conversation_service.get_settings", return_value=cfg_tiered),
        patch("app.services.conversation_service.get_llm_provider", side_effect=fake_factory),
    ):
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(db, c_row, content="Hi"):
                pass
    assert created_calls == []

    # 2. Ambiguous general_qa uses Tier 1 (max_retries=0) for Stage-1 and Tier 2 for Stage-2
    with (
        patch("app.services.conversation_service.get_settings", return_value=cfg_tiered),
        patch("app.services.conversation_service.get_llm_provider", side_effect=fake_factory),
    ):
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(
                db, c_row, content="How should I evaluate a vendor contract?"
            ):
                pass

    assert created_calls == [("lightweight", 0), ("general", cfg_tiered.ai_max_retries)]
    async with AsyncSessionLocal() as db:
        msg = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg.tool_trace["model_selection"] == {
        "mode": "capability_tiered",
        "tier": 2,
        "capability_tier": "general",
        "provider": "nemotron",
        "model": "nvidia/llama-3.3-nemotron-super-49b-v1",
        "classifier_model": "meta/llama-3.1-8b-instruct",
        "synthesis_model": "nvidia/llama-3.3-nemotron-super-49b-v1",
        "reason": "general_qa_synthesis",
        "fallback_used": False,
        "fallback_reason": None,
    }


@pytest.mark.asyncio
async def test_m2_4_pre_token_tier3_to_tier2_fallback_and_strict_no_post_token_or_required_tier3_downgrade():
    """Allows 1 pre-token Tier 3->Tier 2 fallback on discretionary tasks; blocks post-token & mandatory Tier 3 downgrade."""
    cfg_tiered = Settings(
        _env_file=None,  # type: ignore[call-arg]
        nemotron_api_key="test-key",
        ai_classifier_model="meta/llama-3.1-8b-instruct",
        ai_general_model="nvidia/llama-3.3-nemotron-super-49b-v1",
        nemotron_model="nvidia/nemotron-3-ultra-550b-a55b",
    )

    class _FallbackScenarioProvider:
        def __init__(self, tier: str, mode: str) -> None:
            self.tier = tier
            self.mode = mode
        @property
        def provider_name(self) -> str:
            return "nemotron"
        @property
        def model_name(self) -> str:
            return {
                "lightweight": "meta/llama-3.1-8b-instruct",
                "general": "nvidia/llama-3.3-nemotron-super-49b-v1",
                "reasoning": "nvidia/nemotron-3-ultra-550b-a55b",
            }[self.tier]
        async def complete(self, messages, **_kw) -> LLMResponse:
            return LLMResponse(
                content='{"intent":"general_qa","search_query":"multi part","confidence":0.9}',
                model=self.model_name,
                provider=self.provider_name,
            )
        async def stream(self, messages, **_kw) -> AsyncIterator[LLMStreamChunk]:
            if self.tier == "reasoning":
                if self.mode == "pre_token_429":
                    raise AIProviderError("429", code="AI_RATE_LIMITED", retryable=True, status_code=429)
                if self.mode == "post_token_429":
                    yield LLMStreamChunk(delta="Partial Tier 3 token. ")
                    raise AIProviderError("mid-stream 429", code="AI_RATE_LIMITED", retryable=True, status_code=429)
            yield LLMStreamChunk(delta="Tier 2 recovered response.", finish_reason="stop")
        async def close(self) -> None:
            return None

    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M2.4 Fallback Test")
        conv_id = conv.id

    # Long multi-part general_qa triggers discretionary Tier 3 (allow_fallback=True)
    long_multi_part = (
        "Can you explain how centrifugal pump cavitation works in industrial cooling loops? "
        "And what maintenance inspections should plant operators perform monthly across suction piping, "
        "strainers, mechanical seals, and bearing housings to prevent premature wear?"
    )

    # 1. Pre-token Tier 3 429 falls back once to Tier 2 and records fallback telemetry
    calls_1: list[str] = []
    def factory_pre(_s=None, *, tier="reasoning", max_retries=None):
        calls_1.append(tier)
        return _FallbackScenarioProvider(tier, "pre_token_429")

    with (
        patch("app.services.conversation_service.get_settings", return_value=cfg_tiered),
        patch("app.services.conversation_service.get_llm_provider", side_effect=factory_pre),
    ):
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(db, c_row, content=long_multi_part):
                pass

    assert calls_1 == ["lightweight", "reasoning", "general"]
    async with AsyncSessionLocal() as db:
        msg_pre = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg_pre.status == ConversationMessageStatus.COMPLETED
    assert msg_pre.content == "Tier 2 recovered response."
    assert msg_pre.tool_trace["fallback_used"] is True
    assert msg_pre.tool_trace["fallback_reason"] == "tier3_to_tier2:AI_RATE_LIMITED"
    assert msg_pre.tool_trace["error_code"] == "AI_RATE_LIMITED"
    assert msg_pre.tool_trace["model_selection"]["tier"] == 2
    assert msg_pre.tool_trace["model_selection"]["fallback_used"] is True

    # 2. Post-token Tier 3 failure NEVER falls back to Tier 2 and persists INTERRUPTED partial response
    calls_2: list[str] = []
    def factory_post(_s=None, *, tier="reasoning", max_retries=None):
        calls_2.append(tier)
        return _FallbackScenarioProvider(tier, "post_token_429")

    with (
        patch("app.services.conversation_service.get_settings", return_value=cfg_tiered),
        patch("app.services.conversation_service.get_llm_provider", side_effect=factory_post),
    ):
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(db, c_row, content=long_multi_part):
                pass

    assert calls_2 == ["lightweight", "reasoning"]
    async with AsyncSessionLocal() as db:
        msg_post = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg_post.status == ConversationMessageStatus.INTERRUPTED
    assert msg_post.content == "Partial Tier 3 token. "
    assert msg_post.tool_trace.get("fallback_used") is False

    # 3. Mandatory Tier 3 task ("trade-offs" / requirement_analysis) NEVER downgrades to Tier 2
    calls_3: list[str] = []
    def factory_req(_s=None, *, tier="reasoning", max_retries=None):
        calls_3.append(tier)
        return _FallbackScenarioProvider(tier, "pre_token_429")

    with (
        patch("app.services.conversation_service.get_settings", return_value=cfg_tiered),
        patch("app.services.conversation_service.get_llm_provider", side_effect=factory_req),
    ):
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(
                db,
                c_row,
                content="Evaluate the engineering trade-offs between API 610 OH2 and BB2 pumps",
            ):
                pass

    assert calls_3 == ["lightweight", "reasoning"]
    async with AsyncSessionLocal() as db:
        msg_req = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg_req.status == ConversationMessageStatus.FAILED
    assert msg_req.tool_trace["error_code"] == "AI_RATE_LIMITED"
    assert msg_req.tool_trace.get("fallback_used") is False


@pytest.mark.skip_parent_conftest
def test_m2_def01_resolve_llm_provider_preserves_legacy_1arg_and_propagates_internal_errors():
    """M2-DEF-01: Signature adapter supports 1-arg get_llm_provider(settings) without masking internal TypeError."""
    sentinel = object()
    seen_args: list[object] = []

    def legacy_factory(cfg=None):
        seen_args.append(cfg)
        return sentinel

    cfg = Settings(_env_file=None, nemotron_api_key="test-key")  # type: ignore[call-arg]
    with patch("app.services.conversation_service.get_llm_provider", legacy_factory):
        res = conversation_service._resolve_llm_provider(
            cfg, tier="lightweight", max_retries=0
        )
    assert res is sentinel
    assert seen_args == [cfg]

    # Internal TypeError inside a tier-aware factory MUST NOT be swallowed or retried
    calls = 0

    def broken_factory(_cfg=None, *, tier="reasoning", max_retries=None):
        nonlocal calls
        calls += 1
        raise TypeError("internal factory bug")

    with patch("app.services.conversation_service.get_llm_provider", broken_factory):
        with pytest.raises(TypeError, match="internal factory bug"):
            conversation_service._resolve_llm_provider(
                cfg, tier="lightweight", max_retries=0
            )
    assert calls == 1
