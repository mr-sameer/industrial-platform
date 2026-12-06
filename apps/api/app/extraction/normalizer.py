"""
IndustrialNormalizer — Stage 2.5A (stub).

Cross-field normalization, taxonomy mapping, and conflict detection.
Full implementation in Stage 2.5D.

This stub provides the interface and basic unit conversion reuse.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.extraction.unit_conversion import resolve_unit, KNOWN_UNITS
from app.models.product_specification import SpecificationDataType


@dataclass
class NormalizedValue:
    """Result of value normalization."""
    original_value: str
    original_unit: str | None
    normalized_value: str | None
    normalized_unit: str | None
    unit_resolved: bool
    datatype: SpecificationDataType
    warnings: list[str] = None


@dataclass
class TaxonomyMapping:
    """Result of taxonomy term mapping."""
    term: str
    taxonomy_type: str  # process, material, industry, certification
    matched_id: UUID | None
    matched_name: str | None
    match_type: str  # exact, alias, fuzzy, none
    confidence: float
    candidate_created: bool = False


@dataclass
class ConflictDetection:
    """Result of conflict detection."""
    has_conflict: bool
    field_name: str
    existing_value: str | None
    new_value: str
    conflict_type: str  # value_mismatch, unit_mismatch, stale_data
    severity: str  # low, medium, high


class IndustrialNormalizer:
    """
    Normalizes extracted values, maps to taxonomies, and detects conflicts.

    v1 (Stage 2.5A): Stub with unit conversion reuse.
    v2 (Stage 2.5D): Full implementation with taxonomy mapping and conflict detection.
    """

    def __init__(self):
        pass

    def normalize_specification_value(
        self,
        value: str,
        unit: str | None,
        datatype: SpecificationDataType,
        target_unit: str | None = None,
    ) -> NormalizedValue:
        """
        Normalize a specification value using existing unit conversion.

        Reuses app.extraction.unit_conversion.resolve_unit for deterministic
        unit normalization.
        """
        warnings = []

        # Use existing unit conversion infrastructure
        resolution = resolve_unit(unit, target_unit)

        normalized_value = None
        normalized_unit = None
        unit_resolved = False

        # Default: preserve original unit and value
        normalized_unit = unit
        normalized_value = value

        if resolution.unit_resolved:
            unit_resolved = True
            normalized_unit = target_unit or resolution.target_unit
            if resolution.convert is not None:
                try:
                    # Extract numeric part from value
                    import re
                    num_match = re.search(r"([\d.]+)", value)
                    if num_match:
                        num = float(num_match.group(1))
                        converted = resolution.convert(num)
                        normalized_value = f"{converted:g}"
                    else:
                        normalized_value = value
                        warnings.append("Could not extract numeric value for conversion")
                except (ValueError, AttributeError):
                    normalized_value = value
                    warnings.append("Conversion failed, using original value")
            else:
                normalized_value = value

            if resolution.reject_reason:
                warnings.append(f"Unit resolution: {resolution.reject_reason}")
        else:
            # Unit could not be resolved - add warning
            warnings.append(f"Unknown unit: {unit}")

        return NormalizedValue(
            original_value=value,
            original_unit=unit,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            unit_resolved=unit_resolved,
            datatype=datatype,
            warnings=warnings or None,
        )

    def map_to_taxonomy(
        self,
        term: str,
        taxonomy_type: str,
        aliases: dict[str, list[str]] | None = None,
    ) -> TaxonomyMapping:
        """
        Map a term to canonical taxonomy entry.

        v1: Stub - returns no match, candidate_created=False.
        v2: Full implementation with exact -> alias -> fuzzy matching.
        """
        # Stub: always returns no match, signals TaxonomyCandidate should be created
        return TaxonomyMapping(
            term=term,
            taxonomy_type=taxonomy_type,
            matched_id=None,
            matched_name=None,
            match_type="none",
            confidence=0.0,
            candidate_created=True,
        )

    def detect_conflicts(
        self,
        field_name: str,
        existing_value: str | None,
        new_value: str,
        existing_unit: str | None = None,
        new_unit: str | None = None,
        last_observed_at: Any = None,
    ) -> ConflictDetection:
        """
        Detect conflicts between existing and new values.

        v1: Stub - basic value mismatch detection.
        v2: Full implementation with unit mismatch, stale data detection.
        """
        if existing_value is None:
            return ConflictDetection(
                has_conflict=False,
                field_name=field_name,
                existing_value=None,
                new_value=new_value,
                conflict_type="none",
                severity="low",
            )

        # Simple string comparison (normalized)
        existing_norm = existing_value.strip().lower()
        new_norm = new_value.strip().lower()

        if existing_norm != new_norm:
            return ConflictDetection(
                has_conflict=True,
                field_name=field_name,
                existing_value=existing_value,
                new_value=new_value,
                conflict_type="value_mismatch",
                severity="medium",
            )

        return ConflictDetection(
            has_conflict=False,
            field_name=field_name,
            existing_value=existing_value,
            new_value=new_value,
            conflict_type="none",
            severity="low",
        )

    def normalize_company_name(self, name: str) -> str:
        """
        Normalize company name for matching.

        Reuses existing entity_resolution.normalization function.
        """
        from app.entity_resolution.normalization import normalize_company_name_for_matching
        return normalize_company_name_for_matching(name)

    def normalize_product_name(self, name: str) -> dict[str, str]:
        """
        Normalize product name and extract family/model.

        v1: Stub - returns original as family.
        v2: Full prefix detection for family extraction.
        """
        return {
            "canonical_name": name.strip(),
            "product_family": None,
            "model_or_sku": None,
        }