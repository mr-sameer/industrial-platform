"""
Nemotron Client — Server-side client for NVIDIA Nemotron API.
Implements the Nemotron chat-completions endpoint with structured JSON output.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NemotronConfig:
    """Nemotron API configuration."""
    api_key: str
    base_url: str
    model: str
    timeout_seconds: float


@dataclass(frozen=True)
class NemotronRequest:
    """Request payload for Nemotron extraction."""
    text: str
    existing_requirement: dict | None = None


@dataclass(frozen=True)
class NemotronResponse:
    """Parsed Nemotron response with structured extraction."""
    intent: dict | None = None
    product_or_category: dict | None = None
    country: dict | None = None
    city: dict | None = None
    certifications: dict | None = None
    quantity: dict | None = None
    budget: dict | None = None
    timeline: dict | None = None
    technical_criteria: list[dict] | None = None
    ambiguities: list[dict] | None = None
    unrecognized: list[str] | None = None
    overall_confidence: float = 0.0
    raw_response: str | None = None


class NemotronError(Exception):
    """Base exception for Nemotron errors."""
    def __init__(self, message: str, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)


class NemotronAuthError(NemotronError):
    """Authentication/authorization failure."""
    pass


class NemotronRateLimitError(NemotronError):
    """Rate limit exceeded."""
    pass


class NemotronTimeoutError(NemotronError):
    """Request timeout."""
    pass


class NemotronProviderError(NemotronError):
    """Provider-side error (5xx)."""
    pass


class NemotronResponseParseError(NemotronError):
    """Failed to parse Nemotron response."""
    pass


class NemotronClient:
    """
    Async client for NVIDIA Nemotron chat-completions API.
    Uses structured JSON output mode for requirement extraction.
    """

    # System prompt for requirement extraction
    SYSTEM_PROMPT = """You are an industrial procurement assistant that extracts structured requirement fields from buyer queries.

Output ONLY a single valid JSON object. No markdown, no extra text, no explanation.

The JSON object must have exactly these fields:
- intent: {"type": "find_manufacturer|find_supplier|find_distributor|find_exporter|find_company", "confidence": "explicit|inferred|missing"}
- product_or_category: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- country: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- city: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- certifications: {"value": ["string",...]|null, "confidence": "explicit|inferred|ambiguous|missing"}
- quantity: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- budget: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- timeline: {"value": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}
- technical_criteria: [{"specification_id": "string", "operator": "eq|gte|lte|range|in", "value": "number|string|[number,number]|string[]", "confidence": "explicit|inferred|ambiguous"}]
- ambiguities: [{"field": "string", "reason": "string", "suggestions": ["string"]}]
- unrecognized: ["string"]
- overall_confidence: 0.0

Rules:
- Use "explicit" when buyer explicitly states the value
- Use "inferred" when strongly implied by context
- Use "ambiguous" when mentioned but unclear
- Use null for missing values, "missing" for confidence
- Only include technical_criteria for specifications that exist in the system
- For technical criteria: operator must be eq|gte|lte|range|in; value must match operator (number for gte/lte, [min,max] for range, array for in)
- Include ambiguities when buyer intent is unclear but could be clarified
- Include unrecognized for terms that don't map to known fields
- overall_confidence: 0.0 to 1.0 overall extraction quality"""

    def __init__(self, config: NemotronConfig | None = None):
        if config is None:
            settings = get_settings()
            if not settings.enable_nemotron_extraction:
                raise ValueError("Nemotron extraction is disabled (ENABLE_NEMOTRON_EXTRACTION=false)")
            if not settings.nemotron_api_key:
                raise ValueError("NEMOTRON_API_KEY not configured")
            self.config = NemotronConfig(
                api_key=settings.nemotron_api_key,
                base_url=settings.nemotron_base_url,
                model=settings.nemotron_model,
                timeout_seconds=settings.nemotron_timeout_seconds,
            )
        else:
            self.config = config

        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.config.base_url,
                timeout=httpx.Timeout(
                    connect=5.0,
                    read=self.config.timeout_seconds,
                    write=self.config.timeout_seconds,
                    pool=self.config.timeout_seconds,
                ),
                headers={
                    "Authorization": f"Bearer {self.config.api_key}",
                    "Content-Type": "application/json",
                },
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _build_request_payload(self, request: NemotronRequest) -> dict[str, Any]:
        """Build the Nemotron API request payload with structured JSON output."""
        user_content = request.text
        if request.existing_requirement:
            existing = request.existing_requirement
            filled = []
            for k, v in existing.items():
                if v and v.get("value"):
                    filled.append(f"{k}: {v['value']}")
            if filled:
                user_content += "\n\nAlready known: " + "; ".join(filled)

        return {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": self.SYSTEM_PROMPT},
                {"role": "user", "content": user_content}
            ],
            "temperature": 0.0,
            "max_tokens": 1024,
            "response_format": {"type": "json_object"}
        }

    def _parse_response(self, response_text: str) -> dict:
        """Parse and validate Nemotron JSON response."""
        try:
            data = json.loads(response_text)
        except json.JSONDecodeError as e:
            raise NemotronResponseParseError(f"Invalid JSON from Nemotron: {e}") from e

        # Validate required fields exist
        required_fields = ["intent", "product_or_category", "country", "city", "certifications",
                          "quantity", "budget", "timeline", "technical_criteria", "ambiguities", "unrecognized", "overall_confidence"]
        for field in required_fields:
            if field not in data:
                logger.warning(f"Nemotron response missing field: {field}")
                # List-type fields default to empty list, others to None
                if field in {"technical_criteria", "ambiguities", "unrecognized", "certifications"}:
                    data[field] = []
                else:
                    data[field] = None

        return data

    async def extract(self, request: NemotronRequest, max_retries: int = 2) -> NemotronResponse:
        """
        Extract structured requirement fields from buyer query.
        Returns structured response or raises NemotronError on failure.
        Retries on JSON parse errors (model sometimes outputs malformed JSON).
        """
        client = await self._get_client()
        payload = self._build_request_payload(request)

        last_error = None
        for attempt in range(max_retries + 1):
            try:
                response = await client.post(
                    "/chat/completions",
                    json=payload,
                )
            except httpx.TimeoutException as e:
                raise NemotronTimeoutError(f"Nemotron request timed out: {e}") from e
            except httpx.RequestError as e:
                raise NemotronError(f"Nemotron request failed: {e}") from e

            # Handle HTTP errors
            if response.status_code == 401:
                raise NemotronAuthError("Invalid NVIDIA API key", 401)
            if response.status_code == 429:
                raise NemotronRateLimitError("Nemotron rate limit exceeded", 429)
            if response.status_code >= 500:
                raise NemotronProviderError(f"Nemotron provider error: {response.status_code}", response.status_code)

            try:
                response_data = response.json()
            except json.JSONDecodeError as e:
                raise NemotronResponseParseError(f"Invalid JSON from Nemotron: {e}") from e

            # Extract content from chat completion response
            try:
                content = response_data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as e:
                raise NemotronResponseParseError(f"Unexpected response structure: {e}") from e

            # Parse structured JSON response
            try:
                parsed = self._parse_response(content)
            except NemotronResponseParseError as e:
                last_error = e
                if attempt < max_retries:
                    logger.warning(f"Nemotron JSON parse error (attempt {attempt + 1}/{max_retries + 1}), retrying: {e}")
                    continue
                raise

            return NemotronResponse(
                intent=parsed.get("intent"),
                product_or_category=parsed.get("product_or_category"),
                country=parsed.get("country"),
                city=parsed.get("city"),
                certifications=parsed.get("certifications"),
                quantity=parsed.get("quantity"),
                budget=parsed.get("budget"),
                timeline=parsed.get("timeline"),
                technical_criteria=parsed.get("technical_criteria"),
                ambiguities=parsed.get("ambiguities"),
                unrecognized=parsed.get("unrecognized"),
                overall_confidence=parsed.get("overall_confidence", 0.0),
                raw_response=content,
            )

        # All retries exhausted
        raise last_error or NemotronResponseParseError("All retries exhausted")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None