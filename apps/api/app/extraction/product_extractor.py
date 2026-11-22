"""
ProductExtractor & SpecificationExtractor — Stage 2.5C.

Structured extraction of industrial products and technical specifications
from website content. Uses LLM-assisted extraction with deterministic
validation layer, integrating with existing EvidenceAssociator,
SpecificationResolver, and IndustrialNormalizer infrastructure.

Key principles:
- Every extracted claim retains source evidence (URL, RawObservation, text location)
- Deterministic schema validation via SpecificationResolver
- Taxonomy and specification normalization without losing original values
- No fabricated specifications — only extract what is present in source
- No automatic VERIFIED status based on LLM output
- Keep extracted claims distinct from human-reviewed/verified facts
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
from app.extraction.evidence import EvidenceAssociator, ProductSpecEvidence
from app.services.deterministic_extraction import SpecificationResolver
from app.extraction.normalizer import IndustrialNormalizer, NormalizedValue, SpecificationDataType
from app.models.product_specification import SpecificationDataType as ModelSpecificationDataType
from app.services.nemotron_client import NemotronClient, NemotronConfig, NemotronRequest

logger = logging.getLogger(__name__)


# =============================================================================
# Data Structures for Extracted Products & Specifications
# =============================================================================

@dataclass(frozen=True)
class ExtractedProduct:
    """Extracted product information from industrial source."""
    name: str | None = None
    category: str | None = None
    product_family: str | None = None
    description: str | None = None
    model_number: str | None = None
    part_number: str | None = None
    specifications: list[dict] = field(default_factory=list)  # spec_id, value, unit, confidence, original_value, original_unit
    category_id: uuid.UUID | None = None
    confidence: float = 0.0
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    source_url: str | None = None
    raw_observation_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ExtractedSpecification:
    """Extracted technical specification with full provenance."""
    specification_id: uuid.UUID | None = None
    specification_name: str | None = None
    value_observed: str | None = None
    unit_observed: str | None = None
    normalized_value: str | None = None
    normalized_unit: str | None = None
    unit_resolved: bool = False
    datatype: str | None = None
    confidence: float = 0.0  # 0.0 to 1.0
    confidence_level: str = "inferred"  # explicit, inferred, ambiguous, missing
    match_type: str = "exact"  # exact, alias, fuzzy
    extraction_rule: str = "text"  # numeric_with_unit, range, enum_exact, text, boolean
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    page: int = 1
    snippet: str = ""
    ambiguous: bool = False
    source_url: str | None = None
    raw_observation_id: uuid.UUID | None = None


@dataclass
class ProductExtractionResult:
    """Complete product extraction result for a page."""
    page_type: str
    products: list[ExtractedProduct] = field(default_factory=list)
    specifications: list[ExtractedSpecification] = field(default_factory=list)
    overall_confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# =============================================================================
# ProductExtractor
# =============================================================================

class ProductExtractor:
    """
    LLM-assisted extraction of industrial products and their specifications
    from website content. Uses Nemotron for structured extraction with
    deterministic validation layer.
    
    Integrates with existing EvidenceAssociator, SpecificationResolver, and
    IndustrialNormalizer for evidence tracking and taxonomy normalization.
    """

    # System prompt for product/specification extraction from industrial websites
    SYSTEM_PROMPT = """You are an industrial product specification extractor that extracts structured product and technical specification information from industrial website content.

Output ONLY a single valid JSON object. No markdown, no extra text, no explanation.

The JSON object must have exactly these fields:
- page_type: "product_catalog" | "product_detail" | "datasheet" | "other_industrial" | "non_industrial"
- products: [{
    "name": "string|null",
    "category": "string|null",
    "product_family": "string|null",
    "description": "string|null",
    "model_number": "string|null",
    "part_number": "string|null",
    "specifications": [{
        "spec_name": "string",
        "value": "string",
        "unit": "string|null",
        "confidence": "explicit|inferred|ambiguous|missing",
        "original_text": "string|null"
    }],
    "confidence": 0.0
  }]
- overall_confidence: 0.0
- warnings: ["string"]
- errors: ["string"]

Rules:
- Use "explicit" confidence when specification is directly stated with value and unit
- Use "inferred" when value is strongly implied by context (e.g., table row)
- Use "ambiguous" when mentioned but unclear or multiple values present
- Use "missing" when specification is expected but not found
- Only extract information actually present on the page - never hallucinate
- For specifications: extract the exact value and unit as shown (e.g., "5.5", "kW")
- Include the original text snippet where the value was found
- Never fabricate specifications - if not found, omit from specifications array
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
        raw_observation_id: uuid.UUID,
        page_type: str | None = None,
        category_specifications: list[dict] | None = None,
    ) -> ProductExtractionResult:
        """
        Extract products and specifications from parsed HTML.

        Args:
            parsed: ParsedHTML from HTMLParser with evidence refs
            source_url: Original source URL
            raw_observation_id: RawObservation UUID for provenance
            page_type: Optional pre-classified page type
            category_specifications: Category specifications for validation

        Returns:
            ProductExtractionResult with extracted products, specs, and evidence
        """
        # Determine page type if not provided
        if page_type is None:
            from app.extraction.classifier import IndustrialContentClassifier, PageType
            classifier = IndustrialContentClassifier()
            classification = classifier.classify(parsed)
            if not classification.is_industrial:
                return ProductExtractionResult(
                    page_type="non_industrial",
                    overall_confidence=0.0,
                    warnings=["Page classified as non-industrial"],
                )
            page_type = classification.page_types[0].value if classification.page_types else "other_industrial"

        # Get Nemotron client
        nemotron_client = self._get_nemotron_client()

        if nemotron_client is None:
            # Fall back to deterministic extraction only
            return await self._extract_deterministic(parsed, source_url, raw_observation_id, page_type, category_specifications)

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
            return await self._extract_deterministic(parsed, source_url, raw_observation_id, page_type, category_specifications)

        # Parse and validate Nemotron response
        extraction_result = self._parse_nemotron_response(
            nemotron_response,
            parsed,
            category_specifications,
            source_url,
            raw_observation_id,
        )

        # Apply deterministic validation and normalization
        validated_result = await self._validate_and_normalize(
            extraction_result,
            parsed,
            category_specifications,
            source_url,
            raw_observation_id,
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

        # Paragraphs (limit to first 30 for product pages)
        for i, p in enumerate(parsed.paragraphs[:30]):
            if p.value:
                parts.append(f"Paragraph: {p.value}")

        # Tables (specifications - most important for product extraction)
        for table in parsed.tables:
            if table.headers and table.rows:
                parts.append(f"Table headers: {', '.join(table.headers)}")
                for row in table.rows[:20]:  # Limit rows
                    parts.append(f"Table row: {', '.join(str(v) for v in row.values())}")

        # Main text (truncated)
        if parsed.main_text and parsed.main_text.value:
            text = parsed.main_text.value[:8000]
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
        response: Any,
        parsed: ParsedHTML,
        category_specifications: list[dict] | None,
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> ProductExtractionResult:
        """Parse Nemotron response into structured ProductExtractionResult."""
        raw_data = self._nemotron_response_to_dict(response)

        result = ProductExtractionResult(
            page_type=raw_data.get("page_type", "other_industrial"),
            overall_confidence=raw_data.get("overall_confidence", 0.0),
            warnings=raw_data.get("warnings", []),
            errors=raw_data.get("errors", []),
        )

        # Parse products
        for prod_data in raw_data.get("products", []):
            product = ExtractedProduct(
                name=prod_data.get("name"),
                category=prod_data.get("category"),
                product_family=prod_data.get("product_family"),
                description=prod_data.get("description"),
                model_number=prod_data.get("model_number"),
                part_number=prod_data.get("part_number"),
                specifications=prod_data.get("specifications", []),
                category_id=prod_data.get("category_id"),
                confidence=prod_data.get("confidence", 0.0),
                source_url=source_url,
                raw_observation_id=raw_observation_id,
            )
            result.products.append(product)

        return result

    def _nemotron_response_to_dict(self, response: Any) -> dict:
        """Convert NemotronResponse to dict."""
        return {
            "page_type": getattr(response, "page_type", "other_industrial"),
            "products": [self._product_to_dict(p) for p in getattr(response, "products", [])],
            "overall_confidence": getattr(response, "overall_confidence", 0.0),
            "warnings": getattr(response, "warnings", []),
            "errors": getattr(response, "errors", []),
        }

    def _product_to_dict(self, obj: Any) -> dict:
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if v is not None}
        return {}

    async def _validate_and_normalize(
        self,
        result: ProductExtractionResult,
        parsed: ParsedHTML,
        category_specifications: list[dict] | None,
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> ProductExtractionResult:
        """Apply deterministic validation and normalization to extraction result."""
        # Create specification resolver if specs available
        resolver = None
        if category_specifications:
            resolver = SpecificationResolver(category_specifications)

        # Validate and normalize products
        normalized_products = []
        all_specifications = []

        for product in result.products:
            normalized_product, product_specs = await self._normalize_product(
                product, category_specifications, resolver, parsed, source_url, raw_observation_id
            )
            normalized_products.append(normalized_product)
            all_specifications.extend(product_specs)

        result.products = normalized_products
        result.specifications = all_specifications

        # Recalculate overall confidence
        result.overall_confidence = self._calculate_overall_confidence(result)

        return result

    async def _normalize_product(
        self,
        product: ExtractedProduct,
        category_specifications: list[dict] | None,
        resolver: SpecificationResolver | None,
        parsed: ParsedHTML,
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> tuple[ExtractedProduct, list[ExtractedSpecification]]:
        """Normalize product specifications using resolver and normalizer."""
        normalized_specs = []
        spec_evidence_list = []

        for spec in product.specifications:
            spec_name = spec.get("spec_name", "")
            value = spec.get("value", "")
            unit = spec.get("unit")
            confidence_level = spec.get("confidence", "inferred")
            original_text = spec.get("original_text", "")

            # Resolve specification name to ID
            spec_id = None
            match_type = "exact"
            if resolver and spec_name:
                resolved_id = resolver.resolve(spec_name)
                if resolved_id:
                    spec_id = uuid.UUID(resolved_id)
                    match_type = "alias" if spec_name.lower() != resolver.get_specification(resolved_id).get("name", "").lower() else "exact"

            # Determine datatype
            datatype = "number"
            if spec_id and resolver:
                spec_details = resolver.get_specification(str(spec_id))
                if spec_details:
                    datatype = spec_details.get("datatype", "number")

            # Normalize value and unit
            normalized = self.normalizer.normalize_specification_value(
                value, unit, ModelSpecificationDataType(datatype) if datatype in [d.value for d in ModelSpecificationDataType] else ModelSpecificationDataType.NUMBER
            )

            # Build spec evidence
            spec_evidence = ExtractedSpecification(
                specification_id=spec_id,
                specification_name=spec_name,
                value_observed=value,
                unit_observed=unit,
                normalized_value=normalized.normalized_value or value,
                normalized_unit=normalized.normalized_unit or unit,
                unit_resolved=normalized.unit_resolved,
                datatype=datatype,
                confidence=self._confidence_level_to_float(confidence_level),
                confidence_level=confidence_level,
                match_type=match_type,
                extraction_rule=self._determine_extraction_rule(datatype, value, unit),
                evidence_refs=[],  # Will be populated by evidence associator
                page=1,
                snippet=original_text or f"{spec_name}: {value} {unit or ''}",
                ambiguous=confidence_level == "ambiguous",
                source_url=source_url,
                raw_observation_id=raw_observation_id,
            )
            spec_evidence_list.append(spec_evidence)

            normalized_specs.append({
                "spec_id": str(spec_id) if spec_id else None,
                "spec_name": spec_name,
                "value": normalized.normalized_value or value,
                "unit": normalized.normalized_unit or unit,
                "confidence": confidence_level,
                "unit_resolved": normalized.unit_resolved,
                "original_value": value,
                "original_unit": unit,
            })

        # Associate evidence with specifications
        if spec_evidence_list:
            spec_dicts = [
                {
                    "specification_id": se.specification_id,
                    "value_observed": se.value_observed,
                    "unit_observed": se.unit_observed,
                    "normalized_value": se.normalized_value,
                    "normalized_unit": se.normalized_unit,
                    "unit_resolved": se.unit_resolved,
                    "extraction_rule": se.extraction_rule,
                    "match_type": se.match_type,
                    "match_style": "colon",
                    "confidence": se.confidence,
                    "page": se.page,
                    "snippet": se.snippet,
                    "matched_label": se.snippet,
                    "ambiguous": se.ambiguous,
                }
                for se in spec_evidence_list
            ]
            associated = self.evidence_associator.associate_product_specs(parsed, spec_dicts)
            for i, se in enumerate(spec_evidence_list):
                if i < len(associated):
                    se.evidence_refs = associated[i].evidence_refs

        product_dict = {k: v for k, v in product.__dict__.items() if k != 'specifications'}
        normalized_product = ExtractedProduct(
            **product_dict,
            specifications=normalized_specs,
        )

        return normalized_product, spec_evidence_list

    def _confidence_level_to_float(self, level: str) -> float:
        """Convert confidence level string to float."""
        mapping = {
            "explicit": 0.9,
            "inferred": 0.7,
            "ambiguous": 0.4,
            "missing": 0.1,
        }
        return mapping.get(level, 0.5)

    def _determine_extraction_rule(self, datatype: str, value: str, unit: str | None) -> str:
        """Determine extraction rule based on datatype and value format."""
        if datatype == "number" and unit:
            return "numeric_with_unit"
        elif datatype == "range":
            return "range"
        elif datatype == "enum":
            return "enum_exact"
        elif datatype == "boolean":
            return "boolean"
        return "text"

    def _calculate_overall_confidence(self, result: ProductExtractionResult) -> float:
        """Calculate overall confidence from all extracted entities."""
        confidences = []

        for p in result.products:
            confidences.append(p.confidence)
        for s in result.specifications:
            confidences.append(s.confidence)

        if not confidences:
            return 0.0
        return sum(confidences) / len(confidences)

    async def _extract_deterministic(
        self,
        parsed: ParsedHTML,
        source_url: str,
        raw_observation_id: uuid.UUID,
        page_type: str,
        category_specifications: list[dict] | None,
    ) -> ProductExtractionResult:
        """Fallback deterministic extraction when Nemotron unavailable."""
        result = ProductExtractionResult(
            page_type=page_type,
            warnings=["Nemotron unavailable, using deterministic extraction only"],
        )

        # Extract from schema.org Product structured data
        for record in parsed.schema_org:
            if "Product" in record.types:
                props = record.properties
                product = ExtractedProduct(
                    name=props.get("name"),
                    category=props.get("category"),
                    description=props.get("description"),
                    model_number=props.get("sku") or props.get("mpn"),
                    part_number=props.get("gtin"),
                    confidence=0.5,
                    source_url=source_url,
                    raw_observation_id=raw_observation_id,
                )
                result.products.append(product)

        # Extract from tables (common for product catalogs)
        for table in parsed.tables:
            if table.headers and table.rows:
                # Check if this looks like a product specification table
                headers_lower = [h.lower() for h in table.headers]
                if any(h in " ".join(headers_lower) for h in ["spec", "parameter", "value", "unit", "model", "product"]):
                    for row in table.rows:
                        # Try to extract product from row
                        row_values = list(row.values())
                        if row_values:
                            product = ExtractedProduct(
                                name=row_values[0] if row_values else None,
                                confidence=0.4,
                                source_url=source_url,
                                raw_observation_id=raw_observation_id,
                            )
                            result.products.append(product)

        result.overall_confidence = self._calculate_overall_confidence(result)
        return result


# =============================================================================
# SpecificationExtractor (specialized for deep spec extraction)
# =============================================================================

class SpecificationExtractor:
    """
    Specialized extractor for technical specifications from product pages,
    datasheets, and specification tables. Focuses on deep specification
    extraction with label-value matching, unit normalization, and evidence tracking.
    """

    def __init__(self):
        self.normalizer = IndustrialNormalizer()
        self.evidence_associator = EvidenceAssociator()

    async def extract_specifications_from_parsed_html(
        self,
        parsed: ParsedHTML,
        category_specifications: list[dict],
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> list[ExtractedSpecification]:
        """
        Extract technical specifications from parsed HTML using deterministic
        label matching and table parsing.

        Args:
            parsed: ParsedHTML with tables, headings, paragraphs
            category_specifications: ProductSpecification definitions for the category
            source_url: Source URL for provenance
            raw_observation_id: RawObservation UUID for provenance

        Returns:
            List of ExtractedSpecification with full evidence
        """
        from app.extraction.label_matching import build_label_index, resolve_label, normalize_label
        from app.models.specification_alias import SpecificationAlias
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import AsyncSessionLocal
        from app.models.product_specification import ProductSpecification

        # Build label index for this category
        spec_ids = [s["id"] for s in category_specifications]
        # Note: In production, we'd fetch aliases from DB. For now use resolver.
        resolver = SpecificationResolver(category_specifications)

        specifications = []

        # Extract from tables (primary source for specifications)
        for table in parsed.tables:
            table_specs = await self._extract_from_table(
                table, resolver, category_specifications, parsed, source_url, raw_observation_id
            )
            specifications.extend(table_specs)

        # Extract from definition lists (dl/dt/dd)
        # This would require HTMLParser to extract dl elements - using paragraphs as fallback
        for para in parsed.paragraphs:
            para_specs = self._extract_from_paragraph(
                para, resolver, category_specifications, parsed, source_url, raw_observation_id
            )
            specifications.extend(para_specs)

        # Deduplicate by specification_id (keep highest confidence)
        deduped = self._deduplicate_specifications(specifications)

        return deduped

    async def _extract_from_table(
        self,
        table,
        resolver: SpecificationResolver,
        category_specifications: list[dict],
        parsed: ParsedHTML,
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> list[ExtractedSpecification]:
        """Extract specifications from an HTML table."""
        specs = []

        if not table.headers or not table.rows:
            return specs

        # Find label column and value column
        label_col_idx = self._find_label_column(table.headers)
        value_col_idx = self._find_value_column(table.headers)

        if label_col_idx is None or value_col_idx is None:
            return specs

        for row in table.rows:
            row_dict = dict(row)
            label = row_dict.get(table.headers[label_col_idx], "") if label_col_idx < len(table.headers) else ""
            value_cell = row_dict.get(table.headers[value_col_idx], "") if value_col_idx < len(table.headers) else ""

            if not label or not value_cell:
                continue

            # Parse label and value
            label_text = str(label).strip()
            value_text = str(value_cell).strip()

            # Resolve specification
            spec_id = resolver.resolve(label_text)
            if not spec_id:
                continue

            # Find spec details
            spec_details = resolver.get_specification(spec_id)
            if not spec_details:
                continue

            # Parse value and unit
            parsed_value, parsed_unit = self._parse_value_and_unit(value_text, spec_details.get("unit"))

            # Normalize
            datatype = spec_details.get("datatype", "number")
            normalized = self.normalizer.normalize_specification_value(
                parsed_value, parsed_unit, ModelSpecificationDataType(datatype) if datatype in [d.value for d in ModelSpecificationDataType] else ModelSpecificationDataType.NUMBER
            )

            spec = ExtractedSpecification(
                specification_id=uuid.UUID(spec_id),
                specification_name=spec_details.get("name"),
                value_observed=parsed_value,
                unit_observed=parsed_unit,
                normalized_value=normalized.normalized_value or parsed_value,
                normalized_unit=normalized.normalized_unit or parsed_unit,
                unit_resolved=normalized.unit_resolved,
                datatype=datatype,
                confidence=0.85,  # High confidence for table extraction
                confidence_level="explicit",
                match_type="exact",
                extraction_rule=self._determine_extraction_rule(datatype, parsed_value, parsed_unit),
                evidence_refs=table.evidence if hasattr(table, 'evidence') else [],
                page=1,
                snippet=f"{label_text}: {value_text}",
                ambiguous=False,
                source_url=source_url,
                raw_observation_id=raw_observation_id,
            )
            specs.append(spec)

        return specs

    def _find_label_column(self, headers: list[str]) -> int | None:
        """Find the column index that contains specification labels."""
        label_keywords = ["parameter", "spec", "specification", "property", "name", "label", "attribute"]
        for i, header in enumerate(headers):
            if any(kw in header.lower() for kw in label_keywords):
                return i
        # Default to first column
        return 0 if headers else None

    def _find_value_column(self, headers: list[str]) -> int | None:
        """Find the column index that contains specification values."""
        value_keywords = ["value", "spec", "specification", "rating", "measurement", "result"]
        for i, header in enumerate(headers):
            if any(kw in header.lower() for kw in value_keywords):
                return i
        # Default to second column
        return 1 if len(headers) > 1 else (0 if headers else None)

    def _parse_value_and_unit(self, text: str, expected_unit: str | None) -> tuple[str, str | None]:
        """Parse value and unit from text like '5.5 kW' or '150 PSI'."""
        import re

        # Try to match number + unit
        match = re.match(r"^([\d.,]+)\s*(.*)$", text.strip())
        if match:
            value = match.group(1).replace(",", "")
            unit = match.group(2).strip() or expected_unit
            return value, unit if unit else None

        # Try to match unit + number (less common)
        match = re.match(r"^([a-zA-Z°/%]+)\s*([\d.,]+)$", text.strip())
        if match:
            return match.group(2).replace(",", ""), match.group(1)

        # Just return text as value
        return text, expected_unit

    def _extract_from_paragraph(
        self,
        para,
        resolver: SpecificationResolver,
        category_specifications: list[dict],
        parsed: ParsedHTML,
        source_url: str,
        raw_observation_id: uuid.UUID,
    ) -> list[ExtractedSpecification]:
        """Extract specifications from paragraph text using label matching."""
        specs = []

        if not para.value:
            return specs

        text = para.value

        # Try to find label: value patterns
        import re
        patterns = [
            r"([A-Za-z\s]+):\s*([\d.,]+\s*[a-zA-Z°/%]*)",
            r"([A-Za-z\s]+)\s*=\s*([\d.,]+\s*[a-zA-Z°/%]*)",
        ]

        for pattern in patterns:
            for match in re.finditer(pattern, text):
                label = match.group(1).strip()
                value_text = match.group(2).strip()

                spec_id = resolver.resolve(label)
                if not spec_id:
                    continue

                spec_details = resolver.get_specification(spec_id)
                if not spec_details:
                    continue

                parsed_value, parsed_unit = self._parse_value_and_unit(value_text, spec_details.get("unit"))
                datatype = spec_details.get("datatype", "number")
                normalized = self.normalizer.normalize_specification_value(
                    parsed_value, parsed_unit, ModelSpecificationDataType(datatype) if datatype in [d.value for d in ModelSpecificationDataType] else ModelSpecificationDataType.NUMBER
                )

                spec = ExtractedSpecification(
                    specification_id=uuid.UUID(spec_id),
                    specification_name=spec_details.get("name"),
                    value_observed=parsed_value,
                    unit_observed=parsed_unit,
                    normalized_value=normalized.normalized_value or parsed_value,
                    normalized_unit=normalized.normalized_unit or parsed_unit,
                    unit_resolved=normalized.unit_resolved,
                    datatype=datatype,
                    confidence=0.7,
                    confidence_level="inferred",
                    match_type="alias",
                    extraction_rule=self._determine_extraction_rule(datatype, parsed_value, parsed_unit),
                    evidence_refs=para.evidence if hasattr(para, 'evidence') else [],
                    page=1,
                    snippet=match.group(0),
                    ambiguous=False,
                    source_url=source_url,
                    raw_observation_id=raw_observation_id,
                )
                specs.append(spec)

        return specs

    def _determine_extraction_rule(self, datatype: str, value: str, unit: str | None) -> str:
        """Determine extraction rule based on datatype and value format."""
        if datatype == "number" and unit:
            return "numeric_with_unit"
        elif datatype == "range":
            return "range"
        elif datatype == "enum":
            return "enum_exact"
        elif datatype == "boolean":
            return "boolean"
        return "text"

    def _deduplicate_specifications(self, specs: list[ExtractedSpecification]) -> list[ExtractedSpecification]:
        """Deduplicate specifications by specification_id, keeping highest confidence."""
        by_spec_id: dict[uuid.UUID, ExtractedSpecification] = {}
        for spec in specs:
            if spec.specification_id is None:
                continue
            existing = by_spec_id.get(spec.specification_id)
            if existing is None or spec.confidence > existing.confidence:
                by_spec_id[spec.specification_id] = spec
        return list(by_spec_id.values())


# =============================================================================
# Module Exports
# =============================================================================

__all__ = [
    "ProductExtractor",
    "SpecificationExtractor",
    "ExtractedProduct",
    "ExtractedSpecification",
    "ProductExtractionResult",
]