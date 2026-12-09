"""Razemind V2.3 M3 (RC-11) — Streaming Efficiency & Persistence Reliability Tests."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from app.ai.protocol import AIProviderError, LLMMessage, LLMResponse, LLMStreamChunk, LLMUsage
from app.db.session import AsyncSessionLocal
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.services import conversation_service


def _parse_sse(frames: list[str]) -> list[tuple[int, str, dict]]:
    out: list[tuple[int, str, dict]] = []
    for raw in frames:
        for block in raw.strip().split("\n\n"):
            if not block.strip():
                continue
            seq = 0
            event_name = "message"
            data_str = ""
            for line in block.splitlines():
                if line.startswith("id:"):
                    seq = int(line.split(":", 1)[1].strip())
                elif line.startswith("event:"):
                    event_name = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data_str = line.split(":", 1)[1].strip()
            out.append((seq, event_name, json.loads(data_str)))
    return out


class _ChunkedStreamProvider:
    """Fake LLMProvider emitting N deterministic token chunks + cumulative usage."""

    def __init__(
        self,
        *,
        total_chunks: int = 100,
        fail_after: int | None = None,
        fail_exc: BaseException | None = None,
    ) -> None:
        self.total_chunks = total_chunks
        self.fail_after = fail_after
        self.fail_exc = fail_exc

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return "nvidia/nemotron-3-ultra-550b-a55b"

    async def complete(self, messages: list[LLMMessage], **_kw) -> LLMResponse:
        raise AssertionError("Deterministic general_qa should not call Stage-1 complete()")

    async def stream(self, messages: list[LLMMessage], **_kw) -> AsyncIterator[LLMStreamChunk]:
        for idx in range(self.total_chunks):
            if self.fail_after is not None and idx == self.fail_after and self.fail_exc is not None:
                raise self.fail_exc
            yield LLMStreamChunk(
                delta=f"tok{idx:03d} ",
                usage=LLMUsage(
                    prompt_tokens=120,
                    completion_tokens=idx + 1,
                    total_tokens=120 + idx + 1,
                ),
            )
        yield LLMStreamChunk(
            delta="",
            finish_reason="stop",
            usage=LLMUsage(
                prompt_tokens=120,
                completion_tokens=self.total_chunks,
                total_tokens=120 + self.total_chunks,
            ),
        )

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_m3_100_chunk_stream_zero_midstream_commits_placeholder_and_telemetry():
    """100-chunk pure general_qa stream executes exactly 2 commits (placeholder + completion) and zero mid-stream commits."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M3 100-Chunk Test")
        conv_id = conv.id

    provider = _ChunkedStreamProvider(total_chunks=100)
    frames: list[str] = []
    commit_at_frame: list[int] = []
    placeholder_snapshot: tuple[ConversationMessageStatus, str, int] | None = None

    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        orig_commit = db.commit

        async def spy_commit():
            commit_at_frame.append(len(frames))
            return await orig_commit()

        with patch.object(db, "commit", side_effect=spy_commit):
            async for frame in conversation_service.stream_conversation_turn(
                db,
                c_row,
                content="What is a steam generator?",
                provider=provider,
            ):
                frames.append(frame)
                # Right after the first token frame, verify DB placeholder is still STREAMING with empty content
                if len([f for f in frames if "event: token" in f]) == 1 and placeholder_snapshot is None:
                    async with AsyncSessionLocal() as peek_db:
                        ph = (
                            await peek_db.execute(
                                select(ConversationMessage)
                                .where(
                                    ConversationMessage.conversation_id == conv_id,
                                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                                )
                                .order_by(ConversationMessage.created_at.desc())
                                .limit(1)
                            )
                        ).scalar_one()
                        placeholder_snapshot = (ph.status, ph.content, ph.last_event_seq)

    assert placeholder_snapshot == (ConversationMessageStatus.STREAMING, "", 0)
    # Exactly 2 commits: 1 before first frame (placeholder) and 1 after citations (before done)
    assert len(commit_at_frame) == 2
    assert commit_at_frame[0] == 0
    assert commit_at_frame[1] > 100

    events = _parse_sse(frames)
    token_events = [(s, d["delta"]) for s, name, d in events if name == "token"]
    assert len(token_events) == 100
    seqs = [s for s, _, _ in events]
    assert seqs == list(range(1, len(events) + 1))
    done_seq = events[-1][0]
    expected_text = "".join(delta for _, delta in token_events).strip()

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
    assert msg.status == ConversationMessageStatus.COMPLETED
    assert msg.content == expected_text
    assert msg.last_event_seq == done_seq
    assert len(msg.citations) >= 1
    assert msg.tool_trace["usage"] == {
        "prompt_tokens": 120,
        "completion_tokens": 100,
        "total_tokens": 220,
        "stages": {
            "synthesis": {"prompt_tokens": 120, "completion_tokens": 100, "total_tokens": 220}
        },
    }
    assert msg.tool_trace["model_selection"]["mode"] == "single_model"
    assert msg.tool_trace["model_selection"]["synthesis_model"] == "nvidia/nemotron-3-ultra-550b-a55b"


@pytest.mark.asyncio
async def test_m3_client_disconnect_after_60_chunks_preserves_exact_partial_content():
    """Client disconnect after 60 emitted chunks persists all 60 chunks, last_event_seq, and M2 telemetry."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M3 Disconnect 60")
        conv_id = conv.id

    emitted_tokens: list[str] = []
    disc_req = MagicMock()
    disc_req.is_disconnected = AsyncMock(side_effect=lambda: len(emitted_tokens) >= 60)

    frames: list[str] = []
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        async for frame in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is a steam generator?",
            request=disc_req,
            provider=_ChunkedStreamProvider(total_chunks=100),
        ):
            frames.append(frame)
            for _, name, d in _parse_sse([frame]):
                if name == "token":
                    emitted_tokens.append(d["delta"])

    assert len(emitted_tokens) == 60
    events = _parse_sse(frames)
    last_seq = events[-1][0]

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
    assert msg.status == ConversationMessageStatus.INTERRUPTED
    assert msg.content == "".join(emitted_tokens)
    assert msg.last_event_seq == last_seq
    assert msg.tool_trace["interrupted"] is True
    assert msg.tool_trace["usage"] == {
        "prompt_tokens": 120,
        "completion_tokens": 60,
        "total_tokens": 180,
        "stages": {
            "synthesis": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180}
        },
    }
    assert msg.tool_trace["model_selection"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


@pytest.mark.asyncio
async def test_m3_cancelled_error_and_generator_exit_after_60_chunks_preserve_exact_content():
    """Both asyncio.CancelledError and GeneratorExit (aclose) after 60 chunks persist exact 60-chunk partial content."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M3 Cancel & GeneratorExit")
        conv_id = conv.id

    # 1. asyncio.CancelledError after 60 emitted chunks
    emitted_cancel: list[str] = []
    last_seq_cancel = 0
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        gen = conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is a steam generator?",
            provider=_ChunkedStreamProvider(total_chunks=100),
        )
        try:
            async for frame in gen:
                for seq, name, d in _parse_sse([frame]):
                    last_seq_cancel = seq
                    if name == "token":
                        emitted_cancel.append(d["delta"])
                if len(emitted_cancel) == 60:
                    await gen.athrow(asyncio.CancelledError())
        except asyncio.CancelledError:
            pass

    assert len(emitted_cancel) == 60
    async with AsyncSessionLocal() as db:
        msg_c = (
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
    assert msg_c.status == ConversationMessageStatus.INTERRUPTED
    assert msg_c.content == "".join(emitted_cancel)
    assert msg_c.last_event_seq == last_seq_cancel
    assert msg_c.tool_trace["cancelled"] is True
    assert msg_c.tool_trace["usage"]["total_tokens"] == 180
    assert msg_c.tool_trace["model_selection"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"

    # 2. GeneratorExit via aclose() after 60 emitted chunks
    emitted_genexit: list[str] = []
    last_seq_genexit = 0
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        gen2 = conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is a steam generator?",
            provider=_ChunkedStreamProvider(total_chunks=100),
        )
        async for frame in gen2:
            for seq, name, d in _parse_sse([frame]):
                last_seq_genexit = seq
                if name == "token":
                    emitted_genexit.append(d["delta"])
            if len(emitted_genexit) == 60:
                await gen2.aclose()
                break

    assert len(emitted_genexit) == 60
    async with AsyncSessionLocal() as db:
        msg_g = (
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
    assert msg_g.status == ConversationMessageStatus.INTERRUPTED
    assert msg_g.content == "".join(emitted_genexit)
    assert msg_g.last_event_seq == last_seq_genexit
    assert msg_g.tool_trace["cancelled"] is True


@pytest.mark.asyncio
async def test_m3_provider_error_and_unexpected_exception_after_60_chunks_preserve_partial_and_telemetry():
    """AIProviderError and unexpected Exception after 60 chunks persist all 60 chunks, error seq, and M2 telemetry."""
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="M3 Errors 60")
        conv_id = conv.id

    # 1. AIProviderError after 60 chunks
    frames_err: list[str] = []
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        async for frame in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is a steam generator?",
            provider=_ChunkedStreamProvider(
                total_chunks=100,
                fail_after=60,
                fail_exc=AIProviderError("read timeout", code="AI_READ_TIMEOUT", retryable=True),
            ),
        ):
            frames_err.append(frame)

    events_err = _parse_sse(frames_err)
    toks_err = [d["delta"] for _, name, d in events_err if name == "token"]
    assert len(toks_err) == 60
    assert events_err[-1][1] == "error"
    assert events_err[-1][2]["code"] == "AI_READ_TIMEOUT"
    err_seq = events_err[-1][0]

    async with AsyncSessionLocal() as db:
        msg_e = (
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
    assert msg_e.status == ConversationMessageStatus.INTERRUPTED
    assert msg_e.content == "".join(toks_err)
    assert msg_e.last_event_seq == err_seq
    assert msg_e.tool_trace["error_code"] == "AI_READ_TIMEOUT"
    assert msg_e.tool_trace["usage"]["total_tokens"] == 180
    assert msg_e.tool_trace["model_selection"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"

    # 2. Unexpected Exception after 60 chunks
    frames_unexp: list[str] = []
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()
        async for frame in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is a steam generator?",
            provider=_ChunkedStreamProvider(
                total_chunks=100,
                fail_after=60,
                fail_exc=RuntimeError("unexpected stream failure"),
            ),
        ):
            frames_unexp.append(frame)

    events_unexp = _parse_sse(frames_unexp)
    toks_unexp = [d["delta"] for _, name, d in events_unexp if name == "token"]
    assert len(toks_unexp) == 60
    assert events_unexp[-1][1] == "error"
    assert events_unexp[-1][2]["code"] == "CONVERSATION_STREAM_ERROR"
    unexp_seq = events_unexp[-1][0]

    async with AsyncSessionLocal() as db:
        msg_u = (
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
    assert msg_u.status == ConversationMessageStatus.INTERRUPTED
    assert msg_u.content == "".join(toks_unexp)
    assert msg_u.last_event_seq == unexp_seq
    assert msg_u.tool_trace["error_code"] == "CONVERSATION_STREAM_ERROR"
    assert msg_u.tool_trace["usage"]["total_tokens"] == 180
    assert msg_u.tool_trace["model_selection"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"
