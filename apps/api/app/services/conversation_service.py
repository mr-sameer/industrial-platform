"""Conversation persistence, ownership enforcement, and V2.2 intelligence SSE streaming service."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
from fastapi import Request
from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.factory import GENERAL_QA_SYSTEM_PROMPT, get_llm_provider
from app.ai.protocol import AIProviderError, LLMMessage, LLMProvider
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.redis_client import get_redis_client, prefix_redis_key
from app.db.session import AsyncSessionLocal
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.services.intelligence_router import (
    FastPathKind,
    IntelligenceExecutionResult,
    build_grounded_synthesis_messages,
    classify_intent,
    classify_intent_deterministic,
    execute_intelligence_plan,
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


def _build_fast_path_reply(kind: FastPathKind, content: str) -> str:
    """Return a concise, deterministic reply for pure greetings, acknowledgements, or closings."""
    if kind == "greeting":
        return (
            "Hello! I'm Razemind, your industrial & company intelligence assistant. "
            "Ask an engineering question, or ask me to discover suppliers, inspect a company dossier, "
            "or compare products."
        )
    if kind == "acknowledgement":
        lower = content.strip().lower()
        if "thank" in lower or lower in {"thx", "ty"}:
            return (
                "You're welcome! Let me know whenever you'd like to research a company, "
                "discover suppliers, compare specifications, or ask an engineering question."
            )
        return (
            "Got it. Let me know whenever you'd like to discover suppliers, "
            "inspect a company dossier, compare products, or ask an engineering question."
        )
    return (
        "Goodbye! Feel free to return anytime for supplier discovery, "
        "company verification insights, or engineering guidance."
    )


def _extract_provider_retries(provider: LLMProvider | None) -> int:
    """Safely sum retry counts tracked on NemotronProvider without assuming internal attributes."""
    if provider is None:
        return 0
    total = 0
    for attr in ("last_complete_metrics", "last_stream_metrics"):
        metrics = getattr(provider, attr, None)
        if metrics is not None:
            total += int(getattr(metrics, "retry_count", 0) or 0)
    return total


def _build_turn_tool_trace(
    *,
    intent: str,
    classifier_source: str,
    latency_ms: int,
    stage_timings_ms: dict[str, int | None],
    model_selection: dict[str, Any],
    retry_count: int = 0,
    failure_category: str | None = None,
    fast_path_kind: FastPathKind | None = None,
    provider: LLMProvider | None = None,
    usage: dict[str, int] | None = None,
    fallback_used: bool | None = None,
    fallback_reason: str | None = None,
    error_code: str | None = None,
    classifier_error_code: str | None = None,
    interrupted: bool | None = None,
    cancelled: bool | None = None,
    intel_result: IntelligenceExecutionResult | None = None,
) -> dict[str, Any]:
    """Build backward-compatible tool_trace payload enriched with P1 stage telemetry."""
    trace: dict[str, Any] = {
        "intent": intent,
        "classifier_source": classifier_source,
        "fast_path": fast_path_kind is not None,
        "latency_ms": latency_ms,
        "stage_timings_ms": stage_timings_ms,
        "model_selection": model_selection,
        "retry_count": retry_count,
        "failure_category": failure_category,
    }
    if fast_path_kind is not None:
        trace["fast_path_kind"] = fast_path_kind
    if provider is not None:
        trace["provider"] = provider.provider_name
        trace["model"] = provider.model_name
    elif fast_path_kind is not None:
        trace["provider"] = None
        trace["model"] = None
    if usage is not None:
        trace["usage"] = usage
    if fallback_used is not None:
        trace["fallback_used"] = fallback_used
    if fallback_reason is not None:
        trace["fallback_reason"] = fallback_reason
    if error_code is not None:
        trace["error_code"] = error_code
    if classifier_error_code is not None:
        trace["classifier_error_code"] = classifier_error_code
    if interrupted is not None:
        trace["interrupted"] = interrupted
    if cancelled is not None:
        trace["cancelled"] = cancelled
    if intel_result is not None:
        trace["classifier_source"] = intel_result.plan.classifier_source
        trace["tool_metrics"] = intel_result.tool_metrics
    return trace


def _log_turn_telemetry(
    *,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    status: str,
    trace: dict[str, Any],
) -> None:
    """Emit structured stage-level telemetry without secrets, API keys, or user message text."""
    logger.info(
        "conversation_turn_telemetry",
        conversation_id=str(conversation_id),
        message_id=str(message_id),
        status=status,
        intent=trace.get("intent"),
        classifier_source=trace.get("classifier_source"),
        fast_path=trace.get("fast_path"),
        fast_path_kind=trace.get("fast_path_kind"),
        provider=trace.get("provider"),
        model=trace.get("model"),
        model_selection_mode=(trace.get("model_selection") or {}).get("mode"),
        retry_count=trace.get("retry_count", 0),
        failure_category=trace.get("failure_category"),
        error_code=trace.get("error_code"),
        stage_timings_ms=trace.get("stage_timings_ms"),
    )


async def _run_shielded_cleanup(
    coro: Awaitable[Any], *, timeout: float = 5.0
) -> None:
    """Run short async cleanup safely even inside a cancelled task or AnyIO cancel scope."""
    with anyio.CancelScope(shield=True):
        await asyncio.shield(asyncio.wait_for(coro, timeout=timeout))


async def _persist_interrupted_on_cancel(
    *,
    message_id: uuid.UUID,
    conversation_id: uuid.UUID,
    partial_content: str,
    last_event_seq: int,
    tool_trace: dict[str, Any],
) -> None:
    """Persist INTERRUPTED status via a fresh session when an SSE stream is cancelled."""
    async with AsyncSessionLocal() as cleanup_db:
        msg_res = await cleanup_db.execute(
            select(ConversationMessage).where(ConversationMessage.id == message_id)
        )
        msg = msg_res.scalar_one_or_none()
        if msg is None or msg.status != ConversationMessageStatus.STREAMING:
            return

        now = datetime.now(UTC)
        msg.content = partial_content
        msg.status = ConversationMessageStatus.INTERRUPTED
        msg.last_event_seq = last_event_seq
        msg.tool_trace = tool_trace
        msg.updated_at = now

        conv_res = await cleanup_db.execute(
            select(Conversation).where(Conversation.id == conversation_id)
        )
        conv = conv_res.scalar_one_or_none()
        if conv is not None:
            conv.updated_at = now

        await cleanup_db.commit()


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


async def stream_conversation_turn(
    db: AsyncSession,
    conversation: Conversation,
    *,
    content: str,
    client_message_id: uuid.UUID | None = None,
    request: Request | None = None,
    provider: LLMProvider | None = None,
) -> AsyncIterator[str]:
    """Execute one Razemind V2.2 conversational turn as a reliable SSE stream.

    Routes ordinary-language intent deterministically across existing ForgeX
    intelligence engines (discovery, company intelligence, product intelligence,
    comparison, requirement analysis) or general AI Q&A while guaranteeing:
    - Idempotent on (conversation_id, client_message_id): replays persisted result
      (including structured_blocks and citations) without re-invoking tools or AI.
    - Monotonically increasing seq IDs per stream.
    - status events permitted throughout execution (intent -> tools -> synthesis/fallback).
    - Structured `block` events persisted immediately for reload & interruption recovery.
    - Exactly one terminal event (done or error).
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

        idem_lock_key = prefix_redis_key(f"conv:idem:{conversation.id}:{client_message_id}")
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
    conversation_id = conversation.id
    db.add(user_msg)
    db.add(assistant_msg)
    try:
        await db.commit()
        await db.refresh(assistant_msg)
    except IntegrityError:
        await db.rollback()
        if client_message_id is not None:
            existing_race = await _find_existing_assistant_for_idempotency(
                db, conversation_id, client_message_id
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

    assistant_msg_id = assistant_msg.id

    active_provider: LLMProvider | None = None
    owns_provider = False

    accumulated: list[str] = []
    chunk_count = 0
    usage_dict: dict[str, int] = {}
    resolved_intent = "general_qa"
    intel_result: IntelligenceExecutionResult | None = None
    terminal_persisted = False

    classification_ms = 0
    tool_execution_ms = 0
    router_ms = 0
    model_request_start_ms: int | None = None
    first_token_ms: int | None = None
    provider_ttft_ms: int | None = None
    end_to_first_token_ms: int | None = None
    generation_duration_ms: int | None = None
    model_request_duration_ms: int | None = None
    classifier_source = "deterministic"
    fast_path_kind: FastPathKind | None = None
    classifier_error_code: str | None = None
    model_request_start: float | None = None
    first_token_at: float | None = None

    def _stage_timings(total_ms: int) -> dict[str, int | None]:
        return {
            "classification_ms": classification_ms,
            "router_ms": router_ms,
            "tool_execution_ms": tool_execution_ms,
            "model_request_start_ms": model_request_start_ms,
            "time_to_first_token_ms": first_token_ms,
            "provider_ttft_ms": provider_ttft_ms,
            "end_to_first_token_ms": end_to_first_token_ms,
            "generation_duration_ms": generation_duration_ms,
            "model_request_duration_ms": model_request_duration_ms,
            "total_request_duration_ms": total_ms,
        }

    def _model_selection() -> dict[str, Any]:
        if fast_path_kind is not None:
            return {
                "mode": "deterministic_fast_path",
                "provider": None,
                "model": None,
                "reason": fast_path_kind,
            }
        if active_provider is None:
            return {
                "mode": "offline_fallback",
                "provider": None,
                "model": None,
                "reason": "provider_unavailable",
            }
        return {
            "mode": "single_model",
            "provider": active_provider.provider_name,
            "model": active_provider.model_name,
            "reason": "configured_default",
        }

    try:
        yield format_sse_event(
            "status",
            {
                "message_id": str(assistant_msg.id),
                "step": "intent",
                "label": "Understanding your request…",
            },
            next_seq(),
        )

        # 3. Deterministic conversational fast path before history/LLM overhead
        router_start = time.perf_counter()
        det_plan = (
            classify_intent_deterministic(content, conversation.context_state)
            if settings.enable_intelligence_routing
            else None
        )
        if det_plan is not None and det_plan.fast_path_kind is not None:
            classification_ms = int((time.perf_counter() - router_start) * 1000)
            router_ms = classification_ms
            fast_path_kind = det_plan.fast_path_kind
            classifier_source = det_plan.classifier_source

            if request is not None and await request.is_disconnected():
                latency_ms = int((time.perf_counter() - start) * 1000)
                trace = _build_turn_tool_trace(
                    intent=resolved_intent,
                    classifier_source=classifier_source,
                    latency_ms=latency_ms,
                    stage_timings_ms=_stage_timings(latency_ms),
                    model_selection=_model_selection(),
                    fast_path_kind=fast_path_kind,
                    interrupted=True,
                )
                assistant_msg.content = ""
                assistant_msg.status = ConversationMessageStatus.INTERRUPTED
                assistant_msg.last_event_seq = seq
                assistant_msg.tool_trace = trace
                await db.commit()
                terminal_persisted = True
                _log_turn_telemetry(
                    conversation_id=conversation.id,
                    message_id=assistant_msg.id,
                    status="interrupted",
                    trace=trace,
                )
                return

            fast_reply = _build_fast_path_reply(fast_path_kind, content)
            tok_seq = next_seq()
            first_token_ms = int((time.perf_counter() - start) * 1000)
            provider_ttft_ms = None
            end_to_first_token_ms = first_token_ms
            generation_duration_ms = 0
            model_request_duration_ms = 0
            accumulated.append(fast_reply)
            chunk_count = 1
            yield format_sse_event(
                "token",
                {"message_id": str(assistant_msg.id), "delta": fast_reply},
                tok_seq,
            )

            done_seq = next_seq()
            latency_ms = int((time.perf_counter() - start) * 1000)
            trace = _build_turn_tool_trace(
                intent=resolved_intent,
                classifier_source=classifier_source,
                latency_ms=latency_ms,
                stage_timings_ms=_stage_timings(latency_ms),
                model_selection=_model_selection(),
                fast_path_kind=fast_path_kind,
                fallback_used=False,
            )
            assistant_msg.content = fast_reply
            assistant_msg.status = ConversationMessageStatus.COMPLETED
            assistant_msg.citations = []
            assistant_msg.last_event_seq = done_seq
            assistant_msg.tool_trace = trace
            conversation.updated_at = datetime.now(UTC)
            await db.commit()
            terminal_persisted = True
            _log_turn_telemetry(
                conversation_id=conversation.id,
                message_id=assistant_msg.id,
                status="completed",
                trace=trace,
            )
            yield format_sse_event(
                "done",
                {
                    "message_id": str(assistant_msg.id),
                    "status": "completed",
                    "intent": resolved_intent,
                    "replayed": False,
                    "latency_ms": latency_ms,
                },
                done_seq,
            )
            return

        active_provider = provider if provider is not None else get_llm_provider(settings)
        owns_provider = provider is None and active_provider is not None

        # 4. Load bounded history for multi-turn context (deterministic turn ordering)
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

        # 5. V2.2 Hybrid Intent Routing & Deterministic ForgeX Tool Execution
        if settings.enable_intelligence_routing:
            cls_start = time.perf_counter()
            plan = await classify_intent(
                content,
                context_state=conversation.context_state,
                provider=active_provider,
                precomputed_deterministic=det_plan,
            )
            classification_ms = int((time.perf_counter() - cls_start) * 1000)
            classifier_source = plan.classifier_source
            classifier_error_code = plan.classifier_error_code

            if plan.intent != "general_qa":
                pre_step_label = {
                    "discovery": "Searching verified industrial catalog…",
                    "company_intelligence": "Inspecting company dossier, verification & provenance…",
                    "product_intelligence": "Inspecting product specifications & supplier offerings…",
                    "comparison": "Comparing canonical specifications & supplier evidence…",
                    "requirement_analysis": "Extracting technical criteria & matching suppliers…",
                }.get(plan.intent, "Running industrial intelligence lookup…")
                yield format_sse_event(
                    "status",
                    {
                        "message_id": str(assistant_msg.id),
                        "step": plan.intent,
                        "label": pre_step_label,
                    },
                    next_seq(),
                )
                tool_start = time.perf_counter()
                intel_result = await execute_intelligence_plan(
                    db,
                    raw_text=content,
                    plan=plan,
                    context_state=conversation.context_state,
                )
                tool_execution_ms = int((time.perf_counter() - tool_start) * 1000)
                resolved_intent = intel_result.intent
                user_msg.intent_type = resolved_intent
                assistant_msg.intent_type = resolved_intent

                if intel_result.blocks:
                    for blk in intel_result.blocks:
                        blk_seq = next_seq()
                        yield format_sse_event(
                            "block",
                            {
                                "message_id": str(assistant_msg.id),
                                "type": blk["type"],
                                "payload": blk["payload"],
                            },
                            blk_seq,
                        )
                    assistant_msg.structured_blocks = list(intel_result.blocks)
                    assistant_msg.last_event_seq = seq
                if intel_result.context_state_update:
                    conversation.context_state = {
                        **(conversation.context_state or {}),
                        **intel_result.context_state_update,
                    }
                await db.commit()
            router_ms = classification_ms + tool_execution_ms

        has_grounded_blocks = bool(
            intel_result is not None
            and not intel_result.fallback_to_general_qa
            and intel_result.blocks
        )
        effective_citations = (
            list(intel_result.citations)
            if intel_result is not None and intel_result.citations
            else list(_DEFAULT_GENERAL_AI_CITATIONS)
        )

        # 6. If AI provider is unavailable:
        #    - For grounded catalog intelligence turns, emit deterministic summary + blocks (graceful degradation).
        #    - For pure general_qa turns, preserve recoverable AI_PROVIDER_UNAVAILABLE error contract.
        if active_provider is None:
            retry_total = _extract_provider_retries(active_provider)
            if has_grounded_blocks and intel_result is not None:
                yield format_sse_event(
                    "status",
                    {
                        "message_id": str(assistant_msg.id),
                        "step": "fallback",
                        "label": "AI synthesizer offline — presenting verified catalog intelligence",
                    },
                    next_seq(),
                )
                fallback_text = intel_result.deterministic_summary.strip()
                if fallback_text:
                    yield format_sse_event(
                        "token",
                        {"message_id": str(assistant_msg.id), "delta": fallback_text},
                        next_seq(),
                    )
                yield format_sse_event(
                    "citations",
                    {"message_id": str(assistant_msg.id), "items": effective_citations},
                    next_seq(),
                )
                done_seq = next_seq()
                latency_ms = int((time.perf_counter() - start) * 1000)
                trace = _build_turn_tool_trace(
                    intent=resolved_intent,
                    classifier_source=classifier_source,
                    latency_ms=latency_ms,
                    stage_timings_ms=_stage_timings(latency_ms),
                    model_selection=_model_selection(),
                    retry_count=retry_total,
                    fallback_used=True,
                    fallback_reason="AI_PROVIDER_UNAVAILABLE",
                    classifier_error_code=classifier_error_code,
                    intel_result=intel_result,
                )
                assistant_msg.content = fallback_text
                assistant_msg.status = ConversationMessageStatus.COMPLETED
                assistant_msg.citations = effective_citations
                assistant_msg.last_event_seq = done_seq
                assistant_msg.tool_trace = trace
                conversation.updated_at = datetime.now(UTC)
                await db.commit()
                terminal_persisted = True
                _log_turn_telemetry(
                    conversation_id=conversation.id,
                    message_id=assistant_msg.id,
                    status="completed",
                    trace=trace,
                )
                yield format_sse_event(
                    "done",
                    {
                        "message_id": str(assistant_msg.id),
                        "status": "completed",
                        "intent": resolved_intent,
                        "replayed": False,
                        "latency_ms": latency_ms,
                    },
                    done_seq,
                )
                return

            err_seq = next_seq()
            latency_ms = int((time.perf_counter() - start) * 1000)
            trace = _build_turn_tool_trace(
                intent=resolved_intent,
                classifier_source=classifier_source,
                latency_ms=latency_ms,
                stage_timings_ms=_stage_timings(latency_ms),
                model_selection=_model_selection(),
                retry_count=retry_total,
                failure_category="provider_unavailable",
                error_code="AI_PROVIDER_UNAVAILABLE",
                classifier_error_code=classifier_error_code,
            )
            assistant_msg.status = ConversationMessageStatus.FAILED
            assistant_msg.tool_trace = trace
            assistant_msg.last_event_seq = err_seq
            await db.commit()
            terminal_persisted = True
            _log_turn_telemetry(
                conversation_id=conversation.id,
                message_id=assistant_msg.id,
                status="failed",
                trace=trace,
            )
            yield format_sse_event(
                "error",
                {
                    "message_id": str(assistant_msg.id),
                    "status": "failed",
                    "code": "AI_PROVIDER_UNAVAILABLE",
                    "message": "Razemind's AI service is currently unavailable. Please try again shortly or use catalog search.",
                    "recoverable": True,
                },
                err_seq,
            )
            return

        # 7. Stream synthesis via configured LLMProvider (grounded when intelligence blocks exist)
        synthesis_messages = (
            build_grounded_synthesis_messages(llm_messages, intel_result.grounded_context)
            if has_grounded_blocks and intel_result is not None
            else llm_messages
        )
        synthesis_label = (
            "Synthesizing intelligence brief…"
            if has_grounded_blocks
            else "Drafting engineering guidance…"
        )
        yield format_sse_event(
            "status",
            {
                "message_id": str(assistant_msg.id),
                "step": "synthesizing",
                "label": synthesis_label,
            },
            next_seq(),
        )

        model_request_start = time.perf_counter()
        model_request_start_ms = int((model_request_start - start) * 1000)

        async for chunk in active_provider.stream(synthesis_messages):
            if request is not None and await request.is_disconnected():
                now_perf = time.perf_counter()
                latency_ms = int((now_perf - start) * 1000)
                model_request_duration_ms = int((now_perf - model_request_start) * 1000)
                if first_token_at is not None:
                    generation_duration_ms = int((now_perf - first_token_at) * 1000)
                trace = _build_turn_tool_trace(
                    intent=resolved_intent,
                    classifier_source=classifier_source,
                    latency_ms=latency_ms,
                    stage_timings_ms=_stage_timings(latency_ms),
                    model_selection=_model_selection(),
                    retry_count=_extract_provider_retries(active_provider),
                    failure_category="cancelled",
                    provider=active_provider,
                    interrupted=True,
                    classifier_error_code=classifier_error_code,
                    intel_result=intel_result,
                )
                assistant_msg.content = "".join(accumulated)
                assistant_msg.status = ConversationMessageStatus.INTERRUPTED
                assistant_msg.last_event_seq = seq
                assistant_msg.tool_trace = trace
                await db.commit()
                terminal_persisted = True
                _log_turn_telemetry(
                    conversation_id=conversation.id,
                    message_id=assistant_msg.id,
                    status="interrupted",
                    trace=trace,
                )
                return

            if chunk.usage is not None:
                usage_dict = {
                    "prompt_tokens": chunk.usage.prompt_tokens,
                    "completion_tokens": chunk.usage.completion_tokens,
                    "total_tokens": chunk.usage.total_tokens,
                }

            if chunk.delta:
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                    first_token_ms = int((first_token_at - model_request_start) * 1000)
                    provider_ttft_ms = first_token_ms
                    end_to_first_token_ms = int((first_token_at - start) * 1000)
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

        stream_end = time.perf_counter()
        model_request_duration_ms = int((stream_end - model_request_start) * 1000)
        generation_duration_ms = (
            int((stream_end - first_token_at) * 1000)
            if first_token_at is not None
            else 0
        )

        final_content = "".join(accumulated).strip()
        if not final_content:
            raise AIProviderError(
                "AI provider returned an empty response",
                code="AI_EMPTY_RESPONSE",
                retryable=True,
                failure_category="empty_response",
            )

        citations_seq = next_seq()
        yield format_sse_event(
            "citations",
            {
                "message_id": str(assistant_msg.id),
                "items": effective_citations,
            },
            citations_seq,
        )

        done_seq = next_seq()
        latency_ms = int((time.perf_counter() - start) * 1000)
        trace = _build_turn_tool_trace(
            intent=resolved_intent,
            classifier_source=classifier_source,
            latency_ms=latency_ms,
            stage_timings_ms=_stage_timings(latency_ms),
            model_selection=_model_selection(),
            retry_count=_extract_provider_retries(active_provider),
            provider=active_provider,
            usage=usage_dict,
            fallback_used=False,
            classifier_error_code=classifier_error_code,
            intel_result=intel_result,
        )
        assistant_msg.content = final_content
        assistant_msg.status = ConversationMessageStatus.COMPLETED
        assistant_msg.citations = effective_citations
        assistant_msg.last_event_seq = done_seq
        assistant_msg.tool_trace = trace
        conversation.updated_at = datetime.now(UTC)
        await db.commit()
        terminal_persisted = True
        _log_turn_telemetry(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            status="completed",
            trace=trace,
        )

        yield format_sse_event(
            "done",
            {
                "message_id": str(assistant_msg.id),
                "status": "completed",
                "intent": resolved_intent,
                "replayed": False,
                "latency_ms": latency_ms,
            },
            done_seq,
        )
    except (asyncio.CancelledError, GeneratorExit) as cancel_exc:
        now_perf = time.perf_counter()
        latency_ms = int((now_perf - start) * 1000)
        if model_request_start is not None:
            model_request_duration_ms = int((now_perf - model_request_start) * 1000)
        if first_token_at is not None:
            generation_duration_ms = int((now_perf - first_token_at) * 1000)
        logger.info(
            "conversation_stream_cancelled",
            conversation_id=str(conversation_id),
            message_id=str(assistant_msg_id),
            cancel_type=type(cancel_exc).__name__,
            chunks_received=chunk_count,
        )
        if not terminal_persisted:
            cancel_trace = _build_turn_tool_trace(
                intent=resolved_intent,
                classifier_source=classifier_source,
                latency_ms=latency_ms,
                stage_timings_ms=_stage_timings(latency_ms),
                model_selection=_model_selection(),
                retry_count=_extract_provider_retries(active_provider),
                failure_category="cancelled",
                fast_path_kind=fast_path_kind,
                provider=active_provider,
                interrupted=True,
                cancelled=True,
                classifier_error_code=classifier_error_code,
                intel_result=intel_result,
            )
            try:
                try:
                    await _run_shielded_cleanup(db.rollback(), timeout=2.0)
                except Exception:
                    pass
                await _run_shielded_cleanup(
                    _persist_interrupted_on_cancel(
                        message_id=assistant_msg_id,
                        conversation_id=conversation_id,
                        partial_content="".join(accumulated),
                        last_event_seq=seq,
                        tool_trace=cancel_trace,
                    )
                )
                terminal_persisted = True
                _log_turn_telemetry(
                    conversation_id=conversation_id,
                    message_id=assistant_msg_id,
                    status="interrupted",
                    trace=cancel_trace,
                )
            except Exception as cleanup_exc:
                logger.warning(
                    "conversation_stream_cancel_persist_failed",
                    conversation_id=str(conversation_id),
                    message_id=str(assistant_msg_id),
                    error_type=type(cleanup_exc).__name__,
                )
        raise
    except AIProviderError as exc:
        now_perf = time.perf_counter()
        if model_request_start is not None:
            model_request_duration_ms = int((now_perf - model_request_start) * 1000)
        if first_token_at is not None:
            generation_duration_ms = int((now_perf - first_token_at) * 1000)
        retry_total = max(getattr(exc, "retry_count", 0), _extract_provider_retries(active_provider))
        failure_cat = getattr(exc, "failure_category", None) or exc.code.lower()
        partial = "".join(accumulated)
        # If deterministic intelligence blocks already succeeded and no partial prose leaked,
        # degrade gracefully to deterministic summary rather than discarding catalog results.
        if (
            not partial
            and intel_result is not None
            and not intel_result.fallback_to_general_qa
            and intel_result.blocks
            and intel_result.deterministic_summary.strip()
        ):
            yield format_sse_event(
                "status",
                {
                    "message_id": str(assistant_msg.id),
                    "step": "fallback",
                    "label": "AI synthesizer unavailable — showing verified catalog summary",
                },
                next_seq(),
            )
            fallback_text = intel_result.deterministic_summary.strip()
            yield format_sse_event(
                "token",
                {"message_id": str(assistant_msg.id), "delta": fallback_text},
                next_seq(),
            )
            cites = list(intel_result.citations) or list(_DEFAULT_GENERAL_AI_CITATIONS)
            yield format_sse_event(
                "citations",
                {"message_id": str(assistant_msg.id), "items": cites},
                next_seq(),
            )
            done_seq = next_seq()
            latency_ms = int((time.perf_counter() - start) * 1000)
            trace = _build_turn_tool_trace(
                intent=resolved_intent,
                classifier_source=classifier_source,
                latency_ms=latency_ms,
                stage_timings_ms=_stage_timings(latency_ms),
                model_selection=_model_selection(),
                retry_count=retry_total,
                failure_category=failure_cat,
                provider=active_provider,
                error_code=exc.code,
                fallback_used=True,
                classifier_error_code=classifier_error_code,
                intel_result=intel_result,
            )
            assistant_msg.content = fallback_text
            assistant_msg.status = ConversationMessageStatus.COMPLETED
            assistant_msg.citations = cites
            assistant_msg.last_event_seq = done_seq
            assistant_msg.tool_trace = trace
            conversation.updated_at = datetime.now(UTC)
            await db.commit()
            terminal_persisted = True
            _log_turn_telemetry(
                conversation_id=conversation.id,
                message_id=assistant_msg.id,
                status="completed",
                trace=trace,
            )
            yield format_sse_event(
                "done",
                {
                    "message_id": str(assistant_msg.id),
                    "status": "completed",
                    "intent": resolved_intent,
                    "replayed": False,
                    "latency_ms": latency_ms,
                },
                done_seq,
            )
            return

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
        latency_ms = int((time.perf_counter() - start) * 1000)
        trace = _build_turn_tool_trace(
            intent=resolved_intent,
            classifier_source=classifier_source,
            latency_ms=latency_ms,
            stage_timings_ms=_stage_timings(latency_ms),
            model_selection=_model_selection(),
            retry_count=retry_total,
            failure_category=failure_cat,
            provider=active_provider,
            error_code=exc.code,
            classifier_error_code=classifier_error_code,
            intel_result=intel_result,
        )
        assistant_msg.content = partial
        assistant_msg.status = status_after
        assistant_msg.last_event_seq = err_seq
        assistant_msg.tool_trace = trace
        await db.commit()
        terminal_persisted = True
        _log_turn_telemetry(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            status=status_after.value,
            trace=trace,
        )
        recoverable = exc.retryable or (
            exc.code == "AI_TOTAL_DEADLINE_EXCEEDED" and not partial
        )
        yield format_sse_event(
            "error",
            {
                "message_id": str(assistant_msg.id),
                "status": status_after.value,
                "code": exc.code,
                "message": "Razemind could not complete the AI response right now. Please retry in a moment.",
                "recoverable": recoverable,
            },
            err_seq,
        )
    except Exception as exc:
        now_perf = time.perf_counter()
        if model_request_start is not None:
            model_request_duration_ms = int((now_perf - model_request_start) * 1000)
        if first_token_at is not None:
            generation_duration_ms = int((now_perf - first_token_at) * 1000)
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
        latency_ms = int((now_perf - start) * 1000)
        trace = _build_turn_tool_trace(
            intent=resolved_intent,
            classifier_source=classifier_source,
            latency_ms=latency_ms,
            stage_timings_ms=_stage_timings(latency_ms),
            model_selection=_model_selection(),
            retry_count=_extract_provider_retries(active_provider),
            failure_category="unexpected_error",
            fast_path_kind=fast_path_kind,
            provider=active_provider,
            error_code="CONVERSATION_STREAM_ERROR",
            classifier_error_code=classifier_error_code,
            intel_result=intel_result,
        )
        assistant_msg.content = partial
        assistant_msg.status = status_after
        assistant_msg.last_event_seq = err_seq
        assistant_msg.tool_trace = trace
        await db.commit()
        terminal_persisted = True
        _log_turn_telemetry(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            status=status_after.value,
            trace=trace,
        )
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
            try:
                await _run_shielded_cleanup(active_provider.close())
            except Exception:
                pass
        if idem_lock_key and idem_lock_acquired:
            try:
                await _run_shielded_cleanup(get_redis_client().delete(idem_lock_key))
            except Exception:
                pass


# Backward-compatible alias preserved for existing V2.1 callers and tests.
stream_general_qa_turn = stream_conversation_turn
