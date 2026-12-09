"""Razemind Intelligence Orchestration V2 — Milestone 1 (M1) Automated Test Suite.

Covers:
- ACC-01: Context state v2 normalization, atomic transitions, unresolved company
  follow-ups, stale canonical ID clearing, D3 Tier 0 deterministic verification
  status responses (0 LLM calls), and unresolved-to-canonical promotion.
- ACC-02: Deterministic implicit company recognition, read-only internal catalog
  probe (zero writes, zero external search, zero company/product collision),
  D4 generic industrial concept / standard / acronym exclusions, and probe telemetry.
- ACC-03: Safe read-only ActorContext, deterministic Tier 0 personal-context and
  assistant-identity replies (0 LLM calls), guest vs authenticated boundaries,
  lazy explicit user_companies lookup, and cross-tenant isolation.
- Section 7: Typed user-safe SSE error messages with zero credential/traceback leaks.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.protocol import (
    AIProviderError,
    LLMMessage,
    LLMResponse,
    LLMStreamChunk,
    LLMUsage,
)
from app.core.security import create_access_token, hash_password
from app.db.session import AsyncSessionLocal
from app.main import app
from app.models.company import Company, CompanyStatus, VerificationStatus
from app.models.company_member import CompanyMember, CompanyMemberStatus, CompanyRole
from app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationMessageRole,
    ConversationMessageStatus,
)
from app.models.offering import Offering, OfferingRole, OfferingStatus
from app.models.product import Product, ProductStatus
from app.models.product_category import ProductCategory
from app.models.user import Role, User
from app.services import company_service, conversation_service, product_service
from app.services.intelligence_router import (
    ActorContext,
    _has_non_standard_model_or_named_entity,
    apply_context_state_update,
    classify_intent,
    classify_intent_deterministic,
    match_conversational_fast_path,
    normalize_context_state,
    probe_internal_catalog_entity,
)


class _SpyProvider:
    """Deterministic fake LLMProvider tracking every complete() and stream() call."""

    def __init__(
        self,
        *,
        stream_chunks: list[str] | None = None,
        complete_content: str = '{"intent": "discovery", "search_query": "hydraulic valves", "confidence": 0.9}',
        stream_error: AIProviderError | None = None,
        complete_error: AIProviderError | None = None,
    ) -> None:
        self.stream_chunks = stream_chunks or ["Grounded ", "M1 ", "response."]
        self.complete_content = complete_content
        self.stream_error = stream_error
        self.complete_error = complete_error
        self.complete_calls: list[list[LLMMessage]] = []
        self.stream_calls: list[list[LLMMessage]] = []

    @property
    def provider_name(self) -> str:
        return "nemotron"

    @property
    def model_name(self) -> str:
        return "nvidia/nemotron-3-nano-30b-a3b"

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        response_model=None,
    ) -> LLMResponse:
        self.complete_calls.append(messages)
        if self.complete_error is not None:
            raise self.complete_error
        return LLMResponse(
            content=self.complete_content,
            model=self.model_name,
            provider=self.provider_name,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
            latency_ms=5,
            finish_reason="stop",
        )

    async def stream(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        self.stream_calls.append(messages)
        if self.stream_error is not None:
            raise self.stream_error
        for chunk in self.stream_chunks:
            yield LLMStreamChunk(delta=chunk)
        yield LLMStreamChunk(
            delta="",
            finish_reason="stop",
            usage=LLMUsage(prompt_tokens=25, completion_tokens=15, total_tokens=40),
        )

    async def close(self) -> None:
        return None


def _parse_sse_frames(frames: list[str]) -> list[tuple[int, str, dict]]:
    parsed: list[tuple[int, str, dict]] = []
    for raw in frames:
        for block in raw.strip().split("\n\n"):
            if not block.strip():
                continue
            seq = 0
            event_name = "message"
            data_str = ""
            for line in block.splitlines():
                if line.startswith("id:"):
                    seq = int(line.split(":", 1)[1].strip())
                elif line.startswith("event:"):
                    event_name = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data_str = line.split(":", 1)[1].strip()
            parsed.append((seq, event_name, json.loads(data_str)))
    return parsed


async def _run_turn(
    conversation_id: uuid.UUID,
    content: str,
    *,
    provider: _SpyProvider,
    actor_context: ActorContext | None = None,
    client_message_id: uuid.UUID | None = None,
) -> tuple[list[tuple[int, str, dict]], Conversation, ConversationMessage]:
    async with AsyncSessionLocal() as db:
        conv = (
            await db.execute(select(Conversation).where(Conversation.id == conversation_id))
        ).scalar_one()
        frames: list[str] = []
        async for frame in conversation_service.stream_conversation_turn(
            db,
            conv,
            content=content,
            client_message_id=client_message_id,
            provider=provider,
            actor_context=actor_context,
        ):
            frames.append(frame)

    async with AsyncSessionLocal() as verify_db:
        conv_after = (
            await verify_db.execute(
                select(Conversation).where(Conversation.id == conversation_id)
            )
        ).scalar_one()
        latest_assistant = (
            await verify_db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conversation_id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    return _parse_sse_frames(frames), conv_after, latest_assistant


async def _seed_m1_catalog() -> dict[str, object]:
    async with AsyncSessionLocal() as db:
        cat_pumps = ProductCategory(name="Centrifugal Pumps", slug="m1-centrifugal-pumps")
        cat_valves = ProductCategory(name="Hydraulic Valves", slug="m1-hydraulic-valves")
        db.add_all([cat_pumps, cat_valves])
        await db.flush()

        alpha = Company(
            name="Alpha Process Pumps",
            legal_name="Alpha Process Pumps Inc.",
            slug="m1-alpha-process-pumps",
            industry="Industrial Pumps",
            country="USA",
            city="Houston",
            website="https://alphapumps.example.com",
            description="Verified industrial chemical process pump manufacturer.",
            gst_number="M1-PRIVATE-GST-999",
            pan="M1PAN1234Z",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
            export_capable=True,
        )
        bravo = Company(
            name="Bravo Hydraulics GmbH",
            legal_name="Bravo Hydraulics GmbH",
            slug="m1-bravo-hydraulics",
            industry="Hydraulic Systems",
            country="Germany",
            city="Stuttgart",
            description="Hydraulic valve manufacturer.",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.UNVERIFIED,
            export_capable=True,
        )
        db.add_all([alpha, bravo])
        await db.flush()

        cp100 = Product(
            name="CP100 Centrifugal Pump",
            slug="m1-cp100-centrifugal-pump",
            category_id=cat_pumps.id,
            industry="Industrial Pumps",
            status=ProductStatus.PUBLISHED,
        )
        hv50 = Product(
            name="HV50 Hydraulic Valve",
            slug="m1-hv50-hydraulic-valve",
            category_id=cat_valves.id,
            industry="Hydraulic Systems",
            status=ProductStatus.PUBLISHED,
        )
        flowmax = Product(
            name="FlowMax Pro",
            slug="m1-flowmax-pro",
            category_id=cat_pumps.id,
            industry="Industrial Pumps",
            status=ProductStatus.PUBLISHED,
        )
        db.add_all([cp100, hv50, flowmax])
        await db.flush()

        db.add_all(
            [
                Offering(
                    company_id=alpha.id,
                    product_id=cp100.id,
                    role=OfferingRole.MANUFACTURER,
                    country="USA",
                    status=OfferingStatus.ACTIVE,
                ),
                Offering(
                    company_id=bravo.id,
                    product_id=hv50.id,
                    role=OfferingRole.MANUFACTURER,
                    country="Germany",
                    status=OfferingStatus.ACTIVE,
                ),
            ]
        )
        await db.commit()
        return {
            "alpha": alpha,
            "bravo": bravo,
            "cp100": cp100,
            "hv50": hv50,
            "flowmax": flowmax,
        }


async def _create_guest_conversation() -> Conversation:
    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(db, title="New conversation")
        return conv


# =============================================================================
# 1. ACC-01: Context State v2 Normalization, Atomic Updates & Follow-Ups
# =============================================================================


@pytest.mark.skip_parent_conftest
def test_acc01_legacy_v1_context_normalization_and_bounded_unresolved_dedup():
    # Legacy v1 unresolved company row (no schema_version, no active_entity)
    legacy_v1 = {
        "last_intent": "company_intelligence",
        "last_query": "Siemens",
    }
    legacy_copy = dict(legacy_v1)
    norm = normalize_context_state(legacy_v1)
    # Must NOT mutate caller dict
    assert legacy_v1 == legacy_copy
    assert norm["schema_version"] == 2
    assert norm["active_entity"] is not None
    assert norm["active_entity"]["entity_type"] == "company"
    assert norm["active_entity"]["name"] == "Siemens"
    assert norm["active_entity"]["canonical_id"] is None
    assert norm["active_entity"]["resolution_status"] == "unresolved"
    assert len(norm["unresolved_entities"]) == 1
    assert norm["unresolved_entities"][0]["name"] == "Siemens"

    # Follow-up classification directly on legacy v1 context resolves Siemens deterministically
    plan = classify_intent_deterministic("What is their verification status?", context_state=legacy_v1)
    assert plan.intent == "company_intelligence"
    assert plan.use_prior_context is True
    assert plan.is_verification_followup is True
    assert plan.entity_names == ("Siemens",)
    assert plan.search_query == "Siemens"

    # Bounded (max 5) & case-insensitive deduplication of unresolved_entities
    ctx: dict = {}
    for name in ("Siemens", "Bosch Rexroth", "siemens", "Kirloskar", "Sulzer", "KSB", "Flowserve"):
        ctx = apply_context_state_update(
            ctx,
            {
                "last_intent": "company_intelligence",
                "last_query": name,
                "referenced_company_ids": [],
                "referenced_product_ids": [],
                "active_entity": {
                    "entity_type": "company",
                    "name": name,
                    "canonical_id": None,
                    "canonical_slug": None,
                    "resolution_status": "unresolved",
                },
            },
            turn_message_id=str(uuid.uuid4()),
        )
    names = [u["name"] for u in ctx["unresolved_entities"]]
    assert len(names) == 5
    assert len({n.lower() for n in names}) == 5
    assert names[0] == "Flowserve"
    assert ctx["active_entity"]["name"] == "Flowserve"


@pytest.mark.asyncio
async def test_acc01_scenario1_siemens_unresolved_to_verification_followup_tier0():
    """Scenario 1: Siemens unresolved -> 'What is their verification status?' -> Tier 0 (0 LLM calls)."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()
    provider = _SpyProvider()

    # Turn 1: Unresolved company location lookup
    ev1, conv1, msg1 = await _run_turn(conv.id, "Where is Siemens located?", provider=provider)
    assert msg1.intent_type == "company_intelligence"
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 1  # Initial broader question uses grounded synthesis

    block1 = next(d for _, name, d in ev1 if name == "block" and d["type"] == "company_dossier")
    assert block1["payload"]["found"] is False
    assert block1["payload"]["resolution_status"] == "unresolved"
    assert block1["payload"]["queried_name"] == "Siemens"

    ctx1 = conv1.context_state
    assert ctx1["schema_version"] == 2
    assert ctx1["referenced_company_ids"] == []
    assert ctx1["referenced_product_ids"] == []
    assert ctx1["active_entity"]["name"] == "Siemens"
    assert ctx1["active_entity"]["canonical_id"] is None
    assert ctx1["active_entity"]["resolution_status"] == "unresolved"
    assert any(u["name"] == "Siemens" for u in ctx1["unresolved_entities"])

    # Turn 2: Pure verification-status follow-up -> deterministic Tier 0 (0 LLM calls!)
    provider_t2 = _SpyProvider()
    ev2, conv2, msg2 = await _run_turn(
        conv.id, "What is their verification status?", provider=provider_t2
    )
    assert len(provider_t2.complete_calls) == 0
    assert len(provider_t2.stream_calls) == 0
    assert msg2.status == ConversationMessageStatus.COMPLETED
    assert msg2.intent_type == "company_intelligence"

    block2 = next(d for _, name, d in ev2 if name == "block" and d["type"] == "company_dossier")
    assert block2["payload"]["found"] is False
    assert block2["payload"]["resolution_status"] == "unresolved"
    assert block2["payload"]["queried_name"] == "Siemens"

    # D3 honesty invariant: explicitly states no canonical record / no verification status,
    # and NEVER calls an unresolved company "unverified" or "verified" as a status label.
    lower_reply = msg2.content.lower()
    assert "siemens" in lower_reply
    assert "no canonical company record" in lower_reply
    assert "does not have a razemind verification status" in lower_reply
    assert "unverified" not in lower_reply
    assert msg2.tool_trace["model_selection"]["mode"] == "deterministic_grounded"
    assert msg2.tool_trace["provider"] is None
    assert msg2.tool_trace["model"] is None


@pytest.mark.asyncio
async def test_acc01_scenario2_siemens_unresolved_to_verified_products_followup():
    """Scenario 2: Siemens unresolved -> 'Do they have verified products?' -> grounded synthesis."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()
    p1 = _SpyProvider()
    await _run_turn(conv.id, "Where is Siemens located?", provider=p1)

    p2 = _SpyProvider(stream_chunks=["Siemens has no canonical record or products in Razemind yet."])
    ev2, conv2, msg2 = await _run_turn(
        conv.id, "Do they have verified products?", provider=p2
    )
    assert msg2.intent_type == "company_intelligence"
    assert len(p2.complete_calls) == 0
    assert len(p2.stream_calls) == 1  # Broader follow-up uses grounded synthesis path
    block2 = next(d for _, name, d in ev2 if name == "block" and d["type"] == "company_dossier")
    assert block2["payload"]["found"] is False
    assert block2["payload"]["resolution_status"] == "unresolved"
    assert block2["payload"]["queried_name"] == "Siemens"
    # Grounded system prompt enforces empty-catalog anti-fabrication constraint
    sys_prompt = p2.stream_calls[0][0].content
    assert "EMPTY CATALOG CONSTRAINT" in sys_prompt
    assert conv2.context_state["active_entity"]["name"] == "Siemens"


@pytest.mark.asyncio
async def test_acc01_scenario3_canonical_company_then_unresolved_company_no_stale_hijack():
    """Scenario 3: Alpha (canonical) -> Siemens (unresolved) -> verification follow-up resolves Siemens."""
    seeded = await _seed_m1_catalog()
    alpha: Company = seeded["alpha"]  # type: ignore[assignment]
    conv = await _create_guest_conversation()

    # Turn 1: Canonical company Alpha Process Pumps
    p1 = _SpyProvider()
    ev1, conv1, _ = await _run_turn(conv.id, "Research Alpha Process Pumps", provider=p1)
    b1 = next(d for _, name, d in ev1 if name == "block" and d["type"] == "company_dossier")
    assert b1["payload"]["found"] is True
    assert b1["payload"]["resolution_status"] == "canonical_verified"
    assert str(alpha.id) in conv1.context_state["referenced_company_ids"]
    assert conv1.context_state["active_entity"]["canonical_id"] == str(alpha.id)

    # Turn 2: Unresolved company Siemens MUST clear stale canonical referenced_company_ids
    p2 = _SpyProvider()
    _, conv2, _ = await _run_turn(conv.id, "Where is Siemens located?", provider=p2)
    assert conv2.context_state["referenced_company_ids"] == []
    assert conv2.context_state["referenced_product_ids"] == []
    assert conv2.context_state["active_entity"]["name"] == "Siemens"
    assert conv2.context_state["active_entity"]["canonical_id"] is None
    assert conv2.context_state["active_entity"]["resolution_status"] == "unresolved"

    # Turn 3: Pronoun follow-up MUST resolve Siemens (NOT Alpha Process Pumps!) with 0 LLM calls
    p3 = _SpyProvider()
    ev3, _, msg3 = await _run_turn(
        conv.id, "What is their verification status?", provider=p3
    )
    assert len(p3.complete_calls) == 0
    assert len(p3.stream_calls) == 0
    b3 = next(d for _, name, d in ev3 if name == "block" and d["type"] == "company_dossier")
    assert b3["payload"]["found"] is False
    assert b3["payload"]["resolution_status"] == "unresolved"
    assert b3["payload"]["queried_name"] == "Siemens"
    assert "alpha process pumps" not in msg3.content.lower()
    assert "siemens" in msg3.content.lower()


@pytest.mark.asyncio
async def test_acc01_scenario4_two_unresolved_companies_followup_tracks_latest():
    """Scenario 4: Siemens unresolved -> Bosch Rexroth unresolved -> follow-up resolves Bosch Rexroth."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()

    await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())
    _, conv2, _ = await _run_turn(
        conv.id, "Where is Bosch Rexroth located?", provider=_SpyProvider()
    )
    assert conv2.context_state["active_entity"]["name"] == "Bosch Rexroth"
    unresolved_names = [u["name"] for u in conv2.context_state["unresolved_entities"]]
    assert unresolved_names[:2] == ["Bosch Rexroth", "Siemens"]

    p3 = _SpyProvider()
    ev3, _, msg3 = await _run_turn(
        conv.id, "What is their verification status?", provider=p3
    )
    assert len(p3.complete_calls) == 0
    assert len(p3.stream_calls) == 0
    b3 = next(d for _, name, d in ev3 if name == "block" and d["type"] == "company_dossier")
    assert b3["payload"]["queried_name"] == "Bosch Rexroth"
    assert b3["payload"]["resolution_status"] == "unresolved"
    assert "bosch rexroth" in msg3.content.lower()
    assert "siemens" not in msg3.content.lower()


@pytest.mark.asyncio
async def test_acc01_scenario5_product_lookup_then_company_lookup_then_followup():
    """Scenario 5: Product HV50 -> Company Siemens -> follow-up resolves Siemens, not HV50/Bravo."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()

    # Turn 1: Product intelligence (populates referenced_product_ids + supplier Bravo in referenced_company_ids)
    ev1, conv1, msg1 = await _run_turn(
        conv.id, "What is the datasheet for HV50?", provider=_SpyProvider()
    )
    assert msg1.intent_type == "product_intelligence"
    assert conv1.context_state["active_entity"]["entity_type"] == "product"
    assert conv1.context_state["referenced_product_ids"]
    assert conv1.context_state["referenced_company_ids"]  # Bravo Hydraulics

    # Turn 2: Company lookup for Siemens clears product & supplier refs
    _, conv2, msg2 = await _run_turn(
        conv.id, "Where is Siemens located?", provider=_SpyProvider()
    )
    assert msg2.intent_type == "company_intelligence"
    assert conv2.context_state["referenced_company_ids"] == []
    assert conv2.context_state["referenced_product_ids"] == []
    assert conv2.context_state["active_entity"]["entity_type"] == "company"
    assert conv2.context_state["active_entity"]["name"] == "Siemens"

    # Turn 3: Follow-up resolves Siemens (0 LLM calls), NOT Bravo Hydraulics or HV50
    p3 = _SpyProvider()
    ev3, _, msg3 = await _run_turn(
        conv.id, "What is their verification status?", provider=p3
    )
    assert len(p3.complete_calls) == 0
    assert len(p3.stream_calls) == 0
    b3 = next(d for _, name, d in ev3 if name == "block" and d["type"] == "company_dossier")
    assert b3["payload"]["queried_name"] == "Siemens"
    assert b3["payload"]["found"] is False
    assert "bravo" not in msg3.content.lower()


@pytest.mark.asyncio
async def test_acc01_scenario6_unresolved_company_becomes_canonical_between_turns():
    """Scenario 6b: Unresolved Siemens becomes canonical between turns -> follow-up re-queries & promotes."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()

    _, conv1, _ = await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())
    assert conv1.context_state["active_entity"]["resolution_status"] == "unresolved"
    assert any(u["name"] == "Siemens" for u in conv1.context_state["unresolved_entities"])

    # Siemens is added as a canonical VERIFIED company before Turn 2
    async with AsyncSessionLocal() as db:
        siemens = Company(
            name="Siemens",
            legal_name="Siemens AG",
            slug="m1-siemens-ag",
            industry="Industrial Automation",
            country="Germany",
            city="Munich",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
            export_capable=True,
        )
        db.add(siemens)
        await db.commit()
        siemens_id = str(siemens.id)

    p2 = _SpyProvider(stream_chunks=["Siemens is verified in Razemind's canonical catalog."])
    ev2, conv2, msg2 = await _run_turn(
        conv.id, "What is their verification status?", provider=p2
    )
    assert msg2.intent_type == "company_intelligence"
    assert len(p2.complete_calls) == 0
    b2 = next(d for _, name, d in ev2 if name == "block" and d["type"] == "company_dossier")
    assert b2["payload"]["found"] is True
    assert b2["payload"]["resolution_status"] == "canonical_verified"
    assert b2["payload"]["company"]["id"] == siemens_id
    # Promoted entity is updated in active_entity and removed from unresolved_entities
    assert conv2.context_state["active_entity"]["canonical_id"] == siemens_id
    assert conv2.context_state["active_entity"]["resolution_status"] == "canonical_verified"
    assert all(u["name"].lower() != "siemens" for u in conv2.context_state["unresolved_entities"])


# =============================================================================
# 2. ACC-02: Deterministic Company Recognition & Read-Only Catalog Probe
# =============================================================================


@pytest.mark.skip_parent_conftest
@pytest.mark.asyncio
async def test_acc02_deterministic_org_vs_engineering_concepts_and_standards():
    provider = _SpyProvider()

    # Positive organization queries -> deterministic company_intelligence (0 Stage-1 LLM calls)
    for query, expected_entity in (
        ("What is Alpha Process Pumps?", "Alpha Process Pumps"),
        ("Who is Kirloskar Brothers Ltd?", "Kirloskar Brothers Ltd"),
        ("What is Siemens?", "Siemens"),
        ("Where is Siemens located?", "Siemens"),
    ):
        plan = await classify_intent(query, provider=provider)
        assert plan.intent == "company_intelligence", f"Expected company_intelligence for {query!r}"
        assert expected_entity in plan.entity_names
        assert plan.confidence >= 0.85

    # Negative general engineering concepts & standards -> deterministic general_qa (0 Stage-1 LLM calls)
    for concept_query in (
        "What is a steam generator?",
        "What is a Centrifugal Pump?",
        "What is ISO 5199?",
        "What is NPSH?",
        "What is ASTM A216?",
        "What is ASME B16.5?",
        "What is Torque?",
        "What is the difference between ISO 5199 and API 610?",
    ):
        assert _has_non_standard_model_or_named_entity(concept_query) is False, (
            f"Should not flag named entity/model in {concept_query!r}"
        )
        plan = await classify_intent(concept_query, provider=provider)
        assert plan.intent == "general_qa", f"Expected general_qa for {concept_query!r}"
        assert plan.confidence >= 0.85
        assert plan.fast_path_kind is None

    # Zero Stage-1 LLM classification calls across the entire acceptance set
    assert len(provider.complete_calls) == 0


@pytest.mark.asyncio
async def test_acc02_readonly_catalog_probe_company_product_disambiguation_and_telemetry():
    """Verify read-only catalog probe resolves companies & products cleanly with zero writes & zero collisions."""
    await _seed_m1_catalog()
    provider = _SpyProvider()

    async with AsyncSessionLocal() as db:
        comp_before = (await db.execute(select(func.count(Company.id)))).scalar_one()
        prod_before = (await db.execute(select(func.count(Product.id)))).scalar_one()

        # 1. Canonical Company hit via catalog probe
        alpha_plan = await classify_intent(
            "What is Alpha Process Pumps?", provider=provider, db=db
        )
        assert alpha_plan.intent == "company_intelligence"
        assert alpha_plan.classifier_source == "catalog_probe"
        assert alpha_plan.entity_names == ("Alpha Process Pumps",)
        assert alpha_plan.catalog_probe_ms >= 0

        # 2. Canonical Product with model code -> product_intelligence (NO company collision!)
        cp_plan = await classify_intent(
            "What is CP100 Centrifugal Pump?", provider=provider, db=db
        )
        assert cp_plan.intent == "product_intelligence"
        assert cp_plan.classifier_source == "catalog_probe"
        assert cp_plan.entity_names == ("CP100 Centrifugal Pump",)

        # 3. Canonical Product WITHOUT model digits ("FlowMax Pro") -> product_intelligence (NO company collision!)
        fm_plan = await classify_intent("What is FlowMax Pro?", provider=provider, db=db)
        assert fm_plan.intent == "product_intelligence"
        assert fm_plan.classifier_source == "catalog_probe"
        assert fm_plan.entity_names == ("FlowMax Pro",)

        # 4. Non-existent company with overlapping generic word ("Unknown Process Pumps") -> no false Alpha match
        probe_miss, miss_ms = await probe_internal_catalog_entity(db, "Unknown Process Pumps")
        assert probe_miss is None
        assert miss_ms >= 0
        unknown_plan = await classify_intent(
            "What is Unknown Process Pumps?", provider=provider, db=db
        )
        assert unknown_plan.intent == "company_intelligence"
        assert unknown_plan.classifier_source == "deterministic"
        assert unknown_plan.entity_names == ("Unknown Process Pumps",)

        # 5. Engineering concept -> skips catalog probe entirely (catalog_probe_ms == 0)
        concept_plan = await classify_intent(
            "What is a Centrifugal Pump?", provider=provider, db=db
        )
        assert concept_plan.intent == "general_qa"
        assert concept_plan.catalog_probe_ms == 0

        # Verify ZERO LLM calls and ZERO DB writes during catalog probing
        assert len(provider.complete_calls) == 0
        comp_after = (await db.execute(select(func.count(Company.id)))).scalar_one()
        prod_after = (await db.execute(select(func.count(Product.id)))).scalar_one()
        assert comp_after == comp_before
        assert prod_after == prod_before

    # Full end-to-end SSE turn records catalog_probe_ms inside stage_timings_ms
    conv = await _create_guest_conversation()
    p_e2e = _SpyProvider()
    ev, _, msg = await _run_turn(conv.id, "What is Alpha Process Pumps?", provider=p_e2e)
    assert len(p_e2e.complete_calls) == 0
    assert msg.intent_type == "company_intelligence"
    assert msg.tool_trace["classifier_source"] == "catalog_probe"
    assert "catalog_probe_ms" in msg.tool_trace["stage_timings_ms"]
    assert msg.tool_trace["stage_timings_ms"]["catalog_probe_ms"] >= 0
    b = next(d for _, name, d in ev if name == "block" and d["type"] == "company_dossier")
    assert b["payload"]["found"] is True
    assert b["payload"]["company"]["name"] == "Alpha Process Pumps"


# =============================================================================
# 3. ACC-03: Personal Context, Assistant Identity, Guest vs Auth & Tenant Isolation
# =============================================================================


@pytest.mark.skip_parent_conftest
def test_acc03_fast_path_matcher_personal_identity_vs_company_queries():
    for prompt in ("Do u know me", "Do u know me?", "Who am I", "Who am I?", "What do you know about me?"):
        assert match_conversational_fast_path(prompt) == "personal_context"

    for prompt in ("Who are you?", "Who are you", "What is Razemind?"):
        assert match_conversational_fast_path(prompt) == "assistant_identity"

    for prompt in ("What companies do I manage?", "Show my companies"):
        assert match_conversational_fast_path(prompt) == "user_companies"

    # Company & general queries MUST NEVER collide with personal/identity fast path
    for non_match in (
        "Do you know Siemens?",
        "What do you know about Alpha Process Pumps?",
        "Who is Kirloskar Brothers Ltd?",
        "What is Siemens?",
        "What is a steam generator?",
        "Hi?",
        "Ok?",
    ):
        assert match_conversational_fast_path(non_match) is None


@pytest.mark.asyncio
async def test_acc03_guest_personal_context_and_assistant_identity_zero_llm_calls():
    conv = await _create_guest_conversation()
    provider = _SpyProvider()

    for query in ("Do u know me", "Who am I", "What do you know about me?"):
        ev, _, msg = await _run_turn(conv.id, query, provider=provider)
        assert msg.status == ConversationMessageStatus.COMPLETED
        assert msg.tool_trace["fast_path"] is True
        assert msg.tool_trace["fast_path_kind"] == "personal_context"
        assert msg.tool_trace["provider"] is None
        assert msg.tool_trace["model"] is None
        assert "guest session" in msg.content.lower()
        assert "don't know who you are" in msg.content.lower()
        assert any(name == "done" for _, name, _ in ev)

    # Assistant identity must stay clearly distinct from user identity
    _, _, id_msg = await _run_turn(conv.id, "Who are you?", provider=provider)
    assert id_msg.tool_trace["fast_path_kind"] == "assistant_identity"
    assert "razemind" in id_msg.content.lower()
    assert "guest session" not in id_msg.content.lower()

    # Guest asking for user companies gets honest guest boundary reply
    _, _, comp_msg = await _run_turn(conv.id, "What companies do I manage?", provider=provider)
    assert comp_msg.tool_trace["fast_path_kind"] == "user_companies"
    assert "guest session" in comp_msg.content.lower()

    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0


@pytest.mark.asyncio
async def test_acc03_authenticated_personal_context_no_default_db_query_and_tenant_isolation():
    seeded = await _seed_m1_catalog()
    alpha: Company = seeded["alpha"]  # type: ignore[assignment]
    bravo: Company = seeded["bravo"]  # type: ignore[assignment]

    async with AsyncSessionLocal() as db:
        user_a = User(
            email=f"m1_alice_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Alice Industrial",
            role=Role.ANALYST,
            is_active=True,
            is_email_verified=True,
        )
        user_b = User(
            email=f"m1_bob_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Bob TenantB",
            role=Role.VIEWER,
            is_active=True,
            is_email_verified=True,
        )
        db.add_all([user_a, user_b])
        await db.flush()

        # Link Alice ONLY to Alpha; link Bob ONLY to Bravo
        db.add_all(
            [
                CompanyMember(
                    company_id=alpha.id,
                    user_id=user_a.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
                CompanyMember(
                    company_id=bravo.id,
                    user_id=user_b.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
            ]
        )
        await db.commit()
        user_a_id, user_b_id = user_a.id, user_b.id

    async with AsyncSessionLocal() as db:
        conv_a, _ = await conversation_service.create_conversation(
            db, user_id=user_a_id, title="New conversation"
        )
        guest_conv, _ = await conversation_service.create_conversation(
            db, user_id=None, title="New conversation"
        )

    actor_a = ActorContext(
        actor_type="authenticated",
        user_id=user_a_id,
        display_name="Alice Industrial",
        role="analyst",
        is_email_verified=True,
    )
    actor_b = ActorContext(
        actor_type="authenticated",
        user_id=user_b_id,
        display_name="Bob TenantB",
        role="viewer",
        is_email_verified=True,
    )

    provider = _SpyProvider()

    # 1. Default personal_context MUST NOT query company_members / list_my_companies
    with patch.object(
        company_service, "list_my_companies", new=AsyncMock(wraps=company_service.list_my_companies)
    ) as spy_list:
        _, _, msg_a = await _run_turn(
            conv_a.id, "Do u know me", provider=provider, actor_context=actor_a
        )
        spy_list.assert_not_awaited()
    assert "Alice Industrial" in msg_a.content
    assert "analyst" in msg_a.content.lower()
    assert "m1_alice_" not in msg_a.content.lower()  # Never leaks email
    assert "Bob TenantB" not in msg_a.content
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0

    # 2. Explicit "What companies do I manage?" fetches ONLY Alice's companies (Alpha), NEVER Bravo or GST/PAN
    _, _, msg_companies = await _run_turn(
        conv_a.id, "What companies do I manage?", provider=provider, actor_context=actor_a
    )
    assert "Alpha Process Pumps" in msg_companies.content
    assert "Bravo Hydraulics" not in msg_companies.content
    assert "M1-PRIVATE-GST-999" not in msg_companies.content
    assert "M1PAN1234Z" not in msg_companies.content
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0

    # 3. Cross-tenant safeguard: passing User B's ActorContext into User A's conversation MUST NOT leak Bob
    _, _, msg_cross = await _run_turn(
        conv_a.id, "Who am I?", provider=provider, actor_context=actor_b
    )
    assert "Bob TenantB" not in msg_cross.content
    assert "Alice Industrial" not in msg_cross.content
    assert "guest session" in msg_cross.content.lower()

    # 4. Guest conversation safeguard: authenticated ActorContext on guest thread MUST degrade to guest
    _, _, msg_guest_leak = await _run_turn(
        guest_conv.id, "Who am I?", provider=provider, actor_context=actor_a
    )
    assert "Alice Industrial" not in msg_guest_leak.content
    assert "guest session" in msg_guest_leak.content.lower()

    # 5. End-to-end HTTP SSE verification through conversations router with real Bearer JWT
    token_a = create_access_token(str(user_a_id))
    transport = ASGITransport(app=app)
    with patch("app.services.conversation_service.get_llm_provider", return_value=provider):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/v1/conversations/{conv_a.id}/messages/stream",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"content": "What do you know about me?"},
            )
    assert resp.status_code == 200
    http_events = _parse_sse_frames([resp.text])
    token_ev = next(d for _, name, d in http_events if name == "token")
    assert "Alice Industrial" in token_ev["delta"]
    assert "analyst" in token_ev["delta"].lower()
    assert any(name == "done" for _, name, _ in http_events)
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0


# =============================================================================
# 4. Section 7: Typed User-Safe SSE Error Messages
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error_code", "retryable", "expected_snippet"),
    [
        ("AI_RATE_LIMITED", True, "rate-limiting"),
        ("AI_CONNECT_TIMEOUT", True, "connect"),
        ("AI_READ_TIMEOUT", True, "timed out while streaming"),
        ("AI_WRITE_TIMEOUT", True, "sending the request"),
        ("AI_POOL_TIMEOUT", True, "connection pool"),
        ("AI_TOTAL_DEADLINE_EXCEEDED", False, "maximum request time limit"),
        ("AI_PROVIDER_UNAVAILABLE", True, "temporarily unavailable"),
    ],
)
async def test_section7_typed_user_safe_sse_error_messages_no_secret_leakage(
    error_code: str,
    retryable: bool,
    expected_snippet: str,
):
    conv = await _create_guest_conversation()
    secret_raw_msg = "nvapi-SUPER-SECRET-TOKEN Traceback File /srv/internal/nemotron.py line 42"
    provider = _SpyProvider(
        stream_error=AIProviderError(
            secret_raw_msg,
            code=error_code,
            retryable=retryable,
            failure_category=error_code.lower(),
        )
    )
    events, _, msg = await _run_turn(conv.id, "What is a steam generator?", provider=provider)
    err_ev = next(d for _, name, d in events if name == "error")
    assert err_ev["code"] == error_code
    assert expected_snippet in err_ev["message"].lower()
    assert err_ev["message"] != (
        "Razemind could not complete the AI response right now. Please retry in a moment."
    )
    # Never leaks raw exception string, secrets, or stack paths
    assert "nvapi-" not in err_ev["message"]
    assert "Traceback" not in err_ev["message"]
    assert "/srv/internal" not in err_ev["message"]
    assert msg.status == ConversationMessageStatus.FAILED
    assert msg.tool_trace["error_code"] == error_code
    # SSE event framing & monotonic seq preserved
    seqs = [seq for seq, _, _ in events]
    assert seqs == list(range(1, len(seqs) + 1))


@pytest.mark.asyncio
async def test_acc01_legacy_v1_db_row_followup_and_idempotency_replay_zero_llm_calls():
    """Existing pre-M1 v1 JSONB row in DB works seamlessly without migration; idempotency replays cleanly."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(select(Conversation).where(Conversation.id == conv.id))
        ).scalar_one()
        # Simulate pre-M1 legacy v1 JSONB row (no schema_version, no active_entity)
        row.context_state = {
            "last_intent": "company_intelligence",
            "last_query": "Siemens",
        }
        await db.commit()

    idem_id = uuid.uuid4()
    p1 = _SpyProvider()
    ev1, conv1, msg1 = await _run_turn(
        conv.id,
        "What is their verification status?",
        provider=p1,
        client_message_id=idem_id,
    )
    assert len(p1.complete_calls) == 0
    assert len(p1.stream_calls) == 0
    assert msg1.status == ConversationMessageStatus.COMPLETED
    assert msg1.intent_type == "company_intelligence"
    assert conv1.context_state["schema_version"] == 2
    assert conv1.context_state["active_entity"]["name"] == "Siemens"
    assert conv1.context_state["active_entity"]["resolution_status"] == "unresolved"
    b1 = next(d for _, name, d in ev1 if name == "block" and d["type"] == "company_dossier")
    assert b1["payload"]["found"] is False
    assert b1["payload"]["resolution_status"] == "unresolved"
    assert b1["payload"]["queried_name"] == "Siemens"

    # Idempotency replay with same client_message_id replays persisted blocks & content without re-running tools/LLM
    p2 = _SpyProvider()
    ev_replay, _, _ = await _run_turn(
        conv.id,
        "What is their verification status?",
        provider=p2,
        client_message_id=idem_id,
    )
    assert len(p2.complete_calls) == 0
    assert len(p2.stream_calls) == 0
    done_replay = next(d for _, name, d in ev_replay if name == "done")
    assert done_replay["replayed"] is True
    assert any(name == "block" and d["type"] == "company_dossier" for _, name, d in ev_replay)


# =============================================================================
# 5. Narrow Independent Review Remediation Adversarial Tests (8 Approved Fixes)
# =============================================================================


@pytest.mark.asyncio
async def test_remediation_high01_engineering_concepts_remain_general_qa_and_bare_names_stay_ambiguous():
    """HIGH-01: Engineering concepts/methodologies stay general_qa (no empty dossiers); bare names stay Stage-1 eligible."""
    provider = _SpyProvider(
        complete_content='{"intent": "company_intelligence", "search_query": "Meridian", "entity_names": ["Meridian"], "confidence": 0.85}'
    )

    # All 9 required engineering concepts + scientific principles stay deterministic general_qa (0 Stage-1 calls)
    for concept_q in (
        "What is Six Sigma?",
        "What is Lean Manufacturing?",
        "What is Digital Twin?",
        "What is Kaizen?",
        "What is Galvanizing?",
        "What is Electroplating?",
        "What is Brazing?",
        "What is Steam Hammer?",
        "What is Fourier Transform?",
        "What is Bernoulli's Principle?",
        "What is Ohm's Law?",
        "What is Pascal's Law?",
        "What is Stainless Steel 316L?",
    ):
        plan = await classify_intent(concept_q, provider=provider)
        assert plan.intent == "general_qa", f"Misclassified engineering concept {concept_q!r} -> {plan.intent}"
        assert plan.confidence >= 0.85
    assert len(provider.complete_calls) == 0

    # End-to-end SSE turn for an engineering concept emits NO company_dossier block
    conv = await _create_guest_conversation()
    p_sse = _SpyProvider(stream_chunks=["Galvanizing applies a protective zinc coating to steel."])
    ev, conv_after, msg = await _run_turn(conv.id, "What is Galvanizing?", provider=p_sse)
    assert msg.intent_type == "general_qa"
    assert not any(name == "block" and d["type"] == "company_dossier" for _, name, d in ev)
    assert len(p_sse.complete_calls) == 0
    assert conv_after.context_state.get("unresolved_entities", []) == []

    # Ambiguous bare Title-Case names are NOT forced into deterministic general_qa (0.92) OR empty company_dossier (0.88)
    for bare_q in ("What is Meridian?", "What is Vortex?"):
        det = classify_intent_deterministic(bare_q)
        assert det.intent == "general_qa"
        assert det.confidence < 0.85

    p_ambig = _SpyProvider(
        complete_content='{"intent": "company_intelligence", "search_query": "Meridian", "entity_names": ["Meridian"], "confidence": 0.86}'
    )
    ambig_plan = await classify_intent("What is Meridian?", provider=p_ambig)
    assert len(p_ambig.complete_calls) == 1
    assert ambig_plan.classifier_source == "llm_validated"


@pytest.mark.asyncio
async def test_remediation_high02_product_context_takes_precedence_over_supplier_refs():
    """HIGH-02: Product active_entity takes precedence over supplier referenced_company_ids on follow-ups."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()

    # Turn 1: Inspect HV50 product (populates active_entity=product AND referenced_company_ids=[bravo_id])
    ev1, conv1, msg1 = await _run_turn(
        conv.id, "What is the datasheet for HV50?", provider=_SpyProvider()
    )
    assert msg1.intent_type == "product_intelligence"
    assert conv1.context_state["active_entity"]["entity_type"] == "product"
    assert conv1.context_state["referenced_company_ids"]  # Bravo Hydraulics supplier present

    # Turn 2+: Product follow-ups on verification, suppliers, location, provenance stay bound to HV50 product
    for followup in (
        "What is its verification status?",
        "Is it verified?",
        "Who supplies it?",
        "Where is it located?",
        "What is its provenance?",
    ):
        p_fu = _SpyProvider(stream_chunks=["HV50 Hydraulic Valve product details."])
        ev_fu, conv_fu, msg_fu = await _run_turn(conv.id, followup, provider=p_fu)
        assert msg_fu.intent_type == "product_intelligence", f"Follow-up {followup!r} hijacked to {msg_fu.intent_type}"
        assert len(p_fu.complete_calls) == 0
        # Must emit product_dossier (NOT company_dossier for Bravo Hydraulics)
        prod_blk = next(
            (d for _, name, d in ev_fu if name == "block" and d["type"] == "product_dossier"),
            None,
        )
        assert prod_blk is not None
        assert not any(name == "block" and d["type"] == "company_dossier" for _, name, d in ev_fu)
        assert prod_blk["payload"]["product"]["name"] == "HV50 Hydraulic Valve"
        # Preserves distinction between product provenance and supplier company verification_status
        assert "provenance_count" in prod_blk["payload"]
        assert "verified_provenance_count" in prod_blk["payload"]
        assert prod_blk["payload"]["suppliers"][0]["company_name"] == "Bravo Hydraulics GmbH"
        assert prod_blk["payload"]["suppliers"][0]["verification_status"] == "unverified"
        assert conv_fu.context_state["active_entity"]["entity_type"] == "product"

    # Legacy/discovery context with active_entity=None still uses referenced_company_ids fallback
    disc_ctx = {
        "schema_version": 2,
        "last_intent": "discovery",
        "last_query": "pumps",
        "referenced_company_ids": [str(uuid.uuid4()), str(uuid.uuid4())],
        "active_entity": None,
    }
    disc_fu = classify_intent_deterministic("Tell me about the second company", context_state=disc_ctx)
    assert disc_fu.intent == "company_intelligence"
    assert disc_fu.use_prior_context is True


@pytest.mark.asyncio
async def test_remediation_high03_company_blockers_kgaa_parens_and_all_caps_oems():
    """HIGH-03: Real companies ('Company'/'Products'/KGaA/parens) and ALL-CAPS OEMs reach catalog probe & bounded classification."""
    async with AsyncSessionLocal() as db:
        seeded_companies = [
            Company(
                name="Air Products",
                legal_name="Air Products and Chemicals, Inc.",
                slug="m1-air-products",
                industry="Industrial Gases",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="Ford Motor Company",
                legal_name="Ford Motor Company",
                slug="m1-ford-motor-company",
                industry="Automotive",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="General Electric Company",
                legal_name="General Electric Company",
                slug="m1-general-electric-company",
                industry="Power & Energy",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="Timken Company",
                legal_name="The Timken Company",
                slug="m1-timken-company",
                industry="Bearings",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="ABB",
                legal_name="ABB Ltd",
                slug="m1-abb",
                industry="Automation",
                country="Switzerland",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="KSB SE & Co. KGaA",
                legal_name="KSB SE & Co. KGaA",
                slug="m1-ksb-kgaa",
                industry="Industrial Pumps",
                country="Germany",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="L&T Valves",
                legal_name="L&T Valves Limited",
                slug="m1-lt-valves",
                industry="Industrial Valves",
                country="India",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="3M",
                legal_name="3M Company",
                slug="m1-3m",
                industry="Industrial Materials",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
            Company(
                name="Sulzer Pumps (US) Inc.",
                legal_name="Sulzer Pumps (US) Inc.",
                slug="m1-sulzer-us",
                industry="Industrial Pumps",
                country="USA",
                status=CompanyStatus.ACTIVE,
                verification_status=VerificationStatus.VERIFIED,
            ),
        ]
        db.add_all(seeded_companies)
        await db.commit()

    provider = _SpyProvider()
    async with AsyncSessionLocal() as db:
        for query, expected_name in (
            ("What is Air Products?", "Air Products"),
            ("What is Ford Motor Company?", "Ford Motor Company"),
            ("What is General Electric Company?", "General Electric Company"),
            ("Who is Timken Company?", "Timken Company"),
            ("What is ABB?", "ABB"),
            ("What is KSB?", "KSB SE & Co. KGaA"),
            ("What is KSB SE & Co. KGaA?", "KSB SE & Co. KGaA"),
            ("What is L&T Valves?", "L&T Valves"),
            ("What is L&T?", "L&T Valves"),
            ("What is 3M?", "3M"),
            ("What is Sulzer Pumps (US) Inc.?", "Sulzer Pumps (US) Inc."),
        ):
            plan = await classify_intent(query, provider=provider, db=db)
            assert plan.intent == "company_intelligence", f"Expected company_intelligence for {query!r}, got {plan}"
            assert plan.classifier_source == "catalog_probe", f"Expected catalog_probe for {query!r}, got {plan.classifier_source}"
            assert expected_name in plan.entity_names
            assert plan.probed_entity_id is not None
        assert len(provider.complete_calls) == 0

        # Unseeded ALL-CAPS OEM names MUST NOT be forced into deterministic general_qa (confidence < 0.85)
        for unseeded_q in ("What is BHEL?", "What is SKF?", "What is NTPC?"):
            det = classify_intent_deterministic(unseeded_q)
            assert not (det.intent == "general_qa" and det.confidence >= 0.85), (
                f"Unseeded ALL-CAPS brand {unseeded_q!r} must not be forced into deterministic general_qa"
            )
            p_oem = _SpyProvider(
                complete_content='{"intent": "company_intelligence", "search_query": "BHEL", "entity_names": ["BHEL"], "confidence": 0.9}'
            )
            routed = await classify_intent(unseeded_q, provider=p_oem, db=db)
            assert len(p_oem.complete_calls) == 1
            assert routed.classifier_source == "llm_validated"


@pytest.mark.asyncio
async def test_remediation_med01_personal_companies_only_active_memberships_and_active_companies():
    """MED-01: Personal company lookup exposes ONLY ACTIVE memberships on ACTIVE companies."""
    async with AsyncSessionLocal() as db:
        user_a = User(
            email=f"med01_a_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Active Member Alice",
            role=Role.ANALYST,
            is_active=True,
            is_email_verified=True,
        )
        user_b = User(
            email=f"med01_b_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Other Tenant Bob",
            role=Role.VIEWER,
            is_active=True,
            is_email_verified=True,
        )
        db.add_all([user_a, user_b])
        await db.flush()

        c_active = Company(
            name="Authorized Active Co",
            legal_name="Authorized Active Co Inc.",
            slug="med01-authorized-active",
            country="USA",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
        )
        c_susp_member = Company(
            name="Revoked Membership Co",
            legal_name="Revoked Membership Co GmbH",
            slug="med01-revoked-member",
            country="Germany",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
        )
        c_pend_member = Company(
            name="Pending Invite Co",
            legal_name="Pending Invite Co Pvt Ltd",
            slug="med01-pending-invite",
            country="India",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        c_draft = Company(
            name="Draft Status Co",
            legal_name="Draft Status Co LLC",
            slug="med01-draft-status",
            country="USA",
            status=CompanyStatus.DRAFT,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        c_suspended = Company(
            name="Suspended Company Co",
            legal_name="Suspended Company Co LLC",
            slug="med01-suspended-company",
            country="USA",
            status=CompanyStatus.SUSPENDED,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        c_archived = Company(
            name="Archived Company Co",
            legal_name="Archived Company Co LLC",
            slug="med01-archived-company",
            country="USA",
            status=CompanyStatus.ARCHIVED,
            verification_status=VerificationStatus.UNVERIFIED,
        )
        c_other_tenant = Company(
            name="Bob Exclusive Co",
            legal_name="Bob Exclusive Co Ltd",
            slug="med01-bob-exclusive",
            country="UK",
            status=CompanyStatus.ACTIVE,
            verification_status=VerificationStatus.VERIFIED,
        )
        db.add_all(
            [c_active, c_susp_member, c_pend_member, c_draft, c_suspended, c_archived, c_other_tenant]
        )
        await db.flush()

        db.add_all(
            [
                CompanyMember(
                    company_id=c_active.id,
                    user_id=user_a.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
                CompanyMember(
                    company_id=c_susp_member.id,
                    user_id=user_a.id,
                    role=CompanyRole.ADMIN,
                    status=CompanyMemberStatus.SUSPENDED,
                ),
                CompanyMember(
                    company_id=c_pend_member.id,
                    user_id=user_a.id,
                    role=CompanyRole.EDITOR,
                    status=CompanyMemberStatus.PENDING,
                ),
                CompanyMember(
                    company_id=c_draft.id,
                    user_id=user_a.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
                CompanyMember(
                    company_id=c_suspended.id,
                    user_id=user_a.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
                CompanyMember(
                    company_id=c_archived.id,
                    user_id=user_a.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
                CompanyMember(
                    company_id=c_other_tenant.id,
                    user_id=user_b.id,
                    role=CompanyRole.OWNER,
                    status=CompanyMemberStatus.ACTIVE,
                ),
            ]
        )
        await db.commit()
        user_a_id = user_a.id

    async with AsyncSessionLocal() as db:
        conv_a, _ = await conversation_service.create_conversation(
            db, user_id=user_a_id, title="New conversation"
        )

    actor_a = ActorContext(
        actor_type="authenticated",
        user_id=user_a_id,
        display_name="Active Member Alice",
        role="analyst",
        is_email_verified=True,
    )
    provider = _SpyProvider()
    _, _, msg = await _run_turn(
        conv_a.id, "What companies do I manage?", provider=provider, actor_context=actor_a
    )
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0
    assert "Authorized Active Co" in msg.content
    for forbidden in (
        "Revoked Membership Co",
        "Pending Invite Co",
        "Draft Status Co",
        "Suspended Company Co",
        "Archived Company Co",
        "Bob Exclusive Co",
    ):
        assert forbidden not in msg.content, f"Unauthorized/inactive company {forbidden!r} leaked into reply"


@pytest.mark.asyncio
async def test_remediation_med02_safe_substring_savepoint_recovery_and_no_redundant_lookup():
    """MED-02: No 'Max'->'FlowMax Pro' false hit, savepoint prevents DB session poisoning, no duplicate lookups."""
    await _seed_m1_catalog()

    async with AsyncSessionLocal() as db:
        # 1. Substring false-positive guard: "Max" and "Pro" must NOT match "FlowMax Pro"
        hit_max, _ = await probe_internal_catalog_entity(db, "Max")
        hit_pro, _ = await probe_internal_catalog_entity(db, "Pro")
        assert hit_max is None
        assert hit_pro is None

        # 2. Failed probe inside real PostgreSQL transaction MUST NOT poison surrounding AsyncSession
        async def _broken_search(session: AsyncSession, **_kwargs):
            await session.execute(text("SELECT * FROM nonexistent_table_med02_savepoint_check"))
            return [], 0

        with patch.object(company_service, "search_companies", side_effect=_broken_search):
            err_hit, err_ms = await probe_internal_catalog_entity(db, "Alpha Process Pumps")
            assert err_hit is None
            assert err_ms >= 0

        # Surrounding session MUST still execute valid SQL queries cleanly (no InFailedSQLTransactionError)
        count_after = (await db.execute(select(func.count(Company.id)))).scalar_one()
        assert count_after >= 2

    # 3. Successful catalog probe carries probed_entity_id -> executor does NOT repeat search_companies / search_products
    conv = await _create_guest_conversation()
    with patch.object(
        company_service, "search_companies", new=AsyncMock(wraps=company_service.search_companies)
    ) as spy_comp_search:
        ev_c, _, msg_c = await _run_turn(
            conv.id, "What is Alpha Process Pumps?", provider=_SpyProvider()
        )
        assert msg_c.intent_type == "company_intelligence"
        assert msg_c.tool_trace["classifier_source"] == "catalog_probe"
        assert any(name == "block" and d["type"] == "company_dossier" and d["payload"]["found"] for _, name, d in ev_c)
        # Called exactly ONCE (inside Stage A2 probe), NOT repeated inside _execute_company_intelligence
        assert spy_comp_search.await_count == 1

    with patch.object(
        product_service, "search_products", new=AsyncMock(wraps=product_service.search_products)
    ) as spy_prod_search:
        ev_p, _, msg_p = await _run_turn(
            conv.id, "What is FlowMax Pro?", provider=_SpyProvider()
        )
        assert msg_p.intent_type == "product_intelligence"
        assert msg_p.tool_trace["classifier_source"] == "catalog_probe"
        assert any(name == "block" and d["type"] == "product_dossier" for _, name, d in ev_p)
        # Called exactly ONCE (inside Stage A2 probe), NOT repeated inside _execute_product_intelligence
        assert spy_prod_search.await_count == 1


@pytest.mark.asyncio
async def test_remediation_med03_comparison_switch_clears_opposite_refs_and_general_qa_clears_stale_entity():
    """MED-03: Comparison switches clear opposite-type refs; unrelated general_qa clears stale active_entity."""
    seeded = await _seed_m1_catalog()
    async with AsyncSessionLocal() as db:
        cat_pumps = (
            await db.execute(select(ProductCategory).where(ProductCategory.slug == "m1-centrifugal-pumps"))
        ).scalar_one()
        cp200 = Product(
            name="CP200 Industrial Pump",
            slug="m1-cp200-industrial-pump",
            category_id=cat_pumps.id,
            industry="Industrial Pumps",
            status=ProductStatus.PUBLISHED,
        )
        db.add(cp200)
        await db.commit()

    conv = await _create_guest_conversation()

    # 1. Product comparison -> Company comparison -> "Compare them" must compare companies (NOT products!)
    ev_p1, conv_p1, _ = await _run_turn(
        conv.id,
        "Compare CP100 Centrifugal Pump vs CP200 Industrial Pump",
        provider=_SpyProvider(),
    )
    p1_blk = next(d for _, name, d in ev_p1 if name == "block" and d["type"] == "comparison")
    assert p1_blk["payload"]["entity_kind"] == "product"
    assert conv_p1.context_state["referenced_product_ids"]
    assert conv_p1.context_state["referenced_company_ids"] == []

    ev_c1, conv_c1, _ = await _run_turn(
        conv.id,
        "Compare Alpha Process Pumps vs Bravo Hydraulics GmbH",
        provider=_SpyProvider(),
    )
    c1_blk = next(d for _, name, d in ev_c1 if name == "block" and d["type"] == "comparison")
    assert c1_blk["payload"]["entity_kind"] == "company"
    assert conv_c1.context_state["referenced_company_ids"]
    assert conv_c1.context_state["referenced_product_ids"] == []

    ev_them1, _, _ = await _run_turn(conv.id, "Compare them", provider=_SpyProvider())
    them1_blk = next(d for _, name, d in ev_them1 if name == "block" and d["type"] == "comparison")
    assert them1_blk["payload"]["entity_kind"] == "company"

    # Reverse switch: Company comparison -> Product comparison -> "Compare them" compares products
    _, conv_p2, _ = await _run_turn(
        conv.id,
        "Compare CP100 Centrifugal Pump vs CP200 Industrial Pump",
        provider=_SpyProvider(),
    )
    assert conv_p2.context_state["referenced_company_ids"] == []
    ev_them2, _, _ = await _run_turn(conv.id, "Compare them", provider=_SpyProvider())
    them2_blk = next(d for _, name, d in ev_them2 if name == "block" and d["type"] == "comparison")
    assert them2_blk["payload"]["entity_kind"] == "product"

    # 2. Unrelated general_qa topic change clears stale active_entity while preserving unresolved_entities
    conv2 = await _create_guest_conversation()
    _, conv2_t1, _ = await _run_turn(conv2.id, "Where is Siemens located?", provider=_SpyProvider())
    assert conv2_t1.context_state["active_entity"]["name"] == "Siemens"

    p_qa = _SpyProvider(stream_chunks=["A steam generator converts water into steam using thermal energy."])
    _, conv2_t2, msg_qa = await _run_turn(conv2.id, "What is a steam generator?", provider=p_qa)
    assert msg_qa.intent_type == "general_qa"
    assert conv2_t2.context_state["active_entity"] is None
    assert conv2_t2.context_state["last_intent"] == "general_qa"
    # Preserves unresolved_entities history
    assert any(u["name"] == "Siemens" for u in conv2_t2.context_state["unresolved_entities"])

    # Follow-up on steam generator MUST NOT be hijacked by stale Siemens or blocked from deterministic general_qa
    p_how = _SpyProvider(stream_chunks=["It transfers heat from fuel or exhaust into pressurized water."])
    ev_how, _, msg_how = await _run_turn(conv2.id, "How does it work?", provider=p_how)
    assert msg_how.intent_type == "general_qa"
    assert len(p_how.complete_calls) == 0
    assert not any(name == "block" and d["type"] == "company_dossier" for _, name, d in ev_how)

    # "What are its details?" MUST NOT bind back to stale Siemens
    det_after_qa = classify_intent_deterministic(
        "What are its details?", context_state=conv2_t2.context_state
    )
    assert det_after_qa.intent != "company_intelligence"
    assert "Siemens" not in det_after_qa.entity_names


@pytest.mark.asyncio
async def test_remediation_low01_tier0_cancellation_and_disconnect_telemetry_deterministic():
    """LOW-01: Cancellation/disconnect during Stage 5b Tier 0 records deterministic_grounded & provider=None."""
    await _seed_m1_catalog()
    conv = await _create_guest_conversation()
    await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())

    # Case A: Client disconnects right before Stage 5b token emission
    disc_req = MagicMock()
    disc_req.is_disconnected = AsyncMock(return_value=True)
    provider_a = _SpyProvider()
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv.id))).scalar_one()
        async for _ in conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is their verification status?",
            request=disc_req,
            provider=provider_a,
        ):
            pass

    async with AsyncSessionLocal() as db:
        msg_a = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg_a.status == ConversationMessageStatus.INTERRUPTED
    assert msg_a.tool_trace["model_selection"]["mode"] == "deterministic_grounded"
    assert msg_a.tool_trace["provider"] is None
    assert msg_a.tool_trace["model"] is None
    assert len(provider_a.stream_calls) == 0

    # Case B: asyncio.CancelledError mid-yield after Stage 5b token frame (before done commit)
    provider_b = _SpyProvider()
    async with AsyncSessionLocal() as db:
        c_row = (await db.execute(select(Conversation).where(Conversation.id == conv.id))).scalar_one()
        gen = conversation_service.stream_conversation_turn(
            db,
            c_row,
            content="What is their verification status?",
            provider=provider_b,
        )
        seen_token = False
        try:
            async for frame in gen:
                if "event: token" in frame:
                    seen_token = True
                    await gen.athrow(asyncio.CancelledError())
        except asyncio.CancelledError:
            pass
    assert seen_token is True

    async with AsyncSessionLocal() as db:
        msg_b = (
            await db.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.role == ConversationMessageRole.ASSISTANT,
                )
                .order_by(ConversationMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert msg_b.status == ConversationMessageStatus.INTERRUPTED
    assert msg_b.tool_trace["cancelled"] is True
    assert msg_b.tool_trace["model_selection"]["mode"] == "deterministic_grounded"
    assert msg_b.tool_trace["provider"] is None
    assert msg_b.tool_trace["model"] is None
    assert len(provider_b.complete_calls) == 0
    assert len(provider_b.stream_calls) == 0


@pytest.mark.asyncio
async def test_remediation_low03_post_response_scoped_stream_uses_immutable_actor_context_user_id():
    """LOW-03: _scoped_stream() uses immutable actor_context.user_id rather than detached ORM current_user."""
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"low03_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password=hash_password("StrongPass123!"),
            full_name="Immutable Actor User",
            role=Role.VIEWER,
            is_active=True,
            is_email_verified=True,
        )
        db.add(user)
        await db.commit()
        user_id = user.id

    async with AsyncSessionLocal() as db:
        conv, _ = await conversation_service.create_conversation(
            db, user_id=user_id, title="New conversation"
        )

    # Behavioral check: ownership lookup occurs before StreamingResponse using actor_context.user_id,
    # and post-response body_iterator streaming NEVER touches a detached/expired current_user ORM object.
    from starlette.requests import Request
    from app.api.v1 import conversations as conversations_router
    from app.schemas.conversation import MessageStreamRequest

    detached = False

    class _DetachedGuardUser:
        @property
        def id(self):
            if detached:
                raise RuntimeError("Detached ORM User.id accessed inside post-response stream!")
            return user_id

        @property
        def full_name(self):
            if detached:
                raise RuntimeError("Detached ORM User.full_name accessed inside post-response stream!")
            return "Immutable Actor User"

        @property
        def role(self):
            if detached:
                raise RuntimeError("Detached ORM User.role accessed inside post-response stream!")
            return Role.VIEWER

        @property
        def is_email_verified(self):
            if detached:
                raise RuntimeError("Detached ORM User.is_email_verified accessed inside post-response stream!")
            return True

    async def _fake_receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    fake_req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": f"/api/v1/conversations/{conv.id}/messages/stream",
            "headers": [],
            "client": ("127.0.0.1", 12345),
        },
        receive=_fake_receive,
    )
    provider = _SpyProvider()
    with (
        patch("app.services.conversation_service.get_llm_provider", return_value=provider),
        patch.object(
            conversation_service,
            "get_conversation_for_actor",
            new=AsyncMock(wraps=conversation_service.get_conversation_for_actor),
        ) as spy_ownership,
    ):
        streaming_resp = await conversations_router.stream_message(
            conv.id,
            MessageStreamRequest(content="Who am I?"),
            fake_req,
            current_user=_DetachedGuardUser(),
            x_razemind_guest_token=None,
            idempotency_key=None,
        )
        # Ownership check already ran once before StreamingResponse with actor_context.user_id
        assert spy_ownership.await_count == 1
        assert spy_ownership.await_args.kwargs["user_id"] == user_id

        # Simulate request-scoped ORM session closing before SSE body_iterator executes
        detached = True
        body_frames = [
            chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
            async for chunk in streaming_resp.body_iterator
        ]

    body_events = _parse_sse_frames(body_frames)
    body_tok = next(d for _, name, d in body_events if name == "token")
    assert "Immutable Actor User" in body_tok["delta"]
    assert any(name == "done" for _, name, _ in body_events)

    # Verify real end-to-end HTTP SSE request succeeds cleanly with Bearer JWT
    token = create_access_token(str(user_id))
    transport = ASGITransport(app=app)
    with patch("app.services.conversation_service.get_llm_provider", return_value=provider):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/v1/conversations/{conv.id}/messages/stream",
                headers={"Authorization": f"Bearer {token}"},
                json={"content": "Who am I?"},
            )
    assert resp.status_code == 200
    events = _parse_sse_frames([resp.text])
    tok = next(d for _, name, d in events if name == "token")
    assert "Immutable Actor User" in tok["delta"]
    assert any(name == "done" for _, name, _ in events)
    assert len(provider.complete_calls) == 0
    assert len(provider.stream_calls) == 0


@pytest.mark.asyncio
async def test_r2_med01_confident_general_qa_topic_change_clears_active_entity_and_preserves_history():
    """R2-MED-01 (A): Error-free high-confidence general_qa clears active_entity and refs while keeping unresolved history."""
    seeded = await _seed_m1_catalog()

    # Sub-case 1: Unresolved active company (Siemens) -> high-confidence general_qa clears active_entity, keeps history
    conv = await _create_guest_conversation()
    _, conv_t1, msg_t1 = await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())
    assert msg_t1.intent_type == "company_intelligence"
    assert conv_t1.context_state["active_entity"]["name"] == "Siemens"
    assert conv_t1.context_state["active_entity"]["resolution_status"] == "unresolved"

    p_qa = _SpyProvider(stream_chunks=["A steam generator produces pressurized steam from heat energy."])
    _, conv_t2, msg_t2 = await _run_turn(conv.id, "What is a steam generator?", provider=p_qa)
    assert msg_t2.intent_type == "general_qa"
    assert msg_t2.tool_trace.get("classifier_error_code") is None
    assert len(p_qa.complete_calls) == 0
    assert conv_t2.context_state["active_entity"] is None
    assert conv_t2.context_state["referenced_company_ids"] == []
    assert conv_t2.context_state["referenced_product_ids"] == []
    assert conv_t2.context_state["last_intent"] == "general_qa"
    assert any(u["name"] == "Siemens" for u in conv_t2.context_state["unresolved_entities"])

    # Sub-case 2: Canonical active company (non-empty referenced_company_ids) -> confident topic change clears refs too
    conv_canon = await _create_guest_conversation()
    _, conv_c1, _ = await _run_turn(
        conv_canon.id, "What is Alpha Process Pumps?", provider=_SpyProvider()
    )
    assert conv_c1.context_state["active_entity"]["name"] == "Alpha Process Pumps"
    assert str(seeded["alpha"].id) in conv_c1.context_state["referenced_company_ids"]

    _, conv_c2, msg_c2 = await _run_turn(
        conv_canon.id, "What is a steam generator?", provider=_SpyProvider()
    )
    assert msg_c2.intent_type == "general_qa"
    assert conv_c2.context_state["active_entity"] is None
    assert conv_c2.context_state["referenced_company_ids"] == []
    assert conv_c2.context_state["referenced_product_ids"] == []


@pytest.mark.asyncio
async def test_r2_med01_stage1_timeout_preserves_context_and_allows_recovery():
    """R2-MED-01 (B & D): Stage-1 AI_INTENT_TIMEOUT preserves active_entity and refs; follow-up recovers cleanly."""
    seeded = await _seed_m1_catalog()

    # Sub-case 1: Unresolved active company (Siemens) + Stage-1 AI_INTENT_TIMEOUT on "What do they make?"
    conv = await _create_guest_conversation()
    _, conv_t1, _ = await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())
    assert conv_t1.context_state["active_entity"]["name"] == "Siemens"
    assert conv_t1.context_state["active_entity"]["resolution_status"] == "unresolved"
    refs_comp_before = list(conv_t1.context_state["referenced_company_ids"])
    refs_prod_before = list(conv_t1.context_state["referenced_product_ids"])

    timeout_provider = _SpyProvider(
        complete_error=asyncio.TimeoutError(),
        stream_chunks=["Could you clarify which product line you are asking about?"],
    )
    _, conv_t2, msg_t2 = await _run_turn(conv.id, "What do they make?", provider=timeout_provider)
    assert len(timeout_provider.complete_calls) == 1
    assert msg_t2.intent_type == "general_qa"
    assert msg_t2.tool_trace["classifier_error_code"] == "AI_INTENT_TIMEOUT"
    assert conv_t2.context_state["active_entity"] is not None
    assert conv_t2.context_state["active_entity"]["name"] == "Siemens"
    assert conv_t2.context_state["active_entity"]["resolution_status"] == "unresolved"
    assert conv_t2.context_state["referenced_company_ids"] == refs_comp_before
    assert conv_t2.context_state["referenced_product_ids"] == refs_prod_before
    assert any(u["name"] == "Siemens" for u in conv_t2.context_state["unresolved_entities"])

    # Recovery (D): Supported contextual follow-up still resolves against Siemens (Tier 0, 0 LLM calls)
    recovery_provider = _SpyProvider()
    ev_rec, conv_t3, msg_t3 = await _run_turn(
        conv.id, "What is their verification status?", provider=recovery_provider
    )
    assert msg_t3.intent_type == "company_intelligence"
    assert conv_t3.context_state["active_entity"]["name"] == "Siemens"
    assert len(recovery_provider.complete_calls) == 0
    assert len(recovery_provider.stream_calls) == 0
    dossier = next(d for _, name, d in ev_rec if name == "block" and d["type"] == "company_dossier")
    assert dossier["payload"]["found"] is False
    assert dossier["payload"]["resolution_status"] == "unresolved"
    assert dossier["payload"]["queried_name"] == "Siemens"

    # Sub-case 2: Canonical active company (non-empty referenced_company_ids) also preserved on AI_INTENT_TIMEOUT
    conv_canon = await _create_guest_conversation()
    _, conv_c1, _ = await _run_turn(
        conv_canon.id, "What is Alpha Process Pumps?", provider=_SpyProvider()
    )
    expected_alpha_id = str(seeded["alpha"].id)
    assert conv_c1.context_state["active_entity"]["name"] == "Alpha Process Pumps"
    assert conv_c1.context_state["referenced_company_ids"] == [expected_alpha_id]

    canon_timeout_provider = _SpyProvider(
        complete_error=AIProviderError(
            "Stage-1 classification timed out",
            code="AI_INTENT_TIMEOUT",
            retryable=True,
            status_code=504,
            failure_category="intent_timeout",
        ),
        stream_chunks=["Please clarify your question."],
    )
    _, conv_c2, msg_c2 = await _run_turn(
        conv_canon.id, "What do they make?", provider=canon_timeout_provider
    )
    assert len(canon_timeout_provider.complete_calls) == 1
    assert msg_c2.tool_trace["classifier_error_code"] == "AI_INTENT_TIMEOUT"
    assert conv_c2.context_state["active_entity"]["name"] == "Alpha Process Pumps"
    assert conv_c2.context_state["referenced_company_ids"] == [expected_alpha_id]


@pytest.mark.asyncio
async def test_r2_med01_stage1_rate_limit_preserves_context_and_allows_recovery():
    """R2-MED-01 (C & D): Stage-1 AI_RATE_LIMITED preserves active_entity and refs; follow-up recovers cleanly."""
    await _seed_m1_catalog()

    conv = await _create_guest_conversation()
    _, conv_t1, _ = await _run_turn(conv.id, "Where is Siemens located?", provider=_SpyProvider())
    assert conv_t1.context_state["active_entity"]["name"] == "Siemens"
    assert conv_t1.context_state["active_entity"]["resolution_status"] == "unresolved"
    refs_comp_before = list(conv_t1.context_state["referenced_company_ids"])
    refs_prod_before = list(conv_t1.context_state["referenced_product_ids"])

    rate_limit_provider = _SpyProvider(
        complete_error=AIProviderError(
            "Upstream rate limit exceeded",
            code="AI_RATE_LIMITED",
            retryable=True,
            status_code=429,
            failure_category="rate_limited",
        ),
        stream_chunks=["Could you clarify which company or products you are referring to?"],
    )
    _, conv_t2, msg_t2 = await _run_turn(conv.id, "What do they make?", provider=rate_limit_provider)
    assert len(rate_limit_provider.complete_calls) == 1
    assert msg_t2.intent_type == "general_qa"
    assert msg_t2.tool_trace["classifier_error_code"] == "AI_RATE_LIMITED"
    assert conv_t2.context_state["active_entity"] is not None
    assert conv_t2.context_state["active_entity"]["name"] == "Siemens"
    assert conv_t2.context_state["active_entity"]["resolution_status"] == "unresolved"
    assert conv_t2.context_state["referenced_company_ids"] == refs_comp_before
    assert conv_t2.context_state["referenced_product_ids"] == refs_prod_before
    assert any(u["name"] == "Siemens" for u in conv_t2.context_state["unresolved_entities"])

    # Recovery (D): Supported contextual follow-up still resolves against Siemens (Tier 0, 0 LLM calls)
    recovery_provider = _SpyProvider()
    ev_rec, conv_t3, msg_t3 = await _run_turn(
        conv.id, "What is their verification status?", provider=recovery_provider
    )
    assert msg_t3.intent_type == "company_intelligence"
    assert conv_t3.context_state["active_entity"]["name"] == "Siemens"
    assert len(recovery_provider.complete_calls) == 0
    assert len(recovery_provider.stream_calls) == 0
    dossier = next(d for _, name, d in ev_rec if name == "block" and d["type"] == "company_dossier")
    assert dossier["payload"]["found"] is False
    assert dossier["payload"]["resolution_status"] == "unresolved"
    assert dossier["payload"]["queried_name"] == "Siemens"
