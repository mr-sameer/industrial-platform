"""
IndustrialContentClassifier — Stage 2.5A.

Classifies RawObservation pages as industrial-relevant or not, and assigns
page types for downstream extraction routing.

Rule-based classifier using keyword dictionaries and structural heuristics.
No ML model in v1 — escalate if accuracy insufficient.
"""

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.acquisition.html_parser import ParsedHTML, ParsedElementType


class PageType(str, Enum):
    COMPANY_OVERVIEW = "company_overview"
    PRODUCT_CATALOG = "product_catalog"
    PRODUCT_DETAIL = "product_detail"
    DATASHEET = "datasheet"
    CAPABILITIES = "capabilities"
    CERTIFICATIONS = "certifications"
    APPLICATIONS = "applications"
    CONTACT = "contact"
    OTHER_INDUSTRIAL = "other_industrial"
    NON_INDUSTRIAL = "non_industrial"


@dataclass(frozen=True)
class ContentClassification:
    is_industrial: bool
    page_types: list[PageType]
    confidence: float
    matched_keywords: dict[PageType, list[str]]


# Keyword dictionaries for each page type
_PAGE_TYPE_KEYWORDS: dict[PageType, list[str]] = {
    PageType.COMPANY_OVERVIEW: [
        "about us", "about our company", "company profile", "who we are",
        "our story", "our history", "mission", "vision", "values",
        "leadership", "management team", "board of directors",
        "established", "founded", "since", "years of experience",
    ],
    PageType.PRODUCT_CATALOG: [
        "product catalog", "product catalogue", "our products", "product range",
        "product listing", "browse products", "all products", "categories",
        "product families", "series", "models", "select a product",
        "product finder", "product selector",
    ],
    PageType.PRODUCT_DETAIL: [
        "specifications", "specs", "technical specifications", "features",
        "dimensions", "performance", "applications", "datasheet", "data sheet",
        "download datasheet", "pdf", "cad", "drawing", "model number",
        "part number", "sku", "configuration", "options", "accessories",
    ],
    PageType.DATASHEET: [
        "datasheet", "data sheet", "technical data", "specification sheet",
        "product data", "performance data", "rating", "curve", "chart",
    ],
    PageType.CAPABILITIES: [
        "capabilities", "manufacturing capabilities", "production capabilities",
        "processes", "equipment", "machinery", "machines", "facilities",
        "plant", "factory", "workshop", "capacity", "tolerances",
        "quality control", "inspection", "testing", "certifications",
        "cnc", "machining", "fabrication", "welding", "assembly",
        "injection molding", "casting", "forging", "stamping", "forming",
        "heat treatment", "surface treatment", "finishing", "coating",
    ],
    PageType.CERTIFICATIONS: [
        "certifications", "certificates", "certified", "iso 9001", "iso 14001",
        "iso 45001", "ce", "ce mark", "bis", "ul", "atex", "asme", "api",
        "quality management", "quality policy", "quality assurance",
        "compliance", "standards", "accreditations", "approvals",
    ],
    PageType.APPLICATIONS: [
        "applications", "industries", "industries served", "markets",
        "sectors", "use cases", "solutions", "end markets",
        "automotive", "aerospace", "defense", "medical", "pharmaceutical",
        "food", "beverage", "chemical", "oil", "gas", "energy", "power",
        "water", "wastewater", "construction", "mining", "agriculture",
    ],
    PageType.CONTACT: [
        "contact", "contact us", "get in touch", "reach us", "locations",
        "offices", "headquarters", "hq", "address", "phone", "email",
        "fax", "sales", "support", "inquiry", "enquiry", "request a quote",
        "rfq", "distributors", "representatives", "where to buy",
    ],
}

# Non-industrial page indicators (strong negative signals)
_NON_INDUSTRIAL_KEYWORDS: list[str] = [
    "blog", "news", "press release", "careers", "jobs", "join our team",
    "hiring", "vacancies", "internship", "privacy policy", "terms of use",
    "terms of service", "legal", "cookies", "cookie policy", "sitemap",
    "login", "sign in", "register", "account", "dashboard", "my account",
    "forgot password", "reset password", "newsletter", "subscribe",
    "social media", "facebook", "twitter", "linkedin", "instagram",
    "youtube", "follow us", "share", "download", "whitepaper", "case study",
    "testimonial", "review", "rating", "customer story", "success story",
]


# Structural heuristics
_DATASHEET_INDICATORS: list[str] = [
    "pdf", ".pdf", "datasheet", "data sheet", "spec sheet",
    "technical data", "download", "catalog", "catalogue",
]

_CONTACT_PAGE_INDICATORS: list[str] = [
    "contact", "address", "phone", "email", "fax", "map", "location",
    "get directions", "google maps", "visit us",
]


def _normalize_text(text: str) -> str:
    """Normalize text for keyword matching."""
    return re.sub(r"\s+", " ", text.lower().strip())


def _extract_all_text(parsed: ParsedHTML) -> str:
    """Extract all readable text from ParsedHTML for classification."""
    parts: list[str] = []

    if parsed.title:
        parts.append(parsed.title.value or "")

    if parsed.meta_description:
        parts.append(parsed.meta_description.value or "")

    # Headings
    for heading in parsed.headings:
        parts.append(heading.value or "")

    # Paragraphs
    for para in parsed.paragraphs:
        parts.append(para.value or "")

    # Main text
    if parsed.main_text:
        parts.append(parsed.main_text.value or "")

    # Structured data - schema.org
    for record in parsed.schema_org:
        for key, value in record.properties.items():
            if isinstance(value, str):
                parts.append(value)
            elif isinstance(value, list):
                parts.extend(str(v) for v in value)

    # Tables - captions and headers
    for table in parsed.tables:
        if table.caption:
            parts.append(table.caption)
        parts.extend(table.headers)
        for row in table.rows:
            parts.extend(row.values())

    return " ".join(parts)


def _check_keywords(text: str, keywords: list[str]) -> list[str]:
    """Return list of matched keywords."""
    matched = []
    text_lower = text.lower()
    for kw in keywords:
        if kw.lower() in text_lower:
            matched.append(kw)
    return matched


def _check_structure(parsed: ParsedHTML, indicators: list[str]) -> bool:
    """Check structural indicators in the parsed HTML."""
    all_text = _extract_all_text(parsed).lower()
    for indicator in indicators:
        if indicator in all_text:
            return True
    return False


def _has_many_products(parsed: ParsedHTML) -> bool:
    """Heuristic: page has many product-like elements."""
    # Count product-like headings or links
    product_like = 0
    for heading in parsed.headings:
        text = (heading.value or "").lower()
        if any(w in text for w in ["model", "series", "type ", " - ", "sku", "part"]):
            product_like += 1

    # Check tables for product listings
    for table in parsed.tables:
        if len(table.rows) > 5:  # Many rows = likely catalog
            headers_lower = [h.lower() for h in table.headers]
            if any(h in " ".join(headers_lower) for h in ["model", "product", "series", "spec"]):
                product_like += len(table.rows)

    return product_like >= 5


def _is_datasheet(parsed: ParsedHTML) -> bool:
    """Heuristic: page is a datasheet (PDF or structured spec page)."""
    url = (parsed.url or "").lower()
    if url.endswith(".pdf"):
        return True
    return _check_structure(parsed, _DATASHEET_INDICATORS)


class IndustrialContentClassifier:
    """
    Rule-based classifier for industrial website pages.

    Returns a ContentClassification with page types and confidence.
    Conservative default: if uncertain, marks as industrial for downstream filtering.
    """

    def __init__(
        self,
        min_confidence: float = 0.3,
        default_industrial: bool = True,
    ):
        self.min_confidence = min_confidence
        self.default_industrial = default_industrial

    def classify(self, parsed: ParsedHTML) -> ContentClassification:
        """
        Classify a ParsedHTML page into industrial page types.

        Args:
            parsed: ParsedHTML from HTMLParser

        Returns:
            ContentClassification with page types and confidence
        """
        all_text = _extract_all_text(parsed)

        # Check for non-industrial indicators first (strong negative)
        non_industrial_matches = _check_keywords(all_text, _NON_INDUSTRIAL_KEYWORDS)
        if non_industrial_matches and not _check_keywords(all_text, sum(_PAGE_TYPE_KEYWORDS.values(), [])):
            return ContentClassification(
                is_industrial=False,
                page_types=[PageType.NON_INDUSTRIAL],
                confidence=0.8,
                matched_keywords={PageType.NON_INDUSTRIAL: non_industrial_matches},
            )

        # Check each page type
        matched_keywords: dict[PageType, list[str]] = {}
        page_type_scores: dict[PageType, float] = {}

        for page_type, keywords in _PAGE_TYPE_KEYWORDS.items():
            matches = _check_keywords(all_text, keywords)
            if matches:
                matched_keywords[page_type] = matches
                # Score based on number and specificity of matches
                score = min(1.0, len(matches) * 0.15 + 0.3)
                page_type_scores[page_type] = score

        # Structural heuristics
        if _is_datasheet(parsed):
            page_type_scores[PageType.DATASHEET] = max(
                page_type_scores.get(PageType.DATASHEET, 0), 0.7
            )
            if PageType.DATASHEET not in matched_keywords:
                matched_keywords[PageType.DATASHEET] = ["pdf/datasheet structure"]

        if _check_structure(parsed, _CONTACT_PAGE_INDICATORS):
            page_type_scores[PageType.CONTACT] = max(
                page_type_scores.get(PageType.CONTACT, 0), 0.6
            )

        if _has_many_products(parsed):
            page_type_scores[PageType.PRODUCT_CATALOG] = max(
                page_type_scores.get(PageType.PRODUCT_CATALOG, 0), 0.65
            )

        # Schema.org type hints
        for record in parsed.schema_org:
            for rtype in record.types:
                rtype_lower = rtype.lower()
                if "product" in rtype_lower:
                    page_type_scores[PageType.PRODUCT_DETAIL] = max(
                        page_type_scores.get(PageType.PRODUCT_DETAIL, 0), 0.8
                    )
                elif "organization" in rtype_lower or "corporation" in rtype_lower:
                    page_type_scores[PageType.COMPANY_OVERVIEW] = max(
                        page_type_scores.get(PageType.COMPANY_OVERVIEW, 0), 0.7
                    )

        # Determine final page types (above threshold)
        threshold = self.min_confidence
        final_page_types = [
            pt for pt, score in page_type_scores.items() if score >= threshold
        ]

        # If no specific type matched but has industrial keywords
        if not final_page_types:
            industrial_keywords = sum(_PAGE_TYPE_KEYWORDS.values(), [])
            industrial_matches = _check_keywords(all_text, industrial_keywords)
            if industrial_matches:
                final_page_types = [PageType.OTHER_INDUSTRIAL]
                matched_keywords[PageType.OTHER_INDUSTRIAL] = industrial_matches[:5]

        # Confidence calculation
        if final_page_types:
            max_score = max(page_type_scores.get(pt, 0) for pt in final_page_types)
            avg_score = sum(page_type_scores.get(pt, 0) for pt in final_page_types) / len(final_page_types)
            confidence = (max_score + avg_score) / 2
        else:
            confidence = 0.0

        is_industrial = len(final_page_types) > 0 or self.default_industrial

        return ContentClassification(
            is_industrial=is_industrial,
            page_types=final_page_types,
            confidence=min(1.0, confidence),
            matched_keywords=matched_keywords,
        )

    def classify_batch(self, parsed_pages: list[ParsedHTML]) -> list[ContentClassification]:
        """Classify multiple pages."""
        return [self.classify(page) for page in parsed_pages]