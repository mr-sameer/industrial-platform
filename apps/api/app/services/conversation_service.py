"""Conversation persistence, ownership enforcement, and SSE streaming service (V2.1)."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.factory import GENERAL_QA_SYSTEM_PROMPT, get_llm_provider
from app.ai.protocol import AIProviderError, LLMMessage, LLMProvider
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.redis_client import get_redis_client
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)

logger = get_logger(__name__)

_DEFAULT_GENERAL_AI_CITATIONS = [
    {
        "source_type": "general_ai",
        "label": "General Engineering Guidance (not a verified supplier claim)",
    }
]


def hash_guest_token(token: str) -> str:
    """Return SHA-256 hex digest of an opaque guest session token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def format_sse_event(event: str, data: dict[str, Any], seq: int) -> str:
    """Format a single SSE frame with monotonic id:<seq>."""
    payload = {**data, "seq": seq}
    return f"id: {seq}\nevent: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


def _derive_title(content: str) -> str:
    cleaned = " ".join(content.strip().split())
    if len(cleaned) <= 80:
        return cleaned or "New conversation"
    return cleaned[:77].rstrip() + "..."


async def create_conversation(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
    title: str | None = None,
) -> tuple[Conversation, str | None]:
    """Create a conversation for an authenticated user or a bounded guest session."""
    settings = get_settings()
    guest_token: str | None = None
    guest_hash: str | None = None
    guest_expires_at: datetime | None = None

    if user_id is None:
        guest_token = secrets.token_urlsafe(32)
        guest_hash = hash_guest_token(guest_token)
        guest_expires_at = datetime.now(UTC) + timedelta(
            hours=settings.guest_conversation_ttl_hours
        )

    conv = Conversation(
        user_id=user_id,
        guest_session_token_hash=guest_hash,
        guest_expires_at=guest_expires_at,
        title=(title or "New conversation").strip()[:200],
        context_state={},
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv, guest_token


async def list_user_conversations(
    db: AsyncSession, *, user_id: uuid.UUID, limit: int = 50
) -> list[Conversation]:
    """List non-archived conversations belonging to an authenticated user."""
    result = await db.execute(
        select(Conversation)
        .where(
            Conversation.user_id == user_id,
            Conversation.archived_at.is_(None),
        )
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_conversation_for_actor(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    user_id: uuid.UUID | None = None,
    guest_token: str | None = None,
    load_messages: bool = True,
) -> Conversation | None:
    """Return conversation only if owned by user_id or matching non-expired guest token."""
    stmt = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.archived_at.is_(None),
    )
    if load_messages:
        stmt = stmt.options(selectinload(Conversation.messages))

    result = await db.execute(stmt)
    conv = result.scalar_one_or_none()
    if conv is None:
        return None

    if user_id is not None and conv.user_id == user_id:
        return conv

    if guest_token and conv.guest_session_token_hash:
        if conv.guest_expires_at and conv.guest_expires_at < datetime.now(UTC):
            return None
        if secrets.compare_digest(
            hash_guest_token(guest_token), conv.guest_session_token_hash
        ):
            return conv

    return None


async def archive_conversation(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
) -> bool:
    """Soft-archive a conversation owned by user_id."""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.archived_at.is_(None),
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        return False
    conv.archived_at = datetime.now(UTC)
    await db.commit()
    return True


async def get_message_for_actor(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    *,
    user_id: uuid.UUID | None = None,
    guest_token: str | None = None,
) -> ConversationMessage | None:
    """Retrieve a single message for stream recovery after verifying ownership."""
    conv = await get_conversation_for_actor(
        db,
        conversation_id,
        user_id=user_id,
        guest_token=guest_token,
        load_messages=False,
    )
    if conv is None:
        return None

    result = await db.execute(
        select(ConversationMessage).where(
            ConversationMessage.id == message_id,
            ConversationMessage.conversation_id == conversation_id,
        )
    )
    return result.scalar_one_or_none()


async def _find_existing_assistant_for_idempotency(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    client_message_id: uuid.UUID,
) -> ConversationMessage | None:
    result = await db.execute(
        select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.client_message_id == client_message_id,
            ConversationMessage.role == ConversationMessageRole.ASSISTANT,
        )
    )
    return result.scalar_one_or_none()


def _build_llm_context(
    history: list[ConversationMessage], max_messages: int
) -> list[LLMMessage]:
    llm_messages: list[LLMMessage] = [
        LLMMessage(role="system", content=GENERAL_QA_SYSTEM_PROMPT)
    ]
    completed = [
        m
        for m in history
        if m.role in (ConversationMessageRole.USER, ConversationMessageRole.ASSISTANT)
        and m.status == ConversationMessageStatus.COMPLETED
        and m.content
    ]
    for msg in completed[-max_messages:]:
        llm_messages.append(LLMMessage(role=msg.role.value, content=msg.content))
    return llm_messages


async def stream_general_qa_turn(
    db: AsyncSession,
    conversation: Conversation,
    *,
    content: str,
    client_message_id: uuid.UUID | None = None,
    request: Request | None = None,
    provider: LLMProvider | None = None,
) -> AsyncIterator[str]:
    """Execute one GENERAL_QA conversational turn as a reliable SSE stream.

    Guarantees:
    - Idempotent on (conversation_id, client_message_id): replays persisted result
      without re-invoking the AI provider.
    - Monotonically increasing seq IDs per stream.
    - status events permitted throughout execution (including fallback/error transitions).
    - Exactly one terminal event (done or error).
    - Interrupted/failed responses checkpointed cleanly in PostgreSQL.
    """
    settings = get_settings()
    start = time.perf_counter()
    seq = 0

    def next_seq() -> int:
        nonlocal seq
        seq += 1
        return seq

    def _replay_events(existing: ConversationMessage) -> list[str]:
        out: list[str] = []
        out.append(
            format_sse_event(
                "status",
                {
                    "message_id": str(existing.id),
                    "step": "recovery",
                    "label": "Restoring previous response…",
                },
                next_seq(),
            )
        )
        if existing.content:
            out.append(
                format_sse_event(
                    "token",
                    {"message_id": str(existing.id), "delta": existing.content},
                    next_seq(),
                )
            )
        for blk in existing.structured_blocks or []:
            out.append(
                format_sse_event(
                    "block",
                    {"message_id": str(existing.id), **blk},
                    next_seq(),
                )
            )
        if existing.citations:
            out.append(
                format_sse_event(
                    "citations",
                    {"message_id": str(existing.id), "items": existing.citations},
                    next_seq(),
                )
            )
        if existing.status == ConversationMessageStatus.COMPLETED:
            out.append(
                format_sse_event(
                    "done",
                    {
                        "message_id": str(existing.id),
                        "status": existing.status.value,
                        "intent": existing.intent_type or "general_qa",
                        "replayed": True,
                        "latency_ms": int((time.perf_counter() - start) * 1000),
                    },
                    next_seq(),
                )
            )
        elif existing.status == ConversationMessageStatus.STREAMING:
            out.append(
                format_sse_event(
                    "error",
                    {
                        "message_id": str(existing.id),
                        "status": "streaming",
                        "code": "REQUEST_IN_PROGRESS",
                        "message": "This message is already being generated. Please wait a moment and refresh.",
                        "recoverable": True,
                    },
                    next_seq(),
                )
            )
        else:
            out.append(
                format_sse_event(
                    "error",
                    {
                        "message_id": str(existing.id),
                        "status": existing.status.value,
                        "code": existing.tool_trace.get(
                            "error_code", "AI_STREAM_INTERRUPTED"
                        ),
                        "message": "The previous response did not complete. You can ask again.",
                        "recoverable": True,
                    },
                    next_seq(),
                )
            )
        return out

    idem_lock_key: str | None = None
    idem_lock_acquired = False

    # 1. Idempotency check + short-lived Redis lock (SEC-3 concurrency guard)
    if client_message_id is not None:
        existing = await _find_existing_assistant_for_idempotency(
            db, conversation.id, client_message_id
        )
        if existing is not None:
            for frame in _replay_events(existing):
                yield frame
            return

        idem_lock_key = f"conv:idem:{conversation.id}:{client_message_id}"
        try:
            redis_client = get_redis_client()
            idem_lock_acquired = bool(
                await redis_client.set(idem_lock_key, "1", nx=True, ex=60)
            )
            if not idem_lock_acquired:
                existing_after = await _find_existing_assistant_for_idempotency(
                    db, conversation.id, client_message_id
                )
                if existing_after is not None:
                    for frame in _replay_events(existing_after):
                        yield frame
                    return
                yield format_sse_event(
                    "error",
                    {
                        "status": "streaming",
                        "code": "REQUEST_IN_PROGRESS",
                        "message": "This request is already being processed.",
                        "recoverable": True,
                    },
                    next_seq(),
                )
                return
        except Exception:
            # Fail open on Redis lock error; DB unique constraint remains authoritative
            idem_lock_key = None

    # 2. Persist user message + streaming assistant placeholder (with IntegrityError replay guard)
    # Assign strictly ordered timestamps so user always precedes assistant even within one transaction.
    turn_started_at = datetime.now(UTC)
    user_msg = ConversationMessage(
        conversation_id=conversation.id,
        client_message_id=client_message_id,
        role=ConversationMessageRole.USER,
        status=ConversationMessageStatus.COMPLETED,
        content=content.strip(),
        intent_type="general_qa",
        created_at=turn_started_at,
        updated_at=turn_started_at,
    )
    assistant_msg = ConversationMessage(
        conversation_id=conversation.id,
        client_message_id=client_message_id,
        role=ConversationMessageRole.ASSISTANT,
        status=ConversationMessageStatus.STREAMING,
        content="",
        intent_type="general_qa",
        structured_blocks=[],
        citations=[],
        tool_trace={},
        last_event_seq=0,
        created_at=turn_started_at + timedelta(milliseconds=1),
        updated_at=turn_started_at + timedelta(milliseconds=1),
    )
    if conversation.title == "New conversation":
        conversation.title = _derive_title(content)
    conversation.updated_at = datetime.now(UTC)
    db.add(user_msg)
    db.add(assistant_msg)
    try:
        await db.commit()
        await db.refresh(assistant_msg)
    except IntegrityError:
        await db.rollback()
        if client_message_id is not None:
            existing_race = await _find_existing_assistant_for_idempotency(
                db, conversation.id, client_message_id
            )
            if existing_race is not None:
                for frame in _replay_events(existing_race):
                    yield frame
                return
        yield format_sse_event(
            "error",
            {
                "status": "failed",
                "code": "DUPLICATE_REQUEST",
                "message": "Duplicate request detected. Please reload the conversation.",
                "recoverable": True,
            },
            next_seq(),
        )
        return

    yield format_sse_event(
        "status",
        {
            "message_id": str(assistant_msg.id),
            "step": "intent",
            "label": "Understanding your question…",
        },
        next_seq(),
    )

    # 3. Load bounded history for multi-turn context (deterministic turn ordering)
    hist_result = await db.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(
            ConversationMessage.created_at.asc(),
            case(
                (ConversationMessage.role == ConversationMessageRole.USER, 0),
                (ConversationMessage.role == ConversationMessageRole.ASSISTANT, 1),
                else_=2,
            ),
            ConversationMessage.id.asc(),
        )
    )
    history = list(hist_result.scalars().all())
    llm_messages = _build_llm_context(history, settings.ai_context_max_messages)

    active_provider = provider if provider is not None else get_llm_provider(settings)
    owns_provider = provider is None and active_provider is not None

    if active_provider is None:
        assistant_msg.status = ConversationMessageStatus.FAILED
        assistant_msg.tool_trace = {
            "error_code": "AI_PROVIDER_UNAVAILABLE",
            "latency_ms": int((time.perf_counter() - start) * 1000),
        }
        assistant_msg.last_event_seq = seq + 1
        await db.commit()
        yield format_sse_event(
            "error",
            {
                "message_id": str(assistant_msg.id),
                "status": "failed",
                "code": "AI_PROVIDER_UNAVAILABLE",
                "message": "Razemind's AI service is currently unavailable. Please try again shortly or use catalog search.",
                "recoverable": True,
            },
            next_seq(),
        )
        return

    yield format_sse_event(
        "status",
        {
            "message_id": str(assistant_msg.id),
            "step": "synthesizing",
            "label": "Drafting engineering guidance…",
        },
        next_seq(),
    )

    accumulated: list[str] = []
    chunk_count = 0
    usage_dict: dict[str, int] = {}

    try:
        async for chunk in active_provider.stream(llm_messages):
            if request is not None and await request.is_disconnected():
                assistant_msg.content = "".join(accumulated)
                assistant_msg.status = ConversationMessageStatus.INTERRUPTED
                assistant_msg.last_event_seq = seq
                assistant_msg.tool_trace = {
                    "provider": active_provider.provider_name,
                    "model": active_provider.model_name,
                    "interrupted": True,
                    "latency_ms": int((time.perf_counter() - start) * 1000),
                }
                await db.commit()
                return

            if chunk.usage is not None:
                usage_dict = {
                    "prompt_tokens": chunk.usage.prompt_tokens,
                    "completion_tokens": chunk.usage.completion_tokens,
                    "total_tokens": chunk.usage.total_tokens,
                }

            if chunk.delta:
                accumulated.append(chunk.delta)
                chunk_count += 1
                s = next_seq()
                yield format_sse_event(
                    "token",
                    {"message_id": str(assistant_msg.id), "delta": chunk.delta},
                    s,
                )
                # Periodic checkpoint every 25 chunks for interruption recovery
                if chunk_count % 25 == 0:
                    assistant_msg.content = "".join(accumulated)
                    assistant_msg.last_event_seq = s
                    await db.commit()

        final_content = "".join(accumulated).strip()
        if not final_content:
            raise AIProviderError(
                "AI provider returned an empty response",
                code="AI_EMPTY_RESPONSE",
                retryable=True,
            )

        citations_seq = next_seq()
        yield format_sse_event(
            "citations",
            {
                "message_id": str(assistant_msg.id),
                "items": _DEFAULT_GENERAL_AI_CITATIONS,
            },
            citations_seq,
        )

        done_seq = next_seq()
        latency_ms = int((time.perf_counter() - start) * 1000)
        assistant_msg.content = final_content
        assistant_msg.status = ConversationMessageStatus.COMPLETED
        assistant_msg.citations = list(_DEFAULT_GENERAL_AI_CITATIONS)
        assistant_msg.last_event_seq = done_seq
        assistant_msg.tool_trace = {
            "provider": active_provider.provider_name,
            "model": active_provider.model_name,
            "usage": usage_dict,
            "latency_ms": latency_ms,
            "fallback_used": False,
        }
        conversation.updated_at = datetime.now(UTC)
        await db.commit()

        yield format_sse_event(
            "done",
            {
                "message_id": str(assistant_msg.id),
                "status": "completed",
                "intent": "general_qa",
                "replayed": False,
                "latency_ms": latency_ms,
            },
            done_seq,
        )
    except AIProviderError as exc:
        partial = "".join(accumulated)
        status_after = (
            ConversationMessageStatus.INTERRUPTED
            if partial
            else ConversationMessageStatus.FAILED
        )
        yield format_sse_event(
            "status",
            {
                "message_id": str(assistant_msg.id),
                "step": "fallback",
                "label": "AI provider temporarily unavailable",
            },
            next_seq(),
        )
        err_seq = next_seq()
        assistant_msg.content = partial
        assistant_msg.status = status_after
        assistant_msg.last_event_seq = err_seq
        assistant_msg.tool_trace = {
            "provider": active_provider.provider_name,
            "model": active_provider.model_name,
            "error_code": exc.code,
            "latency_ms": int((time.perf_counter() - start) * 1000),
        }
        await db.commit()
        yield format_sse_event(
            "error",
            {
                "message_id": str(assistant_msg.id),
                "status": status_after.value,
                "code": exc.code,
                "message": "Razemind could not complete the AI response right now. Please retry in a moment.",
                "recoverable": exc.retryable,
            },
            err_seq,
        )
    except Exception as exc:
        logger.warning(
            "conversation_stream_unexpected_error",
            conversation_id=str(conversation.id),
            error_type=type(exc).__name__,
        )
        partial = "".join(accumulated)
        status_after = (
            ConversationMessageStatus.INTERRUPTED
            if partial
            else ConversationMessageStatus.FAILED
        )
        err_seq = next_seq()
        assistant_msg.content = partial
        assistant_msg.status = status_after
        assistant_msg.last_event_seq = err_seq
        assistant_msg.tool_trace = {
            "error_code": "CONVERSATION_STREAM_ERROR",
            "latency_ms": int((time.perf_counter() - start) * 1000),
        }
        await db.commit()
        yield format_sse_event(
            "error",
            {
                "message_id": str(assistant_msg.id),
                "status": status_after.value,
                "code": "CONVERSATION_STREAM_ERROR",
                "message": "An unexpected error interrupted the response. Please try again.",
                "recoverable": True,
            },
            err_seq,
        )
    finally:
        if owns_provider and active_provider is not None:
            await active_provider.close()
        if idem_lock_key and idem_lock_acquired:
            try:
                await get_redis_client().delete(idem_lock_key)
            except Exception:
                pass
