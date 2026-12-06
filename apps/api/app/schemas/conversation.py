"""Pydantic schemas for Razemind V2.1 conversations and SSE streaming."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.conversation import ConversationMessageRole, ConversationMessageStatus


class ConversationCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationMessagePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    client_message_id: uuid.UUID | None = None
    role: ConversationMessageRole
    status: ConversationMessageStatus
    content: str
    intent_type: str | None = None
    structured_blocks: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    tool_trace: dict[str, Any] = Field(default_factory=dict)
    last_event_seq: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    is_guest: bool = False
    created_at: datetime
    updated_at: datetime


class ConversationCreateResponse(ConversationSummary):
    guest_token: str | None = None


class ConversationDetail(ConversationSummary):
    context_state: dict[str, Any] = Field(default_factory=dict)
    messages: list[ConversationMessagePublic] = Field(default_factory=list)


class MessageStreamRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    client_message_id: uuid.UUID | None = None
    include_external: bool = False
