"""
HTML Parser — Stage 2.2

Transforms acquired HTML into normalized, evidence-backed extraction results.

Supports:
- HTML metadata (title, meta tags, Open Graph, canonical)
- Schema.org / JSON-LD extraction (Organization, Product, WebPage, @graph)
- Microdata extraction (itemprop, itemscope, itemtype)
- RDFa extraction (property, typeof, prefix)
- HTML table extraction (specifications, dimensions, technical parameters)
- Boilerplate removal (nav, footer, scripts, styles, ads)
- Main content text extraction
- Link extraction with context
- Contact information extraction

All extracted fields preserve source references for provenance tracking.
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment
from bs4.element import Tag

from app.core.logging import get_logger

logger = get_logger(__name__)


class ParsedElementType(str, Enum):
    """Type of parsed element for evidence tracking."""

    META_TAG = "meta_tag"
    JSON_LD = "json_ld"
    MICRODATA = "microdata"
    RDFA = "rdfa"
    HTML_TABLE = "html_table"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LINK = "link"
    CONTACT_INFO = "contact_info"
    IMAGE = "image"


@dataclass(frozen=True)
class EvidenceRef:
    """Reference to source location in HTML for provenance."""

    element_type: ParsedElementType
    selector: str  # CSS selector or XPath-like path
    attribute: str | None = None  # e.g., "content", "href", "itemprop"
    raw_value: str | None = None
    line_number: int | None = None


@dataclass(frozen=True)
class ExtractedField:
    """Single extracted field with evidence."""

    name: str
    value: str | list[str] | None
    evidence: list[EvidenceRef] = field(default_factory=list)
    confidence: float = 1.0


@dataclass
class SchemaOrgRecord:
    """Schema.org structured data record."""

    id: str
    types: list[str]  # @type values
    properties: dict[str, Any]
    raw_json: dict[str, Any]
    evidence: list[EvidenceRef] = field(default_factory=list)


@dataclass
class MicrodataRecord:
    """Microdata record."""

    id: str
    item_type: str | None
    properties: dict[str, list[str]]
    evidence: list[EvidenceRef] = field(default_factory=list)


@dataclass
class RDFArecord:
    """RDFa record."""

    id: str
    types: list[str]
    properties: dict[str, list[str]]
    evidence: list[EvidenceRef] = field(default_factory=list)


@dataclass
class ExtractedTable:
    """Extracted HTML table with structured rows."""

    id: str
    caption: str | None
    headers: list[str]
    rows: list[dict[str, str]]
    source_url: str | None
    evidence: list[EvidenceRef] = field(default_factory=list)


@dataclass
class ParsedHTML:
    """Normalized parser output with full evidence tracking."""

    url: str
    extracted_at: datetime

    # Page metadata
    title: ExtractedField | None = None
    meta_description: ExtractedField | None = None
    meta_keywords: ExtractedField | None = None
    canonical_url: ExtractedField | None = None
    og_metadata: dict[str, ExtractedField] = field(default_factory=dict)
    twitter_metadata: dict[str, ExtractedField] = field(default_factory=dict)

    # Structured data
    schema_org: list[SchemaOrgRecord] = field(default_factory=list)
    microdata: list[MicrodataRecord] = field(default_factory=list)
    rdfa: list[RDFArecord] = field(default_factory=list)

    # Tables
    tables: list[ExtractedTable] = field(default_factory=list)

    # Main content
    headings: list[ExtractedField] = field(default_factory=list)
    main_text: ExtractedField | None = None
    paragraphs: list[ExtractedField] = field(default_factory=list)

    # Links
    links: list[ExtractedField] = field(default_factory=list)

    # Contact info
    contact_info: dict[str, ExtractedField] = field(default_factory=dict)

    # Images
    images: list[ExtractedField] = field(default_factory=list)

    # Warnings and parsing info
    warnings: list[str] = field(default_factory=list)
    parser_version: str = "1.0"
    content_hash: str | None = None


class HTMLParseError(Exception):
    """HTML parsing error with context."""

    def __init__(self, message: str, selector: str | None = None):
        self.selector = selector
        super().__init__(message)


class HTMLParser:
    """
    Industrial HTML parser for manufacturer/supplier websites.

    Extracts structured data while preserving evidence for provenance.
    """

    # Boilerplate selectors to remove
    BOILERPLATE_SELECTORS = [
        "script",
        "style",
        "noscript",
        "iframe",
        "nav",
        "header",
        "footer",
        "aside",
        "[role='navigation']",
        "[role='banner']",
        "[role='contentinfo']",
        ".navigation",
        ".nav",
        ".menu",
        ".sidebar",
        ".widget",
        ".advertisement",
        ".ads",
        ".ad",
        ".banner",
        ".popup",
        ".modal",
        ".cookie",
        ".gdpr",
        "#navigation",
        "#nav",
        "#menu",
        "#sidebar",
        "#footer",
        "#header",
    ]

    # Contact info patterns
    EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
    # Improved phone pattern - matches various international formats
    PHONE_PATTERN = re.compile(
        r'(?:\+\d{1,3}[-.\s]?)?(?:\(\d{1,4}\)[-.\s]?)?\d{1,4}[-.\s]?\d{1,4}[-.\s]?\d{1,9}'
    )
    ADDRESS_KEYWORDS = [
        "address",
        "street",
        "road",
        "avenue",
        "lane",
        "drive",
        "boulevard",
        "parkway",
        "highway",
        "place",
        "court",
        "circle",
        "plaza",
        "square",
        "terrace",
        "city",
        "state",
        "zip",
        "postal",
        "country",
        "province",
        "region",
    ]

    def __init__(
        self,
        max_html_size: int = 5 * 1024 * 1024,  # 5 MB
        remove_boilerplate: bool = True,
        extract_tables: bool = True,
        extract_links: bool = True,
        extract_contact: bool = True,
        extract_images: bool = True,
        min_text_length: int = 50,
    ):
        self.max_html_size = max_html_size
        self.remove_boilerplate = remove_boilerplate
        self.extract_tables = extract_tables
        self.extract_links = extract_links
        self.extract_contact = extract_contact
        self.extract_images = extract_images
        self.min_text_length = min_text_length

    def parse(self, html: bytes | str, content_type: str, url: str) -> ParsedHTML:
        """
        Parse HTML into structured data with evidence tracking.

        Args:
            html: Raw HTML bytes or string
            content_type: Content-Type header value
            url: Source URL for resolving relative links

        Returns:
            ParsedHTML with all extracted fields and evidence
        """
        if isinstance(html, bytes):
            html_str = html.decode("utf-8", errors="replace")
        else:
            html_str = html

        # Size check
        truncated = False
        if len(html_str) > self.max_html_size:
            html_str = html_str[: self.max_html_size]
            truncated = True
            logger.warning("html_truncated", url=url, original_size=len(html), max_size=self.max_html_size)

        # Parse with lxml
        soup = BeautifulSoup(html_str, "lxml")

        # Compute content hash
        import hashlib

        content_hash = hashlib.sha256(html_str.encode("utf-8")).hexdigest()

        result = ParsedHTML(url=url, extracted_at=datetime.now(UTC), content_hash=content_hash)

        if truncated:
            result.warnings.append(f"HTML content truncated from {len(html)} to {self.max_html_size} bytes")

        # Store original text for contact info extraction (before boilerplate removal)
        original_text = soup.get_text()

        # Extract structured data first (before boilerplate removal)
        try:
            self._extract_metadata(soup, result, url)
        except Exception as e:
            result.warnings.append(f"Metadata extraction failed: {e}")

        try:
            self._extract_json_ld(soup, result)
        except Exception as e:
            result.warnings.append(f"JSON-LD extraction failed: {e}")

        try:
            self._extract_microdata(soup, result)
        except Exception as e:
            result.warnings.append(f"Microdata extraction failed: {e}")

        try:
            self._extract_rdfa(soup, result)
        except Exception as e:
            result.warnings.append(f"RDFa extraction failed: {e}")

        try:
            if self.extract_tables:
                self._extract_tables(soup, result, url)
        except Exception as e:
            result.warnings.append(f"Table extraction failed: {e}")

        try:
            if self.extract_links:
                self._extract_links(soup, result, url)
        except Exception as e:
            result.warnings.append(f"Link extraction failed: {e}")

        try:
            if self.extract_images:
                self._extract_images(soup, result, url)
        except Exception as e:
            result.warnings.append(f"Image extraction failed: {e}")

        # Extract contact info from original text (before boilerplate removal)
        try:
            if self.extract_contact:
                self._extract_contact_info_from_text(original_text, result)
        except Exception as e:
            result.warnings.append(f"Contact info extraction failed: {e}")

        # Remove boilerplate
        try:
            if self.remove_boilerplate:
                self._remove_boilerplate(soup)
        except Exception as e:
            result.warnings.append(f"Boilerplate removal failed: {e}")

        # Extract main content from cleaned soup
        try:
            self._extract_main_content(soup, result)
        except Exception as e:
            result.warnings.append(f"Main content extraction failed: {e}")

        return result

    def _get_selector(self, element: Tag) -> str:
        """Generate CSS selector for element."""
        if element.get("id"):
            return f"#{element['id']}"
        parts = []
        for parent in element.parents:
            if parent.name == "body":
                break
            if parent.name:
                siblings = [s for s in parent.children if isinstance(s, Tag) and s.name == element.name]
                if len(siblings) > 1:
                    idx = siblings.index(element) + 1
                    parts.append(f"{element.name}:nth-of-type({idx})")
                else:
                    parts.append(element.name)
                element = parent
                continue
            break
        return " > ".join(reversed(parts)) if parts else element.name or "unknown"

    def _extract_metadata(self, soup: BeautifulSoup, result: ParsedHTML, url: str) -> None:
        """Extract page metadata: title, meta tags, Open Graph, Twitter cards, canonical."""
        base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"

        # Title
        title_tag = soup.find("title")
        if title_tag and title_tag.string:
            result.title = ExtractedField(
                name="title",
                value=title_tag.string.strip(),
                evidence=[EvidenceRef(ParsedElementType.META_TAG, "title", raw_value=title_tag.string.strip())],
            )

        # Meta tags
        for meta in soup.find_all("meta"):
            name = meta.get("name", "").lower()
            property_attr = meta.get("property", "").lower()
            content = meta.get("content", "")
            selector = self._get_selector(meta)

            if not content:
                continue

            # Standard meta
            if name == "description":
                result.meta_description = ExtractedField(
                    name="description",
                    value=content,
                    evidence=[EvidenceRef(ParsedElementType.META_TAG, selector, "content", content)],
                )
            elif name == "keywords":
                keywords = [k.strip() for k in content.split(",") if k.strip()]
                result.meta_keywords = ExtractedField(
                    name="keywords",
                    value=keywords,
                    evidence=[EvidenceRef(ParsedElementType.META_TAG, selector, "content", content)],
                )

            # Open Graph
            elif property_attr.startswith("og:"):
                key = property_attr[3:]
                result.og_metadata[key] = ExtractedField(
                    name=f"og:{key}",
                    value=content,
                    evidence=[EvidenceRef(ParsedElementType.META_TAG, selector, "content", content)],
                )

            # Twitter cards
            elif name.startswith("twitter:"):
                key = name[8:]
                result.twitter_metadata[key] = ExtractedField(
                    name=f"twitter:{key}",
                    value=content,
                    evidence=[EvidenceRef(ParsedElementType.META_TAG, selector, "content", content)],
                )

        # Canonical URL
        canonical = soup.find("link", rel="canonical")
        if canonical and canonical.get("href"):
            href = urljoin(url, canonical["href"])
            result.canonical_url = ExtractedField(
                name="canonical_url",
                value=href,
                evidence=[
                    EvidenceRef(
                        ParsedElementType.META_TAG, "link[rel=canonical]", "href", href
                    )
                ],
            )

    def _extract_json_ld(self, soup: BeautifulSoup, result: ParsedHTML) -> None:
        """Extract Schema.org JSON-LD structured data."""
        scripts = soup.find_all("script", type="application/ld+json")

        for idx, script in enumerate(scripts):
            if not script.string:
                continue

            selector = f"script[type='application/ld+json']:nth-of-type({idx + 1})"

            try:
                data = json.loads(script.string.strip())
            except json.JSONDecodeError as e:
                result.warnings.append(f"Invalid JSON-LD at {selector}: {e}")
                continue

            # Handle @graph arrays, arrays, and single objects
            items = []
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict) and "@graph" in data:
                graph = data.get("@graph", [])
                if isinstance(graph, list):
                    items = graph
                else:
                    items = [data]
            else:
                items = [data]

            for item in items:
                if not isinstance(item, dict):
                    continue

                # Extract @type(s)
                types = item.get("@type", [])
                if isinstance(types, str):
                    types = [types]

                # Generate ID
                item_id = item.get("@id", str(uuid.uuid4()))

                # Extract properties (exclude @context, @type, @id, @graph)
                properties = {k: v for k, v in item.items() if not k.startswith("@")}

                record = SchemaOrgRecord(
                    id=item_id,
                    types=types,
                    properties=properties,
                    raw_json=item,
                    evidence=[
                        EvidenceRef(
                            ParsedElementType.JSON_LD,
                            selector,
                            raw_value=json.dumps(item)[:500],
                        )
                    ],
                )
                result.schema_org.append(record)

    def _extract_microdata(self, soup: BeautifulSoup, result: ParsedHTML) -> None:
        """Extract Microdata (itemscope, itemprop, itemtype)."""
        items = soup.find_all(attrs={"itemscope": True})

        for idx, item in enumerate(items):
            item_type = item.get("itemtype")
            item_id = item.get("itemid", f"microdata_{idx}")

            # Extract all itemprops within this itemscope
            props: dict[str, list[str]] = {}
            prop_elements = item.find_all(attrs={"itemprop": True})

            for prop in prop_elements:
                prop_name = prop.get("itemprop", "")
                if not prop_name:
                    continue

                # Get value based on element type
                if prop.name == "meta":
                    value = prop.get("content", "")
                elif prop.name in ("a", "link"):
                    value = prop.get("href", "")
                elif prop.name in ("img", "source"):
                    value = prop.get("src", "")
                elif prop.name == "time":
                    value = prop.get("datetime", prop.get_text(strip=True))
                elif prop.name == "data":
                    value = prop.get("value", prop.get_text(strip=True))
                else:
                    value = prop.get_text(strip=True)

                if value:
                    if prop_name not in props:
                        props[prop_name] = []
                    props[prop_name].append(value)

            if props or item_type:
                selector = self._get_selector(item)
                result.microdata.append(
                    MicrodataRecord(
                        id=item_id,
                        item_type=item_type,
                        properties=props,
                        evidence=[
                            EvidenceRef(
                                ParsedElementType.MICRODATA, selector, raw_value=str(item)[:500]
                            )
                        ],
                    )
                )

    def _extract_rdfa(self, soup: BeautifulSoup, result: ParsedHTML) -> None:
        """Extract RDFa (property, typeof, prefix)."""
        # Find elements with typeof (root of RDFa structure)
        roots = soup.find_all(attrs={"typeof": True})

        for idx, root in enumerate(roots):
            types = root.get("typeof", "").split()
            item_id = root.get("resource", root.get("about", f"rdfa_{idx}"))

            props: dict[str, list[str]] = {}
            # Find all property elements within this typeof
            prop_elements = root.find_all(attrs={"property": True})

            for prop in prop_elements:
                prop_names = prop.get("property", "").split()
                for prop_name in prop_names:
                    # Get value based on element
                    if prop.name == "meta":
                        value = prop.get("content", "")
                    elif prop.name in ("a", "link"):
                        value = prop.get("href", prop.get("resource", ""))
                    elif prop.name == "img":
                        value = prop.get("src", "")
                    elif prop.name == "time":
                        value = prop.get("datetime", prop.get_text(strip=True))
                    else:
                        value = prop.get("content", prop.get_text(strip=True))

                    if value:
                        if prop_name not in props:
                            props[prop_name] = []
                        props[prop_name].append(value)

            if props or types:
                selector = self._get_selector(root)
                result.rdfa.append(
                    RDFArecord(
                        id=item_id,
                        types=types,
                        properties=props,
                        evidence=[
                            EvidenceRef(ParsedElementType.RDFA, selector, raw_value=str(root)[:500])
                        ],
                    )
                )

    def _extract_tables(self, soup: BeautifulSoup, result: ParsedHTML, url: str) -> None:
        """Extract meaningful HTML tables (specifications, product data)."""
        tables = soup.find_all("table")

        table_count = 0
        for idx, table in enumerate(tables):
            # Skip layout tables (heuristic: has role=presentation, no headers, deeply nested)
            if table.get("role") == "presentation":
                continue

            # Check for nested tables (likely layout)
            nested_tables = table.find_all("table")
            if len(nested_tables) > 1:  # More than 1 means nested tables
                continue

            # Try to extract headers
            headers = []
            thead = table.find("thead")
            if thead:
                header_row = thead.find("tr")
                if header_row:
                    headers = [th.get_text(strip=True) for th in header_row.find_all(["th", "td"])]
            else:
                # Check first row for th elements
                first_row = table.find("tr")
                if first_row:
                    th_cells = first_row.find_all("th")
                    if th_cells:
                        headers = [th.get_text(strip=True) for th in th_cells]

            # Extract rows
            rows = []
            tbody = table.find("tbody") or table
            for row in tbody.find_all("tr"):
                cells = row.find_all(["td", "th"])
                if not cells:
                    continue
                cell_values = [cell.get_text(strip=True) for cell in cells]
                if headers and len(cell_values) == len(headers):
                    rows.append(dict(zip(headers, cell_values)))
                else:
                    # No headers or mismatch - use positional keys
                    rows.append({f"col_{i}": v for i, v in enumerate(cell_values)})

            if rows:
                caption = table.find("caption")
                caption_text = caption.get_text(strip=True) if caption else None

                selector = self._get_selector(table)
                result.tables.append(
                    ExtractedTable(
                        id=f"table_{table_count}",
                        caption=caption_text,
                        headers=headers,
                        rows=rows,
                        source_url=url,
                        evidence=[
                            EvidenceRef(
                                ParsedElementType.HTML_TABLE, selector, raw_value=str(table)[:500]
                            )
                        ],
                    )
                )
                table_count += 1

    def _remove_boilerplate(self, soup: BeautifulSoup) -> None:
        """Remove boilerplate elements from the soup."""
        for selector in self.BOILERPLATE_SELECTORS:
            for element in soup.select(selector):
                element.decompose()

        # Remove comments
        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()

        # Remove hidden elements
        for element in soup.find_all(style=True):
            style = element["style"].lower()
            if "display:none" in style or "visibility:hidden" in style:
                element.decompose()

        # Remove elements with hidden attribute
        for element in soup.find_all(attrs={"hidden": True}):
            element.decompose()

    def _extract_main_content(self, soup: BeautifulSoup, result: ParsedHTML) -> None:
        """Extract main content: headings, paragraphs, main text."""
        # Find main content area
        main = soup.find("main") or soup.find("article") or soup.find("div", role="main")
        content_area = main or soup.find("body") or soup

        # Headings
        for heading in content_area.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
            text = heading.get_text(strip=True)
            if text and len(text) >= 2:
                selector = self._get_selector(heading)
                result.headings.append(
                    ExtractedField(
                        name=f"{heading.name}",
                        value=text,
                        evidence=[EvidenceRef(ParsedElementType.HEADING, selector, raw_value=text)],
                    )
                )

        # Paragraphs
        paragraphs = []
        for p in content_area.find_all("p"):
            text = p.get_text(strip=True)
            if text and len(text) >= max(2, self.min_text_length // 10):  # More lenient for short content
                selector = self._get_selector(p)
                paragraphs.append(
                    ExtractedField(
                        name="paragraph",
                        value=text,
                        evidence=[EvidenceRef(ParsedElementType.PARAGRAPH, selector, raw_value=text)],
                    )
                )

        result.paragraphs = paragraphs

        # Main text (concatenated meaningful text)
        all_text = " ".join([p.value for p in paragraphs if p.value])
        if all_text:
            result.main_text = ExtractedField(
                name="main_text",
                value=all_text[:50000],  # Limit size
                evidence=[
                    EvidenceRef(ParsedElementType.PARAGRAPH, "body", raw_value=all_text[:500])
                ],
            )
        else:
            # Fallback: use all text from content area
            fallback_text = content_area.get_text(strip=True)
            if fallback_text:
                result.main_text = ExtractedField(
                    name="main_text",
                    value=fallback_text[:50000],
                    evidence=[EvidenceRef(ParsedElementType.PARAGRAPH, "body", raw_value=fallback_text[:500])],
                )

    def _extract_links(self, soup: BeautifulSoup, result: ParsedHTML, base_url: str) -> None:
        """Extract links with context."""
        for link in soup.find_all("a", href=True):
            href = link["href"]
            text = link.get_text(strip=True)
            title = link.get("title", "")

            # Filter out javascript:, mailto:, tel:, anchor links BEFORE resolving
            if href.startswith(("javascript:", "mailto:", "tel:", "#")):
                continue

            # Resolve relative URLs
            absolute_url = urljoin(base_url, href)

            selector = self._get_selector(link)
            link_data = {
                "url": absolute_url,
                "text": text,
                "title": title,
                "rel": link.get("rel", []),
            }

            result.links.append(
                ExtractedField(
                    name="link",
                    value=link_data,
                    evidence=[EvidenceRef(ParsedElementType.LINK, selector, "href", absolute_url)],
                )
            )

    def _extract_contact_info_from_text(self, text: str, result: ParsedHTML) -> None:
        """Extract contact information (email, phone, address) from text."""
        # Emails
        emails = set(self.EMAIL_PATTERN.findall(text))
        if emails:
            result.contact_info["emails"] = ExtractedField(
                name="emails",
                value=list(emails),
                evidence=[EvidenceRef(ParsedElementType.CONTACT_INFO, "body")],
            )

        # Phones
        phones = set(self.PHONE_PATTERN.findall(text))
        # Filter valid-looking phones (at least 7 digits)
        valid_phones = [p for p in phones if sum(c.isdigit() for c in p) >= 7]
        if valid_phones:
            result.contact_info["phones"] = ExtractedField(
                name="phones",
                value=valid_phones[:10],  # Limit
                evidence=[EvidenceRef(ParsedElementType.CONTACT_INFO, "body")],
            )

        # Addresses - look for address-like elements
        # We'll search the text for address patterns
        # This is a simple heuristic - in practice you might want more sophisticated NER
        lines = text.split("\n")
        addresses = []
        for line in lines:
            line = line.strip()
            if len(line) > 15 and len(line) < 200:
                # Check for address keywords OR common address patterns
                has_keyword = any(kw in line.lower() for kw in self.ADDRESS_KEYWORDS)
                has_digits = any(c.isdigit() for c in line)
                # Also check for common address patterns like "City, ST ZIP"
                has_city_state_zip = re.search(r'\b[A-Z][a-z]+,\s*[A-Z]{2}\s*\d{5}', line) is not None
                has_street_number = re.search(r'\b\d+\s+[A-Za-z]+\s+(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Boulevard|Blvd|Parkway|Pkwy|Highway|Hwy|Place|Pl|Court|Ct|Circle|Cir|Plaza|Terrace|Ter)\b', line, re.I) is not None
                
                if (has_keyword or has_city_state_zip or has_street_number) and has_digits:
                    addresses.append(line)
        
        if addresses:
            result.contact_info["addresses"] = ExtractedField(
                name="addresses",
                value=addresses[:5],
                evidence=[EvidenceRef(ParsedElementType.CONTACT_INFO, "body")],
            )

    def _extract_images(self, soup: BeautifulSoup, result: ParsedHTML, base_url: str) -> None:
        """Extract images with alt text."""
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if not src:
                continue

            absolute_url = urljoin(base_url, src)
            alt = img.get("alt", "")
            title = img.get("title", "")

            selector = self._get_selector(img)
            img_data = {
                "url": absolute_url,
                "alt": alt,
                "title": title,
                "width": img.get("width"),
                "height": img.get("height"),
            }

            result.images.append(
                ExtractedField(
                    name="image",
                    value=img_data,
                    evidence=[EvidenceRef(ParsedElementType.IMAGE, selector, "src", absolute_url)],
                )
            )


def parse_html(html: bytes | str, content_type: str, url: str) -> ParsedHTML:
    """
    Convenience function for parsing HTML.

    Args:
        html: Raw HTML bytes or string
        content_type: Content-Type header
        url: Source URL

    Returns:
        ParsedHTML with extracted structured data
    """
    parser = HTMLParser()
    return parser.parse(html, content_type, url)


__all__ = [
    "HTMLParser",
    "HTMLParseError",
    "ParsedHTML",
    "ExtractedField",
    "EvidenceRef",
    "SchemaOrgRecord",
    "MicrodataRecord",
    "RDFArecord",
    "ExtractedTable",
    "ParsedElementType",
    "parse_html",
]