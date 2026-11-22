"""
Tests for ProductExtractor & SpecificationExtractor — Stage 2.5C.

Tests structured extraction of industrial products and technical specifications
from website content.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.acquisition.html_parser import EvidenceRef, ParsedElementType, ParsedHTML
from app.extraction.product_extractor import (
    ProductExtractor,
    SpecificationExtractor,
    ExtractedProduct,
    ExtractedSpecification,
    ProductExtractionResult,
)
from app.services.nemotron_client import NemotronResponse


@pytest.fixture
def sample_parsed_html_product():
    """Create a sample ParsedHTML for product page testing."""
    from datetime import UTC, datetime
    parsed = ParsedHTML(
        url="https://example.com/products/ball-valve-100",
        content_hash="abc123",
        extracted_at=datetime.now(UTC),
    )

    parsed.title = MagicMock()
    parsed.title.value = "Ball Valve Series 100 - Industrial Valves"
    parsed.title.evidence = []
    parsed.title.confidence = 1.0

    parsed.meta_description = MagicMock()
    parsed.meta_description.value = "High-pressure ball valve for industrial applications"
    parsed.meta_description.evidence = []
    parsed.meta_description.confidence = 1.0

    # Add headings
    h1 = MagicMock()
    h1.value = "Ball Valve Series 100"
    h1.evidence = []
    h1.confidence = 1.0
    parsed.headings.append(h1)

    # Add paragraphs
    p1 = MagicMock()
    p1.value = "The Series 100 ball valve provides reliable shut-off for high-pressure applications up to 150 PSI."
    p1.evidence = []
    p1.confidence = 1.0
    parsed.paragraphs.append(p1)

    # Add specification table
    from app.acquisition.html_parser import ExtractedTable
    spec_table = ExtractedTable(
        id="specs-table",
        caption="Technical Specifications",
        headers=["Parameter", "Value", "Unit"],
        rows=[
            {"Parameter": "Size", "Value": "2", "Unit": "inch"},
            {"Parameter": "Pressure Rating", "Value": "150", "Unit": "PSI"},
            {"Parameter": "Temperature Range", "Value": "-20 to 200", "Unit": "°F"},
            {"Parameter": "Body Material", "Value": "Stainless Steel 316", "Unit": ""},
        ],
        evidence=[],
    )
    parsed.tables.append(spec_table)

    # Add schema.org Product structured data
    from app.acquisition.html_parser import SchemaOrgRecord
    product_record = SchemaOrgRecord(
        id="prod1",
        types=["Product"],
        properties={
            "name": "Ball Valve Series 100",
            "description": "High-pressure ball valve",
            "sku": "BV-100",
            "mpn": "BV-100",
            "gtin": "1234567890123",
        },
        raw_json={},
        evidence=[],
    )
    parsed.schema_org.append(product_record)

    return parsed


@pytest.fixture
def mock_nemotron_product_response():
    """Create a mock Nemotron response for product extraction."""
    response = MagicMock(spec=type("NemotronResponse", (), {}))
    response.page_type = "product_detail"
    response.products = [
        MagicMock(
            name="Ball Valve Series 100",
            category="Valves",
            product_family="Ball Valves",
            description="High-pressure ball valve for industrial use",
            model_number="BV-100",
            part_number="BV-100-PN",
            specifications=[
                {"spec_name": "Size", "value": "2", "unit": "inch", "confidence": "explicit", "original_text": "Size: 2 inch"},
                {"spec_name": "Pressure Rating", "value": "150", "unit": "PSI", "confidence": "explicit", "original_text": "Pressure Rating: 150 PSI"},
                {"spec_name": "Temperature Range", "value": "-20 to 200", "unit": "°F", "confidence": "explicit", "original_text": "Temperature Range: -20 to 200 °F"},
                {"spec_name": "Body Material", "value": "Stainless Steel 316", "unit": "", "confidence": "explicit", "original_text": "Body Material: Stainless Steel 316"},
            ],
            category_id=None,
            confidence=0.9,
        ),
    ]
    response.overall_confidence = 0.85
    response.warnings = []
    response.errors = []
    return response


@pytest.fixture
def category_specifications():
    """Sample category specifications for validation."""
    return [
        {
            "id": str(uuid.uuid4()),
            "name": "Size",
            "unit": "inch",
            "datatype": "number",
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Pressure Rating",
            "unit": "PSI",
            "datatype": "number",
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Temperature Range",
            "unit": "°F",
            "datatype": "range",
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Body Material",
            "unit": "",
            "datatype": "text",
        },
    ]


class TestProductExtractor:
    """Tests for ProductExtractor."""

    @pytest.fixture
    def extractor(self):
        return ProductExtractor()

    @pytest.mark.asyncio
    async def test_extractor_initialization(self, extractor):
        assert extractor is not None
        assert extractor.evidence_associator is not None
        assert extractor.normalizer is not None

    @pytest.mark.asyncio
    async def test_build_extraction_context(self, extractor, sample_parsed_html_product):
        context = extractor._build_extraction_context(sample_parsed_html_product)
        assert "Ball Valve Series 100" in context
        assert "High-pressure ball valve" in context
        assert "Technical Specifications" in context
        assert "Size" in context
        assert "Pressure Rating" in context

    @pytest.mark.asyncio
    async def test_build_extraction_request(self, extractor):
        context = "Test content"
        request = extractor._build_extraction_request(
            context=context,
            source_url="https://example.com/product",
            page_type="product_detail",
            category_specifications=None,
        )
        assert "Test content" in request.text
        assert "https://example.com/product" in request.text
        assert "product_detail" in request.text

    @pytest.mark.asyncio
    async def test_parse_nemotron_response(
        self, extractor, mock_nemotron_product_response, category_specifications
    ):
        parsed = MagicMock()
        result = extractor._parse_nemotron_response(
            mock_nemotron_product_response,
            parsed,
            category_specifications,
            "https://example.com/product",
            uuid.uuid4(),
        )
        assert isinstance(result, ProductExtractionResult)
        assert result.page_type == "product_detail"
        assert len(result.products) == 1
        assert result.products[0].name == "Ball Valve Series 100"
        assert result.products[0].model_number == "BV-100"
        assert len(result.products[0].specifications) == 4

    @pytest.mark.asyncio
    async def test_normalize_product(
        self, extractor, category_specifications
    ):
        product = ExtractedProduct(
            name="Test Valve",
            specifications=[
                {"spec_name": "Size", "value": "2", "unit": "inch", "confidence": "explicit"},
                {"spec_name": "Pressure Rating", "value": "150", "unit": "PSI", "confidence": "explicit"},
            ],
            confidence=0.8,
            source_url="https://example.com",
            raw_observation_id=uuid.uuid4(),
        )

        from app.services.deterministic_extraction import SpecificationResolver
        resolver = SpecificationResolver(category_specifications)

        parsed = MagicMock()
        normalized_product, specs = await extractor._normalize_product(
            product, category_specifications, resolver, parsed, "https://example.com", uuid.uuid4()
        )

        assert len(specs) == 2
        assert specs[0].specification_name == "Size"
        assert specs[0].value_observed == "2"
        assert specs[0].unit_observed == "inch"
        assert specs[0].confidence_level == "explicit"
        assert specs[0].source_url == "https://example.com"

    @pytest.mark.asyncio
    async def test_confidence_level_to_float(self, extractor):
        assert extractor._confidence_level_to_float("explicit") == 0.9
        assert extractor._confidence_level_to_float("inferred") == 0.7
        assert extractor._confidence_level_to_float("ambiguous") == 0.4
        assert extractor._confidence_level_to_float("missing") == 0.1
        assert extractor._confidence_level_to_float("unknown") == 0.5

    @pytest.mark.asyncio
    async def test_determine_extraction_rule(self, extractor):
        assert extractor._determine_extraction_rule("number", "5.5", "kW") == "numeric_with_unit"
        assert extractor._determine_extraction_rule("range", "10-20", "m") == "range"
        assert extractor._determine_extraction_rule("enum", "Type A", "") == "enum_exact"
        assert extractor._determine_extraction_rule("boolean", "true", "") == "boolean"
        assert extractor._determine_extraction_rule("text", "Stainless Steel", "") == "text"

    @pytest.mark.asyncio
    async def test_calculate_overall_confidence(self, extractor):
        result = ProductExtractionResult(
            page_type="product_detail",
            products=[
                ExtractedProduct(confidence=0.9),
                ExtractedProduct(confidence=0.8),
            ],
            specifications=[
                ExtractedSpecification(confidence=0.85),
                ExtractedSpecification(confidence=0.75),
            ],
        )
        confidence = extractor._calculate_overall_confidence(result)
        expected = (0.9 + 0.8 + 0.85 + 0.75) / 4
        assert abs(confidence - expected) < 0.01

    @pytest.mark.asyncio
    async def test_extract_deterministic(self, extractor, sample_parsed_html_product):
        result = await extractor._extract_deterministic(
            sample_parsed_html_product,
            "https://example.com/product",
            uuid.uuid4(),
            "product_detail",
            None,
        )
        assert isinstance(result, ProductExtractionResult)
        assert len(result.products) >= 1
        assert result.products[0].name == "Ball Valve Series 100"


class TestSpecificationExtractor:
    """Tests for SpecificationExtractor."""

    @pytest.fixture
    def extractor(self):
        return SpecificationExtractor()

    @pytest.fixture
    def spec_resolver(self, category_specifications):
        from app.services.deterministic_extraction import SpecificationResolver
        return SpecificationResolver(category_specifications)

    @pytest.mark.asyncio
    async def test_extract_from_table(
        self, extractor, sample_parsed_html_product, spec_resolver, category_specifications
    ):
        table = sample_parsed_html_product.tables[0]
        specs = await extractor._extract_from_table(
            table, spec_resolver, category_specifications,
            sample_parsed_html_product, "https://example.com", uuid.uuid4()
        )

        assert len(specs) >= 3  # Size, Pressure Rating, Temperature Range, Body Material
        spec_names = [s.specification_name for s in specs]
        assert "Size" in spec_names
        assert "Pressure Rating" in spec_names
        assert "Temperature Range" in spec_names
        assert "Body Material" in spec_names

        # Check first spec
        size_spec = next(s for s in specs if s.specification_name == "Size")
        assert size_spec.value_observed == "2"
        assert size_spec.unit_observed == "inch"
        assert size_spec.confidence_level == "explicit"
        assert size_spec.match_type == "exact"

    @pytest.mark.asyncio
    async def test_parse_value_and_unit(self, extractor):
        value, unit = extractor._parse_value_and_unit("5.5 kW", "kW")
        assert value == "5.5"
        assert unit == "kW"

        value, unit = extractor._parse_value_and_unit("150 PSI", "PSI")
        assert value == "150"
        assert unit == "PSI"

        value, unit = extractor._parse_value_and_unit("Stainless Steel", "")
        assert value == "Stainless Steel"
        assert unit == ""

    @pytest.mark.asyncio
    async def test_find_label_column(self, extractor):
        headers = ["Parameter", "Value", "Unit"]
        assert extractor._find_label_column(headers) == 0

        headers = ["Specification", "Rating", "Units"]
        assert extractor._find_label_column(headers) == 0

        headers = ["Name", "Value"]
        assert extractor._find_label_column(headers) == 0

    @pytest.mark.asyncio
    async def test_find_value_column(self, extractor):
        headers = ["Parameter", "Value", "Unit"]
        assert extractor._find_value_column(headers) == 1

        headers = ["Spec", "Rating", "Units"]
        assert extractor._find_value_column(headers) == 1

    @pytest.mark.asyncio
    async def test_deduplicate_specifications(self, extractor):
        spec1 = ExtractedSpecification(
            specification_id=uuid.uuid4(),
            specification_name="Size",
            confidence=0.8,
        )
        spec2 = ExtractedSpecification(
            specification_id=spec1.specification_id,
            specification_name="Size",
            confidence=0.9,  # Higher confidence
        )
        spec3 = ExtractedSpecification(
            specification_id=uuid.uuid4(),
            specification_name="Pressure",
            confidence=0.7,
        )

        deduped = extractor._deduplicate_specifications([spec1, spec2, spec3])
        assert len(deduped) == 2
        # Should keep higher confidence for Size
        size_spec = next(s for s in deduped if s.specification_name == "Size")
        assert size_spec.confidence == 0.9


class TestProductExtractionResultSchemas:
    """Tests for product extraction result data structures."""

    def test_extracted_product(self):
        product = ExtractedProduct(
            name="Test Valve",
            category="Valves",
            model_number="TV-100",
            confidence=0.8,
        )
        assert product.name == "Test Valve"
        assert product.model_number == "TV-100"
        assert product.confidence == 0.8

    def test_extracted_specification(self):
        spec = ExtractedSpecification(
            specification_id=uuid.uuid4(),
            specification_name="Size",
            value_observed="2",
            unit_observed="inch",
            normalized_value="2",
            normalized_unit="inch",
            unit_resolved=True,
            datatype="number",
            confidence=0.9,
            confidence_level="explicit",
        )
        assert spec.specification_name == "Size"
        assert spec.unit_resolved is True
        assert spec.confidence_level == "explicit"

    def test_product_extraction_result(self):
        result = ProductExtractionResult(
            page_type="product_detail",
            products=[ExtractedProduct(name="Valve 1", confidence=0.8)],
            specifications=[ExtractedSpecification(specification_name="Size", confidence=0.9)],
            overall_confidence=0.85,
        )
        assert result.page_type == "product_detail"
        assert len(result.products) == 1
        assert result.overall_confidence == 0.85


if __name__ == "__main__":
    pytest.main([__file__, "-v"])