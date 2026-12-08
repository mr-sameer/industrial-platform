"""
V2.3-A2.1 Trust & Security unit/ASGI tests:
1. VerificationScoreService counts only VERIFIED, non-expired documents.
2. Source & Provenance mutation endpoints enforce Role.ADMIN via RequireAdmin,
   while preserving legitimate public read access.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.skip_parent_conftest

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.main import app
from app.models.data_conflict import ConflictStatus
from app.models.provenance_record import EntityType, ExtractionMethod, ProvenanceStatus
from app.models.raw_observation import FetchMethod, SourceType
from app.models.source_registry import CollectionMethod, CollectionPolicyStatus, SourceClass
from app.models.user import Role
from app.models.verification_document import DocumentStatus, DocumentType, VerificationDocument
from app.services import verification_score_service


def _make_doc(
    doc_type: DocumentType,
    doc_status: DocumentStatus,
    expiry_date: date | None = None,
) -> VerificationDocument:
    doc = VerificationDocument(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        document_type=doc_type,
        status=doc_status,
        expiry_date=expiry_date,
        is_deleted=False,
    )
    return doc


def _make_company_stub() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        legal_entity_type=None,
        gst_number=None,
        pan=None,
        cin=None,
        business_registration_date=None,
        business_type=None,
        manufacturing_categories=None,
        logo_url=None,
        cover_image_url=None,
        short_description=None,
        mission=None,
        vision=None,
        export_capable=False,
        export_categories=None,
    )


class TestVerificationScoreVerifiedOnlyDocuments:
    @pytest.mark.asyncio
    async def test_pending_document_does_not_count(self):
        company = _make_company_stub()
        pending_doc = _make_doc(DocumentType.BUSINESS_REGISTRATION, DocumentStatus.PENDING)

        with (
            patch(
                "app.services.verification_score_service._company_documents",
                new=AsyncMock(return_value=[pending_doc]),
            ),
            patch(
                "app.services.verification_score_service._owner_email_verified",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "app.services.verification_score_service._has_social_link",
                new=AsyncMock(return_value=False),
            ),
        ):
            score = await verification_score_service.calculate(MagicMock(), company)

        assert score.percentage == 0
        assert "business_registration_document_uploaded" not in score.satisfied_requirement_keys

    @pytest.mark.asyncio
    async def test_rejected_and_expired_status_documents_do_not_count(self):
        company = _make_company_stub()
        docs = [
            _make_doc(DocumentType.BUSINESS_REGISTRATION, DocumentStatus.REJECTED),
            _make_doc(DocumentType.FACTORY_LICENSE, DocumentStatus.EXPIRED),
            _make_doc(DocumentType.ISO, DocumentStatus.PENDING),
        ]

        with (
            patch(
                "app.services.verification_score_service._company_documents",
                new=AsyncMock(return_value=docs),
            ),
            patch(
                "app.services.verification_score_service._owner_email_verified",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "app.services.verification_score_service._has_social_link",
                new=AsyncMock(return_value=False),
            ),
        ):
            score = await verification_score_service.calculate(MagicMock(), company)

        assert score.percentage == 0
        assert score.satisfied_requirement_keys == []

    @pytest.mark.asyncio
    async def test_verified_document_with_past_expiry_date_does_not_count(self):
        company = _make_company_stub()
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        expired_verified_doc = _make_doc(
            DocumentType.ISO,
            DocumentStatus.VERIFIED,
            expiry_date=yesterday,
        )
        assert expired_verified_doc.is_expired is True

        with (
            patch(
                "app.services.verification_score_service._company_documents",
                new=AsyncMock(return_value=[expired_verified_doc]),
            ),
            patch(
                "app.services.verification_score_service._owner_email_verified",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "app.services.verification_score_service._has_social_link",
                new=AsyncMock(return_value=False),
            ),
        ):
            score = await verification_score_service.calculate(MagicMock(), company)

        assert score.percentage == 0
        assert "quality_certificate_uploaded" not in score.satisfied_requirement_keys

    @pytest.mark.asyncio
    async def test_verified_non_expired_documents_count(self):
        company = _make_company_stub()
        next_year = datetime.now(UTC).date() + timedelta(days=365)
        docs = [
            _make_doc(DocumentType.BUSINESS_REGISTRATION, DocumentStatus.VERIFIED, expiry_date=None),
            _make_doc(DocumentType.FACTORY_LICENSE, DocumentStatus.VERIFIED, expiry_date=next_year),
            _make_doc(DocumentType.ISO, DocumentStatus.VERIFIED, expiry_date=next_year),
        ]

        with (
            patch(
                "app.services.verification_score_service._company_documents",
                new=AsyncMock(return_value=docs),
            ),
            patch(
                "app.services.verification_score_service._owner_email_verified",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "app.services.verification_score_service._has_social_link",
                new=AsyncMock(return_value=False),
            ),
        ):
            score = await verification_score_service.calculate(MagicMock(), company)

        assert "business_registration_document_uploaded" in score.satisfied_requirement_keys
        assert "factory_license_document_uploaded" in score.satisfied_requirement_keys
        assert "quality_certificate_uploaded" in score.satisfied_requirement_keys
        assert score.percentage > 0


def _fake_user(role: Role) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        email=f"{role.value}@example.com",
        role=role,
        is_active=True,
        is_email_verified=True,
    )


def _fake_source(source_id: uuid.UUID | None = None) -> SimpleNamespace:
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=source_id or uuid.uuid4(),
        name="Test Source",
        source_class=SourceClass.PUBLIC_GOVERNMENT,
        description="Test description",
        base_url="https://example.gov",
        source_domain="example.gov",
        reliability_weight=0.9,
        collection_method=CollectionMethod.API,
        collection_policy_status=CollectionPolicyStatus.PENDING_LEGAL_REVIEW,
        geographic_scope="IN",
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def _fake_observation(source_id: uuid.UUID, obs_id: uuid.UUID | None = None) -> SimpleNamespace:
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=obs_id or uuid.uuid4(),
        source_id=source_id,
        external_reference="ext-1",
        raw_content={"company_name": "Acme Ltd"},
        content_hash="abc123",
        collection_method_used=CollectionMethod.API,
        collected_at=now,
        created_at=now,
        source_type=SourceType.WEB,
        fetch_method=FetchMethod.HTTP_GET,
        source_url="https://example.gov/acme",
        crawl_depth=0,
    )


def _fake_provenance_record(
    record_id: uuid.UUID,
    company_id: uuid.UUID,
    obs_id: uuid.UUID,
    prov_status: ProvenanceStatus = ProvenanceStatus.OBSERVED,
    verified_by: uuid.UUID | None = None,
) -> SimpleNamespace:
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=record_id,
        entity_type=EntityType.COMPANY,
        company_id=company_id,
        product_id=None,
        field_name="legal_name",
        raw_observation_id=obs_id,
        value_observed="Acme Ltd",
        extraction_method=ExtractionMethod.MANUAL,
        confidence=0.8,
        status=prov_status,
        verified_by=verified_by,
        verified_at=now if verified_by else None,
        last_observed_at=now,
        conflict_id=None,
        review_note=None,
        created_at=now,
        updated_at=now,
    )


def _fake_conflict(conflict_id: uuid.UUID, company_id: uuid.UUID, resolved_by: uuid.UUID) -> SimpleNamespace:
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=conflict_id,
        company_id=company_id,
        product_id=None,
        field_name="legal_name",
        status=ConflictStatus.RESOLVED,
        resolved_by=resolved_by,
        resolved_at=now,
        resolution_note="Resolved by admin",
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def _override_db():
    async def _mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = _mock_db
    yield
    app.dependency_overrides.clear()


class TestSourceAndProvenanceAdminRBAC:
    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_unauthenticated_cannot_mutate_sources_or_provenance(self):
        source_id = uuid.uuid4()
        record_id = uuid.uuid4()
        conflict_id = uuid.uuid4()
        company_id = uuid.uuid4()
        obs_id = uuid.uuid4()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            responses = [
                await ac.post(
                    "/api/v1/sources",
                    json={
                        "name": "Unauthorized Source",
                        "source_class": "public_government",
                        "collection_method": "api",
                    },
                ),
                await ac.patch(f"/api/v1/sources/{source_id}", json={"is_active": False}),
                await ac.post(
                    f"/api/v1/sources/{source_id}/observations",
                    json={
                        "source_id": str(source_id),
                        "raw_content": {"k": "v"},
                        "content_hash": "h1",
                        "collection_method_used": "api",
                        "collected_at": "2026-08-08T00:00:00Z",
                    },
                ),
                await ac.post(
                    "/api/v1/provenance/records",
                    json={
                        "entity_type": "company",
                        "company_id": str(company_id),
                        "field_name": "legal_name",
                        "raw_observation_id": str(obs_id),
                        "value_observed": "Acme",
                        "extraction_method": "manual",
                        "confidence": 0.8,
                    },
                ),
                await ac.post(f"/api/v1/provenance/records/{record_id}/verify"),
                await ac.post(
                    f"/api/v1/provenance/records/{record_id}/apply-to-company",
                    json={"company_id": str(company_id)},
                ),
                await ac.post(
                    f"/api/v1/provenance/conflicts/{conflict_id}/resolve",
                    json={"resolution_note": "nope"},
                ),
            ]

        assert [r.status_code for r in responses] == [401] * 7

    @pytest.mark.asyncio
    @pytest.mark.parametrize("role", [Role.VIEWER, Role.ANALYST])
    @pytest.mark.usefixtures("_override_db")
    async def test_non_admin_user_gets_403_on_all_source_and_provenance_mutations(
        self, role: Role
    ):
        non_admin = _fake_user(role)
        app.dependency_overrides[get_current_user] = lambda: non_admin

        source_id = uuid.uuid4()
        record_id = uuid.uuid4()
        conflict_id = uuid.uuid4()
        company_id = uuid.uuid4()
        obs_id = uuid.uuid4()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            responses = [
                await ac.post(
                    "/api/v1/sources",
                    json={
                        "name": "Regular User Source",
                        "source_class": "public_government",
                        "collection_method": "api",
                    },
                ),
                await ac.patch(f"/api/v1/sources/{source_id}", json={"is_active": False}),
                await ac.post(
                    f"/api/v1/sources/{source_id}/observations",
                    json={
                        "source_id": str(source_id),
                        "raw_content": {"k": "v"},
                        "content_hash": "h1",
                        "collection_method_used": "api",
                        "collected_at": "2026-08-08T00:00:00Z",
                    },
                ),
                await ac.post(
                    "/api/v1/provenance/records",
                    json={
                        "entity_type": "company",
                        "company_id": str(company_id),
                        "field_name": "legal_name",
                        "raw_observation_id": str(obs_id),
                        "value_observed": "Acme",
                        "extraction_method": "manual",
                        "confidence": 0.8,
                    },
                ),
                await ac.post(f"/api/v1/provenance/records/{record_id}/verify"),
                await ac.post(
                    f"/api/v1/provenance/records/{record_id}/apply-to-company",
                    json={"company_id": str(company_id)},
                ),
                await ac.post(
                    f"/api/v1/provenance/conflicts/{conflict_id}/resolve",
                    json={"resolution_note": "forbidden"},
                ),
            ]

        assert [r.status_code for r in responses] == [403] * 7

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_admin_can_mutate_sources_and_provenance(self):
        admin = _fake_user(Role.ADMIN)
        app.dependency_overrides[get_current_user] = lambda: admin

        source = _fake_source()
        obs = _fake_observation(source.id)
        company_id = uuid.uuid4()
        record_id = uuid.uuid4()
        record = _fake_provenance_record(record_id, company_id, obs.id)
        verified_record = _fake_provenance_record(
            record_id, company_id, obs.id, ProvenanceStatus.VERIFIED, verified_by=admin.id
        )
        conflict_id = uuid.uuid4()
        conflict = _fake_conflict(conflict_id, company_id, admin.id)

        with (
            patch(
                "app.services.provenance_service.create_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "app.services.provenance_service.get_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "app.services.provenance_service.update_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "app.services.provenance_service.create_raw_observation",
                new=AsyncMock(return_value=obs),
            ),
            patch(
                "app.services.provenance_service.create_provenance_record",
                new=AsyncMock(return_value=(record, None)),
            ),
            patch(
                "app.services.provenance_service.get_provenance_record",
                new=AsyncMock(return_value=record),
            ),
            patch(
                "app.services.provenance_service.verify_provenance_record",
                new=AsyncMock(return_value=verified_record),
            ),
            patch(
                "app.services.provenance_service.get_conflict",
                new=AsyncMock(return_value=conflict),
            ),
            patch(
                "app.services.provenance_service.resolve_conflict",
                new=AsyncMock(return_value=conflict),
            ),
            patch(
                "app.services.data_quality_service.apply_reviewed_field_to_company",
                new=AsyncMock(),
            ),
        ):
            # Override db execute for company lookup inside apply-to-company
            company_stub = SimpleNamespace(id=company_id)
            mock_exec_res = MagicMock()
            mock_exec_res.scalar_one_or_none.return_value = company_stub
            mock_db_inst = MagicMock()
            mock_db_inst.execute = AsyncMock(return_value=mock_exec_res)

            async def _db_override():
                yield mock_db_inst

            app.dependency_overrides[get_db] = _db_override

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                r1 = await ac.post(
                    "/api/v1/sources",
                    json={
                        "name": "Admin Source",
                        "source_class": "public_government",
                        "collection_method": "api",
                    },
                )
                r2 = await ac.patch(
                    f"/api/v1/sources/{source.id}",
                    json={"collection_policy_status": "allowed"},
                )
                r3 = await ac.post(
                    f"/api/v1/sources/{source.id}/observations",
                    json={
                        "source_id": str(source.id),
                        "raw_content": {"company_name": "Acme Ltd"},
                        "content_hash": "abc123",
                        "collection_method_used": "api",
                        "collected_at": "2026-08-08T00:00:00Z",
                    },
                )
                r4 = await ac.post(
                    "/api/v1/provenance/records",
                    json={
                        "entity_type": "company",
                        "company_id": str(company_id),
                        "field_name": "legal_name",
                        "raw_observation_id": str(obs.id),
                        "value_observed": "Acme Ltd",
                        "extraction_method": "manual",
                        "confidence": 0.8,
                    },
                )
                r5 = await ac.post(f"/api/v1/provenance/records/{record_id}/verify")
                r6 = await ac.post(
                    f"/api/v1/provenance/conflicts/{conflict_id}/resolve",
                    json={"resolution_note": "Resolved by admin"},
                )
                r7 = await ac.post(
                    f"/api/v1/provenance/records/{record_id}/apply-to-company",
                    json={"company_id": str(company_id)},
                )

        assert r1.status_code == 201
        assert r2.status_code == 200
        assert r3.status_code == 201
        assert r4.status_code == 201
        assert r5.status_code == 200
        assert r5.json()["data"]["status"] == "verified"
        assert r6.status_code == 200
        assert r7.status_code == 200

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_override_db")
    async def test_public_read_routes_preserved(self):
        source = _fake_source()
        company_id = uuid.uuid4()
        record_id = uuid.uuid4()
        record = _fake_provenance_record(record_id, company_id, uuid.uuid4())

        with (
            patch(
                "app.services.provenance_service.list_sources",
                new=AsyncMock(return_value=[source]),
            ),
            patch(
                "app.services.provenance_service.get_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "app.services.provenance_service.list_provenance_for_entity",
                new=AsyncMock(return_value=([record], 1)),
            ),
            patch(
                "app.services.provenance_service.get_provenance_record",
                new=AsyncMock(return_value=record),
            ),
            patch(
                "app.services.provenance_service.list_conflicts",
                new=AsyncMock(return_value=([], 0)),
            ),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                r_list_src = await ac.get("/api/v1/sources")
                r_get_src = await ac.get(f"/api/v1/sources/{source.id}")
                r_list_prov = await ac.get(
                    f"/api/v1/provenance?entity_type=company&entity_id={company_id}"
                )
                r_get_prov = await ac.get(f"/api/v1/provenance/records/{record_id}")
                r_list_conf = await ac.get("/api/v1/provenance/conflicts")

        assert [
            r_list_src.status_code,
            r_get_src.status_code,
            r_list_prov.status_code,
            r_get_prov.status_code,
            r_list_conf.status_code,
        ] == [200, 200, 200, 200, 200]
