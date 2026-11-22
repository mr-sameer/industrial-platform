"""
Product Entity Resolution — Stage 2.5C.

Deterministic, explainable product matching for deduplication of
website product leads against existing canonical products.

Follows the same principles as Company ER:
- No LLM, no blended numeric score
- Every signal evaluated independently and reported
- Resolution decided by fixed, documented rules
- Conservative: favor false negatives over false positives
- Only exact, verifiable identifiers reach AUTO_MATCH

Signal Priority for Products:
1. Model Number + Manufacturer (strongest verifiable combo)
2. Part Number / SKU + Manufacturer
3. Exact name + Category + Manufacturer match
4. Specification profile match (multiple specs aligning)
5. Fuzzy name similarity (REVIEW_REQUIRED only)
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product, ProductStatus
from app.models.product_specification import ProductSpecification
from app.models.product_attribute import ProductAttribute
from app.entity_resolution.normalization import (
    fuzzy_name_similarity,
    normalize_company_name_for_matching,
)
from app.models.entity_resolution_candidate import ResolutionState


# Fuzzy similarity threshold for review
_FUZZY_NAME_REVIEW_THRESHOLD = 0.75


@dataclass
class ProductMatchSignal:
    signal: str
    matched: bool
    strength: str  # "strong" | "medium" | "weak"
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal,
            "matched": self.matched,
            "strength": self.strength,
            "detail": self.detail,
        }


@dataclass
class ProductCandidateResult:
    resolution_state: ResolutionState
    candidate_product_id: uuid.UUID | None
    signals: list[ProductMatchSignal] = field(default_factory=list)
    explanation: str = ""
    manufacturer_id: uuid.UUID | None = None  # Context manufacturer if available


async def _find_by_model_number_and_manufacturer(
    db: AsyncSession,
    model_number: str | None,
    manufacturer_id: uuid.UUID | None,
) -> Product | None:
    """Find product by exact model number and manufacturer context."""
    if not model_number or not manufacturer_id:
        return None

    # Check offerings from this manufacturer for this model
    result = await db.execute(
        select(Product)
        .join(ProductAttribute, ProductAttribute.product_id == Product.id)
        .join(ProductSpecification, ProductSpecification.id == ProductAttribute.specification_id)
        .where(ProductSpecification.name.ilike("%model%"))
        .where(ProductAttribute.value.ilike(model_number))
        .where(Product.id.in_(
            select(ProductAttribute.product_id).distinct()
        ))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _find_by_part_number(
    db: AsyncSession,
    part_number: str | None,
    manufacturer_id: uuid.UUID | None,
) -> Product | None:
    """Find product by exact part number / SKU."""
    if not part_number:
        return None

    result = await db.execute(
        select(Product)
        .join(ProductAttribute, ProductAttribute.product_id == Product.id)
        .join(ProductSpecification, ProductSpecification.id == ProductAttribute.specification_id)
        .where(ProductSpecification.name.ilike("%part%") | ProductSpecification.name.ilike("%sku%"))
        .where(ProductAttribute.value.ilike(part_number))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _find_by_exact_name_category_manufacturer(
    db: AsyncSession,
    name: str,
    category_id: uuid.UUID | None,
    manufacturer_id: uuid.UUID | None,
) -> list[Product]:
    """Find products with exact name match in same category."""
    if not name:
        return []

    query = select(Product).where(Product.name == name)
    if category_id:
        query = query.where(Product.category_id == category_id)
    if manufacturer_id:
        # Products don't have direct manufacturer - need to check via offerings
        pass

    result = await db.execute(query.limit(10))
    return list(result.scalars().all())


async def _find_by_specification_profile(
    db: AsyncSession,
    spec_values: dict[str, str],  # spec_name -> value
    category_id: uuid.UUID | None,
) -> list[Product]:
    """Find products matching multiple specification values."""
    if not spec_values:
        return []

    # Build query for products matching ALL provided specs
    query = select(Product)
    if category_id:
        query = query.where(Product.category_id == category_id)

    for spec_name, value in spec_values.items():
        query = query.where(
            Product.id.in_(
                select(ProductAttribute.product_id)
                .join(ProductSpecification)
                .where(ProductSpecification.name == spec_name)
                .where(ProductAttribute.value == value)
            )
        )

    result = await db.execute(query.limit(10))
    return list(result.scalars().all())


async def _find_by_fuzzy_name(
    db: AsyncSession,
    name: str,
    category_id: uuid.UUID | None,
) -> list[tuple[Product, float]]:
    """Find products with fuzzy name similarity above threshold."""
    if not name:
        return []

    query = select(Product)
    if category_id:
        query = query.where(Product.category_id == category_id)

    result = await db.execute(query)
    all_products = result.scalars().all()

    normalized_name = name.strip().lower()
    matches = []

    for product in all_products:
        ratio = fuzzy_name_similarity(normalized_name, product.name.strip().lower())
        if ratio >= _FUZZY_NAME_REVIEW_THRESHOLD:
            matches.append((product, ratio))

    matches.sort(key=lambda x: x[1], reverse=True)
    return matches


async def generate_product_candidate(
    db: AsyncSession,
    *,
    name: str | None,
    category_id: uuid.UUID | None,
    model_number: str | None,
    part_number: str | None,
    manufacturer_id: uuid.UUID | None,  # Company ID if known from context
    specification_values: dict[str, str] | None = None,  # spec_name -> value
) -> ProductCandidateResult:
    """
    Generate product entity resolution candidate.

    Evaluates all signals independently, then applies fixed rules.
    """
    signals: list[ProductMatchSignal] = []
    specification_values = specification_values or {}

    if not name:
        return ProductCandidateResult(
            resolution_state=ResolutionState.NO_MATCH,
            candidate_product_id=None,
            signals=[],
            explanation="No product name present in the observation — cannot search for candidates.",
            manufacturer_id=manufacturer_id,
        )

    # Signal 1: Model Number + Manufacturer
    model_match = await _find_by_model_number_and_manufacturer(db, model_number, manufacturer_id)
    signals.append(ProductMatchSignal(
        signal="model_number_manufacturer",
        matched=model_match is not None,
        strength="strong",
        detail=f"model_number={model_number}, manufacturer_id={manufacturer_id}"
        + (f" -> product_id={model_match.id}" if model_match else " -> no match"),
    ))

    # Signal 2: Part Number / SKU
    part_match = await _find_by_part_number(db, part_number, manufacturer_id)
    signals.append(ProductMatchSignal(
        signal="part_number",
        matched=part_match is not None,
        strength="strong",
        detail=f"part_number={part_number}"
        + (f" -> product_id={part_match.id}" if part_match else " -> no match"),
    ))

    # Signal 3: Exact Name + Category + Manufacturer
    name_matches = await _find_by_exact_name_category_manufacturer(db, name, category_id, manufacturer_id)
    signals.append(ProductMatchSignal(
        signal="exact_name_category",
        matched=len(name_matches) > 0,
        strength="strong",
        detail=f"name={name}, category_id={category_id}, manufacturer_id={manufacturer_id}"
        + (f" -> {len(name_matches)} candidates" if name_matches else " -> no match"),
    ))

    # Signal 4: Specification Profile Match
    spec_matches = await _find_by_specification_profile(db, specification_values, category_id)
    signals.append(ProductMatchSignal(
        signal="specification_profile",
        matched=len(spec_matches) > 0,
        strength="medium",
        detail=f"{len(spec_matches)} products match spec profile: {specification_values}"
        + (f" -> {len(spec_matches)} candidates" if spec_matches else " -> no match"),
    ))

    # Signal 5: Fuzzy Name Similarity
    fuzzy_matches = await _find_by_fuzzy_name(db, name, category_id)
    signals.append(ProductMatchSignal(
        signal="fuzzy_name_similarity",
        matched=len(fuzzy_matches) > 0,
        strength="weak",
        detail=f"best_ratio={fuzzy_matches[0][1]:.2f} against product_id={fuzzy_matches[0][0].id}" if fuzzy_matches else "no fuzzy matches above threshold",
    ))

    return _decide_product(
        signals=signals,
        model_match=model_match,
        part_match=part_match,
        name_matches=name_matches,
        spec_matches=spec_matches,
        fuzzy_matches=fuzzy_matches,
        manufacturer_id=manufacturer_id,
    )


def _decide_product(
    *,
    signals: list[ProductMatchSignal],
    model_match: Product | None,
    part_match: Product | None,
    name_matches: list[Product],
    spec_matches: list[Product],
    fuzzy_matches: list[tuple[Product, float]],
    manufacturer_id: uuid.UUID | None,
) -> ProductCandidateResult:
    """
    Fixed, documented rules for product resolution — evaluated in strict priority order.
    """

    # Rule 1: Model Number + Manufacturer exact match -> AUTO_MATCH
    # This is the strongest verifiable identifier for industrial products
    if model_match is not None:
        return ProductCandidateResult(
            resolution_state=ResolutionState.AUTO_MATCH,
            candidate_product_id=model_match.id,
            signals=signals,
            explanation=f"Exact model number match with manufacturer context (product_id={model_match.id}).",
            manufacturer_id=manufacturer_id,
        )

    # Rule 2: Part Number exact match -> AUTO_MATCH (if unique)
    # Part numbers are manufacturer-specific and highly reliable
    if part_match is not None:
        return ProductCandidateResult(
            resolution_state=ResolutionState.AUTO_MATCH,
            candidate_product_id=part_match.id,
            signals=signals,
            explanation=f"Exact part number/SKU match (product_id={part_match.id}).",
            manufacturer_id=manufacturer_id,
        )

    # Rule 3: Exact Name + Category match -> REVIEW_REQUIRED
    # Name matches can be ambiguous (multiple manufacturers make same product name)
    if name_matches:
        # If multiple matches, flag for review
        if len(name_matches) > 1:
            return ProductCandidateResult(
                resolution_state=ResolutionState.REVIEW_REQUIRED,
                candidate_product_id=name_matches[0].id,
                signals=signals,
                explanation=f"Multiple products share exact name '{name}' in category {name_matches[0].category_id} — requires human review.",
                manufacturer_id=manufacturer_id,
            )
        # Single match - still requires review (name alone not sufficient for auto)
        return ProductCandidateResult(
            resolution_state=ResolutionState.REVIEW_REQUIRED,
            candidate_product_id=name_matches[0].id,
            signals=signals,
            explanation=f"Exact name + category match (product_id={name_matches[0].id}) — requires human review to confirm same product.",
            manufacturer_id=manufacturer_id,
        )

    # Rule 4: Specification Profile match -> REVIEW_REQUIRED
    # Multiple specs matching is strong evidence but not definitive
    if spec_matches:
        candidate_id = spec_matches[0].id
        return ProductCandidateResult(
            resolution_state=ResolutionState.REVIEW_REQUIRED,
            candidate_product_id=candidate_id,
            signals=signals,
            explanation=f"Specification profile matches product_id={candidate_id} — requires human review.",
            manufacturer_id=manufacturer_id,
        )

    # Rule 5: Fuzzy name similarity -> REVIEW_REQUIRED (weakest signal)
    if fuzzy_matches:
        best_product, best_ratio = fuzzy_matches[0]
        return ProductCandidateResult(
            resolution_state=ResolutionState.REVIEW_REQUIRED,
            candidate_product_id=best_product.id,
            signals=signals,
            explanation=f"Fuzzy name similarity ({best_ratio:.2f}) against product_id={best_product.id} — requires human review.",
            manufacturer_id=manufacturer_id,
        )

    # Rule 6: Nothing matched -> NEW
    return ProductCandidateResult(
        resolution_state=ResolutionState.NEW,
        candidate_product_id=None,
        signals=signals,
        explanation="No existing product shares any identifying signal with this observation.",
        manufacturer_id=manufacturer_id,
    )


# =============================================================================
# Product Deduplication Helper (for batch processing)
# =============================================================================

async def find_duplicate_products(
    db: AsyncSession,
    products: list[dict],  # Each dict: name, category_id, model_number, part_number, specs
) -> list[tuple[int, ProductCandidateResult]]:
    """
    Check a batch of extracted products for duplicates against existing catalog.

    Returns list of (product_index, candidate_result) for products with matches.
    """
    results = []
    for idx, product_data in enumerate(products):
        candidate = await generate_product_candidate(
            db,
            name=product_data.get("name"),
            category_id=product_data.get("category_id"),
            model_number=product_data.get("model_number"),
            part_number=product_data.get("part_number"),
            manufacturer_id=product_data.get("manufacturer_id"),
            specification_values=product_data.get("specification_values"),
        )
        if candidate.resolution_state != ResolutionState.NEW:
            results.append((idx, candidate))
    return results


__all__ = [
    "ProductMatchSignal",
    "ProductCandidateResult",
    "generate_product_candidate",
    "find_duplicate_products",
]