"""
Tests for Product Entity Resolution — Stage 2.5C.

Tests deterministic product matching for deduplication of website
product leads against existing canonical products.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.entity_resolution.product_matching import (
    ProductMatchSignal,
    ProductCandidateResult,
    ResolutionState,
    generate_product_candidate,
    find_duplicate_products,
)
from app.models.product import Product, ProductStatus
from app.models.product_category import ProductCategory
from app.models.product_specification import ProductSpecification, SpecificationDataType
from app.models.product_attribute import ProductAttribute


@pytest.fixture
async def product_category(db: AsyncSession) -> ProductCategory:
    """Create a test product category."""
    cat = ProductCategory(
        name="Valves",
        slug="valves",
        description="Industrial valves",
    )
    db.add(cat)
    await db.commit()
    await db.refresh(cat)
    return cat


@pytest.fixture
async def product_specs(db: AsyncSession, product_category: ProductCategory) -> list[ProductSpecification]:
    """Create test product specifications."""
    specs = [
        ProductSpecification(
            category_id=product_category.id,
            name="Size",
            unit="inch",
            datatype=SpecificationDataType.NUMBER,
        ),
        ProductSpecification(
            category_id=product_category.id,
            name="Pressure Rating",
            unit="PSI",
            datatype=SpecificationDataType.NUMBER,
        ),
        ProductSpecification(
            category_id=product_category.id,
            name="Body Material",
            unit="",
            datatype=SpecificationDataType.TEXT,
        ),
    ]
    for spec in specs:
        db.add(spec)
    await db.commit()
    for spec in specs:
        await db.refresh(spec)
    return specs


@pytest.fixture
async def existing_product(db: AsyncSession, product_category: ProductCategory, product_specs: list[ProductSpecification]) -> Product:
    """Create an existing canonical product."""
    product = Product(
        name="Ball Valve Series 100",
        slug="ball-valve-series-100",
        category_id=product_category.id,
        product_family="Ball Valves",
        description="High-pressure ball valve",
        status=ProductStatus.PUBLISHED,
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)

    # Add attributes
    attrs = [
        ProductAttribute(product_id=product.id, specification_id=product_specs[0].id, value="2"),
        ProductAttribute(product_id=product.id, specification_id=product_specs[1].id, value="150"),
        ProductAttribute(product_id=product.id, specification_id=product_specs[2].id, value="Stainless Steel 316"),
    ]
    for attr in attrs:
        db.add(attr)
    await db.commit()

    return product


@pytest.fixture
async def manufacturer_company(db: AsyncSession) -> uuid.UUID:
    """Create a test manufacturer company ID."""
    from app.models.company import Company
    company = Company(
        name="Test Valve Manufacturing Co",
        slug="test-valve-mfg",
        industry="Manufacturing",
    )
    db.add(company)
    await db.commit()
    await db.refresh(company)
    return company.id


class TestProductEntityResolution:
    """Tests for product entity resolution."""

    @pytest.mark.asyncio
    async def test_generate_candidate_no_name(self, db: AsyncSession):
        """Test candidate generation with no product name."""
        result = await generate_product_candidate(
            db,
            name=None,
            category_id=None,
            model_number=None,
            part_number=None,
            manufacturer_id=None,
        )
        assert result.resolution_state == ResolutionState.NO_MATCH
        assert result.candidate_product_id is None
        assert "No product name present" in result.explanation

    @pytest.mark.asyncio
    async def test_generate_candidate_new_product(self, db: AsyncSession, product_category: ProductCategory):
        """Test candidate generation for completely new product."""
        result = await generate_product_candidate(
            db,
            name="Completely New Valve Model XYZ",
            category_id=product_category.id,
            model_number=None,
            part_number=None,
            manufacturer_id=None,
        )
        assert result.resolution_state == ResolutionState.NEW
        assert result.candidate_product_id is None
        assert "No existing product shares" in result.explanation

    @pytest.mark.asyncio
    async def test_generate_candidate_exact_name_match(
        self, db: AsyncSession, product_category: ProductCategory, existing_product: Product
    ):
        """Test candidate generation with exact name match."""
        result = await generate_product_candidate(
            db,
            name="Ball Valve Series 100",
            category_id=product_category.id,
            model_number=None,
            part_number=None,
            manufacturer_id=None,
        )
        assert result.resolution_state == ResolutionState.REVIEW_REQUIRED
        assert result.candidate_product_id == existing_product.id
        assert "Exact name + category match" in result.explanation

    @pytest.mark.asyncio
    async def test_generate_candidate_multiple_name_matches(
        self, db: AsyncSession, product_category: ProductCategory, existing_product: Product
    ):
        """Test candidate generation when multiple products share the same name."""
        # Create another product with same name
        product2 = Product(
            name="Ball Valve Series 100",
            slug="ball-valve-series-100-2",
            category_id=product_category.id,
            product_family="Ball Valves",
            status=ProductStatus.PUBLISHED,
        )
        db.add(product2)
        await db.commit()

        result = await generate_product_candidate(
            db,
            name="Ball Valve Series 100",
            category_id=product_category.id,
            model_number=None,
            part_number=None,
            manufacturer_id=None,
        )
        assert result.resolution_state == ResolutionState.REVIEW_REQUIRED
        assert "Multiple products share exact name" in result.explanation

    @pytest.mark.asyncio
    async def test_generate_candidate_spec_profile_match(
        self, db: AsyncSession, product_category: ProductCategory, existing_product: Product, product_specs
    ):
        """Test candidate generation with specification profile match."""
        result = await generate_product_candidate(
            db,
            name="Different Valve Name",
            category_id=product_category.id,
            model_number=None,
            part_number=None,
            manufacturer_id=None,
            specification_values={
                "Size": "2",
                "Pressure Rating": "150",
                "Body Material": "Stainless Steel 316",
            },
        )
        assert result.resolution_state == ResolutionState.REVIEW_REQUIRED
        assert result.candidate_product_id == existing_product.id
        assert "Specification profile matches" in result.explanation


class TestProductMatchSignals:
    """Tests for individual match signals."""

    def test_product_match_signal_to_dict(self):
        signal = ProductMatchSignal(
            signal="model_number_manufacturer",
            matched=True,
            strength="strong",
            detail="model_number=BV-100, manufacturer_id=xxx -> product_id=yyy",
        )
        d = signal.to_dict()
        assert d["signal"] == "model_number_manufacturer"
        assert d["matched"] is True
        assert d["strength"] == "strong"
        assert "model_number=BV-100" in d["detail"]

    def test_product_candidate_result(self):
        result = ProductCandidateResult(
            resolution_state=ResolutionState.AUTO_MATCH,
            candidate_product_id=uuid.uuid4(),
            signals=[],
            explanation="Test explanation",
            manufacturer_id=uuid.uuid4(),
        )
        assert result.resolution_state == ResolutionState.AUTO_MATCH
        assert result.candidate_product_id is not None
        assert result.manufacturer_id is not None


class TestFindDuplicateProducts:
    """Tests for batch duplicate detection."""

    @pytest.mark.asyncio
    async def test_find_duplicate_products_batch(
        self, db: AsyncSession, product_category: ProductCategory, existing_product: Product
    ):
        products = [
            {
                "name": "Ball Valve Series 100",
                "category_id": product_category.id,
                "model_number": "BV-100",
                "part_number": None,
                "manufacturer_id": None,
                "specification_values": {},
            },
            {
                "name": "Completely New Valve",
                "category_id": product_category.id,
                "model_number": "CNV-1",
                "part_number": None,
                "manufacturer_id": None,
                "specification_values": {},
            },
        ]

        duplicates = await find_duplicate_products(db, products)

        assert len(duplicates) == 1
        idx, candidate = duplicates[0]
        assert idx == 0
        assert candidate.resolution_state == ResolutionState.REVIEW_REQUIRED
        assert candidate.candidate_product_id == existing_product.id


class TestResolutionStates:
    """Tests for resolution state enum."""

    def test_resolution_states(self):
        assert ResolutionState.AUTO_MATCH.value == "auto_match"
        assert ResolutionState.REVIEW_REQUIRED.value == "review_required"
        assert ResolutionState.NEW.value == "new"
        assert ResolutionState.NO_MATCH.value == "no_match"
        assert ResolutionState.CONFLICT.value == "conflict"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])