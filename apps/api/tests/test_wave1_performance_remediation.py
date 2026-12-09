"""Razemind V2.3 Wave 1 Performance Remediation Tests.

Covers:
1. Deterministic conversational fast path (greetings, acknowledgements, closings) -> zero NVIDIA calls.
2. Unnecessary Stage-1 LLM classification elimination for ordinary questions while retaining
   LLM classification on genuinely ambiguous queries and preserving discovery/evidence workflows.
3. Bounded retries, single total request deadline, bounded schema repair, and streaming
   connection/header timeout enforcement without unsafe retry after partial tokens.
4. Typed timeout & upstream failure classification (connect/read/write/pool/total_deadline/upstream).
5. Stage-level telemetry in tool_trace and structured logs (without secrets or user prompt text).
6. End-to-end SSE persistence, idempotency replay, cancellation/interruption on DB + Redis.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import anyio
import httpx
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
from app.db.redis_client import get_redis_client
from app.db.session import AsyncSessionLocal
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.services import conversation_service
from app.services.discovery_service import (
    CoverageAssessment,
    DiscoveryServiceResult,
    ExternalSearchResult,
    ExternalSearchStatus,
    InternalCoverageStatus,
)
from app.services.intelligence_router import (
    _has_non_standard_model_or_named_entity,
    classify_intent,
    classify_intent_deterministic,
    match_conversational_fast_path,
)


class _StrictSchema(BaseModel):
    intent: str
    confidence: float


class _TrackingProvider:
    """Mock LLMProvider tracking complete/stream invocations without hitting NVIDIA APIs."""

    def __init__(
        self,
        *,
        stream_chunks: list[str] | None = None,
        complete_content: str | None = None,
        complete_delay_s: float = 0.0,
        stream_error: AIProviderError | None = None,
    ) -> None:
        self.stream_chunks = stream_chunks or ["Engineering ", "guidance ", "ready."]
        self.complete_content = (
            complete_content or '{"intent": "discovery", "search_query": "valves", "confidence": 0.9}'
        )
        self.complete_delay_s = complete_delay_s
        self.stream_error = stream_error
        self.complete_calls: list[list[LLMMessage]] = []
        self.stream_calls: list[list[LLMMessage]] = []

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return "nvidia/nemotron-3-ultra-550b-a55b"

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
        if self.complete_delay_s > 0:
            await asyncio.sleep(self.complete_delay_s)
        return LLMResponse(
            content=self.complete_content,
            model=self.model_name,
            provider=self.provider_name,
            usage=LLMUsage(prompt_tokens=15, completion_tokens=12, total_tokens=27),
            latency_ms=10,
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
            usage=LLMUsage(prompt_tokens=25, completion_tokens=12, total_tokens=37),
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


# ---- 1 & 2. Fast Path Matching & Intent Classification Elimination ----


@pytest.mark.skip_parent_conftest
def test_fast_path_matcher_accepts_standalone_greetings_acks_closings_only():
    for greeting in ("Hi", "hello", "Hey!", "Hey there", "Good morning", "Hi Razemind!"):
        assert match_conversational_fast_path(greeting) == "greeting"

    for ack in ("Thanks", "Thank you!", "Okay", "Ok.", "Got it", "Sounds good", "Understood"):
        assert match_conversational_fast_path(ack) == "acknowledgement"

    for closing in ("Bye", "Goodbye!", "See you later", "Take care", "Thanks, bye"):
        assert match_conversational_fast_path(closing) == "closing"

    # Must NEVER classify genuine questions or tasks as fast path
    for non_fast_path in (
        "Hi, what is a steam generator?",
        "Hey find pump manufacturers in India",
        "Okay, compare them now",
        "Thanks, can you check ISO 5199?",
        "What is a steam generator?",
        "Ok?",
        "Hi?",
        "Find steam generator manufacturers in India",
        "Compare these companies using verified evidence",
    ):
        assert match_conversational_fast_path(non_fast_path) is None


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_classification_routing_avoids_unnecessary_llm_calls_and_preserves_workflows():
    provider = _TrackingProvider()

    # Greetings -> deterministic fast path, 0 LLM calls
    greet_plan = await classify_intent("Hi", provider=provider)
    assert greet_plan.intent == "general_qa"
    assert greet_plan.fast_path_kind == "greeting"
    assert greet_plan.classifier_source == "deterministic"
    assert len(provider.complete_calls) == 0

    # Ordinary conceptual questions -> deterministic general_qa, 0 LLM classifier calls
    for question in (
        "What is a steam generator?",
        "How does a centrifugal pump work?",
        "Why is NPSHa important in chemical pumping?",
        "Can you explain cavitation in valves?",
        "Hi, what is a steam generator?",
    ):
        # Wait: only strip leading greeting if needed? Note "What is..." matches directly;
        # let's check "Hi, what is a steam generator?" -> does not hit fast path!
        q_plan = await classify_intent(question, provider=provider)
        assert q_plan.fast_path_kind is None
        assert q_plan.intent == "general_qa"

    # All direct conceptual questions must produce 0 Stage-1 LLM calls
    provider_direct = _TrackingProvider()
    for q in (
        "What is a steam generator?",
        "How does a centrifugal pump work?",
        "Why is NPSHa important in chemical pumping?",
        "Can you explain cavitation in valves?",
    ):
        plan = await classify_intent(q, provider=provider_direct)
        assert plan.intent == "general_qa"
        assert plan.confidence >= 0.85
    assert len(provider_direct.complete_calls) == 0

    # Discovery request -> deterministic discovery workflow, 0 classifier calls
    disc_plan = await classify_intent(
        "Find steam generator manufacturers in India", provider=provider_direct
    )
    assert disc_plan.intent == "discovery"
    assert "India" in disc_plan.countries
    assert "manufacturer" in disc_plan.roles
    assert len(provider_direct.complete_calls) == 0

    # Evidence-driven comparison with prior context -> deterministic comparison workflow
    comp_plan = await classify_intent(
        "Compare these companies using verified evidence",
        context_state={"referenced_company_ids": ["c1", "c2"]},
        provider=provider_direct,
    )
    assert comp_plan.intent == "comparison"
    assert comp_plan.use_prior_context is True
    assert len(provider_direct.complete_calls) == 0

    # Genuinely ambiguous industrial query STILL uses bounded LLM classifier
    ambig_plan = await classify_intent(
        "Hydraulic valve options in Germany?", provider=provider_direct
    )
    assert len(provider_direct.complete_calls) == 1
    assert ambig_plan.classifier_source == "llm_validated"


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_intent_classifier_timeout_falls_back_within_tight_budget():
    slow_provider = _TrackingProvider(complete_delay_s=2.0)
    t0 = time.perf_counter()
    plan = await classify_intent(
        "Hydraulic valve options in Germany?",
        provider=slow_provider,
        timeout_seconds=0.1,
    )
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.6
    assert plan.classifier_source == "deterministic"
    assert plan.classifier_error_code == "AI_INTENT_TIMEOUT"
    assert plan.classifier_failure_category == "intent_timeout"


# ---- 3, 4, 9, 10, 11. End-to-End Fast Path, Genuine Questions, Replay, Cancellation & Telemetry ----


@pytest.mark.asyncio
async def test_greetings_and_acknowledgements_make_zero_nvidia_calls_and_replay_idempotently(
    client, caplog
):
    create_resp = await client.post("/api/v1/conversations", json={})
    assert create_resp.status_code == 201
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    tracking_provider = _TrackingProvider()
    idem_key = str(uuid.uuid4())

    with (
        patch(
            "app.services.conversation_service.get_llm_provider",
            return_value=tracking_provider,
        ) as mock_factory,
        patch(
            "app.services.conversation_service.execute_intelligence_plan",
            new=AsyncMock(),
        ) as mock_exec,
    ):
        # Greeting ("Hi")
        r_hi = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token, "Idempotency-Key": idem_key},
            json={"content": "Hi"},
        )
        assert r_hi.status_code == 200
        hi_events = _parse_sse(r_hi.text)
        assert [s for s, _, _ in hi_events] == list(range(1, len(hi_events) + 1))
        assert hi_events[-1][1] == "done"
        assert hi_events[-1][2]["status"] == "completed"
        assert hi_events[-1][2]["replayed"] is False

        # Acknowledgement ("Thanks") and closing ("Bye")
        for ack_text in ("Thanks", "Okay", "Got it", "Bye"):
            r_ack = await client.post(
                f"/api/v1/conversations/{conv_id}/messages/stream",
                headers={"X-Razemind-Guest-Token": guest_token},
                json={"content": ack_text},
            )
            assert r_ack.status_code == 200
            ack_events = _parse_sse(r_ack.text)
            assert ack_events[-1][1] == "done"

        # Idempotent replay on same Idempotency-Key
        r_replay = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token, "Idempotency-Key": idem_key},
            json={"content": "Hi"},
        )
        assert r_replay.status_code == 200
        replay_events = _parse_sse(r_replay.text)
        assert replay_events[-1][1] == "done"
        assert replay_events[-1][2]["replayed"] is True

    # Zero provider factory instantiations, zero complete/stream calls, zero tool calls
    assert mock_factory.call_count == 0
    assert len(tracking_provider.complete_calls) == 0
    assert len(tracking_provider.stream_calls) == 0
    assert mock_exec.await_count == 0

    # Verify DB persistence & telemetry
    async with AsyncSessionLocal() as db:
        msgs = list(
            (
                await db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == uuid.UUID(conv_id),
                        ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                    )
                    .order_by(ConversationMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert len(msgs) == 5
        first = msgs[0]
        assert first.status == ConversationMessageStatus.COMPLETED
        assert first.tool_trace["fast_path"] is True
        assert first.tool_trace["fast_path_kind"] == "greeting"
        assert first.tool_trace["classifier_source"] == "deterministic"
        assert first.tool_trace["model_selection"]["mode"] == "deterministic_fast_path"
        assert first.tool_trace["retry_count"] == 0
        assert first.tool_trace["failure_category"] is None
        assert "total_request_duration_ms" in first.tool_trace["stage_timings_ms"]
        assert msgs[1].tool_trace["fast_path_kind"] == "acknowledgement"
        assert msgs[4].tool_trace["fast_path_kind"] == "closing"


@pytest.mark.asyncio
async def test_genuine_question_and_discovery_route_properly_with_stage_telemetry(client):
    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    qa_provider = _TrackingProvider(
        stream_chunks=["A steam generator converts water ", "into pressurized steam."]
    )

    with patch("app.services.conversation_service.get_llm_provider", return_value=qa_provider):
        resp_qa = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "What is a steam generator?"},
        )
    assert resp_qa.status_code == 200
    qa_events = _parse_sse(resp_qa.text)
    assert qa_events[-1][1] == "done"
    assert len(qa_provider.complete_calls) == 0  # No unnecessary LLM classification!
    assert len(qa_provider.stream_calls) == 1  # Sent through normal answer stream!

    # Discovery request still calls discovery_service.discover
    disc_provider = _TrackingProvider(
        stream_chunks=["Catalog search completed for Indian steam generator manufacturers."]
    )
    empty_disc = DiscoveryServiceResult(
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
            reason="Empty test DB",
        ),
        external_search=ExternalSearchResult(
            status=ExternalSearchStatus.SKIPPED,
            candidates=[],
            error="External search disabled",
        ),
        applied_filters={"country": "India"},
    )
    with (
        patch("app.services.conversation_service.get_llm_provider", return_value=disc_provider),
        patch(
            "app.services.discovery_service.discover", new=AsyncMock(return_value=empty_disc)
        ) as mock_discover,
    ):
        resp_disc = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "Find steam generator manufacturers in India"},
        )
    assert resp_disc.status_code == 200
    assert mock_discover.await_count >= 1
    assert len(disc_provider.complete_calls) == 0
    assert len(disc_provider.stream_calls) == 1
    disc_events = _parse_sse(resp_disc.text)
    assert any(name == "block" and data["type"] == "discovery" for _, name, data in disc_events)

    async with AsyncSessionLocal() as db:
        msgs = list(
            (
                await db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == uuid.UUID(conv_id),
                        ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                    )
                    .order_by(ConversationMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert len(msgs) == 2
        qa_trace = msgs[0].tool_trace
        assert qa_trace["fast_path"] is False
        assert qa_trace["classifier_source"] == "deterministic"
        assert qa_trace["model_selection"]["mode"] == "single_model"
        timings = qa_trace["stage_timings_ms"]
        for key in (
            "classification_ms",
            "router_ms",
            "tool_execution_ms",
            "model_request_start_ms",
            "time_to_first_token_ms",
            "provider_ttft_ms",
            "end_to_first_token_ms",
            "generation_duration_ms",
            "model_request_duration_ms",
            "total_request_duration_ms",
        ):
            assert key in timings
            assert isinstance(timings[key], int) and timings[key] >= 0
        assert timings["provider_ttft_ms"] == timings["time_to_first_token_ms"]
        assert timings["end_to_first_token_ms"] >= timings["model_request_start_ms"]

        disc_trace = msgs[1].tool_trace
        assert disc_trace["intent"] == "discovery"
        assert disc_trace["stage_timings_ms"]["tool_execution_ms"] >= 0


@pytest.mark.asyncio
async def test_fast_path_disconnect_persists_interrupted_and_releases_lock():
    async with AsyncSessionLocal() as setup_db:
        conv, _ = await conversation_service.create_conversation(setup_db)
        conv_id = conv.id

    client_msg_id = uuid.uuid4()
    disconnected_req = MagicMock()
    disconnected_req.is_disconnected = AsyncMock(return_value=True)

    async with AsyncSessionLocal() as sdb:
        row = (
            await sdb.execute(select(Conversation).where(Conversation.id == conv_id))
        ).scalar_one()
        frames = [
            f
            async for f in conversation_service.stream_conversation_turn(
                sdb,
                row,
                content="Hi",
                client_message_id=client_msg_id,
                request=disconnected_req,
            )
        ]

    assert len(frames) == 1  # status("intent") emitted before disconnect check
    async with AsyncSessionLocal() as verify_db:
        msg = (
            await verify_db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert msg.status == ConversationMessageStatus.INTERRUPTED
        assert msg.tool_trace["interrupted"] is True
        assert msg.tool_trace["fast_path"] is True

    assert await get_redis_client().get(f"conv:idem:{conv_id}:{client_msg_id}") is None


# ---- 6, 7, 8 & Typed Errors. NemotronProvider Deadline, Timeout Taxonomy & Partial Safety ----


@pytest.mark.skip_parent_conftest
def test_wave1_config_defaults_enforce_bounded_retries_and_model_preserved():
    cfg = Settings()
    assert cfg.nemotron_model == "nvidia/nemotron-3-ultra-550b-a55b"
    assert cfg.ai_total_timeout_seconds == 90.0
    assert cfg.ai_intent_timeout_seconds == 8.0
    assert cfg.ai_max_retries == 1


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_complete_shares_single_total_deadline_across_retries_and_schema_repair():
    # Case A: Always slow HTTP -> total deadline stops loop well inside configured bound
    async def _slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.5)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    provider_slow = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=0.15,
            max_retries=2,
        )
    )
    provider_slow._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_slow_handler),
    )

    t0 = time.perf_counter()
    with pytest.raises(AIProviderError) as exc_slow:
        await provider_slow.complete([LLMMessage(role="user", content="test")])
    elapsed = time.perf_counter() - t0
    await provider_slow.close()

    assert elapsed < 0.45
    assert exc_slow.value.code == "AI_TOTAL_DEADLINE_EXCEEDED"
    assert exc_slow.value.failure_category == "total_deadline"

    # Case B: Schema repair runs at most ONCE without resetting retry count / budget
    attempts = 0

    async def _bad_json_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "NOT_JSON"}, "finish_reason": "stop"}]},
        )

    provider_schema = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=5.0,
            max_retries=2,
            max_schema_repairs=1,
        )
    )
    provider_schema._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_bad_json_handler),
    )
    with pytest.raises(AIProviderError) as exc_schema:
        await provider_schema.complete(
            [LLMMessage(role="user", content="test")], response_model=_StrictSchema
        )
    await provider_schema.close()
    assert attempts == 2  # 1 initial + 1 bounded repair (never 6 attempts!)
    assert exc_schema.value.code == "AI_SCHEMA_VALIDATION_FAILED"
    assert exc_schema.value.failure_category == "schema_validation"


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_stream_enforces_header_deadline_and_never_retries_after_partial_tokens():
    # Case A: Hanging during connection / response header acquisition
    header_attempts = 0

    async def _hanging_headers(request: httpx.Request) -> httpx.Response:
        nonlocal header_attempts
        header_attempts += 1
        await asyncio.sleep(0.5)
        return httpx.Response(200)

    p_hang = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=0.12,
            max_retries=2,
        )
    )
    p_hang._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_hanging_headers),
    )
    t0 = time.perf_counter()
    with pytest.raises(AIProviderError) as exc_hang:
        async for _chunk in p_hang.stream([LLMMessage(role="user", content="test")]):
            pass
    elapsed = time.perf_counter() - t0
    await p_hang.close()

    assert elapsed < 0.4
    assert header_attempts == 1
    assert exc_hang.value.code == "AI_TOTAL_DEADLINE_EXCEEDED"
    assert exc_hang.value.failure_category == "total_deadline"

    # Case B: Partial token emitted, then ReadTimeout -> NO unsafe retry, retryable=False
    stream_attempts = 0

    class _PartialThenReadTimeoutStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"choices":[{"delta":{"content":"First token "}}]}\n\n'
            raise httpx.ReadTimeout("stalled mid-stream")

    async def _partial_handler(request: httpx.Request) -> httpx.Response:
        nonlocal stream_attempts
        stream_attempts += 1
        return httpx.Response(200, stream=_PartialThenReadTimeoutStream())

    p_partial = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=10.0,
            max_retries=2,
        )
    )
    p_partial._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_partial_handler),
    )
    emitted: list[str] = []
    with pytest.raises(AIProviderError) as exc_partial:
        async for chunk in p_partial.stream([LLMMessage(role="user", content="test")]):
            if chunk.delta:
                emitted.append(chunk.delta)
    await p_partial.close()

    assert emitted == ["First token "]
    assert stream_attempts == 1  # Strictly NO retry once tokens have started!
    assert exc_partial.value.code == "AI_READ_TIMEOUT"
    assert exc_partial.value.failure_category == "read_timeout"
    assert exc_partial.value.retryable is False


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc_factory", "expected_code", "expected_category"),
    [
        (lambda: httpx.ConnectTimeout("connect"), "AI_CONNECT_TIMEOUT", "connect_timeout"),
        (lambda: httpx.ReadTimeout("read"), "AI_READ_TIMEOUT", "read_timeout"),
        (lambda: httpx.WriteTimeout("write"), "AI_WRITE_TIMEOUT", "write_timeout"),
        (lambda: httpx.PoolTimeout("pool"), "AI_POOL_TIMEOUT", "pool_timeout"),
        (lambda: asyncio.TimeoutError(), "AI_TOTAL_DEADLINE_EXCEEDED", "total_deadline"),
    ],
)
async def test_distinct_timeout_classification(exc_factory, expected_code, expected_category):
    async def _failing_transport(request: httpx.Request) -> httpx.Response:
        raise exc_factory()

    p = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=5.0,
            max_retries=0,
        )
    )
    p._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_failing_transport),
    )
    with pytest.raises(AIProviderError) as exc_info:
        await p.complete([LLMMessage(role="user", content="test")])
    await p.close()

    assert exc_info.value.code == expected_code
    assert exc_info.value.failure_category == expected_category
    assert "test-secret-key" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_provider_failure_telemetry_persists_without_leaking_secrets_or_prompt(client):
    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    private_prompt = "What is a steam generator for CONFIDENTIAL_PLANT_XYZ?"
    failing_provider = _TrackingProvider(
        stream_error=AIProviderError(
            "Connect timed out",
            code="AI_CONNECT_TIMEOUT",
            retryable=True,
            failure_category="connect_timeout",
            retry_count=1,
        )
    )
    with (
        patch("app.services.conversation_service.get_llm_provider", return_value=failing_provider),
        patch("app.services.conversation_service.logger.info") as mock_log_info,
    ):
        resp = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": private_prompt},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events[-1][1] == "error"
    assert events[-1][2]["code"] == "AI_CONNECT_TIMEOUT"

    telemetry_calls = [
        call for call in mock_log_info.call_args_list if call.args and call.args[0] == "conversation_turn_telemetry"
    ]
    assert len(telemetry_calls) == 1
    serialized_log = json.dumps(telemetry_calls[0].kwargs, default=str)
    assert "CONFIDENTIAL_PLANT_XYZ" not in serialized_log
    assert "api_key" not in serialized_log
    assert telemetry_calls[0].kwargs["failure_category"] == "connect_timeout"
    assert telemetry_calls[0].kwargs["retry_count"] == 1

    async with AsyncSessionLocal() as db:
        msg = (
            await db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == uuid.UUID(conv_id),
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert msg.status == ConversationMessageStatus.FAILED
        assert msg.tool_trace["error_code"] == "AI_CONNECT_TIMEOUT"
        assert msg.tool_trace["failure_category"] == "connect_timeout"
        assert msg.tool_trace["retry_count"] == 1


# ---- 7. Final Remediation Acceptance Cases (WAVE1-MED-01 & WAVE1-LOW-01..04) ----


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_wave1_final_routing_acceptance_matrix():
    provider = _TrackingProvider(
        complete_content='{"intent": "company_intelligence", "search_query": "Alpha Process Pumps", "entity_names": ["Alpha Process Pumps"], "confidence": 0.9}'
    )

    # 1. Ordinary conceptual question -> deterministic general_qa (0 Stage-1 calls)
    steam_plan = await classify_intent("What is a steam generator?", provider=provider)
    assert steam_plan.intent == "general_qa"
    assert steam_plan.confidence >= 0.85
    assert len(provider.complete_calls) == 0

    # 2. Standards technical explanation -> retained general_qa (0 Stage-1 calls)
    iso_plan = await classify_intent(
        "What is the difference between ISO 5199 and API 610?", provider=provider
    )
    assert iso_plan.intent == "general_qa"
    assert iso_plan.confidence >= 0.85
    assert len(provider.complete_calls) == 0

    # 2b. Technical acronyms and standards must NOT be mistaken for named companies/models
    for prompt_with_acronym in (
        "What is ASME boiler code?",
        "What is IEC 60034?",
        "How does DIN 24255 work?",
        "What does ASTM steel grading mean?",
        "What is NPSH in centrifugal pumps?",
        "How does HVAC enthalpy recovery work?",
        "What is CNC machining tolerance?",
    ):
        assert _has_non_standard_model_or_named_entity(prompt_with_acronym) is False
        acr_plan = await classify_intent(prompt_with_acronym, provider=provider)
        assert acr_plan.intent == "general_qa"
        assert acr_plan.confidence >= 0.85
    assert _has_non_standard_model_or_named_entity("What is an RFQ?") is False
    assert len(provider.complete_calls) == 0

    # 3. Implicit company name -> M1 ACC-02 routes deterministically to company_intelligence (0 Stage-1 calls)
    alpha_det = classify_intent_deterministic("What is Alpha Process Pumps?")
    assert not (alpha_det.intent == "general_qa" and alpha_det.confidence >= 0.85)
    assert alpha_det.intent == "company_intelligence"
    assert "Alpha Process Pumps" in alpha_det.entity_names
    alpha_plan = await classify_intent("What is Alpha Process Pumps?", provider=provider)
    assert len(provider.complete_calls) == 0
    assert alpha_plan.intent == "company_intelligence"

    # 3b. Genuinely ambiguous non-entity industrial query still invokes bounded Stage-1 LLM
    ambig_plan = await classify_intent("Hydraulic valve options in Germany?", provider=provider)
    assert len(provider.complete_calls) == 1
    assert ambig_plan.classifier_source == "llm_validated"

    # 4. Company location phrasing -> company-aware routing
    siemens_plan = await classify_intent("Where is Siemens located?", provider=provider)
    assert siemens_plan.intent == "company_intelligence"
    assert "Siemens" in siemens_plan.entity_names

    # 5. Verification status follow-up with company context -> contextual company intelligence
    comp_ctx = {"referenced_company_ids": [str(uuid.uuid4())]}
    verif_plan = await classify_intent(
        "What is their verification status?", context_state=comp_ctx, provider=provider
    )
    assert verif_plan.intent == "company_intelligence"
    assert verif_plan.use_prior_context is True
    assert verif_plan.confidence >= 0.9

    # 6. Datasheet product phrasing -> product-aware routing
    datasheet_plan = await classify_intent(
        "What is the datasheet for HV50?", provider=provider
    )
    assert datasheet_plan.intent == "product_intelligence"
    assert "hv50" in datasheet_plan.search_query.lower()

    # 7. "Okay" vs "Okay, only verified" in active discovery context
    disc_ctx = {
        "last_intent": "discovery",
        "last_query": "centrifugal pumps",
        "last_roles": ["manufacturer"],
        "last_countries": ["Germany"],
        "last_verified_only": False,
    }
    okay_plan = classify_intent_deterministic("Okay", context_state=disc_ctx)
    assert okay_plan.fast_path_kind == "acknowledgement"

    filtered_plan = classify_intent_deterministic(
        "Okay, only verified", context_state=disc_ctx
    )
    assert filtered_plan.fast_path_kind is None
    assert filtered_plan.intent == "discovery"
    assert filtered_plan.verified_only is True
    assert filtered_plan.use_prior_context is True
    assert filtered_plan.confidence >= 0.9


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_wave1_low01_jitter_margin_prevents_deadline_overshoot():
    attempts = 0

    async def _connect_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectTimeout("connect timed out")

    p = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=1.15,
            max_retries=2,
        )
    )
    p._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_connect_timeout),
    )

    t0 = time.perf_counter()
    with (
        patch("app.ai.nemotron_provider.random.uniform", return_value=0.25),
        pytest.raises(AIProviderError) as exc_info,
    ):
        await p.complete([LLMMessage(role="user", content="test")])
    elapsed = time.perf_counter() - t0
    await p.close()

    assert attempts == 1  # Jitter 1.25s + margin > 1.15s remaining -> fails cleanly without oversleep
    assert elapsed < 0.25
    assert exc_info.value.code == "AI_CONNECT_TIMEOUT"


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_wave1_low02_classifier_cancellation_retains_retry_count():
    calls = 0

    async def _flaky_then_slow(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": "busy"})
        await asyncio.sleep(2.0)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    p = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-secret-key",
            total_timeout_seconds=10.0,
            max_retries=2,
        )
    )
    p._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_flaky_then_slow),
    )

    with patch.object(p, "_backoff_sleep", new_callable=AsyncMock):
        plan = await classify_intent(
            "Hydraulic valve options in Germany?",
            provider=p,
            timeout_seconds=0.15,
        )
    await p.close()

    assert calls == 2
    assert plan.classifier_error_code == "AI_INTENT_TIMEOUT"
    assert p.last_complete_metrics is not None
    assert p.last_complete_metrics.retry_count == 1
    assert p.last_complete_metrics.attempts_made == 2


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_wave1_low03_malformed_200_json_and_shielded_stream_close():
    # Part A: HTTP 200 non-JSON HTML error page classifies cleanly as AIProviderError
    async def _html_200(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Gateway Proxy Error</html>")

    p_json = NemotronProvider(
        NemotronProviderConfig(api_key="test-secret-key", max_retries=0)
    )
    p_json._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_html_200),
    )
    with pytest.raises(AIProviderError) as exc_json:
        await p_json.complete([LLMMessage(role="user", content="test")])
    await p_json.close()
    assert exc_json.value.code == "AI_PROVIDER_ERROR"
    assert exc_json.value.failure_category == "upstream_error"

    # Part B: Shielded resp.aclose() completes even under AnyIO task-group cancellation
    aclose_called = False
    started = asyncio.Event()

    class _ShieldCheckStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
            started.set()
            await asyncio.sleep(5.0)

        async def aclose(self) -> None:
            nonlocal aclose_called
            await asyncio.sleep(0)
            aclose_called = True

    async def _stream_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_ShieldCheckStream())

    p_stream = NemotronProvider(
        NemotronProviderConfig(api_key="test-secret-key", total_timeout_seconds=10.0)
    )
    p_stream._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_stream_handler),
    )

    async with anyio.create_task_group() as tg:
        async def _consumer() -> None:
            async for _chunk in p_stream.stream([LLMMessage(role="user", content="test")]):
                pass

        async def _canceller() -> None:
            await started.wait()
            tg.cancel_scope.cancel()

        tg.start_soon(_consumer)
        tg.start_soon(_canceller)

    await p_stream.close()
    assert aclose_called is True


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_wave1_provider_retry_recovery_repair_success_and_error_classes():
    # Part A: Pre-token 429 on stream() retries once cleanly and succeeds with retry_count == 1
    stream_calls = 0

    class _OkStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"choices":[{"delta":{"content":"Recovered "}}]}\n\n'
            yield b'data: {"choices":[{"delta":{"content":"answer."},"finish_reason":"stop"}]}\n\n'
            yield b"data: [DONE]\n\n"

    async def _retry_stream_handler(request: httpx.Request) -> httpx.Response:
        nonlocal stream_calls
        stream_calls += 1
        if stream_calls == 1:
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(200, stream=_OkStream())

    p_stream = NemotronProvider(
        NemotronProviderConfig(api_key="test-secret-key", total_timeout_seconds=10.0, max_retries=1)
    )
    p_stream._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_retry_stream_handler),
    )
    collected: list[str] = []
    with patch.object(p_stream, "_backoff_sleep", new_callable=AsyncMock):
        async for ch in p_stream.stream([LLMMessage(role="user", content="test")]):
            if ch.delta:
                collected.append(ch.delta)
    await p_stream.close()
    assert "".join(collected) == "Recovered answer."
    assert stream_calls == 2
    assert p_stream.last_stream_metrics is not None
    assert p_stream.last_stream_metrics.retry_count == 1

    # Part B: complete() schema repair succeeds on 2nd attempt -> attempts_made == 2, retry_count == 1
    repair_calls = 0

    async def _repair_ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal repair_calls
        repair_calls += 1
        if repair_calls == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "bad json"}}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"intent": "general_qa", "confidence": 0.9}'}}]},
        )

    p_repair = NemotronProvider(
        NemotronProviderConfig(api_key="test-secret-key", max_retries=1, max_schema_repairs=1)
    )
    p_repair._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_repair_ok_handler),
    )
    res_repair = await p_repair.complete(
        [LLMMessage(role="user", content="test")], response_model=_StrictSchema
    )
    await p_repair.close()
    assert repair_calls == 2
    assert res_repair.retry_count == 1
    assert p_repair.last_complete_metrics is not None
    assert p_repair.last_complete_metrics.attempts_made == 2
    assert p_repair.last_complete_metrics.retry_count == 1

    # Part C: HTTP 500 -> AI_PROVIDER_UNAVAILABLE (upstream_error); ConnectError -> AI_NETWORK_ERROR
    async def _http_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "internal"})

    p_500 = NemotronProvider(NemotronProviderConfig(api_key="test-secret-key", max_retries=0))
    p_500._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_http_500),
    )
    with pytest.raises(AIProviderError) as exc_500:
        await p_500.complete([LLMMessage(role="user", content="test")])
    await p_500.close()
    assert exc_500.value.code == "AI_PROVIDER_UNAVAILABLE"
    assert exc_500.value.failure_category == "upstream_error"
    assert exc_500.value.retryable is True

    async def _net_err(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection reset")

    p_net = NemotronProvider(NemotronProviderConfig(api_key="test-secret-key", max_retries=0))
    p_net._client = httpx.AsyncClient(
        base_url="https://mock.local/v1",
        transport=httpx.MockTransport(_net_err),
    )
    with pytest.raises(AIProviderError) as exc_net:
        await p_net.complete([LLMMessage(role="user", content="test")])
    await p_net.close()
    assert exc_net.value.code == "AI_NETWORK_ERROR"
    assert exc_net.value.failure_category == "upstream_network"


@pytest.mark.asyncio
async def test_wave1_partial_total_deadline_persists_interrupted_and_low04_ttft(client):
    create_resp = await client.post("/api/v1/conversations", json={})
    conv_id = create_resp.json()["data"]["id"]
    guest_token = create_resp.json()["data"]["guest_token"]

    # First check fast-path LOW-04 telemetry fields
    r_fast = await client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        headers={"X-Razemind-Guest-Token": guest_token},
        json={"content": "Okay"},
    )
    assert r_fast.status_code == 200

    # Partial token emitted, then AI_TOTAL_DEADLINE_EXCEEDED
    class _PartialDeadlineProvider(_TrackingProvider):
        async def stream(
            self,
            messages: list[LLMMessage],
            *,
            temperature: float = 0.2,
            max_tokens: int | None = None,
        ) -> AsyncIterator[LLMStreamChunk]:
            self.stream_calls.append(messages)
            yield LLMStreamChunk(delta="Partial engineering ")
            raise AIProviderError(
                "AI request exceeded total deadline during streaming",
                code="AI_TOTAL_DEADLINE_EXCEEDED",
                retryable=False,
                failure_category="total_deadline",
                retry_count=0,
            )

    with patch(
        "app.services.conversation_service.get_llm_provider",
        return_value=_PartialDeadlineProvider(),
    ):
        r_partial = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            headers={"X-Razemind-Guest-Token": guest_token},
            json={"content": "What is a steam generator?"},
        )
    assert r_partial.status_code == 200
    events = _parse_sse(r_partial.text)
    assert events[-1][1] == "error"
    assert events[-1][2]["code"] == "AI_TOTAL_DEADLINE_EXCEEDED"
    assert events[-1][2]["status"] == "interrupted"
    assert events[-1][2]["recoverable"] is False

    async with AsyncSessionLocal() as db:
        msgs = list(
            (
                await db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == uuid.UUID(conv_id),
                        ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                    )
                    .order_by(ConversationMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert len(msgs) == 2
        fast_timings = msgs[0].tool_trace["stage_timings_ms"]
        assert fast_timings["provider_ttft_ms"] is None
        assert fast_timings["end_to_first_token_ms"] >= 0

        partial_msg = msgs[1]
        assert partial_msg.status == ConversationMessageStatus.INTERRUPTED
        assert partial_msg.content == "Partial engineering "
        assert partial_msg.tool_trace["error_code"] == "AI_TOTAL_DEADLINE_EXCEEDED"
        assert partial_msg.tool_trace["failure_category"] == "total_deadline"
