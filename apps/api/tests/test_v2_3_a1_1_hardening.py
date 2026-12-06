"""
Razemind V2.3-A1.1 — Pre-Deployment Hardening & Isolation Preparation tests.

Verifies:
1. Optional `REDIS_KEY_PREFIX` config (defaults to "", validates whitespace/control chars,
   A1 testing render.yaml configured with "v23a1:").
2. Complete Redis key-prefix coverage and strict isolation between unprefixed V2.2 ("")
   and prefixed A1 ("v23a1:") namespaces on the same Redis DB 0:
   - Auth per-IP rate limits (register, login, refresh, verify-email, forgot-password)
   - Account lockout and failed-login strikes (including clear_failed_logins deletion safety)
   - Conversation guest & user create/stream rate limits
   - Conversation SSE stream idempotency locks (atomic SET NX EX + cleanup DELETE safety)
   - Discovery external search cache (JSON payload untouched, TTL preserved)
   - Acquisition Lua token-bucket domain rate limiter (KEYS[1] atomic HMGET/HMSET/EXPIRE/DEL)
   - Outbox enqueue dedupe lock + ARQ queue name & job ID namespacing
   - Non-key Redis commands (PING health check) remain unaffected
3. CORS exposes `Content-Disposition` on cross-origin document download responses while
   strictly preserving allowed origins, credentials, methods, and headers policy.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.acquisition.rate_limit import DomainRateLimiter
from app.core.config import Settings, get_settings
from app.core.rate_limit import (
    RateLimitExceededError,
    check_rate_limit,
    clear_failed_logins,
    is_account_locked,
    register_failed_login,
)
from app.db.redis_client import (
    check_redis,
    get_redis_client,
    get_redis_key_prefix,
    prefix_redis_key,
)
from app.schemas.discovery import DiscoveryMatchedField, DiscoveryResultType
from app.services.discovery_service import (
    DiscoveryCandidate,
    _build_external_cache_key,
    _cache_external_results,
    _get_cached_external_results,
)
from app.workers.outbox_processor import OutboxProcessor
from app.workers.settings import get_arq_queue_name
from tests.test_acquisition import _register_admin
from tests.test_companies import _auth_headers
from tests.test_company_verification import (
    _create_verified_owner_company,
    _make_test_pdf_bytes,
)
from tests.test_v2_2_intelligence import _FakeProvider


# --------------------------------------------------------------------------
# 1. Config defaults, validation & A1 blueprint check
# --------------------------------------------------------------------------


def test_redis_key_prefix_config_defaults_validation_and_blueprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REDIS_KEY_PREFIX", raising=False)
    default_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert default_settings.redis_key_prefix == ""
    assert prefix_redis_key("ratelimit:login:ip:1.2.3.4", prefix="") == "ratelimit:login:ip:1.2.3.4"

    monkeypatch.setenv("REDIS_KEY_PREFIX", "v23a1:")
    a1_settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert a1_settings.redis_key_prefix == "v23a1:"
    assert (
        prefix_redis_key("ratelimit:login:ip:1.2.3.4", prefix="v23a1:")
        == "v23a1:ratelimit:login:ip:1.2.3.4"
    )
    # Idempotent: already-prefixed keys are not double-prefixed
    assert (
        prefix_redis_key("v23a1:ratelimit:login:ip:1.2.3.4", prefix="v23a1:")
        == "v23a1:ratelimit:login:ip:1.2.3.4"
    )

    for bad_prefix in ["v23a1 :bad", "v23a1\n", "v23a1\x00:"]:
        with pytest.raises(ValueError, match="REDIS_KEY_PREFIX"):
            Settings(_env_file=None, redis_key_prefix=bad_prefix)  # type: ignore[call-arg]

    # Verify A1 testing Render blueprint configures REDIS_KEY_PREFIX=v23a1:
    render_yaml = (Path(__file__).resolve().parent.parent / "render.yaml").read_text()
    assert "key: REDIS_KEY_PREFIX" in render_yaml
    assert 'value: "v23a1:"' in render_yaml


# --------------------------------------------------------------------------
# 2. Auth rate limits & account lockouts — isolation on shared Redis DB
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redis_prefix_isolates_auth_rate_limits_and_lockouts(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis_client = get_redis_client()
    settings = get_settings()
    test_ip = "203.0.113.55"
    shared_email = "shared-user@example.com"

    # Seed unprefixed V2.2 keys directly (simulating live V2.2 Preview on shared Upstash DB 0)
    await redis_client.set(f"ratelimit:login:ip:{test_ip}", "99", ex=300)
    await redis_client.set(f"ratelimit:register:{test_ip}", "99", ex=300)
    await redis_client.set(f"ratelimit:refresh:{test_ip}", "99", ex=300)
    await redis_client.set(f"ratelimit:verify_email:{test_ip}", "99", ex=300)
    await redis_client.set(f"ratelimit:forgot_password:{test_ip}", "99", ex=300)
    await redis_client.set(f"auth:login_strikes:{shared_email}", "7", ex=300)
    await redis_client.set(f"auth:lockout:{shared_email}", "1", ex=300)

    # Enable A1 prefix
    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    assert get_redis_key_prefix() == "v23a1:"

    # A1 must NOT read V2.2's lockout state
    assert await is_account_locked(redis_client, shared_email) == 0

    # Trigger lockout inside A1 namespace (5 failed logins)
    for _ in range(5):
        await register_failed_login(redis_client, shared_email)

    assert await is_account_locked(redis_client, shared_email) > 0
    assert await redis_client.get(f"v23a1:auth:login_strikes:{shared_email}") == "5"
    assert await redis_client.get(f"v23a1:auth:lockout:{shared_email}") == "1"
    assert await redis_client.ttl(f"v23a1:auth:lockout:{shared_email}") > 0
    assert await redis_client.ttl(f"v23a1:auth:login_strikes:{shared_email}") > 0

    # Clearing A1 lockouts MUST NOT delete V2.2's unprefixed lockout/strikes keys
    await clear_failed_logins(redis_client, shared_email)
    assert await redis_client.get(f"v23a1:auth:lockout:{shared_email}") is None
    assert await redis_client.get(f"v23a1:auth:login_strikes:{shared_email}") is None
    assert await redis_client.get(f"auth:lockout:{shared_email}") == "1"
    assert await redis_client.get(f"auth:login_strikes:{shared_email}") == "7"

    # Rate limit check under A1 must NOT collide with V2.2's maxed-out counter (99)
    await check_rate_limit(redis_client, f"ratelimit:login:ip:{test_ip}", max_attempts=2, window_seconds=60)
    await check_rate_limit(redis_client, f"ratelimit:login:ip:{test_ip}", max_attempts=2, window_seconds=60)
    with pytest.raises(RateLimitExceededError) as exc_info:
        await check_rate_limit(
            redis_client, f"ratelimit:login:ip:{test_ip}", max_attempts=2, window_seconds=60
        )
    assert exc_info.value.retry_after_seconds >= 1
    assert await redis_client.get(f"v23a1:ratelimit:login:ip:{test_ip}") == "3"
    assert await redis_client.ttl(f"v23a1:ratelimit:login:ip:{test_ip}") > 0
    assert await redis_client.get(f"ratelimit:login:ip:{test_ip}") == "99"

    # Exercise live HTTP auth endpoints with X-Forwarded-For under v23a1:
    fwd = {"X-Forwarded-For": "203.0.113.88"}
    reg_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "a1-http-user@example.com", "password": "StrongPassword123!", "full_name": "A1 User"},
        headers=fwd,
    )
    assert reg_res.status_code == 201
    refresh_tok = reg_res.json()["data"]["refresh_token"]

    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_tok}, headers=fwd)).status_code == 200
    assert (await client.post("/api/v1/auth/forgot-password", json={"email": "a1-http-user@example.com"}, headers=fwd)).status_code == 204
    assert (await client.post("/api/v1/auth/verify-email", json={"token": "invalid-token"}, headers=fwd)).status_code == 400
    assert (await client.post("/api/v1/auth/login", json={"email": "a1-http-user@example.com", "password": "StrongPassword123!"}, headers=fwd)).status_code == 200

    for expected_key in [
        "v23a1:ratelimit:register:203.0.113.88",
        "v23a1:ratelimit:refresh:203.0.113.88",
        "v23a1:ratelimit:forgot_password:203.0.113.88",
        "v23a1:ratelimit:verify_email:203.0.113.88",
        "v23a1:ratelimit:login:ip:203.0.113.88",
    ]:
        assert await redis_client.get(expected_key) == "1"
        assert await redis_client.ttl(expected_key) > 0
        unprefixed = expected_key.removeprefix("v23a1:")
        assert await redis_client.get(unprefixed) is None

    # Non-key Redis commands (PING health probe) continue working normally
    status_str, latency_ms, err = await check_redis()
    assert status_str == "ok"
    assert latency_ms is not None
    assert err is None


# --------------------------------------------------------------------------
# 3. Conversation guest/user rate limits & SSE idempotency lock isolation
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redis_prefix_isolates_conversation_rate_limits_and_idempotency_locks(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis_client = get_redis_client()
    settings = get_settings()
    guest_ip = "203.0.113.77"
    fwd = {"X-Forwarded-For": guest_ip}

    # Seed maxed-out V2.2 unprefixed guest rate-limit counters
    await redis_client.set(f"ai:conv:create:guest_ip:{guest_ip}", "999", ex=300)
    await redis_client.set(f"ai:conv:guest_ip:{guest_ip}", "999", ex=300)

    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")

    # Creating a guest conversation under A1 succeeds (does NOT read V2.2's 999 counter)
    create_res = await client.post("/api/v1/conversations", json={}, headers=fwd)
    assert create_res.status_code == 201
    conv_id = create_res.json()["data"]["id"]
    guest_token = create_res.json()["data"]["guest_token"]

    assert await redis_client.get(f"v23a1:ai:conv:create:guest_ip:{guest_ip}") == "1"
    assert await redis_client.ttl(f"v23a1:ai:conv:create:guest_ip:{guest_ip}") > 0
    assert await redis_client.get(f"ai:conv:create:guest_ip:{guest_ip}") == "999"

    # Seed an active unprefixed V2.2 idempotency lock for the exact same (conv_id, msg_id)
    client_msg_id = str(uuid.uuid4())
    v22_lock_key = f"conv:idem:{conv_id}:{client_msg_id}"
    a1_lock_key = f"v23a1:{v22_lock_key}"
    await redis_client.set(v22_lock_key, "v22-sentinel", ex=120)

    # Stream under A1 MUST succeed (not blocked by V2.2 lock) and cleanup MUST NOT delete V2.2 lock
    provider = _FakeProvider(stream_chunks=["Hello ", "from A1"])
    monkeypatch.setattr(
        "app.services.conversation_service.get_llm_provider",
        lambda _settings=None: provider,
    )
    stream_res = await client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        headers={"X-Razemind-Guest-Token": guest_token, **fwd},
        json={"content": "Explain ISO 5199", "client_message_id": client_msg_id},
    )
    assert stream_res.status_code == 200
    assert "event: done" in stream_res.text

    assert await redis_client.get(f"v23a1:ai:conv:guest_ip:{guest_ip}") == "1"
    assert await redis_client.ttl(f"v23a1:ai:conv:guest_ip:{guest_ip}") > 0
    assert await redis_client.get(f"ai:conv:guest_ip:{guest_ip}") == "999"
    # A1 lock was acquired and released cleanly, while V2.2 lock sentinel stayed untouched
    assert await redis_client.get(a1_lock_key) is None
    assert await redis_client.get(v22_lock_key) == "v22-sentinel"

    # Verify atomic NX conflict still works inside A1's own prefixed namespace
    conflict_msg_id = str(uuid.uuid4())
    await redis_client.set(f"v23a1:conv:idem:{conv_id}:{conflict_msg_id}", "1", ex=60)
    conflict_res = await client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        headers={"X-Razemind-Guest-Token": guest_token, **fwd},
        json={"content": "Second turn", "client_message_id": conflict_msg_id},
    )
    assert conflict_res.status_code == 200
    assert "REQUEST_IN_PROGRESS" in conflict_res.text

    # Authenticated user conversation create/stream rate limit keys also respect v23a1:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "a1-conv-user@example.com", "password": "StrongPassword123!", "full_name": "Conv User"},
    )
    assert reg.status_code == 201
    user_id = reg.json()["data"]["user"]["id"]
    user_hdrs = {"Authorization": f"Bearer {reg.json()['data']['access_token']}"}
    await redis_client.set(f"ai:conv:create:user:{user_id}", "999", ex=300)
    await redis_client.set(f"ai:conv:user:{user_id}", "999", ex=300)

    u_conv = await client.post("/api/v1/conversations", json={}, headers=user_hdrs)
    assert u_conv.status_code == 201
    u_stream = await client.post(
        f"/api/v1/conversations/{u_conv.json()['data']['id']}/messages/stream",
        headers=user_hdrs,
        json={"content": "Explain API 610"},
    )
    assert u_stream.status_code == 200
    assert await redis_client.get(f"v23a1:ai:conv:create:user:{user_id}") == "1"
    assert await redis_client.get(f"v23a1:ai:conv:user:{user_id}") == "1"
    assert await redis_client.get(f"ai:conv:create:user:{user_id}") == "999"
    assert await redis_client.get(f"ai:conv:user:{user_id}") == "999"


# --------------------------------------------------------------------------
# 4. Discovery external search cache — key prefixed, JSON value untouched
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redis_prefix_isolates_discovery_cache_without_prefixing_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_client = get_redis_client()
    settings = get_settings()

    def _candidate(name: str) -> DiscoveryCandidate:
        return DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=uuid.uuid4(),
            display_name=name,
            matched_fields=[DiscoveryMatchedField.NAME],
            company=None,
            product=None,
            offering=None,
            offering_count=0,
            source_type="external_web",
            source_provider="serper",
            source_url="https://supplier.example.com",
            retrieved_at="2026-12-07T00:00:00Z",
            relevance_score=10,
            score_breakdown={},
            trust_score=0,
            trust_level=0,
            explanation_data=None,
        )

    # Write under unprefixed V2.2 ("")
    monkeypatch.setattr(settings, "redis_key_prefix", "")
    v22_key = _build_external_cache_key("centrifugal pump", {"country": "IN"})
    assert v22_key.startswith("discovery:external:")
    await _cache_external_results(v22_key, [_candidate("V22 Pump Corp")])

    # Switch to A1 ("v23a1:")
    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    a1_key = _build_external_cache_key("centrifugal pump", {"country": "IN"})
    assert a1_key == f"v23a1:{v22_key}"

    # A1 must NOT read V2.2's cached entry
    assert await _get_cached_external_results(a1_key) is None

    # Write under A1 and verify payload JSON is NOT prefixed and TTL is preserved
    await _cache_external_results(a1_key, [_candidate("A1 Valve Corp")])
    raw_a1 = await redis_client.get(a1_key)
    assert raw_a1 is not None
    parsed_a1 = json.loads(raw_a1)
    assert parsed_a1[0]["display_name"] == "A1 Valve Corp"
    assert not raw_a1.startswith("v23a1:")
    assert await redis_client.ttl(a1_key) > 0

    # V2.2 cached entry remains intact and readable
    v22_cached = await _get_cached_external_results(v22_key)
    assert v22_cached is not None
    assert v22_cached[0].display_name == "V22 Pump Corp"


# --------------------------------------------------------------------------
# 5. Acquisition Lua token-bucket domain rate limiter — atomic isolation
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redis_prefix_isolates_lua_domain_rate_limiter_atomically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_client = get_redis_client()
    settings = get_settings()
    domain = "industrial-vendor.example.com"

    # Exhaust V2.2 unprefixed bucket (burst=1)
    monkeypatch.setattr(settings, "redis_key_prefix", "")
    v22_limiter = DomainRateLimiter(redis_client, default_rate=0.05, default_burst=1)
    first_v22 = await v22_limiter.acquire(domain)
    second_v22 = await v22_limiter.acquire(domain)
    assert first_v22.allowed is True
    assert second_v22.allowed is False
    assert await redis_client.ttl(f"ratelimit:domain:{domain}") > 0

    # Under A1 ("v23a1:"), bucket is completely independent
    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    a1_limiter = DomainRateLimiter(redis_client, default_rate=0.05, default_burst=1)
    assert await a1_limiter.peek(domain) == pytest.approx(1.0)
    first_a1 = await a1_limiter.acquire(domain)
    second_a1 = await a1_limiter.acquire(domain)
    assert first_a1.allowed is True
    assert second_a1.allowed is False

    a1_redis_key = f"v23a1:ratelimit:domain:{domain}"
    assert await redis_client.ttl(a1_redis_key) > 0
    # Hash fields inside the bucket are untouched (not prefixed)
    hash_fields = await redis_client.hkeys(a1_redis_key)
    assert set(hash_fields) == {"tokens", "last_refill"}

    # Resetting A1 domain bucket deletes ONLY A1's key, leaving V2.2's bucket intact
    await a1_limiter.reset_domain(domain)
    assert await redis_client.exists(a1_redis_key) == 0
    assert await redis_client.exists(f"ratelimit:domain:{domain}") == 1


# --------------------------------------------------------------------------
# 6. Outbox dedupe & ARQ queue namespacing
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redis_prefix_isolates_outbox_dedupe_and_arq_queue_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_client = get_redis_client()
    settings = get_settings()

    monkeypatch.setattr(settings, "redis_key_prefix", "")
    assert get_arq_queue_name() == "arq:queue:acquisition"

    # Seed V2.2 unprefixed outbox dedupe key
    idem_key = "job_created:11111111-2222-3333-4444-555555555555"
    await redis_client.set(f"outbox:enqueued:{idem_key}", "1", ex=86400)

    # Switch to A1 prefix
    monkeypatch.setattr(settings, "redis_key_prefix", "v23a1:")
    assert get_arq_queue_name() == "v23a1:arq:queue:acquisition"

    class _RealRedisBackedArqStub:
        def __init__(self, fail_enqueue: bool = False) -> None:
            self.fail_enqueue = fail_enqueue
            self.enqueue_job = AsyncMock(
                side_effect=RuntimeError("boom") if fail_enqueue else None
            )

        async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None):
            return await redis_client.set(key, value, nx=nx, ex=ex)

        async def delete(self, *keys: str):
            return await redis_client.delete(*keys)

    event = SimpleNamespace(
        id=uuid.uuid4(),
        idempotency_key=idem_key,
        payload={"job_id": "11111111-2222-3333-4444-555555555555"},
    )

    # Dispatch under A1 succeeds (not blocked by V2.2 dedupe key) and uses prefixed queue + job_id
    arq_ok = _RealRedisBackedArqStub(fail_enqueue=False)
    proc_ok = OutboxProcessor(arq_redis=arq_ok)  # type: ignore[arg-type]
    await proc_ok._dispatch_job_created(event)  # type: ignore[arg-type]

    assert await redis_client.get(f"v23a1:outbox:enqueued:{idem_key}") == "1"
    assert await redis_client.ttl(f"v23a1:outbox:enqueued:{idem_key}") > 0
    arq_ok.enqueue_job.assert_awaited_once_with(
        "execute_acquisition_job",
        uuid.UUID("11111111-2222-3333-4444-555555555555"),
        _queue_name="v23a1:arq:queue:acquisition",
        _job_id=f"v23a1:outbox-job:{idem_key}",
    )

    # On enqueue failure for a second event, cleanup deletes ONLY the prefixed key, never V2.2's
    await redis_client.delete(f"v23a1:outbox:enqueued:{idem_key}")
    arq_fail = _RealRedisBackedArqStub(fail_enqueue=True)
    proc_fail = OutboxProcessor(arq_redis=arq_fail)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="boom"):
        await proc_fail._dispatch_job_created(event)  # type: ignore[arg-type]

    assert await redis_client.get(f"v23a1:outbox:enqueued:{idem_key}") is None
    assert await redis_client.get(f"outbox:enqueued:{idem_key}") == "1"


# --------------------------------------------------------------------------
# 7. CORS exposes Content-Disposition while preserving existing CORS policy
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cors_exposes_content_disposition_on_cross_origin_downloads(client) -> None:
    allowed_origin = "http://localhost:3000"
    disallowed_origin = "https://untrusted.example.com"

    owner, company = await _create_verified_owner_company(client, "cors-doc-owner@example.com")
    pdf_bytes = _make_test_pdf_bytes()
    upload_res = await client.post(
        f"/api/v1/companies/{company['id']}/documents",
        data={"document_type": "iso"},
        files={"file": ("iso-9001-cert.pdf", pdf_bytes, "application/pdf")},
        headers=_auth_headers(owner),
    )
    assert upload_res.status_code == 201
    download_url = upload_res.json()["data"]["file_url"]

    # Preflight OPTIONS for allowed origin preserves credentials/methods/headers
    preflight_ok = await client.options(
        download_url,
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight_ok.status_code == 200
    assert preflight_ok.headers.get("access-control-allow-origin") == allowed_origin
    assert preflight_ok.headers.get("access-control-allow-credentials") == "true"

    # Cross-origin GET for company verification document exposes Content-Disposition
    dl_ok = await client.get(
        download_url,
        headers={**_auth_headers(owner), "Origin": allowed_origin},
    )
    assert dl_ok.status_code == 200
    assert dl_ok.content == pdf_bytes
    assert dl_ok.headers.get("access-control-allow-origin") == allowed_origin
    assert dl_ok.headers.get("access-control-allow-credentials") == "true"
    exposed = [
        h.strip().lower()
        for h in dl_ok.headers.get("access-control-expose-headers", "").split(",")
        if h.strip()
    ]
    assert "content-disposition" in exposed
    assert dl_ok.headers["content-disposition"].startswith('attachment; filename="')
    assert dl_ok.headers["content-disposition"].endswith('iso-9001-cert.pdf"')
    assert dl_ok.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in dl_ok.headers["cache-control"]

    # Cross-origin GET for admin source document also exposes Content-Disposition
    admin = await _register_admin(client, "cors-src-admin@example.com")
    src_up = await client.post(
        "/api/v1/documents",
        files={"file": ("valve-datasheet.pdf", pdf_bytes, "application/pdf")},
        headers=_auth_headers(admin),
    )
    assert src_up.status_code == 201
    storage_key = src_up.json()["data"]["storage_key"]

    src_dl = await client.get(
        f"/api/v1/documents/{storage_key}",
        headers={**_auth_headers(admin), "Origin": allowed_origin},
    )
    assert src_dl.status_code == 200
    src_exposed = [
        h.strip().lower()
        for h in src_dl.headers.get("access-control-expose-headers", "").split(",")
        if h.strip()
    ]
    assert "content-disposition" in src_exposed
    assert src_dl.headers.get("access-control-allow-origin") == allowed_origin

    # Disallowed origin MUST NOT receive ACAO or pass preflight
    preflight_bad = await client.options(
        download_url,
        headers={
            "Origin": disallowed_origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight_bad.status_code == 400
    assert preflight_bad.headers.get("access-control-allow-origin") is None

    dl_bad_origin = await client.get(
        download_url,
        headers={**_auth_headers(owner), "Origin": disallowed_origin},
    )
    assert dl_bad_origin.headers.get("access-control-allow-origin") is None
