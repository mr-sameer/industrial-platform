"""Razemind V2.3 M4 — Backend Hot-Path Efficiency & Reliability Tests (RC-10, RC-12, RC-13, LOW-05)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai.protocol import LLMMessage, LLMResponse, LLMStreamChunk, LLMUsage
from app.core.rate_limit import RateLimitExceededError, check_rate_limit
from app.core.security import create_access_token, hash_password
from app.db.redis_client import get_redis_client, prefix_redis_key
from app.db.session import AsyncSessionLocal
from app.main import app
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.models.user import Role, User
from app.services import conversation_service


class _SimpleStreamProvider:
    def __init__(self, reply: str = "M4 grounded answer.") -> None:
        self.reply = reply
        self.stream_calls: list[list[LLMMessage]] = []

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return "nvidia/nemotron-3-ultra-550b-a55b"

    async def complete(self, messages: list[LLMMessage], **_kw) -> LLMResponse:
        return LLMResponse(
            content='{"intent":"general_qa","search_query":"test","confidence":0.9}',
            model=self.model_name,
            provider=self.provider_name,
        )

    async def stream(self, messages: list[LLMMessage], **_kw) -> AsyncIterator[LLMStreamChunk]:
        self.stream_calls.append(messages)
        yield LLMStreamChunk(
            delta=self.reply,
            finish_reason="stop",
            usage=LLMUsage(prompt_tokens=15, completion_tokens=5, total_tokens=20),
        )

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_m4_1_rc13_atomic_lua_rate_limit_single_eval_and_ttl_repair():
    """RC-13: check_rate_limit uses 1 EVAL RTT, enforces limits, and repairs existing TTL-less keys."""
    redis_client = get_redis_client()
    key = f"m4:ratelimit:{uuid.uuid4().hex}"
    prefixed = prefix_redis_key(key)
    await redis_client.delete(prefixed)

    # 1. First & normal requests via single EVAL
    orig_eval = redis_client.eval
    eval_calls = 0

    async def spy_eval(*args, **kwargs):
        nonlocal eval_calls
        eval_calls += 1
        return await orig_eval(*args, **kwargs)

    with patch.object(redis_client, "eval", side_effect=spy_eval):
        await check_rate_limit(redis_client, key, max_attempts=2, window_seconds=60)
        assert eval_calls == 1
        ttl_after_first = await redis_client.ttl(prefixed)
        assert 1 <= ttl_after_first <= 60

        await check_rate_limit(redis_client, key, max_attempts=2, window_seconds=60)
        assert eval_calls == 2

        # 2. Exceeded limit raises RateLimitExceededError with positive retry_after_seconds
        with pytest.raises(RateLimitExceededError) as exc_info:
            await check_rate_limit(redis_client, key, max_attempts=2, window_seconds=60)
        assert exc_info.value.retry_after_seconds >= 1
        assert eval_calls == 3

    # 3. Existing TTL-less key (TTL == -1) is repaired atomically on next check
    key_broken = f"m4:ratelimit:broken:{uuid.uuid4().hex}"
    prefixed_broken = prefix_redis_key(key_broken)
    await redis_client.set(prefixed_broken, "1")  # no EX -> TTL == -1
    assert await redis_client.ttl(prefixed_broken) == -1

    await check_rate_limit(redis_client, key_broken, max_attempts=5, window_seconds=45)
    repaired_ttl = await redis_client.ttl(prefixed_broken)
    assert 1 <= repaired_ttl <= 45
    assert await redis_client.get(prefixed_broken) == "2"

    await redis_client.delete(prefixed, prefixed_broken)


@pytest.mark.asyncio
async def test_m4_2_rc12_bounded_sql_history_matches_full_build_and_equal_timestamps():
    """RC-12: SQL LIMIT + WHERE filters match full _build_llm_context() across 40 turns, mixed statuses, and equal timestamps."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M4 Bounded History")
        conv_id = conv.id
        base_ts = datetime.now(UTC) - timedelta(minutes=30)

        # Insert 15 completed pairs (30 msgs) + equal-timestamp pair + INTERRUPTED/FAILED/empty noise
        msgs: list[ConversationMessage] = []
        for idx in range(15):
            t_u = base_ts + timedelta(seconds=idx * 10)
            t_a = t_u + timedelta(milliseconds=5)
            msgs.append(
                ConversationMessage(
                    conversation_id=conv_id,
                    role=ConversationMessageRole.USER,
                    status=ConversationMessageStatus.COMPLETED,
                    content=f"User turn {idx}",
                    created_at=t_u,
                    updated_at=t_u,
                )
            )
            msgs.append(
                ConversationMessage(
                    conversation_id=conv_id,
                    role=ConversationMessageRole.ASSISTANT,
                    status=ConversationMessageStatus.COMPLETED,
                    content=f"Assistant turn {idx}",
                    created_at=t_a,
                    updated_at=t_a,
                )
            )

        # Equal timestamp tie-breaking pair (USER must precede ASSISTANT)
        eq_ts = base_ts + timedelta(seconds=200)
        msgs.append(
            ConversationMessage(
                conversation_id=conv_id,
                role=ConversationMessageRole.ASSISTANT,
                status=ConversationMessageStatus.COMPLETED,
                content="Equal-ts assistant",
                created_at=eq_ts,
                updated_at=eq_ts,
            )
        )
        msgs.append(
            ConversationMessage(
                conversation_id=conv_id,
                role=ConversationMessageRole.USER,
                status=ConversationMessageStatus.COMPLETED,
                content="Equal-ts user",
                created_at=eq_ts,
                updated_at=eq_ts,
            )
        )
        # Non-completed / empty noise after eq_ts (must be ignored in SQL LIMIT)
        msgs.append(
            ConversationMessage(
                conversation_id=conv_id,
                role=ConversationMessageRole.ASSISTANT,
                status=ConversationMessageStatus.INTERRUPTED,
                content="Partial interrupted",
                created_at=eq_ts + timedelta(seconds=1),
                updated_at=eq_ts + timedelta(seconds=1),
            )
        )
        msgs.append(
            ConversationMessage(
                conversation_id=conv_id,
                role=ConversationMessageRole.ASSISTANT,
                status=ConversationMessageStatus.COMPLETED,
                content="",
                created_at=eq_ts + timedelta(seconds=2),
                updated_at=eq_ts + timedelta(seconds=2),
            )
        )
        db.add_all(msgs)
        await db.commit()

    async with AsyncSessionLocal() as db:
        # Full reference via original ordering
        full_res = await db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv_id)
            .order_by(
                ConversationMessage.created_at.asc(),
                # USER=0, ASSISTANT=1
                (ConversationMessage.role != ConversationMessageRole.USER).asc(),
                ConversationMessage.id.asc(),
            )
        )
        expected = conversation_service._build_llm_context(list(full_res.scalars().all()), 6)
        actual = await conversation_service._load_bounded_llm_context(db, conv_id, 6)

    assert actual == expected
    assert len(actual) == 7  # 1 system + 6 recent completed messages
    assert actual[-2].role == "user" and actual[-2].content == "Equal-ts user"
    assert actual[-1].role == "assistant" and actual[-1].content == "Equal-ts assistant"


@pytest.mark.asyncio
async def test_m4_3_low05_tier0_skips_history_query_while_stage7_loads_bounded_history():
    """LOW-05: Fast-path and Tier 0 deterministic grounded turns execute 0 history queries; Stage 7 loads bounded history."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M4 Tier 0 Skip")
        conv_id = conv.id

    with patch.object(
        conversation_service,
        "_load_bounded_llm_context",
        new=AsyncMock(wraps=conversation_service._load_bounded_llm_context),
    ) as spy_hist:
        # 1. Stage 3 fast-path ("Who am I?") -> 0 history queries
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(
                db, c_row, content="Who am I?", provider=_SimpleStreamProvider()
            ):
                pass
        assert spy_hist.await_count == 0

        # 2. Unresolved Siemens lookup (uses Stage 7 synthesis) -> 1 history query
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(
                db, c_row, content="Where is Siemens located?", provider=_SimpleStreamProvider()
            ):
                pass
        assert spy_hist.await_count == 1

        # 3. Tier 0 deterministic verification follow-up ("What is their verification status?") -> 0 additional history queries
        async with AsyncSessionLocal() as db:
            c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
            async for _ in conversation_service.stream_conversation_turn(
                db, c_row, content="What is their verification status?", provider=_SimpleStreamProvider()
            ):
                pass
        assert spy_hist.await_count == 1


@pytest.mark.asyncio
async def test_m4_4_rc10_single_session_sse_ownership_404_and_clean_closure():
    """RC-10: /messages/stream runs get_conversation_for_actor once, handles 404, auth, guest, and closes stream_db."""
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"m4_rc10_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="M4 Stream User",
            role=Role.VIEWER,
            is_active=True,
            is_email_verified=True,
        )
        db.add(user)
        await db.commit()
        user_id = user.id

    async with AsyncSessionLocal() as db:
        auth_conv, _ = await conversation_service.create_conversation(db, user_id=user_id, title="M4 Auth")
        guest_conv, guest_tok = await conversation_service.create_conversation(db, title="M4 Guest")

    token = create_access_token(str(user_id))
    transport = ASGITransport(app=app)

    # 1. Authenticated SSE stream executes get_conversation_for_actor ONCE (not twice!)
    with (
        patch("app.services.conversation_service.get_llm_provider", return_value=_SimpleStreamProvider()),
        patch.object(
            conversation_service,
            "get_conversation_for_actor",
            new=AsyncMock(wraps=conversation_service.get_conversation_for_actor),
        ) as spy_get_conv,
    ):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/v1/conversations/{auth_conv.id}/messages/stream",
                headers={"Authorization": f"Bearer {token}"},
                json={"content": "Hi"},
            )
    assert resp.status_code == 200
    assert "event: done" in resp.text
    assert spy_get_conv.await_count == 1

    # 2. Guest SSE stream executes get_conversation_for_actor ONCE
    with (
        patch("app.services.conversation_service.get_llm_provider", return_value=_SimpleStreamProvider()),
        patch.object(
            conversation_service,
            "get_conversation_for_actor",
            new=AsyncMock(wraps=conversation_service.get_conversation_for_actor),
        ) as spy_get_guest,
    ):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp_g = await client.post(
                f"/api/v1/conversations/{guest_conv.id}/messages/stream",
                headers={"X-Razemind-Guest-Token": guest_tok or ""},
                json={"content": "What is a steam generator?"},
            )
    assert resp_g.status_code == 200
    assert "event: done" in resp_g.text
    assert spy_get_guest.await_count == 1

    # 3. Wrong-tenant / missing conversation returns HTTP 404 before StreamingResponse
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp_404 = await client.post(
            f"/api/v1/conversations/{uuid.uuid4()}/messages/stream",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "Hi"},
        )
        resp_cross = await client.post(
            f"/api/v1/conversations/{guest_conv.id}/messages/stream",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "Hi"},
        )
    assert resp_404.status_code == 404
    assert resp_cross.status_code == 404

    # 4. Unstarted StreamingResponse background task still closes stream_db cleanly
    from app.api.v1.conversations import stream_message
    from app.schemas.conversation import MessageStreamRequest
    from starlette.requests import Request

    fake_scope = {
        "type": "http",
        "method": "POST",
        "path": f"/api/v1/conversations/{guest_conv.id}/messages/stream",
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    fake_req = Request(fake_scope)
    close_spy = AsyncMock()
    orig_session_cls = AsyncSessionLocal

    class _SessionProxy:
        def __init__(self):
            self._inner = orig_session_cls()
        async def execute(self, *args, **kwargs):
            return await self._inner.execute(*args, **kwargs)
        async def close(self):
            await close_spy()
            await self._inner.close()

    with patch("app.db.session.AsyncSessionLocal", side_effect=_SessionProxy):
        streaming_resp = await stream_message(
            guest_conv.id,
            MessageStreamRequest(content="Hi"),
            fake_req,
            current_user=None,
            x_razemind_guest_token=guest_tok,
            idempotency_key=None,
        )
    assert streaming_resp.background is not None
    # Simulate client dropping before body iterator starts -> Starlette runs background task
    await streaming_resp.background()
    assert close_spy.await_count == 1
