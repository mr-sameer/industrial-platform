"""
Tests for Extraction Worker with Product/Specification Extraction — Stage 2.5C.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.extraction_job import ExtractionJob, ExtractionJobStatus
from app.models.raw_observation import RawObservation
from app.models.source_registry import SourceRegistry, CollectionMethod, SourceClass, CollectionPolicyStatus


@pytest.fixture
async def source_registry(db: AsyncSession) -> SourceRegistry:
    """Create a test source registry entry."""
    source = SourceRegistry(
        name="Test Website Source",
        source_class=SourceClass.THIRD_PARTY_STRUCTURED,
        description="Test source for extraction",
        base_url="https://example.com",
        reliability_weight=0.8,
        collection_method=CollectionMethod.API,
        geographic_scope="global",
        is_active=True,
        collection_policy_status=CollectionPolicyStatus.ALLOWED,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source


@pytest.fixture
async def raw_observation_product_page(db: AsyncSession, source_registry: SourceRegistry) -> RawObservation:
    """Create a test raw observation with product page content."""
    import hashlib
    import json

    raw_content = {
        "url": "https://example.com/products/ball-valve-100",
        "metadata": {
            "title": {"name": "title", "value": "Ball Valve Series 100 - Industrial Valves", "evidence": [], "confidence": 1.0},
            "meta_description": {"name": "description", "value": "High-pressure ball valve", "evidence": [], "confidence": 1.0},
        },
        "structured_data": {
            "schema_org": [
                {
                    "id": "prod1",
                    "types": ["Product"],
                    "properties": {
                        "name": "Ball Valve Series 100",
                        "description": "High-pressure ball valve",
                        "sku": "BV-100",
                        "mpn": "BV-100",
                    },
                    "raw_json": {},
                    "evidence": [],
                }
            ]
        },
        "content": {
            "headings": [
                {"name": "heading", "value": "Ball Valve Series 100", "evidence": [], "confidence": 1.0},
            ],
            "paragraphs": [
                {"name": "paragraph", "value": "High-pressure ball valve for industrial applications up to 150 PSI.", "evidence": [], "confidence": 1.0},
            ],
            "main_text": {"name": "main_text", "value": "Full product description...", "evidence": [], "confidence": 1.0},
            "tables": [
                {
                    "id": "specs-table",
                    "caption": "Technical Specifications",
                    "headers": ["Parameter", "Value", "Unit"],
                    "rows": [
                        {"Parameter": "Size", "Value": "2", "Unit": "inch"},
                        {"Parameter": "Pressure Rating", "Value": "150", "Unit": "PSI"},
                        {"Parameter": "Body Material", "Value": "Stainless Steel 316", "Unit": ""},
                    ],
                    "evidence": [],
                }
            ],
        },
        "extracted_at": datetime.now(UTC).isoformat(),
        "content_hash": "abc123",
    }
    content_hash = hashlib.sha256(json.dumps(raw_content, sort_keys=True).encode()).hexdigest()

    obs = RawObservation(
        source_id=source_registry.id,
        external_reference="https://example.com/products/ball-valve-100",
        raw_content=raw_content,
        content_hash=content_hash,
        collection_method_used=CollectionMethod.API,
        collected_at=datetime.now(UTC),
        source_type="web",
        fetch_method="http_get",
        source_url="https://example.com/products/ball-valve-100",
        crawl_depth=0,
    )
    db.add(obs)
    await db.commit()
    await db.refresh(obs)
    return obs


class TestExtractionWorkerStage25C:
    """Tests for extraction worker with product/spec extraction."""

    @pytest.mark.asyncio
    async def test_extraction_job_model_fields(self, db: AsyncSession, raw_observation_product_page: RawObservation):
        """Test that ExtractionJob model supports new fields."""
        job = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-deterministic-v1",
            status=ExtractionJobStatus.PENDING,
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)

        # Verify all count fields exist
        assert job.company_count == 0
        assert job.product_count == 0
        assert job.spec_count == 0
        assert job.capability_count == 0
        assert job.industry_app_count == 0
        assert job.evidence_created == 0
        assert job.avg_confidence is None
        assert job.extraction_result is None

    @pytest.mark.asyncio
    async def test_extraction_job_with_results(self, db: AsyncSession, raw_observation_product_page: RawObservation):
        """Test storing detailed extraction results in extraction_result JSONB."""
        job = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-test",
            status=ExtractionJobStatus.SUCCEEDED,
            company_count=0,
            product_count=1,
            spec_count=3,
            capability_count=0,
            industry_app_count=0,
            evidence_created=5,
            avg_confidence=0.85,
            extraction_result={
                "page_type": "product_detail",
                "products": [
                    {
                        "name": "Ball Valve Series 100",
                        "category": "Valves",
                        "specifications_count": 3,
                        "confidence": 0.9,
                    }
                ],
                "specifications": [
                    {
                        "specification_name": "Size",
                        "value_observed": "2",
                        "unit_observed": "inch",
                        "confidence": 0.9,
                        "confidence_level": "explicit",
                    },
                    {
                        "specification_name": "Pressure Rating",
                        "value_observed": "150",
                        "unit_observed": "PSI",
                        "confidence": 0.9,
                        "confidence_level": "explicit",
                    },
                    {
                        "specification_name": "Body Material",
                        "value_observed": "Stainless Steel 316",
                        "unit_observed": "",
                        "confidence": 0.85,
                        "confidence_level": "explicit",
                    },
                ],
                "overall_confidence": 0.85,
            },
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)

        assert job.extraction_result is not None
        assert job.extraction_result["page_type"] == "product_detail"
        assert len(job.extraction_result["products"]) == 1
        assert len(job.extraction_result["specifications"]) == 3
        assert job.extraction_result["products"][0]["name"] == "Ball Valve Series 100"


class TestExtractionJobIdempotency:
    """Tests for extraction job idempotency with new version."""

    @pytest.mark.asyncio
    async def test_unique_constraint_raw_obs_version(self, db: AsyncSession, raw_observation_product_page: RawObservation):
        """Test unique constraint on (raw_observation_id, extraction_version)."""
        job1 = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-deterministic-v1",
            status=ExtractionJobStatus.PENDING,
        )
        job2 = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-deterministic-v1",
            status=ExtractionJobStatus.PENDING,
        )
        db.add(job1)
        await db.commit()

        db.add(job2)
        with pytest.raises(Exception):  # IntegrityError
            await db.commit()

    @pytest.mark.asyncio
    async def test_different_versions_allowed(self, db: AsyncSession, raw_observation_product_page: RawObservation):
        """Test different extraction versions allowed for same observation."""
        job1 = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-deterministic-v1",
            status=ExtractionJobStatus.PENDING,
        )
        job2 = ExtractionJob(
            raw_observation_id=raw_observation_product_page.id,
            extraction_version="2.5.0-deterministic-v2",  # New version
            status=ExtractionJobStatus.PENDING,
        )
        db.add(job1)
        db.add(job2)
        await db.commit()  # Should not raise


class TestExtractionSchemas:
    """Tests for updated extraction schemas."""

    def test_extraction_job_response_with_detailed_result(self):
        """Test ExtractionJobResponse with detailed extraction_result."""
        from app.schemas.extraction import ExtractionJobResponse

        job = ExtractionJobResponse(
            id=uuid.uuid4(),
            raw_observation_id=uuid.uuid4(),
            extraction_version="2.5.0-deterministic-v1",
            status="succeeded",
            company_count=0,
            product_count=1,
            spec_count=3,
            capability_count=0,
            industry_app_count=0,
            evidence_created=5,
            avg_confidence=0.85,
            extraction_result={
                "page_type": "product_detail",
                "products": [
                    {
                        "name": "Ball Valve Series 100",
                        "category": "Valves",
                        "specifications_count": 3,
                        "confidence": 0.9,
                    }
                ],
                "specifications": [
                    {
                        "specification_name": "Size",
                        "value_observed": "2",
                        "unit_observed": "inch",
                        "confidence": 0.9,
                        "confidence_level": "explicit",
                    }
                ],
                "overall_confidence": 0.85,
            },
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        assert job.extraction_result is not None
        assert job.product_count == 1
        assert job.spec_count == 3
        assert job.extraction_result["products"][0]["name"] == "Ball Valve Series 100"

    def test_product_extraction_result_schema(self):
        """Test ProductExtractionResult schema structure."""
        from app.extraction.product_extractor import ProductExtractionResult, ExtractedProduct, ExtractedSpecification

        result = ProductExtractionResult(
            page_type="product_detail",
            products=[
                ExtractedProduct(
                    name="Test Valve",
                    category="Valves",
                    model_number="TV-100",
                    specifications=[{"spec_name": "Size", "value": "2", "unit": "inch", "confidence": "explicit"}],
                    confidence=0.9,
                )
            ],
            specifications=[
                ExtractedSpecification(
                    specification_name="Size",
                    value_observed="2",
                    unit_observed="inch",
                    confidence=0.9,
                    confidence_level="explicit",
                )
            ],
            overall_confidence=0.85,
        )

        assert result.page_type == "product_detail"
        assert len(result.products) == 1
        assert len(result.specifications) == 1
        assert result.products[0].model_number == "TV-100"
        assert result.specifications[0].confidence_level == "explicit"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])