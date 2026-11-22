"""Entity resolution — Module 5D. Deterministic, explainable candidate
generation and identity rules for combining information from multiple
sources without unsafe merging. See app.entity_resolution.matching for
the actual rules, and app.entity_resolution.normalization for the
identity-matching normalization layer (distinct from
app.collectors.normalization, which is MCA-field-parsing specific).

Stage 2.5C: Product Entity Resolution for deduplication of web product leads.
"""

from app.entity_resolution.product_matching import (
    ProductMatchSignal,
    ProductCandidateResult,
    generate_product_candidate,
    find_duplicate_products,
)

__all__ = [
    "ProductMatchSignal",
    "ProductCandidateResult",
    "generate_product_candidate",
    "find_duplicate_products",
]
