"""Conversation persistence, ownership enforcement, and V2.2 intelligence SSE streaming service."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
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

from app.ai.factory import (
    GENERAL_QA_SYSTEM_PROMPT,
    CapabilityTier,
    get_llm_provider,
    resolve_model_for_tier,
)
from app.ai.model_selector import ModelSelectionDecision, ModelSelector
from app.ai.protocol import AIProviderError, LLMMessage, LLMProvider, LLMUsage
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
from app.services import company_service
from app.services.intelligence_router import (
    ActorContext,
    FastPathKind,
    IntelligenceExecutionResult,
    apply_context_state_update,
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


SSE_KEEPALIVE_FRAME = ": keepalive\n\n"


async def with_sse_heartbeats(
    source: AsyncIterator[str],
    *,
    interval_seconds: float = 12.0,
    request: Request | None = None,
) -> AsyncIterator[str]:
    """Wrap an SSE frame iterator to emit `: keepalive\\n\\n` comments during silent I/O waits.

    Uses a bounded queue and a single producer task so heartbeats are emitted during
    intent classification, tool execution, or provider TTFT waits without altering
    event sequence numbers, creating fake tokens, or persisting comments.
    """
    if interval_seconds <= 0:
        async for frame in source:
            yield frame
        return

    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=32)

    async def _produce() -> None:
        try:
            async for frame in source:
                await queue.put(("item", frame))
            await queue.put(("done", None))
        except BaseException as exc:  # noqa: BLE001 — forwarded to consumer or cancelled cleanly
            if isinstance(exc, asyncio.CancelledError):
                raise
            await queue.put(("error", exc))

    producer = asyncio.create_task(_produce())
    try:
        while True:
            try:
                kind, payload = await asyncio.wait_for(
                    queue.get(), timeout=interval_seconds
                )
            except TimeoutError:
                if request is not None:
                    try:
                        if await request.is_disconnected():
                            break
                    except Exception:
                        pass
                yield SSE_KEEPALIVE_FRAME
                continue

            if kind == "item":
                yield payload
            elif kind == "done":
                break
            elif kind == "error":
                raise payload
    finally:
        if not producer.done():
            producer.cancel()
        try:
            await _run_shielded_cleanup(producer)
        except (asyncio.CancelledError, Exception):
            pass
        aclose = getattr(source, "aclose", None)
        if callable(aclose):
            try:
                await _run_shielded_cleanup(aclose())
            except Exception:
                pass


def _derive_title(content: str) -> str:
    cleaned = " ".join(content.strip().split())
    if len(cleaned) <= 80:
        return cleaned or "New conversation"
    return cleaned[:77].rstrip() + "..."


def _build_fast_path_reply(
    kind: FastPathKind,
    content: str,
    actor_context: ActorContext | None = None,
) -> str:
    """Return a concise, deterministic reply for greetings, acks, closings, or identity queries."""
    actor = actor_context or ActorContext(actor_type="guest")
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
    if kind == "assistant_identity":
        return (
            "I'm **Razemind**, your industrial & company intelligence assistant. "
            "I can help you discover manufacturers and suppliers, inspect canonical company dossiers "
            "and verification provenance, review product specifications, compare options, or answer "
            "general engineering questions."
        )
    if kind == "personal_context":
        if actor.actor_type == "authenticated":
            display_label = (
                actor.display_name.strip()
                if actor.display_name and actor.display_name.strip()
                else "an authenticated user"
            )
            role_label = actor.role or "member"
            return (
                f"You're signed in to Razemind as **{display_label}** (role: `{role_label}`). "
                "I can see your active account session and the context of this conversation, "
                "but I don't have access to private personal details outside Razemind. "
                'If you want to view companies linked to your account, ask "What companies do I manage?".'
            )
        return (
            "You're currently chatting in a guest session, so I don't know who you are outside "
            "this conversation and I don't have access to personal account information or prior threads. "
            "I can use the context you share here—or if you sign in, I can recognize your Razemind "
            "account name and role. How can I help with industrial intelligence or engineering questions?"
        )
    if kind == "user_companies":
        return (
            "You're currently in a guest session, so no company memberships are linked to this session. "
            "Sign in to your Razemind account to view companies associated with your account."
        )
    return (
        "Goodbye! Feel free to return anytime for supplier discovery, "
        "company verification insights, or engineering guidance."
    )


async def _resolve_fast_path_reply(
    db: AsyncSession,
    kind: FastPathKind,
    content: str,
    actor_context: ActorContext,
) -> str:
    """Resolve deterministic Tier 0 fast-path reply; queries DB ONLY for explicit user_companies."""
    if (
        kind == "user_companies"
        and actor_context.actor_type == "authenticated"
        and actor_context.user_id is not None
    ):
        companies = await company_service.list_my_companies(
            db, actor_context.user_id, active_only=True
        )
        if not companies:
            return (
                "There are currently no active companies linked to your Razemind account."
            )
        lines = ["Here are the active companies linked to your Razemind account:", ""]
        for comp in companies[:10]:
            loc = ", ".join(p for p in (comp.city, comp.country) if p) or "Location unspecified"
            lines.append(
                f"- **{comp.name}** — {loc} · verification: `{comp.verification_status.value}`"
            )
        return "\n".join(lines)
    return _build_fast_path_reply(kind, content, actor_context)


def _user_safe_ai_error_message(exc: AIProviderError) -> str:
    """Map typed AIProviderError codes to safe, actionable user-facing SSE messages."""
    code = (exc.code or "").upper()
    if code == "AI_RATE_LIMITED":
        return (
            "The AI model provider is temporarily rate-limiting requests. "
            "Please wait a few seconds and retry."
        )
    if code == "AI_CONNECT_TIMEOUT":
        return (
            "Could not connect to the AI model provider in time. "
            "Please retry in a moment."
        )
    if code == "AI_READ_TIMEOUT":
        return (
            "The AI model provider timed out while streaming a response. "
            "Please retry or ask a shorter question."
        )
    if code == "AI_WRITE_TIMEOUT":
        return (
            "Sending the request to the AI model provider timed out. "
            "Please retry in a moment."
        )
    if code == "AI_POOL_TIMEOUT":
        return (
            "The AI service connection pool is temporarily busy. "
            "Please retry in a moment."
        )
    if code == "AI_TOTAL_DEADLINE_EXCEEDED":
        return (
            "The AI response exceeded the maximum request time limit. "
            "Please retry or narrow your question."
        )
    if code in ("AI_PROVIDER_UNAVAILABLE", "AI_NETWORK_ERROR", "AI_EMPTY_RESPONSE"):
        return (
            "The AI model provider is temporarily unavailable. "
            "Please retry in a moment or use catalog search."
        )
    if code == "AI_INPUT_TOO_LARGE":
        return (
            "Your request exceeds the AI input size limit. "
            "Please shorten your message or start a new conversation."
        )
    if code in ("AI_AUTH_ERROR", "AI_BAD_REQUEST"):
        return (
            "The AI service could not process this request due to a provider error. "
            "Please try again later."
        )
    return "Razemind could not complete the AI response right now. Please retry in a moment."


def _user_safe_ai_status_label(exc: AIProviderError) -> str:
    """Return a concise, safe SSE fallback status label for a typed provider failure."""
    code = (exc.code or "").upper()
    if code == "AI_RATE_LIMITED":
        return "AI provider temporarily rate-limited"
    if code in (
        "AI_CONNECT_TIMEOUT",
        "AI_READ_TIMEOUT",
        "AI_WRITE_TIMEOUT",
        "AI_POOL_TIMEOUT",
        "AI_TOTAL_DEADLINE_EXCEEDED",
        "AI_TIMEOUT",
    ):
        return "AI request timed out"
    return "AI provider temporarily unavailable"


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
    usage: dict[str, Any] | None = None,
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
    elif fast_path_kind is not None or model_selection.get("mode") == "deterministic_grounded":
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


def _build_usage_telemetry(
    stage1_usage: LLMUsage | None,
    stage2_usage: dict[str, int] | None,
) -> dict[str, Any]:
    """Build per-stage and combined usage telemetry from actual provider-reported counts only."""
    try:
        stages: dict[str, dict[str, int]] = {}
        prompt_sum = 0
        completion_sum = 0
        total_sum = 0

        if (
            isinstance(stage1_usage, LLMUsage)
            and (
                stage1_usage.prompt_tokens > 0
                or stage1_usage.completion_tokens > 0
                or stage1_usage.total_tokens > 0
            )
        ):
            s1 = {
                "prompt_tokens": int(stage1_usage.prompt_tokens),
                "completion_tokens": int(stage1_usage.completion_tokens),
                "total_tokens": int(stage1_usage.total_tokens),
            }
            stages["classification"] = s1
            prompt_sum += s1["prompt_tokens"]
            completion_sum += s1["completion_tokens"]
            total_sum += s1["total_tokens"]

        if isinstance(stage2_usage, dict) and (
            int(stage2_usage.get("prompt_tokens") or 0) > 0
            or int(stage2_usage.get("completion_tokens") or 0) > 0
            or int(stage2_usage.get("total_tokens") or 0) > 0
        ):
            s2 = {
                "prompt_tokens": int(stage2_usage.get("prompt_tokens") or 0),
                "completion_tokens": int(stage2_usage.get("completion_tokens") or 0),
                "total_tokens": int(stage2_usage.get("total_tokens") or 0),
            }
            stages["synthesis"] = s2
            prompt_sum += s2["prompt_tokens"]
            completion_sum += s2["completion_tokens"]
            total_sum += s2["total_tokens"]

        if not stages:
            return {}
        return {
            "prompt_tokens": prompt_sum,
            "completion_tokens": completion_sum,
            "total_tokens": total_sum,
            "stages": stages,
        }
    except Exception:
        return {}


def _resolve_llm_provider(
    settings: Any,
    *,
    tier: CapabilityTier,
    max_retries: int | None,
    read_timeout_seconds: float | None = None,
    total_timeout_seconds: float | None = None,
) -> LLMProvider | None:
    """Invoke get_llm_provider with tier kwargs when supported, preserving 1-arg callables."""
    side_effect = getattr(get_llm_provider, "side_effect", None)
    sig_target = side_effect if callable(side_effect) else get_llm_provider
    sig = inspect.signature(sig_target)
    params = sig.parameters
    accepts_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )
    kwargs: dict[str, Any] = {}
    if accepts_kwargs or "tier" in params:
        kwargs["tier"] = tier
    if accepts_kwargs or "max_retries" in params:
        kwargs["max_retries"] = max_retries
    if read_timeout_seconds is not None and (accepts_kwargs or "read_timeout_seconds" in params):
        kwargs["read_timeout_seconds"] = read_timeout_seconds
    if total_timeout_seconds is not None and (accepts_kwargs or "total_timeout_seconds" in params):
        kwargs["total_timeout_seconds"] = total_timeout_seconds
    return get_llm_provider(settings, **kwargs)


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


async def _load_bounded_llm_context(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    max_messages: int,
) -> list[LLMMessage]:
    """Fetch only the most recent bounded completed messages from SQL in deterministic order."""
    if max_messages <= 0:
        return [LLMMessage(role="system", content=GENERAL_QA_SYSTEM_PROMPT)]
    hist_result = await db.execute(
        select(ConversationMessage)
        .where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.role.in_(
                (ConversationMessageRole.USER, ConversationMessageRole.ASSISTANT)
            ),
            ConversationMessage.status == ConversationMessageStatus.COMPLETED,
            ConversationMessage.content != "",
        )
        .order_by(
            ConversationMessage.created_at.desc(),
            case(
                (ConversationMessage.role == ConversationMessageRole.USER, 0),
                (ConversationMessage.role == ConversationMessageRole.ASSISTANT, 1),
                else_=2,
            ).desc(),
            ConversationMessage.id.desc(),
        )
        .limit(max_messages)
    )
    history = list(reversed(hist_result.scalars().all()))
    return _build_llm_context(history, max_messages)


async def stream_conversation_turn(
    db: AsyncSession,
    conversation: Conversation,
    *,
    content: str,
    client_message_id: uuid.UUID | None = None,
    request: Request | None = None,
    provider: LLMProvider | None = None,
    actor_context: ActorContext | None = None,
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

    injected_provider = provider is not None
    classifier_provider: LLMProvider | None = provider
    owns_classifier_provider = False
    active_provider: LLMProvider | None = provider
    owns_provider = False
    classifier_decision: ModelSelectionDecision | None = None
    synthesis_decision: ModelSelectionDecision | None = None
    plan: IntentPlan | None = None
    fallback_used = False
    fallback_reason: str | None = None
    original_error_code: str | None = None

    accumulated: list[str] = []
    chunk_count = 0
    stage1_usage: LLMUsage | None = None
    usage_dict: dict[str, int] = {}

    def _current_usage_trace() -> dict[str, Any]:
        return _build_usage_telemetry(stage1_usage, usage_dict)
    resolved_intent = "general_qa"
    intel_result: IntelligenceExecutionResult | None = None
    terminal_persisted = False

    # Enforce tenant/guest boundary on ActorContext: never expose another user's identity
    if conversation.user_id is None:
        effective_actor = ActorContext(actor_type="guest")
    elif (
        actor_context is not None
        and actor_context.actor_type == "authenticated"
        and actor_context.user_id == conversation.user_id
    ):
        effective_actor = actor_context
    else:
        effective_actor = ActorContext(actor_type="guest")

    classification_ms = 0
    catalog_probe_ms = 0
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
            "catalog_probe_ms": catalog_probe_ms,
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
                "tier": 0,
                "capability_tier": "deterministic",
                "provider": None,
                "model": None,
                "classifier_model": None,
                "synthesis_model": None,
                "reason": fast_path_kind,
                "fallback_used": False,
                "fallback_reason": None,
            }
        if intel_result is not None and intel_result.deterministic_only:
            return {
                "mode": "deterministic_grounded",
                "tier": 0,
                "capability_tier": "deterministic",
                "provider": None,
                "model": None,
                "classifier_model": None,
                "synthesis_model": None,
                "reason": "unresolved_verification_followup",
                "fallback_used": False,
                "fallback_reason": None,
            }
        if active_provider is None:
            return {
                "mode": "offline_fallback",
                "tier": None,
                "capability_tier": None,
                "provider": None,
                "model": None,
                "classifier_model": classifier_decision.model if classifier_decision else None,
                "synthesis_model": None,
                "reason": "provider_unavailable",
                "fallback_used": fallback_used,
                "fallback_reason": fallback_reason,
            }
        cls_model = (
            classifier_provider.model_name
            if classifier_provider is not None and classifier_source == "llm_validated"
            else None
        )
        if synthesis_decision is not None:
            return {
                "mode": synthesis_decision.mode,
                "tier": 2 if fallback_used else synthesis_decision.tier_number,
                "capability_tier": "general" if fallback_used else synthesis_decision.tier,
                "provider": active_provider.provider_name,
                "model": active_provider.model_name,
                "classifier_model": cls_model,
                "synthesis_model": active_provider.model_name,
                "reason": synthesis_decision.reason,
                "fallback_used": fallback_used,
                "fallback_reason": fallback_reason,
            }
        return {
            "mode": "single_model",
            "tier": 3,
            "capability_tier": "reasoning",
            "provider": active_provider.provider_name,
            "model": active_provider.model_name,
            "classifier_model": cls_model,
            "synthesis_model": active_provider.model_name,
            "reason": "configured_default",
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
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

            fast_reply = await _resolve_fast_path_reply(
                db, fast_path_kind, content, effective_actor
            )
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

        if not injected_provider and settings.enable_intelligence_routing:
            classifier_decision = ModelSelector.select_classifier_policy(settings)
            classifier_provider = _resolve_llm_provider(
                settings,
                tier=classifier_decision.tier,
                max_retries=classifier_decision.max_retries,
                read_timeout_seconds=classifier_decision.read_timeout_seconds,
                total_timeout_seconds=classifier_decision.total_timeout_seconds,
            )
            owns_classifier_provider = classifier_provider is not None

        # 5. V2.2 Hybrid Intent Routing & Deterministic ForgeX Tool Execution
        if settings.enable_intelligence_routing:
            cls_start = time.perf_counter()
            plan = await classify_intent(
                content,
                context_state=conversation.context_state,
                provider=classifier_provider,
                db=db,
                precomputed_deterministic=det_plan,
                max_tokens=settings.ai_classifier_max_tokens,
            )
            classification_ms = int((time.perf_counter() - cls_start) * 1000)
            catalog_probe_ms = plan.catalog_probe_ms
            classifier_source = plan.classifier_source
            classifier_error_code = plan.classifier_error_code
            stage1_usage = plan.classifier_usage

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
                    conversation.context_state = apply_context_state_update(
                        conversation.context_state,
                        intel_result.context_state_update,
                        turn_message_id=str(assistant_msg.id),
                    )
                await db.commit()
            elif (
                not plan.use_prior_context
                and plan.classifier_error_code is None
                and plan.confidence >= 0.85
            ):
                # Confident, error-free unrelated general_qa topic change: clear stale
                # active_entity and cross-entity refs while preserving unresolved_entities
                # history in context_state v2. Do not clear on Stage-1 failure fallbacks.
                cur_ctx = conversation.context_state or {}
                if (
                    cur_ctx.get("active_entity") is not None
                    or cur_ctx.get("referenced_company_ids")
                    or cur_ctx.get("referenced_product_ids")
                    or cur_ctx.get("last_intent") not in (None, "general_qa")
                ):
                    conversation.context_state = apply_context_state_update(
                        conversation.context_state,
                        {
                            "last_intent": "general_qa",
                            "last_query": content.strip()[:160],
                            "referenced_company_ids": [],
                            "referenced_product_ids": [],
                            "active_entity": None,
                        },
                        turn_message_id=str(assistant_msg.id),
                    )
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

        evidence_count = 0
        if intel_result is not None:
            evidence_count = len(intel_result.blocks) + len(intel_result.citations)
            for metric_val in (intel_result.tool_metrics or {}).values():
                if isinstance(metric_val, int):
                    evidence_count = max(evidence_count, metric_val)
        synthesis_decision = ModelSelector.select_synthesis_policy(
            settings,
            intent=resolved_intent,
            raw_text=content,
            has_grounded_blocks=has_grounded_blocks,
            evidence_count=evidence_count,
            is_ambiguous=bool(plan is not None and plan.confidence < 0.85),
            remaining_deadline_seconds=max(
                0.0, settings.ai_total_timeout_seconds - (time.perf_counter() - start)
            ),
        )
        if not injected_provider:
            active_provider = _resolve_llm_provider(
                settings,
                tier=synthesis_decision.tier,
                max_retries=synthesis_decision.max_retries,
                read_timeout_seconds=synthesis_decision.read_timeout_seconds,
                total_timeout_seconds=synthesis_decision.total_timeout_seconds,
            )
            owns_provider = active_provider is not None

        # 5b. Deterministic Tier 0 grounded path (e.g., D3 unresolved verification follow-up; 0 LLM calls)
        if (
            intel_result is not None
            and intel_result.deterministic_only
            and intel_result.deterministic_summary.strip()
        ):
            if request is not None and await request.is_disconnected():
                latency_ms = int((time.perf_counter() - start) * 1000)
                trace = _build_turn_tool_trace(
                    intent=resolved_intent,
                    classifier_source=classifier_source,
                    latency_ms=latency_ms,
                    stage_timings_ms=_stage_timings(latency_ms),
                    model_selection=_model_selection(),
                    retry_count=_extract_provider_retries(active_provider),
                    provider=None,
                    interrupted=True,
                    classifier_error_code=classifier_error_code,
                    intel_result=intel_result,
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

            det_text = intel_result.deterministic_summary.strip()
            tok_seq = next_seq()
            first_token_ms = int((time.perf_counter() - start) * 1000)
            provider_ttft_ms = None
            end_to_first_token_ms = first_token_ms
            generation_duration_ms = 0
            model_request_duration_ms = 0
            accumulated.append(det_text)
            chunk_count = 1
            yield format_sse_event(
                "token",
                {"message_id": str(assistant_msg.id), "delta": det_text},
                tok_seq,
            )
            citations_seq = next_seq()
            yield format_sse_event(
                "citations",
                {"message_id": str(assistant_msg.id), "items": effective_citations},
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
                provider=None,
                fallback_used=False,
                classifier_error_code=classifier_error_code,
                intel_result=intel_result,
            )
            assistant_msg.content = det_text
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

        # 7. Load bounded SQL history only when Stage-7 LLM synthesis is required,
        #    then stream synthesis via configured LLMProvider.
        llm_messages = await _load_bounded_llm_context(
            db, conversation.id, settings.ai_context_max_messages
        )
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

        for _tier_attempt in range(2):
            try:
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
                            usage=_current_usage_trace(),
                            fallback_used=fallback_used,
                            fallback_reason=fallback_reason,
                            error_code=original_error_code,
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

                    if chunk.usage is not None and (
                        chunk.usage.prompt_tokens > 0
                        or chunk.usage.completion_tokens > 0
                        or chunk.usage.total_tokens > 0
                    ):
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
                break
            except AIProviderError as tier_exc:
                remaining_budget = settings.ai_total_timeout_seconds - (time.perf_counter() - start)
                can_tier_fallback = (
                    _tier_attempt == 0
                    and not injected_provider
                    and not accumulated
                    and synthesis_decision is not None
                    and synthesis_decision.tier == "reasoning"
                    and synthesis_decision.allow_fallback
                    and synthesis_decision.fallback_tier == "general"
                    and tier_exc.retryable
                    and tier_exc.code != "AI_TOTAL_DEADLINE_EXCEEDED"
                    and remaining_budget > 1.0
                )
                if not can_tier_fallback:
                    raise
                fallback_model = resolve_model_for_tier(settings, tier="general")
                if fallback_model == active_provider.model_name:
                    raise
                fallback_provider = _resolve_llm_provider(
                    settings,
                    tier="general",
                    max_retries=settings.ai_max_retries,
                )
                if fallback_provider is None:
                    raise
                if owns_provider and active_provider is not None:
                    try:
                        await _run_shielded_cleanup(active_provider.close())
                    except Exception:
                        pass
                active_provider = fallback_provider
                owns_provider = True
                fallback_used = True
                fallback_reason = f"tier3_to_tier2:{tier_exc.code}"
                original_error_code = tier_exc.code
                logger.warning(
                    "ai_cross_tier_pre_token_fallback",
                    from_tier="reasoning",
                    to_tier="general",
                    fallback_model=fallback_provider.model_name,
                    original_error_code=original_error_code,
                )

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
            usage=_current_usage_trace(),
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            error_code=original_error_code,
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
            cancel_provider = (
                None
                if (
                    fast_path_kind is not None
                    or (intel_result is not None and intel_result.deterministic_only)
                )
                else active_provider
            )
            cancel_trace = _build_turn_tool_trace(
                intent=resolved_intent,
                classifier_source=classifier_source,
                latency_ms=latency_ms,
                stage_timings_ms=_stage_timings(latency_ms),
                model_selection=_model_selection(),
                retry_count=_extract_provider_retries(active_provider),
                failure_category="cancelled",
                fast_path_kind=fast_path_kind,
                provider=cancel_provider,
                usage=_current_usage_trace(),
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
                usage=_current_usage_trace(),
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
                "label": _user_safe_ai_status_label(exc),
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
            usage=_current_usage_trace(),
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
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
                "message": _user_safe_ai_error_message(exc),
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
            usage=_current_usage_trace(),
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
        if owns_classifier_provider and classifier_provider is not None:
            try:
                await _run_shielded_cleanup(classifier_provider.close())
            except Exception:
                pass
        if owns_provider and active_provider is not None and active_provider is not classifier_provider:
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
