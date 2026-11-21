"""
Tests for CompanyInfoExtractor — Stage 2.5B.

Tests the LLM-assisted extraction of Company, Product, Role, and Factory
information from industrial website content.
"""

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.acquisition.html_parser import EvidenceRef, ParsedElementType, ParsedHTML
from app.extraction.company_extractor import (
    CompanyInfoExtractor,
    ExtractedCompany,
    ExtractedProduct,
    ExtractedRole,
    ExtractedFactory,
    ExtractionResult,
)
from app.services.nemotron_client import NemotronResponse, NemotronRequest


@pytest.fixture
def sample_parsed_html():
    """Create a sample ParsedHTML for testing."""
    from datetime import UTC, datetime
    parsed = ParsedHTML(
        url="https://example.com",
        content_hash="abc123",
        extracted_at=datetime.now(UTC),
    )
    # Add some basic content
    parsed.title = MagicMock()
    parsed.title.value = "Test Manufacturing Co - Industrial Valves"
    parsed.title.evidence = []
    parsed.title.confidence = 1.0

    parsed.meta_description = MagicMock()
    parsed.meta_description.value = "Leading manufacturer of industrial valves and flow control equipment"
    parsed.meta_description.evidence = []
    parsed.meta_description.confidence = 1.0

    # Add headings
    h1 = MagicMock()
    h1.value = "Industrial Valves and Flow Control"
    h1.evidence = []
    h1.confidence = 1.0
    parsed.headings.append(h1)

    # Add paragraphs
    p1 = MagicMock()
    p1.value = "We are a leading manufacturer of ball valves, gate valves, and butterfly valves for industrial applications."
    p1.evidence = []
    p1.confidence = 1.0
    parsed.paragraphs.append(p1)

    # Add schema.org structured data
    from app.acquisition.html_parser import SchemaOrgRecord
    org_record = SchemaOrgRecord(
        id="org1",
        types=["Organization"],
        properties={
            "name": "Test Manufacturing Co",
            "description": "Industrial valve manufacturer",
            "url": "https://example.com",
        },
        raw_json={},
        evidence=[],
    )
    parsed.schema_org.append(org_record)

    return parsed


@pytest.fixture
def mock_nemotron_response():
    """Create a mock Nemotron response for testing."""
    response = MagicMock(spec=type("NemotronResponse", (), {}))
    response.page_type = "company_overview"
    response.company = MagicMock()
    response.company.name = "Test Manufacturing Co"
    response.company.legal_name = "Test Manufacturing Co Pvt Ltd"
    response.company.description = "Leading manufacturer of industrial valves"
    response.company.website = "https://example.com"
    response.company.domain = "example.com"
    response.company.industry = "Manufacturing"
    response.company.business_type = "manufacturer"
    response.company.year_established = 1995
    response.company.employee_count_range = "100-500"
    response.company.headquarters_address = "123 Industrial Way"
    response.company.headquarters_city = "Pune"
    response.company.headquarters_state = "Maharashtra"
    response.company.headquarters_country = "India"
    response.company.phone = "+91-20-12345678"
    response.company.email = "info@example.com"
    response.company.capabilities = ["CNC Machining", "Injection Molding", "Forging"]
    response.company.certifications = ["ISO 9001", "ISO 14001", "CE"]
    response.company.confidence = 0.9
    response.products = [
        MagicMock(
            name="Ball Valve Series 100",
            category="Valves",
            product_family="Ball Valves",
            description="High-pressure ball valve for industrial use",
            model_or_sku="BV-100",
            specifications=[
                {"spec_name": "Size", "value": "2 inch", "unit": "inch", "confidence": "explicit"},
                {"spec_name": "Pressure Rating", "value": "150", "unit": "PSI", "confidence": "explicit"},
            ],
            category_id=None,
            confidence=0.85,
        ),
        MagicMock(
            name="Gate Valve Series 200",
            category="Valves",
            product_family="Gate Valves",
            description="Rising stem gate valve",
            model_or_sku="GV-200",
            specifications=[
                {"spec_name": "Size", "value": "3 inch", "unit": "inch", "confidence": "explicit"},
                {"spec_name": "Pressure Rating", "value": "300", "unit": "PSI", "confidence": "explicit"},
            ],
            category_id=None,
            confidence=0.8,
        ),
    ]
    response.roles = [
        MagicMock(
            product_name="Ball Valve Series 100",
            role="manufacturer",
            moq="10 units",
            lead_time="4 weeks",
            capacity="1000 units/month",
            country="India",
            confidence=0.85,
        ),
    ]
    response.factories = [
        MagicMock(
            name="Pune Manufacturing Plant",
            address="123 Industrial Area",
            city="Pune",
            state="Maharashtra",
            country="India",
            capabilities=["CNC Machining", "Forging"],
            certifications=["ISO 9001"],
            processes=["CNC Machining", "Forging"],
            confidence=0.8,
        ),
    ]
    response.overall_confidence = 0.85
    response.warnings = []
    response.errors = []
    return response


class TestCompanyInfoExtractor:
    """Tests for CompanyInfoExtractor."""

    @pytest.fixture
    def extractor(self):
        """Create a CompanyInfoExtractor instance."""
        return CompanyInfoExtractor()

    @pytest.mark.asyncio
    async def test_extractor_initialization(self, extractor):
        """Test that extractor initializes correctly."""
        assert extractor is not None
        assert extractor.evidence_associator is not None
        assert extractor.normalizer is not None

    @pytest.mark.asyncio
    async def test_build_extraction_context(self, extractor, sample_parsed_html):
        """Test building extraction context from parsed HTML."""
        context = extractor._build_extraction_context(sample_parsed_html)
        assert "Test Manufacturing Co" in context
        assert "Industrial Valves" in context
        assert "ball valves" in context.lower()
        assert "CNC Machining" not in context  # Not in the sample

    @pytest.mark.asyncio
    async def test_build_extraction_request(self, extractor):
        """Test building Nemotron extraction request."""
        context = "Test content for extraction"
        request = extractor._build_extraction_request(
            context=context,
            source_url="https://example.com",
            page_type="company_overview",
            category_specifications=None,
        )
        assert isinstance(request, NemotronRequest)
        assert context in request.text
        assert "https://example.com" in request.text
        assert "company_overview" in request.text
        assert request.existing_requirement is None

    @pytest.mark.asyncio
    async def test_parse_nemotron_response(
        self, extractor, mock_nemotron_response
    ):
        """Test parsing Nemotron response into ExtractionResult."""
        parsed = MagicMock()
        result = extractor._parse_nemotron_response(
            mock_nemotron_response, parsed, None
        )
        assert isinstance(result, ExtractionResult)
        assert result.page_type == "company_overview"
        assert result.company is not None
        assert result.company.name == "Test Manufacturing Co"
        assert len(result.products) == 2
        assert len(result.roles) == 1
        assert len(result.factories) == 1
        assert result.overall_confidence == 0.85

    @pytest.mark.asyncio
    async def test_normalize_company(self, extractor):
        """Test company normalization with taxonomy mapping."""
        company = ExtractedCompany(
            name="Test Co",
            capabilities=["CNC Machining", "Custom Process"],
            certifications=["ISO 9001", "Custom Cert"],
            confidence=0.8,
        )
        parsed = MagicMock()
        normalized = await extractor._normalize_company(company, parsed)
        assert "CNC Machining" in normalized.capabilities
        assert "ISO 9001" in normalized.certifications

    @pytest.mark.asyncio
    async def test_normalize_role(self, extractor):
        """Test role normalization to valid enum values."""
        # Test valid role
        role = ExtractedRole(role="manufacturer", confidence=0.8)
        normalized = extractor._normalize_role(role)
        assert normalized.role == "manufacturer"

        # Test role normalization
        role = ExtractedRole(role="Manufacturer", confidence=0.8)
        normalized = extractor._normalize_role(role)
        assert normalized.role == "manufacturer"

        # Test invalid role
        role = ExtractedRole(role="invalid_role", confidence=0.8)
        normalized = extractor._normalize_role(role)
        assert normalized.role is None

    @pytest.mark.asyncio
    async def test_calculate_overall_confidence(self, extractor):
        """Test overall confidence calculation."""
        result = ExtractionResult(
            page_type="company_overview",
            company=ExtractedCompany(confidence=0.9),
            products=[ExtractedProduct(confidence=0.8), ExtractedProduct(confidence=0.7)],
            roles=[ExtractedRole(confidence=0.8)],
            factories=[ExtractedFactory(confidence=0.8)],
        )
        confidence = extractor._calculate_overall_confidence(result)
        expected = (0.9 + 0.8 + 0.7 + 0.8 + 0.8) / 5
        assert abs(confidence - expected) < 0.01

    @pytest.mark.asyncio
    async def test_extract_deterministic(self, extractor, sample_parsed_html):
        """Test deterministic fallback extraction."""
        result = await extractor._extract_deterministic(
            sample_parsed_html,
            "https://example.com",
            "company_overview",
            None,
        )
        assert isinstance(result, ExtractionResult)
        assert result.company is not None
        assert result.company.name == "Test Manufacturing Co"

    @pytest.mark.asyncio
    async def test_normalize_product(self, extractor):
        """Test product specification normalization."""
        product = ExtractedProduct(
            name="Test Valve",
            specifications=[
                {"spec_name": "Size", "value": "2 inch", "unit": "inch", "confidence": "explicit"},
                {"spec_name": "Pressure", "value": "150", "unit": "PSI", "confidence": "explicit"},
            ],
            confidence=0.8,
        )
        normalized = await extractor._normalize_product(product, None, None)
        assert len(normalized.specifications) == 2
        assert normalized.specifications[0]["spec_name"] == "Size"
        assert normalized.specifications[0]["value"] == "2 inch"

    @pytest.mark.asyncio
    async def test_normalize_factory(self, extractor):
        """Test factory normalization."""
        factory = ExtractedFactory(
            name="Test Factory",
            capabilities=["CNC Machining", "Custom Process"],
            certifications=["ISO 9001", "Custom Cert"],
            processes=["CNC Machining", "Custom Process"],
            confidence=0.8,
        )
        parsed = MagicMock()
        normalized = await extractor._normalize_factory(factory, parsed)
        assert "CNC Machining" in normalized.capabilities
        assert "ISO 9001" in normalized.certifications
        assert "CNC Machining" in normalized.processes

    @pytest.mark.asyncio
    async def test_calculate_overall_confidence_empty(self, extractor):
        """Test overall confidence with no entities."""
        result = ExtractionResult(page_type="other_industrial")
        confidence = extractor._calculate_overall_confidence(result)
        assert confidence == 0.0


class TestExtractionResultSchemas:
    """Tests for extraction result Pydantic schemas."""

    def test_extracted_company_response(self):
        """Test ExtractedCompanyResponse schema."""
        from app.schemas.extraction import ExtractedCompanyResponse
        company = ExtractedCompanyResponse(
            name="Test Co",
            confidence=0.8,
            capabilities=["CNC Machining"],
        )
        assert company.name == "Test Co"
        assert company.confidence == 0.8
        assert "CNC Machining" in company.capabilities

    def test_extracted_product_response(self):
        """Test ExtractedProductResponse schema."""
        from app.schemas.extraction import ExtractedProductResponse, ExtractedProductSpecBase
        spec = ExtractedProductSpecBase(spec_name="Size", value="2 inch", unit="inch")
        product = ExtractedProductResponse(
            name="Test Valve",
            specifications=[spec],
            confidence=0.8,
        )
        assert product.name == "Test Valve"
        assert len(product.specifications) == 1
        assert product.specifications[0].spec_name == "Size"

    def test_extracted_role_response(self):
        """Test ExtractedRoleResponse schema."""
        from app.schemas.extraction import ExtractedRoleResponse
        role = ExtractedRoleResponse(
            role="manufacturer",
            moq="10 units",
            confidence=0.8,
        )
        assert role.role == "manufacturer"
        assert role.moq == "10 units"

    def test_extracted_factory_response(self):
        """Test ExtractedFactoryResponse schema."""
        from app.schemas.extraction import ExtractedFactoryResponse
        factory = ExtractedFactoryResponse(
            name="Test Factory",
            capabilities=["CNC Machining"],
            confidence=0.8,
        )
        assert factory.name == "Test Factory"
        assert "CNC Machining" in factory.capabilities

    def test_extraction_result_response(self):
        """Test ExtractionResultResponse schema."""
        from app.schemas.extraction import ExtractionResultResponse, ExtractedCompanyResponse
        company = ExtractedCompanyResponse(name="Test Co", confidence=0.8)
        result = ExtractionResultResponse(
            page_type="company_overview",
            company=company,
            overall_confidence=0.8,
        )
        assert result.page_type == "company_overview"
        assert result.company is not None
        assert result.overall_confidence == 0.8


class TestExtractionJobSchemas:
    """Tests for updated extraction job schemas."""

    def test_extraction_job_response_with_result(self):
        """Test ExtractionJobResponse with extraction_result."""
        from app.schemas.extraction import ExtractionJobResponse
        import uuid
        from datetime import datetime

        job = ExtractionJobResponse(
            id=uuid.uuid4(),
            raw_observation_id=uuid.uuid4(),
            extraction_version="2.5.0-deterministic-v1",
            status="succeeded",
            company_count=1,
            product_count=2,
            extraction_result={"company": {"name": "Test Co"}, "products": []},
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        assert job.extraction_result is not None
        assert job.extraction_result["company"]["name"] == "Test Co"

    def test_extraction_result_response(self):
        """Test ExtractionResultResponse schema."""
        from app.schemas.extraction import ExtractionResultResponse, ExtractedCompanyResponse
        company = ExtractedCompanyResponse(name="Test Co", confidence=0.8)
        result = ExtractionResultResponse(
            page_type="company_overview",
            company=company,
            overall_confidence=0.85,
        )
        assert result.company is not None
        assert result.overall_confidence == 0.85


if __name__ == "__main__":
    pytest.main([__file__, "-v"])