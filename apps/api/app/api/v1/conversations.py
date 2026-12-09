"""Razemind V2.1 Conversations & SSE Streaming API."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.core.config import get_settings
from app.core.dependencies import CurrentUser
from app.core.logging import get_logger
from app.core.rate_limit import RateLimitExceededError, check_rate_limit
from app.core.responses import ApiSuccess, success_response
from app.core.security import InvalidTokenError, TokenType, decode_token
from app.db.redis_client import get_redis_client
from app.db.session import DbSession, get_db
from app.models.user import User
from app.schemas.conversation import (
    ConversationCreateRequest,
    ConversationCreateResponse,
    ConversationDetail,
    ConversationMessagePublic,
    ConversationSummary,
    MessageStreamRequest,
)
from app.services import conversation_service
from app.services.auth_service import get_user_by_id
from app.services.intelligence_router import ActorContext, classify_intent_deterministic

router = APIRouter(prefix="/conversations", tags=["conversations"])
logger = get_logger(__name__)

_optional_bearer = HTTPBearer(auto_error=False)


async def get_optional_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User | None:
    """Resolve authenticated user if Bearer token is present; return None for guests."""
    if credentials is None:
        return None
    try:
        payload = decode_token(credentials.credentials, TokenType.ACCESS)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = await get_user_by_id(db, payload["sub"])
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


OptionalUser = Annotated[User | None, Depends(get_optional_current_user)]


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _enforce_stream_rate_limit(
    request: Request,
    current_user: User | None,
    *,
    guest_session_key: str | None = None,
    is_tier0: bool = False,
) -> None:
    """Enforce two-layer rate limiting: general request protection + AI execution allowance.

    - Tier 0 deterministic zero-LLM turns are protected by the general request limit
      but do NOT consume the expensive AI execution allowance.
    - Guest limits combine per-session (hashed token) fairness with an IP-level abuse ceiling.
    """
    settings = get_settings()
    redis_client = get_redis_client()
    request_id = getattr(request.state, "request_id", None)
    classification = "tier0_deterministic" if is_tier0 else "ai_execution"

    async def _check(
        key: str,
        *,
        limit: int,
        window_seconds: int,
        limit_category: str,
        error_code: str,
    ) -> None:
        try:
            await check_rate_limit(
                redis_client,
                key,
                max_attempts=limit,
                window_seconds=window_seconds,
            )
        except RateLimitExceededError as exc:
            logger.warning(
                "stream_rate_limited",
                request_id=request_id,
                limit_category=limit_category,
                classification=classification,
                rejection_reason=error_code,
                configured_limit=limit,
                window_seconds=window_seconds,
                retry_after_seconds=exc.retry_after_seconds,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": error_code,
                    "message": f"Rate limit exceeded. Try again in {exc.retry_after_seconds} seconds.",
                    "limit_category": limit_category,
                    "retry_after_seconds": exc.retry_after_seconds,
                },
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc

    if current_user is not None:
        # 1. General request protection for authenticated user
        await _check(
            f"ai:conv:req:user:{current_user.id}",
            limit=settings.rate_limit_general_per_user,
            window_seconds=settings.rate_limit_ai_window_seconds,
            limit_category="user_general_request",
            error_code="GENERAL_RATE_LIMITED",
        )
        # 2. Expensive AI execution allowance (skipped for Tier 0 zero-LLM turns)
        if not is_tier0:
            await _check(
                f"ai:conv:user:{current_user.id}",
                limit=settings.rate_limit_ai_per_user,
                window_seconds=settings.rate_limit_ai_window_seconds,
                limit_category="user_ai_execution",
                error_code="AI_RATE_LIMITED",
            )
        return

    client_ip = _client_ip(request)
    # 1. General guest request protection (session-level + IP abuse ceiling)
    if guest_session_key:
        await _check(
            f"ai:conv:req:guest_sess:{guest_session_key}",
            limit=settings.guest_general_rate_limit_per_session,
            window_seconds=settings.guest_general_rate_limit_window_seconds,
            limit_category="guest_session_general_request",
            error_code="GENERAL_RATE_LIMITED",
        )
    await _check(
        f"ai:conv:req:guest_ip:{client_ip}",
        limit=settings.guest_general_rate_limit_per_ip,
        window_seconds=settings.guest_general_rate_limit_window_seconds,
        limit_category="guest_ip_general_abuse",
        error_code="GENERAL_RATE_LIMITED",
    )

    # 2. Expensive AI execution allowance (skipped for Tier 0 zero-LLM turns)
    if not is_tier0:
        if guest_session_key:
            await _check(
                f"ai:conv:ai:guest_sess:{guest_session_key}",
                limit=settings.guest_ai_rate_limit_per_session,
                window_seconds=settings.guest_ai_rate_limit_window_seconds,
                limit_category="guest_session_ai_execution",
                error_code="AI_RATE_LIMITED",
            )
        await _check(
            f"ai:conv:ai:guest_ip:{client_ip}",
            limit=settings.guest_ai_rate_limit_per_ip,
            window_seconds=settings.guest_ai_rate_limit_window_seconds,
            limit_category="guest_ip_ai_abuse",
            error_code="AI_RATE_LIMITED",
        )


async def _enforce_create_rate_limit(
    request: Request, current_user: User | None
) -> None:
    settings = get_settings()
    redis_client = get_redis_client()
    request_id = getattr(request.state, "request_id", None)
    try:
        if current_user is not None:
            await check_rate_limit(
                redis_client,
                f"ai:conv:create:user:{current_user.id}",
                max_attempts=settings.rate_limit_ai_per_user,
                window_seconds=settings.rate_limit_ai_window_seconds,
            )
        else:
            await check_rate_limit(
                redis_client,
                f"ai:conv:create:guest_ip:{_client_ip(request)}",
                max_attempts=settings.guest_conversation_create_rate_limit_per_ip,
                window_seconds=settings.guest_conversation_create_window_seconds,
            )
    except RateLimitExceededError as exc:
        limit_category = (
            "user_conversation_create" if current_user is not None else "guest_ip_conversation_create"
        )
        limit_val = (
            settings.rate_limit_ai_per_user
            if current_user is not None
            else settings.guest_conversation_create_rate_limit_per_ip
        )
        win_val = (
            settings.rate_limit_ai_window_seconds
            if current_user is not None
            else settings.guest_conversation_create_window_seconds
        )
        logger.warning(
            "conversation_create_rate_limited",
            request_id=request_id,
            limit_category=limit_category,
            classification="conversation_create",
            rejection_reason="CONVERSATION_CREATE_RATE_LIMITED",
            configured_limit=limit_val,
            window_seconds=win_val,
            retry_after_seconds=exc.retry_after_seconds,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "CONVERSATION_CREATE_RATE_LIMITED",
                "message": f"Too many conversations created. Try again in {exc.retry_after_seconds} seconds.",
                "limit_category": limit_category,
                "retry_after_seconds": exc.retry_after_seconds,
            },
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc


@router.post(
    "",
    response_model=ApiSuccess[ConversationCreateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    request: Request,
    payload: ConversationCreateRequest | None = None,
    current_user: OptionalUser = None,
    db: DbSession = None,
) -> ApiSuccess[ConversationCreateResponse]:
    """Create a persisted conversation for an authenticated user or bounded guest session."""
    await _enforce_create_rate_limit(request, current_user)
    conv, guest_token = await conversation_service.create_conversation(
        db,
        user_id=current_user.id if current_user is not None else None,
        title=payload.title if payload else None,
    )
    return success_response(
        ConversationCreateResponse(
            id=conv.id,
            title=conv.title,
            is_guest=conv.user_id is None,
            guest_token=guest_token,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )
    )


@router.get("", response_model=ApiSuccess[list[ConversationSummary]])
async def list_conversations(
    limit: int = Query(50, ge=1, le=100),
    current_user: CurrentUser = None,
    db: DbSession = None,
) -> ApiSuccess[list[ConversationSummary]]:
    """List persisted conversation history for the authenticated user."""
    convs = await conversation_service.list_user_conversations(
        db, user_id=current_user.id, limit=limit
    )
    return success_response(
        [
            ConversationSummary(
                id=c.id,
                title=c.title,
                is_guest=False,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c in convs
        ]
    )


@router.get("/{conversation_id}", response_model=ApiSuccess[ConversationDetail])
async def get_conversation(
    conversation_id: uuid.UUID,
    current_user: OptionalUser = None,
    x_razemind_guest_token: str | None = Header(default=None),
    db: DbSession = None,
) -> ApiSuccess[ConversationDetail]:
    """Retrieve a conversation and its persisted messages after verifying ownership."""
    conv = await conversation_service.get_conversation_for_actor(
        db,
        conversation_id,
        user_id=current_user.id if current_user is not None else None,
        guest_token=x_razemind_guest_token,
        load_messages=True,
    )
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found"},
        )
    return success_response(
        ConversationDetail(
            id=conv.id,
            title=conv.title,
            is_guest=conv.user_id is None,
            context_state=conv.context_state or {},
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            messages=[
                ConversationMessagePublic.model_validate(m) for m in conv.messages
            ],
        )
    )


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def archive_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUser = None,
    db: DbSession = None,
) -> Response:
    """Soft-archive a conversation owned by the authenticated user."""
    archived = await conversation_service.archive_conversation(
        db, conversation_id, user_id=current_user.id
    )
    if not archived:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found"},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{conversation_id}/messages/{message_id}",
    response_model=ApiSuccess[ConversationMessagePublic],
)
async def get_conversation_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: OptionalUser = None,
    x_razemind_guest_token: str | None = Header(default=None),
    db: DbSession = None,
) -> ApiSuccess[ConversationMessagePublic]:
    """Fetch persisted state of a single message for SSE reconnection/recovery."""
    msg = await conversation_service.get_message_for_actor(
        db,
        conversation_id,
        message_id,
        user_id=current_user.id if current_user is not None else None,
        guest_token=x_razemind_guest_token,
    )
    if msg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"},
        )
    return success_response(ConversationMessagePublic.model_validate(msg))


@router.post("/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: uuid.UUID,
    payload: MessageStreamRequest,
    request: Request,
    current_user: OptionalUser = None,
    x_razemind_guest_token: str | None = Header(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> StreamingResponse:
    """Stream a Razemind conversational response over SSE with single-session ownership."""
    import app.db.session as db_session_module

    actor_context = (
        ActorContext(
            actor_type="authenticated",
            user_id=current_user.id,
            display_name=current_user.full_name,
            role=current_user.role.value,
            is_email_verified=bool(current_user.is_email_verified),
        )
        if current_user is not None
        else ActorContext(actor_type="guest")
    )

    effective_client_id = payload.client_message_id
    if effective_client_id is None and idempotency_key:
        try:
            effective_client_id = uuid.UUID(idempotency_key)
        except ValueError:
            effective_client_id = uuid.uuid5(uuid.NAMESPACE_OID, idempotency_key)

    stream_db = db_session_module.AsyncSessionLocal()
    try:
        # 1. Authentication & ownership verification before consuming any rate-limit allowance
        stream_conv = await conversation_service.get_conversation_for_actor(
            stream_db,
            conversation_id,
            user_id=actor_context.user_id,
            guest_token=x_razemind_guest_token,
            load_messages=False,
        )
        if stream_conv is None:
            await stream_db.close()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found"},
            )

        # 2. Idempotency replay check: replays do NOT consume another rate-limit allowance
        is_idempotent_replay = False
        if effective_client_id is not None:
            existing_replay = await conversation_service._find_existing_assistant_for_idempotency(
                stream_db, stream_conv.id, effective_client_id
            )
            is_idempotent_replay = existing_replay is not None

        # 3. Deterministic Tier 0 check + 4. Two-layer rate-limit enforcement
        if not is_idempotent_replay:
            det_plan = classify_intent_deterministic(payload.content, stream_conv.context_state)
            is_tier0 = det_plan.fast_path_kind is not None
            guest_session_key = (
                conversation_service.hash_guest_token(x_razemind_guest_token)[:24]
                if (current_user is None and x_razemind_guest_token)
                else None
            )
            await _enforce_stream_rate_limit(
                request,
                current_user,
                guest_session_key=guest_session_key,
                is_tier0=is_tier0,
            )
    except Exception:
        await stream_db.close()
        raise

    stream_entered = False
    stream_closed = False

    async def _close_stream_db() -> None:
        nonlocal stream_closed
        if not stream_closed:
            stream_closed = True
            await conversation_service._run_shielded_cleanup(stream_db.close())

    async def _close_if_unentered() -> None:
        if not stream_entered:
            await _close_stream_db()

    async def _scoped_stream():
        nonlocal stream_entered
        stream_entered = True
        settings = get_settings()
        try:
            turn_stream = conversation_service.stream_conversation_turn(
                stream_db,
                stream_conv,
                content=payload.content,
                client_message_id=effective_client_id,
                request=request,
                actor_context=actor_context,
            )
            async for chunk in conversation_service.with_sse_heartbeats(
                turn_stream,
                interval_seconds=settings.ai_sse_heartbeat_seconds,
                request=request,
            ):
                yield chunk
        finally:
            await _close_stream_db()

    return StreamingResponse(
        _scoped_stream(),
        media_type="text/event-stream",
        background=BackgroundTask(_close_if_unentered),
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
