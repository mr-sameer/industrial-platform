"""
Extraction Package — Stage 2.5 Industrial Information Extraction.

This package contains the shared extraction infrastructure:

Core deterministic extraction (existing):
- patterns, validation, label_matching, unit_conversion, confidence, table_geometry

Stage 2.5A Foundation:
- classifier: IndustrialContentClassifier for page-type classification
- evidence: EvidenceAssociator for cross-module evidence aggregation
- normalizer: IndustrialNormalizer for value normalization and taxonomy mapping
- job: ExtractionJob model and worker
- taxonomy: ManufacturingProcess, Material, IndustryApplication, CertificationType models

Stage 2.5B Company Information Extraction:
- company_extractor: CompanyInfoExtractor for LLM-assisted company/product/role/factory extraction
"""

# Re-export core deterministic extraction modules
from app.extraction import patterns, validation, label_matching, unit_conversion, confidence, table_geometry, ocr_confidence

# Stage 2.5A Foundation exports
from app.extraction.classifier import (
    IndustrialContentClassifier,
    ContentClassification,
    PageType,
)
from app.extraction.evidence import (
    EvidenceAssociator,
    FieldEvidence,
    ProductSpecEvidence,
    CompanyFieldEvidence,
)
from app.extraction.normalizer import (
    IndustrialNormalizer,
    NormalizedValue,
    TaxonomyMapping,
    ConflictDetection,
)

# Stage 2.5B Company Information Extraction exports
from app.extraction.company_extractor import (
    CompanyInfoExtractor,
    ExtractedCompany,
    ExtractedProduct,
    ExtractedRole,
    ExtractedFactory,
    ExtractionResult,
)

# Stage 2.5C Product & Specification Extraction exports
from app.extraction.product_extractor import (
    ProductExtractor,
    SpecificationExtractor,
    ExtractedProduct as ExtractedProductSpec,
    ExtractedSpecification,
    ProductExtractionResult,
)

__all__ = [
    # Core deterministic
    "patterns",
    "validation",
    "label_matching",
    "unit_conversion",
    "confidence",
    "table_geometry",
    "ocr_confidence",
    # Stage 2.5A
    "IndustrialContentClassifier",
    "ContentClassification",
    "PageType",
    "EvidenceAssociator",
    "FieldEvidence",
    "ProductSpecEvidence",
    "CompanyFieldEvidence",
    "IndustrialNormalizer",
    "NormalizedValue",
    "TaxonomyMapping",
    "ConflictDetection",
    # Stage 2.5B
    "CompanyInfoExtractor",
    "ExtractedCompany",
    "ExtractedProduct",
    "ExtractedRole",
    "ExtractedFactory",
    "ExtractionResult",
    # Stage 2.5C
    "ProductExtractor",
    "SpecificationExtractor",
    "ExtractedProductSpec",
    "ExtractedSpecification",
    "ProductExtractionResult",
]