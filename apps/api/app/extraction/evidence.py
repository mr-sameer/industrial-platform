"""
EvidenceAssociator — Stage 2.5A.

Cross-module evidence aggregation. Binds extracted claims to their
source EvidenceRef from HTMLParser, constructing the extraction_context
JSONB for ProductAttributeEvidence and ProvenanceRecord.

Reuses the existing EvidenceRef infrastructure from HTMLParser.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.acquisition.html_parser import EvidenceRef, ParsedElementType, ParsedHTML


@dataclass
class FieldEvidence:
    """Evidence for a single extracted field."""
    field_name: str
    value: str
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    page: int | None = None
    snippet: str | None = None
    extraction_method: str = "rule_based"
    confidence: float = 0.0


@dataclass
class ProductSpecEvidence:
    """Evidence for a product specification (maps to ProductAttributeEvidence)."""
    specification_id: UUID
    value_observed: str
    unit_observed: str | None
    normalized_value: str | None
    normalized_unit: str | None
    unit_resolved: bool
    extraction_rule: str  # numeric_with_unit, range, enum_exact, text
    match_type: str       # exact, alias, fuzzy
    match_style: str      # colon, gap
    confidence: float
    evidence_refs: list[EvidenceRef]
    page: int
    snippet: str
    ambiguous: bool


@dataclass
class CompanyFieldEvidence:
    """Evidence for a company field (maps to ProvenanceRecord)."""
    field_name: str
    value_observed: str
    evidence_refs: list[EvidenceRef]
    extraction_method: str = "rule_based"
    confidence: float = 0.5


class EvidenceAssociator:
    """
    Aggregates EvidenceRef from HTMLParser and extractors into structured
    evidence objects ready for persistence.

    Responsibilities:
    - Collect EvidenceRef from ParsedHTML (HTMLParser output)
    - Associate extractor output with relevant EvidenceRef
    - Build extraction_context JSONB for ProductAttributeEvidence
    - Build evidence maps for ProvenanceRecord creation
    """

    def __init__(self):
        pass

    def associate_company_fields(
        self,
        parsed: ParsedHTML,
        extracted_fields: dict[str, str],
        field_to_selector_map: dict[str, str] | None = None,
    ) -> dict[str, CompanyFieldEvidence]:
        """
        Associate company field extractions with EvidenceRef from ParsedHTML.

        Args:
            parsed: ParsedHTML with EvidenceRef in each extracted field
            extracted_fields: Dict of field_name -> extracted_value
            field_to_selector_map: Optional mapping of field_name to CSS selector
                                   for finding relevant EvidenceRef

        Returns:
            Dict of field_name -> CompanyFieldEvidence
        """
        # Build index of all EvidenceRef in parsed HTML by selector/field
        evidence_index = self._build_evidence_index(parsed)

        result: dict[str, CompanyFieldEvidence] = {}

        for field_name, value in extracted_fields.items():
            if not value:
                continue

            # Find relevant EvidenceRef for this field
            relevant_refs = self._find_evidence_for_field(
                field_name, value, evidence_index, field_to_selector_map
            )

            # Determine extraction method based on source
            extraction_method = self._infer_extraction_method(relevant_refs)

            result[field_name] = CompanyFieldEvidence(
                field_name=field_name,
                value_observed=value,
                evidence_refs=relevant_refs,
                extraction_method=extraction_method,
                confidence=self._calculate_field_confidence(relevant_refs),
            )

        return result

    def associate_product_specs(
        self,
        parsed: ParsedHTML,
        spec_extractions: list[dict[str, Any]],
    ) -> list[ProductSpecEvidence]:
        """
        Associate product specification extractions with EvidenceRef.

        Args:
            parsed: ParsedHTML with EvidenceRef
            spec_extractions: List of spec extraction dicts with keys:
                - specification_id, value_observed, unit_observed,
                  normalized_value, normalized_unit, unit_resolved,
                  extraction_rule, match_type, match_style, confidence,
                  page, snippet, matched_label, ambiguous

        Returns:
            List of ProductSpecEvidence with populated evidence_refs
        """
        evidence_index = self._build_evidence_index(parsed)

        result: list[ProductSpecEvidence] = []

        for spec in spec_extractions:
            # Find evidence refs matching this spec's page and snippet
            page = spec.get("page", 1)
            snippet = spec.get("snippet", "")
            matched_label = spec.get("matched_label", "")

            relevant_refs = self._find_spec_evidence(
                page, snippet, matched_label, evidence_index
            )

            result.append(ProductSpecEvidence(
                specification_id=spec["specification_id"],
                value_observed=spec["value_observed"],
                unit_observed=spec.get("unit_observed"),
                normalized_value=spec.get("normalized_value"),
                normalized_unit=spec.get("normalized_unit"),
                unit_resolved=spec.get("unit_resolved", False),
                extraction_rule=spec.get("extraction_rule", "text"),
                match_type=spec.get("match_type", "exact"),
                match_style=spec.get("match_style", "colon"),
                confidence=spec.get("confidence", 0.0),
                evidence_refs=relevant_refs,
                page=page,
                snippet=snippet,
                ambiguous=spec.get("ambiguous", False),
            ))

        return result

    def build_extraction_context(self, spec_evidence: ProductSpecEvidence) -> dict[str, Any]:
        """
        Build extraction_context JSONB for ProductAttributeEvidence.

        This is the critical provenance link that allows reviewers to
        trace exactly where in the source document a value was extracted.
        """
        return {
            "page": spec_evidence.page,
            "snippet": spec_evidence.snippet,
            "matched_label": spec_evidence.snippet,  # Could be refined
            "match_type": spec_evidence.match_type,
            "match_style": spec_evidence.match_style,
            "extraction_rule": spec_evidence.extraction_rule,
            "occurrences": [
                {
                    "page": ref.line_number or spec_evidence.page,
                    "value": ref.raw_value,
                    "unit": None,  # Could be extracted from context
                    "snippet": ref.raw_value,
                }
                for ref in spec_evidence.evidence_refs
            ],
            "ambiguous": spec_evidence.ambiguous,
        }

    def _build_evidence_index(self, parsed: ParsedHTML) -> dict[str, list[EvidenceRef]]:
        """Build a searchable index of all EvidenceRef in parsed HTML."""
        index: dict[str, list[EvidenceRef]] = defaultdict(list)

        # Index by element type
        for field_name in [
            "title", "meta_description", "meta_keywords", "canonical_url",
            "og_metadata", "twitter_metadata"
        ]:
            field_obj = getattr(parsed, field_name, None)
            if field_obj and field_obj.evidence:
                for ref in field_obj.evidence:
                    index[f"meta:{field_name}"].append(ref)

        # Schema.org
        for i, record in enumerate(parsed.schema_org):
            for ref in record.evidence:
                index[f"schema:{record.types[0] if record.types else 'unknown'}:{i}"].append(ref)

        # Microdata
        for i, record in enumerate(parsed.microdata):
            for ref in record.evidence:
                index[f"microdata:{record.item_type or 'unknown'}:{i}"].append(ref)

        # RDFa
        for i, record in enumerate(parsed.rdfa):
            for ref in record.evidence:
                index[f"rdfa:{record.types[0] if record.types else 'unknown'}:{i}"].append(ref)

        # Tables
        for table in parsed.tables:
            for ref in table.evidence:
                index[f"table:{table.id}"].append(ref)

        # Headings
        for i, heading in enumerate(parsed.headings):
            for ref in heading.evidence:
                index[f"heading:{i}"].append(ref)

        # Paragraphs
        for i, para in enumerate(parsed.paragraphs):
            for ref in para.evidence:
                index[f"paragraph:{i}"].append(ref)

        # Main text
        if parsed.main_text and parsed.main_text.evidence:
            for ref in parsed.main_text.evidence:
                index["main_text"].append(ref)

        # Contact info
        for field_name, field_obj in parsed.contact_info.items():
            for ref in field_obj.evidence:
                index[f"contact:{field_name}"].append(ref)

        return index

    def _find_evidence_for_field(
        self,
        field_name: str,
        value: str,
        evidence_index: dict[str, list[EvidenceRef]],
        field_to_selector_map: dict[str, str] | None = None,
    ) -> list[EvidenceRef]:
        """Find EvidenceRef relevant to a specific field extraction."""
        relevant: list[EvidenceRef] = []

        # 1. Check explicit selector map
        if field_to_selector_map and field_name in field_to_selector_map:
            selector = field_to_selector_map[field_name]
            for key, refs in evidence_index.items():
                for ref in refs:
                    if ref.selector == selector or selector in ref.selector:
                        relevant.append(ref)

        # 2. Check contact info (common fields)
        if field_name in ["email", "phone", "address", "website"]:
            key = f"contact:{field_name}"
            if key in evidence_index:
                relevant.extend(evidence_index[key])

        # 3. Check schema.org Organization
        for key, refs in evidence_index.items():
            if key.startswith("schema:") and "organization" in key.lower():
                for ref in refs:
                    if ref.raw_value and value.lower() in ref.raw_value.lower():
                        relevant.append(ref)

        # 4. Fallback: search all evidence for value match
        if not relevant:
            for refs in evidence_index.values():
                for ref in refs:
                    if ref.raw_value and value.lower() in ref.raw_value.lower():
                        relevant.append(ref)

        # Deduplicate by selector
        seen = set()
        deduped = []
        for ref in relevant:
            key = (ref.selector, ref.raw_value)
            if key not in seen:
                seen.add(key)
                deduped.append(ref)

        return deduped[:10]  # Limit to top 10 most relevant

    def _find_spec_evidence(
        self,
        page: int,
        snippet: str,
        matched_label: str,
        evidence_index: dict[str, list[EvidenceRef]],
    ) -> list[EvidenceRef]:
        """Find EvidenceRef for a specification extraction."""
        relevant: list[EvidenceRef] = []

        # Search tables (most common for specs)
        for key, refs in evidence_index.items():
            if key.startswith("table:"):
                for ref in refs:
                    if ref.raw_value and (
                        snippet.lower() in ref.raw_value.lower() or
                        (matched_label and matched_label.lower() in ref.raw_value.lower())
                    ):
                        relevant.append(ref)

        # Search paragraphs and headings
        for key, refs in evidence_index.items():
            if key.startswith(("paragraph:", "heading:")):
                for ref in refs:
                    if ref.raw_value and snippet.lower() in ref.raw_value.lower():
                        relevant.append(ref)

        # Deduplicate
        seen = set()
        deduped = []
        for ref in relevant:
            key = (ref.selector, ref.raw_value)
            if key not in seen:
                seen.add(key)
                deduped.append(ref)

        return deduped[:5]

    def _infer_extraction_method(self, refs: list[EvidenceRef]) -> str:
        """Infer extraction method from EvidenceRef types."""
        if not refs:
            return "rule_based"

        element_types = {ref.element_type for ref in refs}
        if ParsedElementType.JSON_LD in element_types or ParsedElementType.MICRODATA in element_types:
            return "rule_based"  # Structured data = deterministic
        if ParsedElementType.HTML_TABLE in element_types:
            return "rule_based"  # Table parsing = deterministic
        return "rule_based"

    def _calculate_field_confidence(self, refs: list[EvidenceRef]) -> float:
        """Calculate confidence based on evidence quality."""
        if not refs:
            return 0.3

        # Higher confidence for structured data
        element_types = {ref.element_type for ref in refs}
        if ParsedElementType.JSON_LD in element_types:
            return 0.9
        if ParsedElementType.MICRODATA in element_types:
            return 0.85
        if ParsedElementType.HTML_TABLE in element_types:
            return 0.8
        if ParsedElementType.META_TAG in element_types:
            return 0.7

        return 0.5