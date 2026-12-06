"""Nemotron LLMProvider implementation with streaming, timeouts, retries, and observability."""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.ai.protocol import (
    AIProviderError,
    LLMMessage,
    LLMResponse,
    LLMStreamChunk,
    LLMUsage,
    TModel,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

_RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
_NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 422}


@dataclass(frozen=True)
class NemotronProviderConfig:
    """Configuration for NVIDIA Nemotron (OpenAI-compatible /chat/completions)."""

    api_key: str
    base_url: str = "https://integrate.api.nvidia.com/v1"
    model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 30.0
    total_timeout_seconds: float = 120.0
    max_retries: int = 2
    max_input_tokens: int = 8192
    max_output_tokens: int = 2560


class NemotronProvider:
    """Model-independent LLMProvider backed by NVIDIA Nemotron."""

    def __init__(self, config: NemotronProviderConfig) -> None:
        self._config = config
        self._client: httpx.AsyncClient | None = None

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return self._config.model

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._config.base_url.rstrip("/"),
                timeout=httpx.Timeout(
                    connect=self._config.connect_timeout_seconds,
                    read=self._config.read_timeout_seconds,
                    write=10.0,
                    pool=5.0,
                ),
                headers={
                    "Authorization": f"Bearer {self._config.api_key}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _estimate_input_tokens(self, messages: list[LLMMessage]) -> int:
        # Conservative ~4 chars/token estimate for pre-call budget enforcement.
        return sum(max(1, len(m.content) // 4) for m in messages)

    def _validate_input_budget(self, messages: list[LLMMessage]) -> None:
        est = self._estimate_input_tokens(messages)
        if est > self._config.max_input_tokens:
            raise AIProviderError(
                f"Input exceeds token budget ({est} > {self._config.max_input_tokens})",
                code="AI_INPUT_TOO_LARGE",
                retryable=False,
            )

    def _build_payload(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int | None,
        stream: bool,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        capped_max = min(max_tokens or self._config.max_output_tokens, self._config.max_output_tokens)
        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": capped_max,
            "stream": stream,
        }
        if json_mode and not stream:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _classify_http_error(self, status_code: int) -> AIProviderError:
        if status_code in (401, 403):
            return AIProviderError(
                "AI provider authentication failed",
                code="AI_AUTH_ERROR",
                retryable=False,
                status_code=status_code,
            )
        if status_code == 429:
            return AIProviderError(
                "AI provider rate limit exceeded",
                code="AI_RATE_LIMITED",
                retryable=True,
                status_code=status_code,
            )
        if status_code in _RETRYABLE_STATUS_CODES:
            return AIProviderError(
                f"AI provider temporary error (HTTP {status_code})",
                code="AI_PROVIDER_UNAVAILABLE",
                retryable=True,
                status_code=status_code,
            )
        return AIProviderError(
            f"AI provider request rejected (HTTP {status_code})",
            code="AI_BAD_REQUEST",
            retryable=False,
            status_code=status_code,
        )

    async def _backoff_sleep(self, attempt: int) -> None:
        base_delay = float(2**attempt)  # 1.0s, 2.0s
        jitter = random.uniform(0.0, 0.25)
        await asyncio.sleep(base_delay + jitter)

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        response_model: type[TModel] | None = None,
    ) -> LLMResponse:
        self._validate_input_budget(messages)
        effective_messages = list(messages)
        schema_repaired = False

        while True:
            response = await self._complete_once(
                effective_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode or (response_model is not None),
            )
            if response_model is None:
                return response

            try:
                parsed = json.loads(response.content)
                response_model.model_validate(parsed)
                return response
            except (json.JSONDecodeError, ValidationError) as exc:
                if schema_repaired:
                    raise AIProviderError(
                        "AI provider returned invalid structured output",
                        code="AI_SCHEMA_VALIDATION_FAILED",
                        retryable=False,
                    ) from exc
                schema_repaired = True
                logger.warning(
                    "ai_structured_output_repair_retry",
                    provider=self.provider_name,
                    model=self.model_name,
                    error_type=type(exc).__name__,
                )
                effective_messages = [
                    *effective_messages,
                    LLMMessage(role="assistant", content=response.content),
                    LLMMessage(
                        role="user",
                        content="Your previous response did not match the required JSON schema. Return ONLY valid JSON matching the requested structure.",
                    ),
                ]

    async def _complete_once(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int | None,
        json_mode: bool,
    ) -> LLMResponse:
        start = time.perf_counter()
        payload = self._build_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            json_mode=json_mode,
        )
        client = self._get_client()
        last_error: AIProviderError | None = None

        for attempt in range(self._config.max_retries + 1):
            try:
                resp = await asyncio.wait_for(
                    client.post("/chat/completions", json=payload),
                    timeout=self._config.total_timeout_seconds,
                )
                if resp.status_code != 200:
                    err = self._classify_http_error(resp.status_code)
                    last_error = err
                    if err.retryable and attempt < self._config.max_retries:
                        await self._backoff_sleep(attempt)
                        continue
                    logger.warning(
                        "ai_complete_failed",
                        provider=self.provider_name,
                        model=self.model_name,
                        status_code=resp.status_code,
                        error_code=err.code,
                        retry_count=attempt,
                    )
                    raise err

                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise AIProviderError(
                        "AI provider returned empty choices",
                        code="AI_EMPTY_RESPONSE",
                        retryable=False,
                    )
                message_obj = choices[0].get("message") or {}
                content = message_obj.get("content") or ""
                finish_reason = choices[0].get("finish_reason")
                usage_raw = data.get("usage") or {}
                usage = LLMUsage(
                    prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
                    completion_tokens=int(usage_raw.get("completion_tokens") or 0),
                    total_tokens=int(usage_raw.get("total_tokens") or 0),
                )
                latency_ms = int((time.perf_counter() - start) * 1000)
                logger.info(
                    "ai_complete_success",
                    provider=self.provider_name,
                    model=self.model_name,
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                    total_tokens=usage.total_tokens,
                    latency_ms=latency_ms,
                    retry_count=attempt,
                )
                return LLMResponse(
                    content=content,
                    model=self.model_name,
                    provider=self.provider_name,
                    usage=usage,
                    latency_ms=latency_ms,
                    finish_reason=finish_reason,
                    retry_count=attempt,
                )
            except AIProviderError:
                raise
            except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
                last_error = AIProviderError(
                    "AI provider timed out",
                    code="AI_TIMEOUT",
                    retryable=True,
                )
                if attempt < self._config.max_retries:
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_complete_timeout",
                    provider=self.provider_name,
                    model=self.model_name,
                    retry_count=attempt,
                )
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = AIProviderError(
                    "AI provider network error",
                    code="AI_NETWORK_ERROR",
                    retryable=True,
                )
                if attempt < self._config.max_retries:
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_complete_network_error",
                    provider=self.provider_name,
                    model=self.model_name,
                    retry_count=attempt,
                    error_type=type(exc).__name__,
                )
                raise last_error from exc

        raise last_error or AIProviderError("AI provider failed", code="AI_PROVIDER_ERROR")

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        self._validate_input_budget(messages)
        start = time.perf_counter()
        first_token_ms: int | None = None
        payload = self._build_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            json_mode=False,
        )
        client = self._get_client()

        for attempt in range(self._config.max_retries + 1):
            emitted_any = False
            try:
                async with client.stream("POST", "/chat/completions", json=payload) as resp:
                    if resp.status_code != 200:
                        err = self._classify_http_error(resp.status_code)
                        if err.retryable and attempt < self._config.max_retries:
                            await self._backoff_sleep(attempt)
                            continue
                        logger.warning(
                            "ai_stream_failed",
                            provider=self.provider_name,
                            model=self.model_name,
                            status_code=resp.status_code,
                            error_code=err.code,
                            retry_count=attempt,
                        )
                        raise err

                    async for raw_line in resp.aiter_lines():
                        if (time.perf_counter() - start) > self._config.total_timeout_seconds:
                            raise AIProviderError(
                                "AI stream exceeded total timeout",
                                code="AI_STREAM_TIMEOUT",
                                retryable=not emitted_any,
                            )
                        line = raw_line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            event_obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        usage_obj = event_obj.get("usage")
                        parsed_usage = (
                            LLMUsage(
                                prompt_tokens=int(usage_obj.get("prompt_tokens") or 0),
                                completion_tokens=int(usage_obj.get("completion_tokens") or 0),
                                total_tokens=int(usage_obj.get("total_tokens") or 0),
                            )
                            if isinstance(usage_obj, dict)
                            else None
                        )
                        choices = event_obj.get("choices") or []
                        delta_text = ""
                        finish_reason = None
                        if choices:
                            delta_obj = choices[0].get("delta") or {}
                            delta_text = delta_obj.get("content") or ""
                            finish_reason = choices[0].get("finish_reason")

                        if delta_text:
                            if first_token_ms is None:
                                first_token_ms = int((time.perf_counter() - start) * 1000)
                            emitted_any = True
                            yield LLMStreamChunk(
                                delta=delta_text,
                                finish_reason=finish_reason,
                                usage=parsed_usage,
                            )
                        elif finish_reason or parsed_usage:
                            yield LLMStreamChunk(
                                delta="",
                                finish_reason=finish_reason,
                                usage=parsed_usage,
                            )

                latency_ms = int((time.perf_counter() - start) * 1000)
                logger.info(
                    "ai_stream_success",
                    provider=self.provider_name,
                    model=self.model_name,
                    time_to_first_token_ms=first_token_ms,
                    latency_ms=latency_ms,
                    retry_count=attempt,
                )
                return
            except AIProviderError:
                raise
            except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
                if not emitted_any and attempt < self._config.max_retries:
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_stream_timeout",
                    provider=self.provider_name,
                    model=self.model_name,
                    emitted_any=emitted_any,
                    retry_count=attempt,
                )
                raise AIProviderError(
                    "AI provider timed out during streaming",
                    code="AI_TIMEOUT",
                    retryable=not emitted_any,
                ) from exc
            except httpx.HTTPError as exc:
                if not emitted_any and attempt < self._config.max_retries:
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_stream_network_error",
                    provider=self.provider_name,
                    model=self.model_name,
                    emitted_any=emitted_any,
                    retry_count=attempt,
                    error_type=type(exc).__name__,
                )
                raise AIProviderError(
                    "AI provider network error during streaming",
                    code="AI_NETWORK_ERROR",
                    retryable=not emitted_any,
                ) from exc
