"""Regression tests for Razemind staging reliability remediation (Auth, SSE Heartbeats, Routing, Timeouts)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.ai.model_selector import ModelSelector
from app.ai.nemotron_provider import NemotronProvider, NemotronProviderConfig
from app.ai.protocol import AIProviderError, LLMMessage, LLMStreamChunk
from app.core.config import Settings
from app.services.conversation_service import SSE_KEEPALIVE_FRAME, with_sse_heartbeats
from app.services.intelligence_router import classify_intent_deterministic


@pytest.mark.skip_parent_conftest
async def test_sse_heartbeats_emitted_during_slow_provider_wait_and_cleanup() -> None:
    """Verify `: keepalive\\n\\n` frames arrive during silent I/O without corrupting sequence or leaking tasks."""

    async def _slow_turn() -> AsyncIterator[str]:
        yield 'id: 1\nevent: status\ndata: {"step":"synthesizing","seq":1}\n\n'
        await asyncio.sleep(0.12)  # exceeds 0.04s heartbeat interval -> emits >=2 keepalives
        yield 'id: 2\nevent: token\ndata: {"delta":"OK","seq":2}\n\n'
        yield 'id: 3\nevent: done\ndata: {"status":"completed","seq":3}\n\n'

    frames: list[str] = []
    async for frame in with_sse_heartbeats(_slow_turn(), interval_seconds=0.04):
        frames.append(frame)

    keepalives = [f for f in frames if f == SSE_KEEPALIVE_FRAME]
    data_frames = [f for f in frames if f != SSE_KEEPALIVE_FRAME]
    assert len(keepalives) >= 2
    assert len(data_frames) == 3
    assert '"seq":1' in data_frames[0]
    assert '"seq":2' in data_frames[1]
    assert '"seq":3' in data_frames[2]


@pytest.mark.skip_parent_conftest
async def test_sse_heartbeats_clean_cancellation_on_early_disconnect() -> None:
    """Closing the heartbeat consumer early cancels the producer task cleanly with no orphaned work."""
    closed = asyncio.Event()

    async def _infinite_slow_turn() -> AsyncIterator[str]:
        try:
            yield 'id: 1\nevent: status\ndata: {"step":"intent","seq":1}\n\n'
            await asyncio.sleep(10.0)
        finally:
            closed.set()

    stream = with_sse_heartbeats(_infinite_slow_turn(), interval_seconds=0.02)
    first = await anext(stream)
    assert '"step":"intent"' in first
    second = await anext(stream)
    assert second == SSE_KEEPALIVE_FRAME
    await stream.aclose()
    await asyncio.wait_for(closed.wait(), timeout=1.0)


@pytest.mark.skip_parent_conftest
@pytest.mark.parametrize(
    "prompt,expected_intent",
    [
        ("hi", "general_qa"),
        ("Who are you?", "general_qa"),
        ("What is a centrifugal pump?", "general_qa"),
        ("What is a centrifugal pump? Answer in 2 sentences.", "general_qa"),
        ("What is the difference between NPSHa and NPSHr?", "general_qa"),
        ("What is the difference between NPSHa and NPSHr in centrifugal pumps? Keep it brief.", "general_qa"),
        ("Explain NPSHa vs NPSHr.", "general_qa"),
        ("Explain this in 2 sentences.", "general_qa"),
        ("What is the difference between 304 and 316 stainless steel?", "general_qa"),
        ("What is a steam generator?", "general_qa"),
        ("Explain pressure vs temperature.", "general_qa"),
        ("Compare Flowserve vs Sulzer", "comparison"),
        ("Explain Alfa Laval vs GEA", "comparison"),
        ("Tell me about Quasay.", "company_intelligence"),
        ("Find centrifugal pump manufacturers in Germany.", "discovery"),
    ],
)
def test_deterministic_routing_for_conceptual_qa_and_specialist_intents(
    prompt: str, expected_intent: str
) -> None:
    plan = classify_intent_deterministic(prompt)
    assert plan.intent == expected_intent
    assert plan.confidence >= 0.85


@pytest.mark.skip_parent_conftest
async def test_nemotron_stream_does_not_retry_full_budget_read_timeout() -> None:
    """A full-budget ReadTimeout (>=10s) must fail cleanly in 1 attempt instead of doubling the silent stall."""
    attempts = 0

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("provider stalled waiting for first token")

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = NemotronProvider(
        NemotronProviderConfig(
            api_key="test-key",
            read_timeout_seconds=15.0,
            total_timeout_seconds=45.0,
            max_retries=2,
        ),
        http_client=client,
    )
    try:
        with pytest.raises(AIProviderError) as exc_info:
            async for _ in provider.stream([LLMMessage(role="user", content="Explain NPSHa")]):
                pass
        assert exc_info.value.code == "AI_READ_TIMEOUT"
        assert attempts == 1
        assert provider.last_stream_metrics is not None
        assert provider.last_stream_metrics.retry_count == 0
    finally:
        await client.aclose()


@pytest.mark.skip_parent_conftest
def test_model_selector_assigns_per_tier_timeout_budgets() -> None:
    settings = Settings(
        ai_read_timeout_seconds=30.0,
        ai_total_timeout_seconds=90.0,
        ai_intent_timeout_seconds=8.0,
    )
    c_policy = ModelSelector.select_classifier_policy(settings)
    assert c_policy.read_timeout_seconds == 8.0
    assert c_policy.total_timeout_seconds == 8.0
    assert c_policy.max_retries == 0

    g_policy = ModelSelector.select_synthesis_policy(
        settings, intent="general_qa", raw_text="What is a centrifugal pump?"
    )
    assert g_policy.tier == "general"
    assert g_policy.read_timeout_seconds == 20.0
    assert g_policy.total_timeout_seconds == 50.0

    r_policy = ModelSelector.select_synthesis_policy(
        settings,
        intent="requirement_analysis",
        raw_text="Analyze failure mode and FMEA sizing",
    )
    assert r_policy.tier == "reasoning"
    assert r_policy.read_timeout_seconds == 30.0
    assert r_policy.total_timeout_seconds == 75.0
