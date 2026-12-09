"""Regression tests for Razemind guest rate-limit fairness, Tier 0 exemption, and 429 behavior."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from unittest.mock import patch

import pytest

from app.ai.protocol import AIProviderError, LLMStreamChunk, LLMUsage
from app.core.config import Settings
from app.core.rate_limit import RateLimitExceededError, check_rate_limit
from app.db.redis_client import get_redis_client, prefix_redis_key


class _FakeProvider:
    provider_name = "nemotron"
    model_name = "nvidia/nemotron-3-ultra-550b-a55b"

    def __init__(self, *, raise_rate_limit: bool = False) -> None:
        self.raise_rate_limit = raise_rate_limit

    async def complete(self, *_args, **_kwargs):
        raise AssertionError("Classifier should not be called in these tests")

    async def stream(self, *_args, **_kwargs) -> AsyncIterator[LLMStreamChunk]:
        if self.raise_rate_limit:
            raise AIProviderError(
                "429 from NVIDIA",
                code="AI_RATE_LIMITED",
                retryable=True,
                status_code=429,
                failure_category="upstream_rate_limit",
            )
        yield LLMStreamChunk(
            delta="Centrifugal pump guidance.",
            finish_reason="stop",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    async def close(self) -> None:
        return None


async def _create_guest_conv(client, ip: str) -> tuple[str, str]:
    resp = await client.post(
        "/api/v1/conversations",
        json={},
        headers={"X-Forwarded-For": ip},
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    return data["id"], data["guest_token"]


async def _register_user(client, email: str, ip: str) -> str:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Test Engineer",
        },
        headers={"X-Forwarded-For": ip},
    )
    assert resp.status_code == 201
    return resp.json()["data"]["access_token"]


def _test_settings(**overrides) -> Settings:
    defaults = dict(
        _env_file=None,
        nemotron_api_key="test-key",
        guest_general_rate_limit_per_session=4,
        guest_general_rate_limit_per_ip=6,
        guest_general_rate_limit_window_seconds=120,
        guest_ai_rate_limit_per_session=2,
        guest_ai_rate_limit_per_ip=4,
        guest_ai_rate_limit_window_seconds=300,
        rate_limit_general_per_user=10,
        rate_limit_ai_per_user=3,
        rate_limit_ai_window_seconds=300,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_guest_within_and_exceeding_limits_and_multi_session_same_ip(client) -> None:
    """Tests 1, 2, 3, 9: Guest within limits, exceeding limits, Retry-After, and Session B unaffected on same IP."""
    cfg = _test_settings()
    shared_ip = "203.0.113.10"

    with (
        patch("app.api.v1.conversations.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_llm_provider", return_value=_FakeProvider()),
    ):
        conv_a, gt_a = await _create_guest_conv(client, shared_ip)
        conv_b, gt_b = await _create_guest_conv(client, shared_ip)

        # Session A: 2 AI requests succeed (within guest_ai_rate_limit_per_session=2)
        for _ in range(2):
            r = await client.post(
                f"/api/v1/conversations/{conv_a}/messages/stream",
                json={"content": "What is a centrifugal pump?", "client_message_id": str(uuid.uuid4())},
                headers={"X-Forwarded-For": shared_ip, "X-Razemind-Guest-Token": gt_a},
            )
            assert r.status_code == 200

        # Session A: 3rd AI request hits session AI limit (429 + Retry-After header)
        r_blocked = await client.post(
            f"/api/v1/conversations/{conv_a}/messages/stream",
            json={"content": "What is a centrifugal pump?", "client_message_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": shared_ip, "X-Razemind-Guest-Token": gt_a},
        )
        assert r_blocked.status_code == 429
        assert "Retry-After" in r_blocked.headers
        retry_after = int(r_blocked.headers["Retry-After"])
        assert 1 <= retry_after <= 300
        body = r_blocked.json()
        assert body["error"]["code"] == "AI_RATE_LIMITED"
        assert f"{retry_after} seconds" in body["error"]["message"]

        # Session B on the SAME shared IP still succeeds (per-session fairness!)
        r_b = await client.post(
            f"/api/v1/conversations/{conv_b}/messages/stream",
            json={"content": "What is a centrifugal pump?", "client_message_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": shared_ip, "X-Razemind-Guest-Token": gt_b},
        )
        assert r_b.status_code == 200


@pytest.mark.asyncio
async def test_separate_ips_and_authenticated_users_independent(client) -> None:
    """Tests 4 & 5: Exhausting IP A does not block IP B or authenticated users; User A independent of User B."""
    cfg = _test_settings(guest_ai_rate_limit_per_session=5, guest_ai_rate_limit_per_ip=2, rate_limit_ai_per_user=1)
    ip_a = "198.51.100.1"
    ip_b = "198.51.100.2"

    with (
        patch("app.api.v1.conversations.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_llm_provider", return_value=_FakeProvider()),
    ):
        conv_a, gt_a = await _create_guest_conv(client, ip_a)
        for _ in range(2):
            assert (
                await client.post(
                    f"/api/v1/conversations/{conv_a}/messages/stream",
                    json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                    headers={"X-Forwarded-For": ip_a, "X-Razemind-Guest-Token": gt_a},
                )
            ).status_code == 200

        # IP A is now exhausted at IP ceiling (2/2)
        assert (
            await client.post(
                f"/api/v1/conversations/{conv_a}/messages/stream",
                json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                headers={"X-Forwarded-For": ip_a, "X-Razemind-Guest-Token": gt_a},
            )
        ).status_code == 429

        # IP B is unaffected
        conv_b, gt_b = await _create_guest_conv(client, ip_b)
        assert (
            await client.post(
                f"/api/v1/conversations/{conv_b}/messages/stream",
                json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                headers={"X-Forwarded-For": ip_b, "X-Razemind-Guest-Token": gt_b},
            )
        ).status_code == 200

        # Authenticated User A on IP A is ALSO unaffected by guest IP exhaustion
        tok_a = await _register_user(client, "usera@razemind.com", ip_a)
        tok_b = await _register_user(client, "userb@razemind.com", ip_a)
        r_ca = await client.post(
            "/api/v1/conversations",
            json={},
            headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": ip_a},
        )
        conv_ua = r_ca.json()["data"]["id"]
        assert (
            await client.post(
                f"/api/v1/conversations/{conv_ua}/messages/stream",
                json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": ip_a},
            )
        ).status_code == 200
        # User A hits user limit (1/1)
        assert (
            await client.post(
                f"/api/v1/conversations/{conv_ua}/messages/stream",
                json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": ip_a},
            )
        ).status_code == 429
        # User B on same IP A still has independent allowance
        r_cb = await client.post(
            "/api/v1/conversations",
            json={},
            headers={"Authorization": f"Bearer {tok_b}", "X-Forwarded-For": ip_a},
        )
        conv_ub = r_cb.json()["data"]["id"]
        assert (
            await client.post(
                f"/api/v1/conversations/{conv_ub}/messages/stream",
                json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
                headers={"Authorization": f"Bearer {tok_b}", "X-Forwarded-For": ip_a},
            )
        ).status_code == 200


@pytest.mark.asyncio
async def test_tier0_does_not_consume_ai_allowance_but_has_general_protection(client) -> None:
    """Tests 6 & 7: Tier 0 greetings do not consume AI quota, yet general abuse limit still protects Tier 0."""
    cfg = _test_settings(
        guest_general_rate_limit_per_session=3,
        guest_general_rate_limit_per_ip=10,
        guest_ai_rate_limit_per_session=1,
        guest_ai_rate_limit_per_ip=5,
    )
    ip = "203.0.113.55"

    with (
        patch("app.api.v1.conversations.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_llm_provider", return_value=_FakeProvider()),
    ):
        conv_id, gt = await _create_guest_conv(client, ip)

        # Send 2 Tier 0 greetings -> consumes general quota (2/3), 0 AI quota (0/1)
        for _ in range(2):
            r = await client.post(
                f"/api/v1/conversations/{conv_id}/messages/stream",
                json={"content": "Hey", "client_message_id": str(uuid.uuid4())},
                headers={"X-Forwarded-For": ip, "X-Razemind-Guest-Token": gt},
            )
            assert r.status_code == 200

        # AI request still succeeds because Tier 0 did NOT consume AI allowance! (general 3/3, AI 1/1)
        r_ai = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            json={"content": "What is a centrifugal pump?", "client_message_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": ip, "X-Razemind-Guest-Token": gt},
        )
        assert r_ai.status_code == 200

        # 4th request (even Tier 0) hits general abuse limit (GENERAL_RATE_LIMITED)
        r_gen = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            json={"content": "Hey", "client_message_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": ip, "X-Razemind-Guest-Token": gt},
        )
        assert r_gen.status_code == 429
        assert r_gen.json()["error"]["code"] == "GENERAL_RATE_LIMITED"
        assert "Retry-After" in r_gen.headers


@pytest.mark.asyncio
async def test_idempotent_replay_does_not_consume_allowance_and_provider_429_is_distinct(client) -> None:
    """Tests 8 & 10: Idempotent replay bypasses rate-limit consumption; provider 429 returns SSE error, not HTTP 429."""
    cfg = _test_settings(guest_ai_rate_limit_per_session=1, guest_general_rate_limit_per_session=1)
    ip = "203.0.113.77"
    cmid = str(uuid.uuid4())

    # Part A: Idempotent replay succeeds even after quota is exhausted
    with (
        patch("app.api.v1.conversations.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_settings", return_value=cfg),
        patch("app.services.conversation_service.get_llm_provider", return_value=_FakeProvider()),
    ):
        conv_id, gt = await _create_guest_conv(client, ip)
        r1 = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            json={"content": "What is a pump?", "client_message_id": cmid},
            headers={"X-Forwarded-For": ip, "X-Razemind-Guest-Token": gt, "Idempotency-Key": cmid},
        )
        assert r1.status_code == 200

        # Quota is now 1/1 exhausted, yet replaying the SAME client_message_id succeeds (200 replay)
        r_replay = await client.post(
            f"/api/v1/conversations/{conv_id}/messages/stream",
            json={"content": "What is a pump?", "client_message_id": cmid},
            headers={"X-Forwarded-For": ip, "X-Razemind-Guest-Token": gt, "Idempotency-Key": cmid},
        )
        assert r_replay.status_code == 200
        assert '"replayed": true' in r_replay.text

    # Part B: Provider 429 emits SSE error (HTTP 200) with provider message, distinct from app HTTP 429
    with (
        patch("app.api.v1.conversations.get_settings", return_value=_test_settings()),
        patch("app.services.conversation_service.get_settings", return_value=_test_settings()),
        patch(
            "app.services.conversation_service.get_llm_provider",
            return_value=_FakeProvider(raise_rate_limit=True),
        ),
    ):
        conv_p, gt_p = await _create_guest_conv(client, "203.0.113.88")
        r_prov = await client.post(
            f"/api/v1/conversations/{conv_p}/messages/stream",
            json={"content": "What is a pump?", "client_message_id": str(uuid.uuid4())},
            headers={"X-Forwarded-For": "203.0.113.88", "X-Razemind-Guest-Token": gt_p},
        )
        assert r_prov.status_code == 200
        assert "temporarily rate-limiting requests" in r_prov.text


@pytest.mark.asyncio
async def test_redis_expiry_and_concurrent_rate_limit_accuracy() -> None:
    """Test 12: Redis Lua script sets valid TTL and enforces exact count under concurrency."""
    redis_client = get_redis_client()
    key = f"test:ratelimit:conc:{uuid.uuid4()}"
    prefixed = prefix_redis_key(key)

    async def _hit():
        try:
            await check_rate_limit(redis_client, key, max_attempts=5, window_seconds=60)
            return "ok"
        except RateLimitExceededError as exc:
            return f"429:{exc.retry_after_seconds}"

    results = await asyncio.gather(*[_hit() for _ in range(8)])
    ok_count = sum(1 for r in results if r == "ok")
    blocked = [r for r in results if r.startswith("429:")]
    assert ok_count == 5
    assert len(blocked) == 3

    ttl = await redis_client.ttl(prefixed)
    assert 1 <= ttl <= 60
    await redis_client.delete(prefixed)
