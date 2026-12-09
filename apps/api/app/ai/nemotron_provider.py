"""Nemotron LLMProvider implementation with streaming, timeouts, retries, and observability."""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import anyio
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

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 422}


@dataclass
class AICallMetrics:
    """Structured timing & retry telemetry for a single provider operation."""

    retry_count: int = 0
    attempts_made: int = 0
    first_token_ms: int | None = None
    generation_duration_ms: int | None = None
    total_duration_ms: int = 0
    failure_category: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class NemotronProviderConfig:
    """Configuration for NVIDIA Nemotron (OpenAI-compatible /chat/completions)."""

    api_key: str
    base_url: str = "https://integrate.api.nvidia.com/v1"
    model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 30.0
    write_timeout_seconds: float = 10.0
    pool_timeout_seconds: float = 5.0
    total_timeout_seconds: float = 90.0
    max_retries: int = 1
    max_schema_repairs: int = 1
    retry_after_max_seconds: float = 10.0
    include_stream_usage: bool = True
    max_input_tokens: int = 8192
    max_output_tokens: int = 2560


class NemotronProvider:
    """Model-independent LLMProvider backed by NVIDIA Nemotron."""

    def __init__(
        self,
        config: NemotronProviderConfig,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._client: httpx.AsyncClient | None = http_client
        self._owns_client: bool = http_client is None
        self.last_complete_metrics: AICallMetrics | None = None
        self.last_stream_metrics: AICallMetrics | None = None

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return self._config.model

    def _request_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            connect=self._config.connect_timeout_seconds,
            read=self._config.read_timeout_seconds,
            write=self._config.write_timeout_seconds,
            pool=self._config.pool_timeout_seconds,
        )

    def _request_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
        }

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._config.base_url.rstrip("/"),
                timeout=self._request_timeout(),
                headers=self._request_headers(),
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
            )
            self._owns_client = True
        return self._client

    def _request_url(self) -> str:
        if self._owns_client:
            return "/chat/completions"
        return f"{self._config.base_url.rstrip('/')}/chat/completions"

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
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
        if stream and self._config.include_stream_usage:
            payload["stream_options"] = {"include_usage": True}
        return payload

    @staticmethod
    def _parse_usage_obj(usage_obj: Any) -> LLMUsage | None:
        """Safely parse provider-reported usage counts without fabricating missing values."""
        if not isinstance(usage_obj, dict):
            return None
        try:
            prompt_tokens = int(usage_obj.get("prompt_tokens") or 0)
            completion_tokens = int(usage_obj.get("completion_tokens") or 0)
            total_tokens = int(usage_obj.get("total_tokens") or 0)
        except (TypeError, ValueError):
            return None
        if prompt_tokens < 0 or completion_tokens < 0 or total_tokens < 0:
            return None
        if prompt_tokens == 0 and completion_tokens == 0 and total_tokens == 0:
            return None
        return LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    def _parse_retry_after_seconds(
        self, headers: Mapping[str, str] | None
    ) -> float | None:
        """Parse Retry-After header (numeric seconds or HTTP-date), bounded to [0, max]."""
        if not headers:
            return None
        raw = None
        for k, v in headers.items():
            if k.lower() == "retry-after":
                raw = v
                break
        if raw is None:
            return None
        text_val = str(raw).strip()
        if not text_val:
            return None
        max_bound = max(0.0, float(self._config.retry_after_max_seconds))

        # 1. Numeric seconds
        try:
            seconds = float(text_val)
            if not math.isfinite(seconds):
                return None
            return max(0.0, min(seconds, max_bound))
        except ValueError:
            pass

        # 2. HTTP-date (RFC 7231 / IMF-fixdate)
        try:
            dt = parsedate_to_datetime(text_val)
        except (TypeError, ValueError, OverflowError):
            return None
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        if not math.isfinite(delta):
            return None
        return max(0.0, min(delta, max_bound))

    def _classify_http_error(
        self,
        status_code: int,
        *,
        retry_count: int = 0,
        retry_after_seconds: float | None = None,
    ) -> AIProviderError:
        if status_code in (401, 403):
            return AIProviderError(
                "AI provider authentication failed",
                code="AI_AUTH_ERROR",
                retryable=False,
                status_code=status_code,
                failure_category="upstream_auth",
                retry_count=retry_count,
            )
        if status_code == 429:
            return AIProviderError(
                "AI provider rate limit exceeded",
                code="AI_RATE_LIMITED",
                retryable=True,
                status_code=status_code,
                failure_category="upstream_rate_limit",
                retry_count=retry_count,
                retry_after_seconds=retry_after_seconds,
            )
        if status_code in _RETRYABLE_STATUS_CODES:
            return AIProviderError(
                f"AI provider temporary error (HTTP {status_code})",
                code="AI_PROVIDER_UNAVAILABLE",
                retryable=True,
                status_code=status_code,
                failure_category="upstream_error",
                retry_count=retry_count,
                retry_after_seconds=retry_after_seconds if status_code == 503 else None,
            )
        if status_code >= 500:
            return AIProviderError(
                f"AI provider server error (HTTP {status_code})",
                code="AI_PROVIDER_UNAVAILABLE",
                retryable=False,
                status_code=status_code,
                failure_category="upstream_error",
                retry_count=retry_count,
            )
        return AIProviderError(
            f"AI provider request rejected (HTTP {status_code})",
            code="AI_BAD_REQUEST",
            retryable=False,
            status_code=status_code,
            failure_category="upstream_bad_request",
            retry_count=retry_count,
        )

    def _classify_timeout_error(
        self,
        exc: BaseException,
        *,
        emitted_any: bool = False,
        retry_count: int = 0,
        stream: bool = False,
    ) -> AIProviderError:
        phase = " during streaming" if stream else ""
        if isinstance(exc, httpx.ConnectTimeout):
            return AIProviderError(
                f"AI provider connect timed out{phase}",
                code="AI_CONNECT_TIMEOUT",
                retryable=not emitted_any,
                failure_category="connect_timeout",
                retry_count=retry_count,
            )
        if isinstance(exc, httpx.ReadTimeout):
            return AIProviderError(
                f"AI provider read timed out{phase}",
                code="AI_READ_TIMEOUT",
                retryable=not emitted_any,
                failure_category="read_timeout",
                retry_count=retry_count,
            )
        if isinstance(exc, httpx.WriteTimeout):
            return AIProviderError(
                f"AI provider write timed out{phase}",
                code="AI_WRITE_TIMEOUT",
                retryable=not emitted_any,
                failure_category="write_timeout",
                retry_count=retry_count,
            )
        if isinstance(exc, httpx.PoolTimeout):
            return AIProviderError(
                f"AI provider connection pool timed out{phase}",
                code="AI_POOL_TIMEOUT",
                retryable=not emitted_any,
                failure_category="pool_timeout",
                retry_count=retry_count,
            )
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return AIProviderError(
                f"AI request exceeded total deadline{phase}",
                code="AI_TOTAL_DEADLINE_EXCEEDED",
                retryable=False,
                failure_category="total_deadline",
                retry_count=retry_count,
            )
        return AIProviderError(
            f"AI provider timed out{phase}",
            code="AI_TIMEOUT",
            retryable=not emitted_any,
            failure_category="timeout",
            retry_count=retry_count,
        )

    @staticmethod
    def _remaining_budget(deadline: float) -> float:
        return max(0.0, deadline - time.perf_counter())

    def _deadline_exceeded_error(
        self, *, retry_count: int = 0, stream: bool = False
    ) -> AIProviderError:
        phase = " during streaming" if stream else ""
        return AIProviderError(
            f"AI request exceeded total deadline{phase}",
            code="AI_TOTAL_DEADLINE_EXCEEDED",
            retryable=False,
            failure_category="total_deadline",
            retry_count=retry_count,
        )

    def _can_retry(
        self,
        *,
        retryable: bool,
        emitted_any: bool,
        attempt: int,
        max_retries: int,
        deadline: float,
        retry_after_seconds: float | None = None,
    ) -> bool:
        if not retryable or emitted_any or attempt >= max_retries:
            return False
        remaining = self._remaining_budget(deadline)
        # Ensure maximum exponential jitter (or bounded Retry-After) + margin fit within deadline.
        max_backoff = float(2**attempt) + 0.25
        if retry_after_seconds is not None:
            max_backoff = max(max_backoff, max(0.0, float(retry_after_seconds)))
        return remaining > (max_backoff + 0.05)

    async def _backoff_sleep(
        self, attempt: int, *, retry_after_seconds: float | None = None
    ) -> None:
        base_delay = float(2**attempt)  # 1.0s, 2.0s
        jitter = random.uniform(0.0, 0.25)
        delay = base_delay + jitter
        if retry_after_seconds is not None:
            delay = max(delay, max(0.0, float(retry_after_seconds)))
        await asyncio.sleep(delay)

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
        start = time.perf_counter()
        deadline = start + max(0.05, self._config.total_timeout_seconds)
        effective_messages = list(messages)
        repairs_used = 0
        total_attempts = 0
        self.last_complete_metrics = AICallMetrics()

        while True:
            # Share one single deadline across primary attempts + bounded schema repair.
            pass_max_retries = self._config.max_retries if repairs_used == 0 else 0
            response, pass_attempts = await self._complete_once(
                effective_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode or (response_model is not None),
                deadline=deadline,
                start=start,
                max_retries=pass_max_retries,
                prior_retries=total_attempts,
            )
            total_attempts += pass_attempts
            total_retries = max(0, total_attempts - 1)

            if response_model is None:
                self.last_complete_metrics = AICallMetrics(
                    retry_count=total_retries,
                    attempts_made=total_attempts,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                )
                return LLMResponse(
                    content=response.content,
                    model=response.model,
                    provider=response.provider,
                    usage=response.usage,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    finish_reason=response.finish_reason,
                    retry_count=total_retries,
                )

            try:
                parsed = json.loads(response.content)
                response_model.model_validate(parsed)
                total_ms = int((time.perf_counter() - start) * 1000)
                self.last_complete_metrics = AICallMetrics(
                    retry_count=total_retries,
                    attempts_made=total_attempts,
                    total_duration_ms=total_ms,
                )
                return LLMResponse(
                    content=response.content,
                    model=response.model,
                    provider=response.provider,
                    usage=response.usage,
                    latency_ms=total_ms,
                    finish_reason=response.finish_reason,
                    retry_count=total_retries,
                )
            except (json.JSONDecodeError, ValidationError) as exc:
                if repairs_used >= self._config.max_schema_repairs:
                    err = AIProviderError(
                        "AI provider returned invalid structured output",
                        code="AI_SCHEMA_VALIDATION_FAILED",
                        retryable=False,
                        failure_category="schema_validation",
                        retry_count=total_retries,
                    )
                    self.last_complete_metrics = AICallMetrics(
                        retry_count=total_retries,
                        attempts_made=total_attempts,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err from exc

                if self._remaining_budget(deadline) <= 0.25:
                    err = self._deadline_exceeded_error(retry_count=total_retries)
                    self.last_complete_metrics = AICallMetrics(
                        retry_count=total_retries,
                        attempts_made=total_attempts,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err from exc

                repairs_used += 1
                logger.warning(
                    "ai_structured_output_repair_retry",
                    provider=self.provider_name,
                    model=self.model_name,
                    error_type=type(exc).__name__,
                    repair_attempt=repairs_used,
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
        deadline: float,
        start: float,
        max_retries: int,
        prior_retries: int = 0,
    ) -> tuple[LLMResponse, int]:
        payload = self._build_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            json_mode=json_mode,
        )
        client = self._get_client()
        last_error: AIProviderError | None = None

        for attempt in range(max_retries + 1):
            total_attempt_idx = prior_retries + attempt
            self.last_complete_metrics = AICallMetrics(
                retry_count=total_attempt_idx,
                attempts_made=total_attempt_idx + 1,
                total_duration_ms=int((time.perf_counter() - start) * 1000),
            )
            remaining = self._remaining_budget(deadline)
            if remaining <= 0.05:
                err = self._deadline_exceeded_error(retry_count=total_attempt_idx)
                self.last_complete_metrics = AICallMetrics(
                    retry_count=total_attempt_idx,
                    attempts_made=total_attempt_idx,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err

            try:
                post_kwargs: dict[str, Any] = {"json": payload}
                if not self._owns_client:
                    post_kwargs["headers"] = self._request_headers()
                    post_kwargs["timeout"] = self._request_timeout()
                resp = await asyncio.wait_for(
                    client.post(self._request_url(), **post_kwargs),
                    timeout=remaining,
                )
                if resp.status_code != 200:
                    retry_after = (
                        self._parse_retry_after_seconds(getattr(resp, "headers", None))
                        if resp.status_code in (429, 503)
                        else None
                    )
                    err = self._classify_http_error(
                        resp.status_code,
                        retry_count=total_attempt_idx,
                        retry_after_seconds=retry_after,
                    )
                    last_error = err
                    if self._can_retry(
                        retryable=err.retryable,
                        emitted_any=False,
                        attempt=attempt,
                        max_retries=max_retries,
                        deadline=deadline,
                        retry_after_seconds=err.retry_after_seconds,
                    ):
                        await self._backoff_sleep(
                            attempt, retry_after_seconds=err.retry_after_seconds
                        )
                        continue
                    logger.warning(
                        "ai_complete_failed",
                        provider=self.provider_name,
                        model=self.model_name,
                        status_code=resp.status_code,
                        error_code=err.code,
                        failure_category=err.failure_category,
                        retry_count=total_attempt_idx,
                    )
                    self.last_complete_metrics = AICallMetrics(
                        retry_count=total_attempt_idx,
                        attempts_made=total_attempt_idx + 1,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err

                try:
                    data = resp.json()
                except (json.JSONDecodeError, ValueError) as exc:
                    err = AIProviderError(
                        "AI provider returned malformed JSON response",
                        code="AI_PROVIDER_ERROR",
                        retryable=False,
                        status_code=resp.status_code,
                        failure_category="upstream_error",
                        retry_count=total_attempt_idx,
                    )
                    self.last_complete_metrics = AICallMetrics(
                        retry_count=total_attempt_idx,
                        attempts_made=total_attempt_idx + 1,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err from exc

                choices = data.get("choices") or []
                if not choices:
                    err = AIProviderError(
                        "AI provider returned empty choices",
                        code="AI_EMPTY_RESPONSE",
                        retryable=False,
                        failure_category="empty_response",
                        retry_count=total_attempt_idx,
                    )
                    self.last_complete_metrics = AICallMetrics(
                        retry_count=total_attempt_idx,
                        attempts_made=total_attempt_idx + 1,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err

                message_obj = choices[0].get("message") or {}
                content = message_obj.get("content") or ""
                finish_reason = choices[0].get("finish_reason")
                usage = self._parse_usage_obj(data.get("usage")) or LLMUsage()
                latency_ms = int((time.perf_counter() - start) * 1000)
                logger.info(
                    "ai_complete_success",
                    provider=self.provider_name,
                    model=self.model_name,
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                    total_tokens=usage.total_tokens,
                    latency_ms=latency_ms,
                    retry_count=total_attempt_idx,
                )
                return (
                    LLMResponse(
                        content=content,
                        model=self.model_name,
                        provider=self.provider_name,
                        usage=usage,
                        latency_ms=latency_ms,
                        finish_reason=finish_reason,
                        retry_count=attempt,
                    ),
                    attempt + 1,
                )
            except AIProviderError:
                raise
            except (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError) as exc:
                err = self._classify_timeout_error(
                    exc, emitted_any=False, retry_count=total_attempt_idx, stream=False
                )
                last_error = err
                if self._can_retry(
                    retryable=err.retryable,
                    emitted_any=False,
                    attempt=attempt,
                    max_retries=max_retries,
                    deadline=deadline,
                ):
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_complete_timeout",
                    provider=self.provider_name,
                    model=self.model_name,
                    error_code=err.code,
                    failure_category=err.failure_category,
                    retry_count=total_attempt_idx,
                )
                self.last_complete_metrics = AICallMetrics(
                    retry_count=total_attempt_idx,
                    attempts_made=total_attempt_idx + 1,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err from exc
            except httpx.HTTPError as exc:
                err = AIProviderError(
                    "AI provider network error",
                    code="AI_NETWORK_ERROR",
                    retryable=True,
                    failure_category="upstream_network",
                    retry_count=total_attempt_idx,
                )
                last_error = err
                if self._can_retry(
                    retryable=err.retryable,
                    emitted_any=False,
                    attempt=attempt,
                    max_retries=max_retries,
                    deadline=deadline,
                ):
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_complete_network_error",
                    provider=self.provider_name,
                    model=self.model_name,
                    error_code=err.code,
                    failure_category=err.failure_category,
                    retry_count=total_attempt_idx,
                    error_type=type(exc).__name__,
                )
                self.last_complete_metrics = AICallMetrics(
                    retry_count=total_attempt_idx,
                    attempts_made=total_attempt_idx + 1,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err from exc

        raise last_error or AIProviderError(
            "AI provider failed",
            code="AI_PROVIDER_ERROR",
            failure_category="upstream_error",
        )

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        self._validate_input_budget(messages)
        start = time.perf_counter()
        deadline = start + max(0.05, self._config.total_timeout_seconds)
        first_token_at: float | None = None
        first_token_ms: int | None = None
        self.last_stream_metrics = AICallMetrics()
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
            self.last_stream_metrics = AICallMetrics(
                retry_count=attempt,
                attempts_made=attempt + 1,
                first_token_ms=first_token_ms,
                total_duration_ms=int((time.perf_counter() - start) * 1000),
            )
            remaining = self._remaining_budget(deadline)
            if remaining <= 0.05:
                err = self._deadline_exceeded_error(retry_count=attempt, stream=True)
                self.last_stream_metrics = AICallMetrics(
                    retry_count=attempt,
                    attempts_made=attempt,
                    first_token_ms=first_token_ms,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err

            resp: httpx.Response | None = None
            try:
                req_kwargs: dict[str, Any] = {"json": payload}
                if not self._owns_client:
                    req_kwargs["headers"] = self._request_headers()
                    req_kwargs["timeout"] = self._request_timeout()
                req = client.build_request("POST", self._request_url(), **req_kwargs)
                resp = await asyncio.wait_for(
                    client.send(req, stream=True),
                    timeout=remaining,
                )
                if resp.status_code != 200:
                    retry_after = (
                        self._parse_retry_after_seconds(getattr(resp, "headers", None))
                        if resp.status_code in (429, 503)
                        else None
                    )
                    err = self._classify_http_error(
                        resp.status_code,
                        retry_count=attempt,
                        retry_after_seconds=retry_after,
                    )
                    await resp.aclose()
                    resp = None
                    if self._can_retry(
                        retryable=err.retryable,
                        emitted_any=False,
                        attempt=attempt,
                        max_retries=self._config.max_retries,
                        deadline=deadline,
                        retry_after_seconds=err.retry_after_seconds,
                    ):
                        await self._backoff_sleep(
                            attempt, retry_after_seconds=err.retry_after_seconds
                        )
                        continue
                    logger.warning(
                        "ai_stream_failed",
                        provider=self.provider_name,
                        model=self.model_name,
                        status_code=err.status_code,
                        error_code=err.code,
                        failure_category=err.failure_category,
                        retry_count=attempt,
                    )
                    self.last_stream_metrics = AICallMetrics(
                        retry_count=attempt,
                        attempts_made=attempt + 1,
                        total_duration_ms=int((time.perf_counter() - start) * 1000),
                        failure_category=err.failure_category,
                        error_code=err.code,
                    )
                    raise err

                line_iter = resp.aiter_lines()
                while True:
                    remaining = self._remaining_budget(deadline)
                    if remaining <= 0.0:
                        raise self._deadline_exceeded_error(
                            retry_count=attempt, stream=True
                        )
                    try:
                        raw_line = await asyncio.wait_for(
                            line_iter.__anext__(), timeout=remaining
                        )
                    except StopAsyncIteration:
                        break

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

                    parsed_usage = self._parse_usage_obj(event_obj.get("usage"))
                    choices = event_obj.get("choices") or []
                    delta_text = ""
                    finish_reason = None
                    if choices:
                        delta_obj = choices[0].get("delta") or {}
                        delta_text = delta_obj.get("content") or ""
                        finish_reason = choices[0].get("finish_reason")

                    if delta_text:
                        if first_token_at is None:
                            first_token_at = time.perf_counter()
                            first_token_ms = int((first_token_at - start) * 1000)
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

                end_at = time.perf_counter()
                latency_ms = int((end_at - start) * 1000)
                gen_ms = (
                    int((end_at - first_token_at) * 1000)
                    if first_token_at is not None
                    else 0
                )
                self.last_stream_metrics = AICallMetrics(
                    retry_count=attempt,
                    attempts_made=attempt + 1,
                    first_token_ms=first_token_ms,
                    generation_duration_ms=gen_ms,
                    total_duration_ms=latency_ms,
                )
                logger.info(
                    "ai_stream_success",
                    provider=self.provider_name,
                    model=self.model_name,
                    time_to_first_token_ms=first_token_ms,
                    generation_duration_ms=gen_ms,
                    latency_ms=latency_ms,
                    retry_count=attempt,
                )
                return
            except AIProviderError as exc:
                self.last_stream_metrics = AICallMetrics(
                    retry_count=attempt,
                    attempts_made=attempt + 1,
                    first_token_ms=first_token_ms,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=exc.failure_category,
                    error_code=exc.code,
                )
                raise
            except (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError) as exc:
                err = self._classify_timeout_error(
                    exc, emitted_any=emitted_any, retry_count=attempt, stream=True
                )
                # Do not retry a full-budget ReadTimeout (>=10s) on streaming: it already
                # spent an entire read window waiting for first token, so retrying doubles
                # the silent stall. Transient connect/pool timeouts still retry safely.
                allow_timeout_retry = not (
                    err.failure_category == "read_timeout"
                    and self._config.read_timeout_seconds >= 10.0
                )
                if allow_timeout_retry and self._can_retry(
                    retryable=err.retryable,
                    emitted_any=emitted_any,
                    attempt=attempt,
                    max_retries=self._config.max_retries,
                    deadline=deadline,
                ):
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_stream_timeout",
                    provider=self.provider_name,
                    model=self.model_name,
                    emitted_any=emitted_any,
                    error_code=err.code,
                    failure_category=err.failure_category,
                    retry_count=attempt,
                )
                self.last_stream_metrics = AICallMetrics(
                    retry_count=attempt,
                    attempts_made=attempt + 1,
                    first_token_ms=first_token_ms,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err from exc
            except httpx.HTTPError as exc:
                err = AIProviderError(
                    "AI provider network error during streaming",
                    code="AI_NETWORK_ERROR",
                    retryable=not emitted_any,
                    failure_category="upstream_network",
                    retry_count=attempt,
                )
                if self._can_retry(
                    retryable=err.retryable,
                    emitted_any=emitted_any,
                    attempt=attempt,
                    max_retries=self._config.max_retries,
                    deadline=deadline,
                ):
                    await self._backoff_sleep(attempt)
                    continue
                logger.warning(
                    "ai_stream_network_error",
                    provider=self.provider_name,
                    model=self.model_name,
                    emitted_any=emitted_any,
                    error_code=err.code,
                    failure_category=err.failure_category,
                    retry_count=attempt,
                    error_type=type(exc).__name__,
                )
                self.last_stream_metrics = AICallMetrics(
                    retry_count=attempt,
                    attempts_made=attempt + 1,
                    first_token_ms=first_token_ms,
                    total_duration_ms=int((time.perf_counter() - start) * 1000),
                    failure_category=err.failure_category,
                    error_code=err.code,
                )
                raise err from exc
            finally:
                if resp is not None:
                    with anyio.CancelScope(shield=True):
                        await resp.aclose()
