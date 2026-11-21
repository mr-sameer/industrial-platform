"""
CompanyInfoExtractor — Stage 2.5B.

LLM-assisted extraction of Company, Product, Role, and Factory information
from industrial website content. Uses Nemotron with structured JSON output
and deterministic validation layer.

Integrates with existing EvidenceAssociator, SpecificationResolver, and
IndustrialNormalizer for evidence tracking and taxonomy normalization.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.acquisition.html_parser import EvidenceRef, ParsedHTML
from app.core.config import get_settings
from app.extraction.evidence import EvidenceAssociator, CompanyFieldEvidence, ProductSpecEvidence
from app.services.deterministic_extraction import SpecificationResolver
from app.extraction.normalizer import IndustrialNormalizer, NormalizedValue, TaxonomyMapping
from app.models.product_specification import SpecificationDataType
from app.services.nemotron_client import NemotronClient, NemotronConfig, NemotronRequest, NemotronResponse

logger = logging.getLogger(__name__)


# =============================================================================
# Extraction Result Data Structures
# =============================================================================

@dataclass(frozen=True)
class ExtractedCompany:
    """Extracted company information."""
    name: str | None = None
    legal_name: str | None = None
    description: str | None = None
    website: str | None = None
    domain: str | None = None
    industry: str | None = None
    business_type: str | None = None
    year_established: int | None = None
    employee_count_range: str | None = None
    headquarters_address: str | None = None
    headquarters_city: str | None = None
    headquarters_state: str | None = None
    headquarters_country: str | None = None
    phone: str | None = None
    email: str | None = None
    capabilities: list[str] = field(default_factory=list)
    certifications: list[str] = field(default_factory=list)
    confidence: float = 0.0
    evidence_refs: list[EvidenceRef] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedProduct:
    """Extracted product information."""
    name: str | None = None
    category: str | None = None
    product_family: str | None = None
    description: str | None = None
    model_or_sku: str | None = None
    specifications: list[dict] = field(default_factory=list)  # spec_id, value, unit, confidence
    category_id: uuid.UUID | None = None
    confidence: float = 0.0
    evidence_refs: list[EvidenceRef] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedRole:
    """Extracted company role for a product."""
    product_name: str | None = None
    role: str | None = None  # manufacturer, supplier, distributor, exporter, service_provider
    moq: str | None = None
    lead_time: str | None = None
    capacity: str | None = None
    country: str | None = None
    confidence: float = 0.0
    evidence_refs: list[EvidenceRef] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedFactory:
    """Extracted factory information."""
    name: str | None = None
    address: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    capabilities: list[str] = field(default_factory=list)
    certifications: list[str] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    confidence: float = 0.0
    evidence_refs: list[EvidenceRef] = field(default_factory=list)


@dataclass
class ExtractionResult:
    """Complete extraction result for a page."""
    page_type: str
    company: ExtractedCompany | None = None
    products: list[ExtractedProduct] = field(default_factory=list)
    roles: list[ExtractedRole] = field(default_factory=list)
    factories: list[ExtractedFactory] = field(default_factory=list)
    overall_confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# =============================================================================
# CompanyInfoExtractor
# =============================================================================

class CompanyInfoExtractor:
    """
    LLM-assisted extraction of industrial intelligence from website content.
    
    Uses Nemotron for structured extraction with deterministic validation layer.
    Integrates with existing EvidenceAssociator, SpecificationResolver, and
    IndustrialNormalizer for evidence tracking and taxonomy normalization.
    """
    
    # System prompt for company/product extraction from industrial websites
    SYSTEM_PROMPT = """You are an industrial intelligence extractor that extracts structured company, product, and factory information from industrial website content.

Output ONLY a single valid JSON object. No markdown, no extra text, no explanation.

The JSON object must have exactly these fields:
- page_type: "company_overview" | "product_catalog" | "product_detail" | "datasheet" | "capabilities" | "certifications" | "applications" | "contact" | "other_industrial" | "non_industrial"
- company: {
    "name": "string|null",
    "legal_name": "string|null",
    "description": "string|null",
    "website": "string|null",
    "domain": "string|null",
    "industry": "string|null",
    "business_type": "manufacturer|trader|both|null",
    "year_established": "integer|null",
    "employee_count_range": "string|null",
    "headquarters_address": "string|null",
    "headquarters_city": "string|null",
    "headquarters_state": "string|null",
    "headquarters_country": "string|null",
    "phone": "string|null",
    "email": "string|null",
    "capabilities": ["string",...],
    "certifications": ["string",...],
    "confidence": 0.0
  }
- products: [{
    "name": "string|null",
    "category": "string|null",
    "product_family": "string|null",
    "description": "string|null",
    "model_or_sku": "string|null",
    "specifications": [{"spec_name": "string", "value": "string", "unit": "string|null", "confidence": "explicit|inferred|ambiguous|missing"}],
    "category_id": "uuid|null",
    "confidence": 0.0
  }]
- roles: [{
    "product_name": "string|null",
    "role": "manufacturer|supplier|distributor|exporter|service_provider|null",
    "moq": "string|null",
    "lead_time": "string|null",
    "capacity": "string|null",
    "country": "string|null",
    "confidence": 0.0
  }]
- factories: [{
    "name": "string|null",
    "address": "string|null",
    "city": "string|null",
    "state": "string|null",
    "country": "string|null",
    "capabilities": ["string",...],
    "certifications": ["string",...],
    "processes": ["string",...],
    "confidence": 0.0
  }]
- overall_confidence: 0.0
- warnings: ["string"]
- errors: ["string"]

Rules:
- Use "explicit" confidence when information is directly stated on the page
- Use "inferred" confidence when strongly implied by context
- Use "ambiguous" when mentioned but unclear
- Use null for missing values
- Only extract information actually present on the page - never hallucinate
- For capabilities/processes/certifications: use standard industrial terminology
- Map capabilities to standard manufacturing process names (e.g., "CNC Machining", "Injection Molding", "Forging")
- For certifications: use standard names (ISO 9001, ISO 14001, CE, UL, etc.)
- Never fabricate information - if not found, return null
- confidence values: 0.0 to 1.0"""

    def __init__(self):
        self.settings = get_settings()
        self.evidence_associator = EvidenceAssociator()
        self.normalizer = IndustrialNormalizer()
        self._nemotron_client: NemotronClient | None = None
        
    def _get_nemotron_client(self) -> NemotronClient | None:
        """Get or create Nemotron client."""
        if self._nemotron_client is None:
            if not self.settings.enable_nemotron_extraction:
                logger.warning("Nemotron extraction is disabled")
                return None
            if not self.settings.nemotron_api_key:
                logger.warning("NEMOTRON_API_KEY not configured")
                return None
            self._nemotron_client = NemotronClient(NemotronConfig(
                api_key=self.settings.nemotron_api_key,
                base_url=self.settings.nemotron_base_url,
                model=self.settings.nemotron_model,
                timeout_seconds=self.settings.nemotron_timeout_seconds,
            ))
        return self._nemotron_client

    async def extract_from_parsed_html(
        self,
        parsed: ParsedHTML,
        source_url: str,
        page_type: str | None = None,
        category_specifications: list[dict] | None = None,
    ) -> ExtractionResult:
        """
        Extract company, product, role, and factory information from parsed HTML.
        
        Args:
            parsed: ParsedHTML from HTMLParser with evidence refs
            source_url: Original source URL
            page_type: Optional pre-classified page type
            category_specifications: Category specifications for product spec validation
            
        Returns:
            ExtractionResult with extracted entities and evidence
        """
        # Determine page type if not provided
        if page_type is None:
            from app.extraction.classifier import IndustrialContentClassifier, PageType
            classifier = IndustrialContentClassifier()
            classification = classifier.classify(parsed)
            if not classification.is_industrial:
                return ExtractionResult(
                    page_type="non_industrial",
                    overall_confidence=0.0,
                    warnings=["Page classified as non-industrial"],
                )
            page_type = classification.page_types[0].value if classification.page_types else "other_industrial"
        
        # Get Nemotron client
        nemotron_client = self._get_nemotron_client()
        
        if nemotron_client is None:
            # Fall back to deterministic extraction only
            return await self._extract_deterministic(parsed, source_url, page_type, category_specifications)
        
        # Build context from parsed HTML for Nemotron
        context = self._build_extraction_context(parsed)
        
        # Build extraction request
        request = self._build_extraction_request(
            context=context,
            source_url=source_url,
            page_type=page_type,
            category_specifications=category_specifications,
        )
        
        # Call Nemotron
        try:
            nemotron_response = await nemotron_client.extract(request)
        except Exception as e:
            logger.warning(f"Nemotron extraction failed: {e}")
            return await self._extract_deterministic(parsed, source_url, page_type, category_specifications)
        
        # Parse and validate Nemotron response
        extraction_result = self._parse_nemotron_response(
            nemotron_response,
            parsed,
            category_specifications,
        )
        
        # Apply deterministic validation and normalization
        validated_result = await self._validate_and_normalize(
            extraction_result,
            parsed,
            category_specifications,
        )
        
        return validated_result

    def _build_extraction_context(self, parsed: ParsedHTML) -> str:
        """Build text context from parsed HTML for LLM extraction."""
        parts = []
        
        # Title and meta
        if parsed.title and parsed.title.value:
            parts.append(f"Title: {parsed.title.value}")
        if parsed.meta_description and parsed.meta_description.value:
            parts.append(f"Description: {parsed.meta_description.value}")
        
        # Schema.org structured data
        for record in parsed.schema_org:
            if record.types:
                parts.append(f"Schema.org type: {', '.join(record.types)}")
            if record.properties:
                for k, v in record.properties.items():
                    if isinstance(v, str):
                        parts.append(f"{k}: {v}")
        
        # Headings
        for h in parsed.headings:
            if h.value:
                parts.append(f"Heading: {h.value}")
        
        # Paragraphs (limit to first 20)
        for i, p in enumerate(parsed.paragraphs[:20]):
            if p.value:
                parts.append(f"Paragraph: {p.value}")
        
        # Tables (specifications)
        for table in parsed.tables:
            if table.headers and table.rows:
                parts.append(f"Table headers: {', '.join(table.headers)}")
                for row in table.rows[:10]:
                    parts.append(f"Table row: {', '.join(row)}")
        
        # Main text (truncated)
        if parsed.main_text and parsed.main_text.value:
            text = parsed.main_text.value[:5000]
            parts.append(f"Main text: {text}")
        
        return "\n\n".join(parts)

    def _build_extraction_request(
        self,
        context: str,
        source_url: str,
        page_type: str,
        category_specifications: list[dict] | None,
    ) -> NemotronRequest:
        """Build Nemotron extraction request."""
        # Build specification context for the LLM
        spec_context = ""
        if category_specifications:
            spec_lines = []
            for spec in category_specifications:
                spec_lines.append(f"- {spec.get('name', '')}: {spec.get('unit', '')} ({spec.get('datatype', '')})")
            spec_context = f"\n\nAvailable specifications for this category:\n" + "\n".join(spec_lines)
        
        user_content = f"""Source URL: {source_url}
Page Type: {page_type}
{spec_context}

Content:
{context}"""
        
        return NemotronRequest(
            text=user_content,
            existing_requirement=None,
        )

    def _parse_nemotron_response(
        self,
        response: NemotronResponse,
        parsed: ParsedHTML,
        category_specifications: list[dict] | None,
    ) -> ExtractionResult:
        """Parse Nemotron response into structured ExtractionResult."""
        raw_data = self._nemotron_response_to_dict(response)
        
        result = ExtractionResult(
            page_type=raw_data.get("page_type", "other_industrial"),
            overall_confidence=raw_data.get("overall_confidence", 0.0),
            warnings=raw_data.get("warnings", []),
            errors=raw_data.get("errors", []),
        )
        
        # Parse company
        if raw_data.get("company"):
            company_data = raw_data["company"]
            result.company = ExtractedCompany(
                name=company_data.get("name"),
                legal_name=company_data.get("legal_name"),
                description=company_data.get("description"),
                website=company_data.get("website"),
                domain=company_data.get("domain"),
                industry=company_data.get("industry"),
                business_type=company_data.get("business_type"),
                year_established=company_data.get("year_established"),
                employee_count_range=company_data.get("employee_count_range"),
                headquarters_address=company_data.get("headquarters_address"),
                headquarters_city=company_data.get("headquarters_city"),
                headquarters_state=company_data.get("headquarters_state"),
                headquarters_country=company_data.get("headquarters_country"),
                phone=company_data.get("phone"),
                email=company_data.get("email"),
                capabilities=company_data.get("capabilities", []),
                certifications=company_data.get("certifications", []),
                confidence=company_data.get("confidence", 0.0),
            )
        
        # Parse products
        for prod_data in raw_data.get("products", []):
            result.products.append(ExtractedProduct(
                name=prod_data.get("name"),
                category=prod_data.get("category"),
                product_family=prod_data.get("product_family"),
                description=prod_data.get("description"),
                model_or_sku=prod_data.get("model_or_sku"),
                specifications=prod_data.get("specifications", []),
                category_id=prod_data.get("category_id"),
                confidence=prod_data.get("confidence", 0.0),
            ))
        
        # Parse roles
        for role_data in raw_data.get("roles", []):
            result.roles.append(ExtractedRole(
                product_name=role_data.get("product_name"),
                role=role_data.get("role"),
                moq=role_data.get("moq"),
                lead_time=role_data.get("lead_time"),
                capacity=role_data.get("capacity"),
                country=role_data.get("country"),
                confidence=role_data.get("confidence", 0.0),
            ))
        
        # Parse factories
        for factory_data in raw_data.get("factories", []):
            result.factories.append(ExtractedFactory(
                name=factory_data.get("name"),
                address=factory_data.get("address"),
                city=factory_data.get("city"),
                state=factory_data.get("state"),
                country=factory_data.get("country"),
                capabilities=factory_data.get("capabilities", []),
                certifications=factory_data.get("certifications", []),
                processes=factory_data.get("processes", []),
                confidence=factory_data.get("confidence", 0.0),
            ))
        
        return result

    def _nemotron_response_to_dict(self, response: NemotronResponse) -> dict:
        """Convert NemotronResponse to dict."""
        return {
            "page_type": getattr(response, "page_type", "other_industrial"),
            "company": self._field_to_dict(response.company) if hasattr(response, "company") else None,
            "products": [self._product_to_dict(p) for p in getattr(response, "products", [])],
            "roles": [self._role_to_dict(r) for r in getattr(response, "roles", [])],
            "factories": [self._factory_to_dict(f) for f in getattr(response, "factories", [])],
            "overall_confidence": getattr(response, "overall_confidence", 0.0),
            "warnings": getattr(response, "warnings", []),
            "errors": getattr(response, "errors", []),
        }

    def _field_to_dict(self, obj: Any) -> dict | None:
        """Convert object to dict."""
        if obj is None:
            return None
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if v is not None}
        return None

    def _product_to_dict(self, obj: Any) -> dict:
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if v is not None}
        return {}

    def _role_to_dict(self, obj: Any) -> dict:
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if v is not None}
        return {}

    def _factory_to_dict(self, obj: Any) -> dict:
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if v is not None}
        return {}

    async def _validate_and_normalize(
        self,
        result: ExtractionResult,
        parsed: ParsedHTML,
        category_specifications: list[dict] | None,
    ) -> ExtractionResult:
        """Apply deterministic validation and normalization to extraction result."""
        # Create specification resolver if specs available
        resolver = None
        if category_specifications:
            resolver = SpecificationResolver(category_specifications)
        
        # Validate and normalize company capabilities
        if result.company:
            result.company = await self._normalize_company(result.company, parsed)
        
        # Validate and normalize products
        normalized_products = []
        for product in result.products:
            normalized = await self._normalize_product(product, category_specifications, resolver)
            normalized_products.append(normalized)
        result.products = normalized_products
        
        # Validate roles
        normalized_roles = []
        for role in result.roles:
            normalized = self._normalize_role(role)
            normalized_roles.append(normalized)
        result.roles = normalized_roles
        
        # Validate factories
        normalized_factories = []
        for factory in result.factories:
            normalized = await self._normalize_factory(factory, parsed)
            normalized_factories.append(normalized)
        result.factories = normalized_factories
        
        # Recalculate overall confidence
        result.overall_confidence = self._calculate_overall_confidence(result)
        
        return result

    async def _normalize_company(self, company: ExtractedCompany, parsed: ParsedHTML) -> ExtractedCompany:
        """Normalize company fields using taxonomies and evidence."""
        # Normalize industry to taxonomy
        if company.industry:
            mapping = self.normalizer.map_to_taxonomy(company.industry, "industry")
            if mapping.matched_name:
                # Update with canonical name
                pass  # Keep original but could normalize
        
        # Map capabilities to manufacturing processes taxonomy
        normalized_capabilities = []
        for cap in company.capabilities:
            mapping = self.normalizer.map_to_taxonomy(cap, "process")
            if mapping.matched_name:
                normalized_capabilities.append(mapping.matched_name)
            else:
                normalized_capabilities.append(cap)
        
        # Normalize certifications
        normalized_certs = []
        for cert in company.certifications:
            mapping = self.normalizer.map_to_taxonomy(cert, "certification")
            if mapping.matched_name:
                normalized_certs.append(mapping.matched_name)
            else:
                normalized_certs.append(cert)
        
        company_dict = {k: v for k, v in company.__dict__.items() if k not in ('capabilities', 'certifications')}
        return ExtractedCompany(
            **company_dict,
            capabilities=normalized_capabilities,
            certifications=normalized_certs,
        )

    async def _normalize_product(
        self,
        product: ExtractedProduct,
        category_specifications: list[dict] | None,
        resolver: SpecificationResolver | None,
    ) -> ExtractedProduct:
        """Normalize product specifications using resolver."""
        normalized_specs = []
        for spec in product.specifications:
            spec_name = spec.get("spec_name", "")
            value = spec.get("value", "")
            unit = spec.get("unit")
            confidence = spec.get("confidence", "inferred")
            
            # Resolve specification name to ID
            spec_id = None
            if resolver and spec_name:
                resolved_id = resolver.resolve(spec_name)
                if resolved_id:
                    spec_id = str(resolved_id)
            
            # Normalize value and unit
            normalized = self.normalizer.normalize_specification_value(value, unit, SpecificationDataType.NUMBER)
            
            normalized_specs.append({
                "spec_id": spec_id,
                "spec_name": spec_name,
                "value": normalized.normalized_value or value,
                "unit": normalized.normalized_unit or unit,
                "confidence": confidence,
                "unit_resolved": normalized.unit_resolved,
            })
        
        product_dict = {k: v for k, v in product.__dict__.items() if k != 'specifications'}
        return ExtractedProduct(
            **product_dict,
            specifications=normalized_specs,
        )

    def _normalize_role(self, role: ExtractedRole) -> ExtractedRole:
        """Normalize role to valid enum values."""
        valid_roles = {"manufacturer", "supplier", "distributor", "exporter", "service_provider"}
        role_value = role.role
        if role_value and role_value not in valid_roles:
            # Try to map common variations
            role_lower = role_value.lower()
            if "manufactur" in role_lower:
                role_value = "manufacturer"
            elif "suppl" in role_lower:
                role_value = "supplier"
            elif "distribut" in role_lower:
                role_value = "distributor"
            elif "export" in role_lower:
                role_value = "exporter"
            elif "service" in role_lower:
                role_value = "service_provider"
            else:
                role_value = None
        
        role_dict = {k: v for k, v in role.__dict__.items() if k != 'role'}
        return ExtractedRole(
            **role_dict,
            role=role_value,
        )

    async def _normalize_factory(self, factory: ExtractedFactory, parsed: ParsedHTML) -> ExtractedFactory:
        """Normalize factory fields using taxonomies."""
        normalized_capabilities = []
        for cap in factory.capabilities:
            mapping = self.normalizer.map_to_taxonomy(cap, "process")
            if mapping.matched_name:
                normalized_capabilities.append(mapping.matched_name)
            else:
                normalized_capabilities.append(cap)
        
        normalized_certs = []
        for cert in factory.certifications:
            mapping = self.normalizer.map_to_taxonomy(cert, "certification")
            if mapping.matched_name:
                normalized_certs.append(mapping.matched_name)
            else:
                normalized_certs.append(cert)
        
        normalized_processes = []
        for proc in factory.processes:
            mapping = self.normalizer.map_to_taxonomy(proc, "process")
            if mapping.matched_name:
                normalized_processes.append(mapping.matched_name)
            else:
                normalized_processes.append(proc)
        
        # Create a new dict with updated values
        factory_dict = {k: v for k, v in factory.__dict__.items() if k not in ('capabilities', 'certifications', 'processes')}
        return ExtractedFactory(
            **factory_dict,
            capabilities=normalized_capabilities,
            certifications=normalized_certs,
            processes=normalized_processes,
        )

    def _normalize_role(self, role: ExtractedRole) -> ExtractedRole:
        """Normalize role to valid enum values."""
        valid_roles = {"manufacturer", "supplier", "distributor", "exporter", "service_provider"}
        role_value = role.role
        if role_value and role_value not in valid_roles:
            role_lower = role_value.lower()
            if "manufactur" in role_lower:
                role_value = "manufacturer"
            elif "suppl" in role_lower:
                role_value = "supplier"
            elif "distribut" in role_lower:
                role_value = "distributor"
            elif "export" in role_lower:
                role_value = "exporter"
            elif "service" in role_lower:
                role_value = "service_provider"
            else:
                role_value = None
        
        role_dict = {k: v for k, v in role.__dict__.items() if k != 'role'}
        return ExtractedRole(
            **role_dict,
            role=role_value,
        )

    def _calculate_overall_confidence(self, result: ExtractionResult) -> float:
        """Calculate overall confidence from all extracted entities."""
        confidences = []
        
        if result.company:
            confidences.append(result.company.confidence)
        for p in result.products:
            confidences.append(p.confidence)
        for r in result.roles:
            confidences.append(r.confidence)
        for f in result.factories:
            confidences.append(f.confidence)
        
        if not confidences:
            return 0.0
        return sum(confidences) / len(confidences)

    async def _extract_deterministic(
        self,
        parsed: ParsedHTML,
        source_url: str,
        page_type: str,
        category_specifications: list[dict] | None,
    ) -> ExtractionResult:
        """Fallback deterministic extraction when Nemotron unavailable."""
        # Use existing classifier and structured data extraction
        result = ExtractionResult(page_type=page_type, warnings=["Nemotron unavailable, using deterministic extraction only"])
        
        # Extract from schema.org structured data
        for record in parsed.schema_org:
            if "Organization" in record.types or "Corporation" in record.types:
                props = record.properties
                result.company = ExtractedCompany(
                    name=props.get("name"),
                    legal_name=props.get("legalName"),
                    description=props.get("description"),
                    website=props.get("url"),
                    industry=props.get("industry"),
                    confidence=0.5,
                )
            elif "Product" in record.types:
                props = record.properties
                product = ExtractedProduct(
                    name=props.get("name"),
                    category=props.get("category"),
                    description=props.get("description"),
                    model_or_sku=props.get("sku") or props.get("mpn"),
                    confidence=0.5,
                )
                result.products.append(product)
        
        result.overall_confidence = self._calculate_overall_confidence(result)
        return result


# =============================================================================
# Module Exports
# =============================================================================

__all__ = [
    "CompanyInfoExtractor",
    "ExtractedCompany",
    "ExtractedProduct",
    "ExtractedRole",
    "ExtractedFactory",
    "ExtractionResult",
]

logger = logging.getLogger(__name__)