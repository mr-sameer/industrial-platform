"""Model-independent LLM and Vision provider protocols."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


class AIProviderError(Exception):
    """Typed error raised when an AI provider call fails."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "AI_PROVIDER_ERROR",
        retryable: bool = False,
        status_code: int | None = None,
        failure_category: str | None = None,
        retry_count: int = 0,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        self.failure_category = failure_category or code.lower()
        self.retry_count = retry_count
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class LLMMessage:
    """Single message in a model-independent chat prompt."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMUsage:
    """Token accounting metadata returned by a provider."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class LLMResponse:
    """Normalized non-streaming LLM response."""

    content: str
    model: str
    provider: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    latency_ms: int = 0
    finish_reason: str | None = None
    retry_count: int = 0


@dataclass(frozen=True)
class LLMStreamChunk:
    """Single streamed token delta or final usage summary."""

    delta: str = ""
    finish_reason: str | None = None
    usage: LLMUsage | None = None


@runtime_checkable
class LLMProvider(Protocol):
    """Model-independent text/chat LLM provider protocol."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        response_model: type[TModel] | None = None,
    ) -> LLMResponse: ...

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]: ...

    async def close(self) -> None: ...


@runtime_checkable
class VisionProvider(Protocol):
    """Model-independent vision/multimodal provider protocol (implemented in V2.3)."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def analyze_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        prompt: str,
        *,
        json_mode: bool = False,
    ) -> LLMResponse: ...

    async def close(self) -> None: ...
