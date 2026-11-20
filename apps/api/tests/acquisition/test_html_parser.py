"""
Tests for HTML Parser — Stage 2.2

Covers:
1. Basic HTML metadata extraction
2. Organization JSON-LD extraction
3. Product JSON-LD extraction
4. Nested JSON-LD and @graph support
5. Multiple JSON-LD blocks
6. Malformed JSON-LD handling
7. Microdata extraction
8. RDFa extraction
9. HTML specification table extraction
10. Multiple tables extraction
11. Empty and malformed documents
12. Duplicate structured data handling
13. Industrial product pages
14. Manufacturer company pages
15. Evidence and source URL preservation
16. Large HTML documents and parser limits
"""

import pytest
from pathlib import Path

from app.acquisition.html_parser import (
    HTMLParser,
    ParsedHTML,
    ExtractedField,
    EvidenceRef,
    SchemaOrgRecord,
    MicrodataRecord,
    RDFArecord,
    ExtractedTable,
    ParsedElementType,
    parse_html,
)


FIXTURE_DIR = Path(__file__).parent.parent / "fixtures" / "html"


def load_fixture(name: str) -> str:
    """Load HTML fixture file."""
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


class TestHTMLParserBasic:
    """Basic parser functionality tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.fixture
    def product_html(self):
        return load_fixture("product_page.html")

    @pytest.mark.asyncio
    async def test_parse_company_page_basic_metadata(self, parser, company_html):
        """Test extraction of basic metadata from company page."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert isinstance(result, ParsedHTML)
        assert result.url == "https://acme-motors.com/"
        assert result.content_hash is not None

        # Title
        assert result.title is not None
        assert "Acme Industrial Motors" in result.title.value

        # Meta description
        assert result.meta_description is not None
        assert "electric motors" in result.meta_description.value.lower()

        # Meta keywords
        assert result.meta_keywords is not None
        assert isinstance(result.meta_keywords.value, list)
        assert "electric motors" in result.meta_keywords.value

        # Canonical URL
        assert result.canonical_url is not None
        assert result.canonical_url.value == "https://acme-motors.com/"

    @pytest.mark.asyncio
    async def test_parse_company_page_open_graph(self, parser, company_html):
        """Test Open Graph metadata extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert "title" in result.og_metadata
        assert "Acme Industrial Motors" in result.og_metadata["title"].value

        assert "description" in result.og_metadata
        assert "ISO 9001" in result.og_metadata["description"].value

        assert "type" in result.og_metadata
        assert result.og_metadata["type"].value == "website"

        assert "url" in result.og_metadata
        assert result.og_metadata["url"].value == "https://acme-motors.com/"

        assert "image" in result.og_metadata
        assert "logo.png" in result.og_metadata["image"].value

    @pytest.mark.asyncio
    async def test_parse_company_page_twitter_cards(self, parser, company_html):
        """Test Twitter card metadata extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert "card" in result.twitter_metadata
        assert result.twitter_metadata["card"].value == "summary_large_image"

        assert "title" in result.twitter_metadata
        assert "Acme Industrial Motors" in result.twitter_metadata["title"].value

    @pytest.mark.asyncio
    async def test_parse_product_page_metadata(self, parser, product_html):
        """Test product page metadata extraction."""
        result = parser.parse(product_html, "text/html", "https://acme-motors.com/products/acme-5000-pump-motor")

        assert result.title is not None
        assert "ACME-5000" in result.title.value
        assert "50 HP" in result.title.value

        assert result.meta_description is not None
        assert "50 HP" in result.meta_description.value
        assert "TEFC" in result.meta_description.value

        # Open Graph product type
        assert result.og_metadata.get("type").value == "product"
        assert "price:amount" in result.og_metadata
        assert result.og_metadata["price:amount"].value == "3250.00"
        assert result.og_metadata["price:currency"].value == "USD"


class TestJSONLDExtraction:
    """JSON-LD / Schema.org structured data extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.fixture
    def product_html(self):
        return load_fixture("product_page.html")

    @pytest.fixture
    def catalog_html(self):
        return load_fixture("catalog_page.html")

    @pytest.mark.asyncio
    async def test_organization_json_ld(self, parser, company_html):
        """Test Organization JSON-LD extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert len(result.schema_org) >= 2  # Organization + WebPage

        org_records = [r for r in result.schema_org if "Organization" in r.types]
        assert len(org_records) >= 1

        org = org_records[0]
        assert "Organization" in org.types
        assert org.properties.get("name") == "Acme Industrial Motors"
        assert org.properties.get("url") == "https://acme-motors.com/"
        assert "address" in org.properties
        assert org.properties["address"].get("streetAddress") == "123 Industrial Parkway"
        assert org.properties["address"].get("addressLocality") == "Chicago"
        assert org.properties["telephone"] == "+1-312-555-0100"
        assert org.properties["email"] == "sales@acme-motors.com"

        # Check evidence
        assert len(org.evidence) > 0
        assert org.evidence[0].element_type == ParsedElementType.JSON_LD

    @pytest.mark.asyncio
    async def test_webpage_json_ld(self, parser, company_html):
        """Test WebPage JSON-LD extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        webpage_records = [r for r in result.schema_org if "WebPage" in r.types]
        assert len(webpage_records) >= 1

        wp = webpage_records[0]
        assert "WebPage" in wp.types
        assert wp.properties.get("url") == "https://acme-motors.com/"

    @pytest.mark.asyncio
    async def test_product_json_ld(self, parser, product_html):
        """Test Product JSON-LD extraction with specifications."""
        result = parser.parse(product_html, "text/html", "https://acme-motors.com/products/acme-5000-pump-motor")

        product_records = [r for r in result.schema_org if "Product" in r.types]
        assert len(product_records) >= 1

        product = product_records[0]
        assert "Product" in product.types
        assert product.properties.get("name") == "ACME-5000 Industrial Pump Motor"
        assert product.properties.get("sku") == "ACME-5000"
        assert product.properties.get("mpn") == "ACME-5000-PM"

        # Brand
        assert "brand" in product.properties
        assert product.properties["brand"].get("name") == "Acme Industrial Motors"

        # Offers
        assert "offers" in product.properties
        offer = product.properties["offers"]
        assert offer.get("price") == "3250.00"
        assert offer.get("priceCurrency") == "USD"
        assert offer.get("availability") == "https://schema.org/InStock"

        # Additional properties (specifications)
        assert "additionalProperty" in product.properties
        props = product.properties["additionalProperty"]
        assert isinstance(props, list)
        assert len(props) >= 8

        # Check specific spec values
        hp_prop = next((p for p in props if p.get("name") == "Horsepower"), None)
        assert hp_prop is not None
        assert hp_prop.get("value") == "50 HP"

        rpm_prop = next((p for p in props if p.get("name") == "Speed"), None)
        assert rpm_prop is not None
        assert rpm_prop.get("value") == "1800"

    @pytest.mark.asyncio
    async def test_itemlist_json_ld(self, parser, catalog_html):
        """Test ItemList JSON-LD extraction for catalog."""
        result = parser.parse(catalog_html, "text/html", "https://acme-motors.com/products/pump-motors")

        itemlist_records = [r for r in result.schema_org if "ItemList" in r.types]
        assert len(itemlist_records) >= 1

        catalog = itemlist_records[0]
        assert "ItemList" in catalog.types
        assert catalog.properties.get("numberOfItems") == 25

        items = catalog.properties.get("itemListElement", [])
        assert len(items) >= 3

        # Check first item
        first_item = items[0]
        assert first_item.get("@type") == "ListItem"
        assert first_item.get("position") == 1
        assert "item" in first_item
        assert first_item["item"].get("@type") == "Product"
        assert first_item["item"].get("name") == "ACME-1000 Pump Motor"

    @pytest.mark.asyncio
    async def test_multiple_json_ld_blocks(self, parser, company_html):
        """Test handling of multiple JSON-LD script blocks."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        # Should have both Organization and WebPage
        types_found = []
        for record in result.schema_org:
            types_found.extend(record.types)

        assert "Organization" in types_found
        assert "WebPage" in types_found

    @pytest.mark.asyncio
    async def test_malformed_json_ld_handling(self, parser):
        """Test graceful handling of malformed JSON-LD."""
        malformed_html = load_fixture("malformed_jsonld.html")
        result = parser.parse(malformed_html, "text/html", "https://example.com/")

        # Should have warning about malformed JSON-LD
        assert any("Invalid JSON-LD" in w for w in result.warnings)

        # Should still extract valid JSON-LD
        org_records = [r for r in result.schema_org if "Organization" in r.types]
        assert len(org_records) >= 1
        assert org_records[0].properties.get("name") == "Valid Organization"


class TestMicrodataExtraction:
    """Microdata (itemscope/itemprop) extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_microdata_organization(self, parser):
        """Test Microdata Organization extraction."""
        html = load_fixture("microdata_rdfa.html")
        result = parser.parse(html, "text/html", "https://microdata.example.com/")

        assert len(result.microdata) >= 1

        org = result.microdata[0]
        assert org.item_type == "https://schema.org/Organization"
        assert org.properties.get("name") == ["Microdata Test Company"]
        assert org.properties.get("url") == ["https://microdata.example.com/"]
        assert "streetAddress" in org.properties
        assert org.properties["streetAddress"] == ["456 Microdata Lane"]
        assert "addressLocality" in org.properties
        assert org.properties["telephone"] == ["+1-555-123-4567"]
        assert "email" in org.properties

    @pytest.mark.asyncio
    async def test_microdata_product(self, parser):
        """Test Microdata Product extraction."""
        html = load_fixture("microdata_rdfa.html")
        result = parser.parse(html, "text/html", "https://microdata.example.com/")

        # Should also find the product microdata
        product_records = [r for r in result.microdata if r.item_type == "https://schema.org/Product"]
        assert len(product_records) >= 1

        product = product_records[0]
        assert product.properties.get("name") == ["Mixed Format Product"]
        assert product.properties.get("sku") == ["MIX-001"]


class TestRDFAExtraction:
    """RDFa extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_rdfa_product(self, parser):
        """Test RDFa Product extraction."""
        html = load_fixture("microdata_rdfa.html")
        result = parser.parse(html, "text/html", "https://microdata.example.com/")

        assert len(result.rdfa) >= 1

        # Find the Product record
        product_records = [r for r in result.rdfa if "schema:Product" in r.types]
        assert len(product_records) >= 1
        product = product_records[0]
        assert "schema:Product" in product.types
        # The schema:name property may have multiple values due to nested items
        # Check that the first value is the product name
        assert "RDFa Test Product" in product.properties.get("schema:name", [])
        assert product.properties.get("schema:sku") == ["RDFa-001"]
        # Nested offers properties are flattened (price, priceCurrency, availability)
        assert "schema:price" in product.properties
        assert product.properties.get("schema:price") == ["299.99"]
        assert "schema:additionalProperty" in product.properties


class TestTableExtraction:
    """HTML table extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def product_html(self):
        return load_fixture("product_page.html")

    @pytest.fixture
    def catalog_html(self):
        return load_fixture("catalog_page.html")

    @pytest.fixture
    def multiple_tables_html(self):
        return load_fixture("multiple_tables.html")

    @pytest.mark.asyncio
    async def test_product_spec_table(self, parser, product_html):
        """Test product specification table extraction."""
        result = parser.parse(product_html, "text/html", "https://acme-motors.com/products/acme-5000-pump-motor")

        assert len(result.tables) >= 2  # Specs + Dimensions

        # Find spec table
        spec_table = next((t for t in result.tables if "Specifications" in (t.caption or "")), None)
        assert spec_table is not None
        assert spec_table.caption == "ACME-5000 Technical Specifications"
        assert "Parameter" in spec_table.headers
        assert "Value" in spec_table.headers
        assert "Unit" in spec_table.headers

        # Check row data
        hp_row = next((r for r in spec_table.rows if r.get("Parameter") == "Horsepower"), None)
        assert hp_row is not None
        assert hp_row.get("Value") == "50"
        assert hp_row.get("Unit") == "HP"

        voltage_row = next((r for r in spec_table.rows if r.get("Parameter") == "Voltage"), None)
        assert voltage_row is not None
        assert voltage_row.get("Value") == "460"
        assert voltage_row.get("Unit") == "V"

    @pytest.mark.asyncio
    async def test_dimensions_table(self, parser, product_html):
        """Test dimensions table extraction."""
        result = parser.parse(product_html, "text/html", "https://acme-motors.com/products/acme-5000-pump-motor")

        dim_table = next((t for t in result.tables if "Dimensions" in (t.caption or "")), None)
        assert dim_table is not None
        assert dim_table.caption == "Mounting Dimensions (inches)"
        assert "Dimension" in dim_table.headers
        assert "Value" in dim_table.headers

        c_dim = next((r for r in dim_table.rows if r.get("Dimension") == "C Dimension"), None)
        assert c_dim is not None
        assert c_dim.get("Value") == "30.5"

    @pytest.mark.asyncio
    async def test_catalog_table(self, parser, catalog_html):
        """Test catalog product table extraction."""
        result = parser.parse(catalog_html, "text/html", "https://acme-motors.com/products/pump-motors")

        catalog_table = next((t for t in result.tables if "Catalog" in (t.caption or "")), None)
        assert catalog_table is not None
        assert "Model" in catalog_table.headers
        assert "HP" in catalog_table.headers
        assert "Price (USD)" in catalog_table.headers

        # Check first row
        first_row = catalog_table.rows[0]
        assert first_row.get("Model") == "ACME-1000"
        assert first_row.get("HP") == "1"
        assert first_row.get("Price (USD)") == "$425"

    @pytest.mark.asyncio
    async def test_multiple_tables(self, parser, multiple_tables_html):
        """Test extraction of multiple tables on one page."""
        result = parser.parse(multiple_tables_html, "text/html", "https://example.com/")

        assert len(result.tables) >= 3  # Electrical + Mechanical + Performance

        # Check each table has correct headers
        electrical = next((t for t in result.tables if "Electrical" in (t.caption or "")), None)
        assert electrical is not None
        assert "Parameter" in electrical.headers

        mechanical = next((t for t in result.tables if "Mechanical" in (t.caption or "")), None)
        assert mechanical is not None

        performance = next((t for t in result.tables if "Speed vs Torque" in (t.caption or "")), None)
        assert performance is not None
        assert "Speed (RPM)" in performance.headers

    @pytest.mark.asyncio
    async def test_layout_table_skipped(self, parser, multiple_tables_html):
        """Test that layout tables are skipped."""
        result = parser.parse(multiple_tables_html, "text/html", "https://example.com/")

        # Layout table should not be in results (has nested tables/role=presentation)
        layout_tables = [t for t in result.tables if "Sidebar" in str(t.rows)]
        assert len(layout_tables) == 0


class TestMainContentExtraction:
    """Main content, headings, and text extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.mark.asyncio
    async def test_headings_extraction(self, parser, company_html):
        """Test heading extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert len(result.headings) >= 3  # h1 + h2s

        h1 = next((h for h in result.headings if "Acme Industrial Motors" in h.value), None)
        assert h1 is not None

        h2s = [h for h in result.headings if h.name == "h2"]
        assert len(h2s) >= 2

    @pytest.mark.asyncio
    async def test_paragraphs_extraction(self, parser, company_html):
        """Test paragraph extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert len(result.paragraphs) >= 2
        for p in result.paragraphs:
            assert len(p.value) >= parser.min_text_length

    @pytest.mark.asyncio
    async def test_main_text(self, parser, company_html):
        """Test main text concatenation."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert result.main_text is not None
        assert "Acme Industrial Motors" in result.main_text.value
        assert "electric motors" in result.main_text.value.lower()
        assert len(result.main_text.value) > 100


class TestLinkExtraction:
    """Link extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.mark.asyncio
    async def test_link_extraction(self, parser, company_html):
        """Test link extraction with absolute URL resolution."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert len(result.links) >= 4  # nav links

        # Check relative URLs are resolved
        for link in result.links:
            link_data = link.value
            assert link_data["url"].startswith("https://acme-motors.com/")
            assert "text" in link_data

        # Check specific links
        products_link = next((l for l in result.links if "/products" in l.value["url"]), None)
        assert products_link is not None

    @pytest.mark.asyncio
    async def test_link_filtering(self, parser):
        """Test that javascript:, mailto:, tel:, # links are filtered."""
        html = """
        <html><body>
            <a href="/valid">Valid</a>
            <a href="javascript:void(0)">JS</a>
            <a href="mailto:test@example.com">Email</a>
            <a href="tel:+1234567890">Phone</a>
            <a href="#anchor">Anchor</a>
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        urls = [l.value["url"] for l in result.links]
        assert "https://example.com/valid" in urls
        assert not any("javascript:" in u for u in urls)
        assert not any("mailto:" in u for u in urls)
        assert not any("tel:" in u for u in urls)
        assert not any("#anchor" in u for u in urls)


class TestContactInfoExtraction:
    """Contact information extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.mark.asyncio
    async def test_email_extraction(self, parser, company_html):
        """Test email extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert "emails" in result.contact_info
        emails = result.contact_info["emails"].value
        assert "sales@acme-motors.com" in emails

    @pytest.mark.asyncio
    async def test_phone_extraction(self, parser, company_html):
        """Test phone number extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert "phones" in result.contact_info
        phones = result.contact_info["phones"].value
        assert any("312-555-0100" in p for p in phones)

    @pytest.mark.asyncio
    async def test_address_extraction(self, parser, company_html):
        """Test address extraction."""
        result = parser.parse(company_html, "text/html", "https://acme-motors.com/")

        assert "addresses" in result.contact_info
        addresses = result.contact_info["addresses"].value
        assert len(addresses) >= 1
        assert any("Industrial Parkway" in a for a in addresses)
        assert any("Chicago" in a for a in addresses)


class TestImageExtraction:
    """Image extraction tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_image_extraction(self, parser):
        """Test image extraction with alt text."""
        html = """
        <html><body>
            <img src="/images/logo.png" alt="Company Logo" title="Acme Logo" width="200" height="100">
            <img data-src="/images/lazy.jpg" alt="Lazy loaded">
            <img src="/images/no-alt.jpg">
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        assert len(result.images) >= 2

        logo = next((i for i in result.images if "logo.png" in i.value["url"]), None)
        assert logo is not None
        assert logo.value["alt"] == "Company Logo"
        assert logo.value["title"] == "Acme Logo"
        assert logo.value["width"] == "200"
        assert logo.value["height"] == "100"

        lazy = next((i for i in result.images if "lazy.jpg" in i.value["url"]), None)
        assert lazy is not None
        assert lazy.value["alt"] == "Lazy loaded"


class TestBoilerplateRemoval:
    """Boilerplate removal tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_scripts_and_styles_removed(self, parser):
        """Test that scripts and styles are removed from content."""
        html = """
        <html><head>
            <script>alert('xss');</script>
            <style>.hidden { display: none; }</style>
        </head><body>
            <script>document.write('bad');</script>
            <p>Real content</p>
            <style>.more { color: red; }</style>
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        # Main text should not contain script/style content
        assert "alert" not in result.main_text.value
        assert "display: none" not in result.main_text.value
        assert "Real content" in result.main_text.value

    @pytest.mark.asyncio
    async def test_hidden_elements_removed(self, parser):
        """Test that hidden elements are removed."""
        html = """
        <html><body>
            <p>Visible content</p>
            <div style="display:none">Hidden content</div>
            <div style="visibility:hidden">Also hidden</div>
            <div hidden>Hidden attribute</div>
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        assert "Visible content" in result.main_text.value
        assert "Hidden content" not in result.main_text.value
        assert "Also hidden" not in result.main_text.value
        assert "Hidden attribute" not in result.main_text.value

    @pytest.mark.asyncio
    async def test_comments_removed(self, parser):
        """Test that HTML comments are removed."""
        html = """
        <html><body>
            <p>Real content</p>
            <!-- This is a comment -->
            <p>More content</p>
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        assert "Real content" in result.main_text.value
        assert "More content" in result.main_text.value
        assert "comment" not in result.main_text.value.lower()


class TestLargeDocumentHandling:
    """Large document and limit tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser(max_html_size=1024)  # 1 KB limit

    @pytest.mark.asyncio
    async def test_html_truncation(self, parser):
        """Test that large HTML is truncated."""
        large_html = "<html><body>" + "<p>Content " + "x" * 2000 + "</p>" * 10 + "</body></html>"
        result = parser.parse(large_html, "text/html", "https://example.com/")

        # Should have warning about truncation
        assert any("truncated" in w.lower() for w in result.warnings)

    @pytest.fixture
    def default_parser(self):
        return HTMLParser()

    @pytest.fixture
    def company_html(self):
        return load_fixture("company_page.html")

    @pytest.mark.asyncio
    async def test_evidence_preservation(self, default_parser, company_html):
        """Test that all extracted fields have evidence references."""
        result = default_parser.parse(company_html, "text/html", "https://acme-motors.com/")

        # Title has evidence
        assert result.title is not None
        assert len(result.title.evidence) > 0
        assert result.title.evidence[0].element_type == ParsedElementType.META_TAG

        # Meta description has evidence
        assert result.meta_description is not None
        assert len(result.meta_description.evidence) > 0

        # JSON-LD has evidence
        for record in result.schema_org:
            assert len(record.evidence) > 0
            assert record.evidence[0].element_type == ParsedElementType.JSON_LD

        # Tables have evidence
        for table in result.tables:
            assert len(table.evidence) > 0
            assert table.evidence[0].element_type == ParsedElementType.HTML_TABLE


class TestParseHtmlFunction:
    """Convenience function tests."""

    @pytest.mark.asyncio
    async def test_parse_html_function(self):
        """Test the parse_html convenience function."""
        html = "<html><head><title>Test</title></head><body><p>Content</p></body></html>"
        result = parse_html(html, "text/html", "https://example.com/")

        assert isinstance(result, ParsedHTML)
        assert result.title is not None
        assert result.title.value == "Test"


class TestDuplicateStructuredData:
    """Duplicate structured data handling."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_duplicate_json_ld_same_type(self, parser):
        """Test handling of duplicate JSON-LD of same type."""
        html = """
        <html><head>
            <script type="application/ld+json">
            {"@context": "https://schema.org", "@type": "Product", "name": "Product A", "sku": "A1"}
            </script>
            <script type="application/ld+json">
            {"@context": "https://schema.org", "@type": "Product", "name": "Product B", "sku": "B2"}
            </script>
        </head><body></body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        products = [r for r in result.schema_org if "Product" in r.types]
        assert len(products) == 2
        assert products[0].properties.get("name") == "Product A"
        assert products[1].properties.get("name") == "Product B"


class TestEdgeCases:
    """Edge case tests."""

    @pytest.fixture
    def parser(self):
        return HTMLParser()

    @pytest.mark.asyncio
    async def test_empty_document(self, parser):
        """Test empty document handling."""
        result = parser.parse("<html></html>", "text/html", "https://example.com/")
        assert result.title is None
        assert len(result.warnings) == 0

    @pytest.mark.asyncio
    async def test_missing_meta_tags(self, parser):
        """Test handling of missing meta tags."""
        html = "<html><head><title>No Meta</title></head><body><p>Content</p></body></html>"
        result = parser.parse(html, "text/html", "https://example.com/")
        assert result.title is not None
        assert result.meta_description is None
        assert result.meta_keywords is None

    @pytest.mark.asyncio
    async def test_relative_url_resolution(self, parser):
        """Test relative URL resolution in links and images."""
        html = """
        <html><body>
            <a href="/relative">Relative</a>
            <a href="relative/page">Relative page</a>
            <a href="https://absolute.com">Absolute</a>
            <img src="/image.png" alt="Image">
        </body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/base/")

        urls = [l.value["url"] for l in result.links]
        assert "https://example.com/relative" in urls
        assert "https://example.com/base/relative/page" in urls
        assert "https://absolute.com" in urls

        img_urls = [i.value["url"] for i in result.images]
        assert "https://example.com/image.png" in img_urls

    @pytest.mark.asyncio
    async def test_nested_json_ld_graph(self, parser):
        """Test @graph array in JSON-LD."""
        html = """
        <html><head>
            <script type="application/ld+json">
            {
                "@context": "https://schema.org",
                "@graph": [
                    {"@type": "Organization", "@id": "#org", "name": "Graph Org"},
                    {"@type": "Product", "@id": "#prod", "name": "Graph Product"}
                ]
            }
            </script>
        </head><body></body></html>
        """
        result = parser.parse(html, "text/html", "https://example.com/")

        org_records = [r for r in result.schema_org if "Organization" in r.types]
        prod_records = [r for r in result.schema_org if "Product" in r.types]

        assert len(org_records) >= 1
        assert org_records[0].properties.get("name") == "Graph Org"

        assert len(prod_records) >= 1
        assert prod_records[0].properties.get("name") == "Graph Product"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])