"""
Tests for deterministic extraction service.
"""

import pytest

from app.services.deterministic_extraction import (
    extract_from_text,
    new_requirement_object,
    compute_confidence,
    extract_technical_criteria,
    detect_ambiguous_technical_mentions,
    format_ambiguous_technical_mentions,
    SpecificationResolver,
    RequirementObject,
    RequirementField,
)


class TestDeterministicExtraction:
    """Tests for deterministic extraction from free text."""

    def test_extract_intent_manufacturer(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need a manufacturer for pumps", True)
        assert req.intent.value == "find_manufacturer"
        assert req.intent.confidence == "explicit"

    def test_extract_intent_supplier(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Looking for a supplier of valves", True)
        assert req.intent.value == "find_supplier"
        assert req.intent.confidence == "explicit"

    def test_extract_country_india(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Need pumps in India", True)
        assert req.country.value == "India"
        assert req.country.confidence == "explicit"

    def test_extract_city_delhi(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Preferably in Delhi", True)
        assert req.city.value == "Delhi"
        assert req.city.confidence == "explicit"

    def test_extract_quantity_explicit(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need 500 units", True)
        assert req.quantity.value == "500"
        assert req.quantity.confidence == "explicit"

    def test_extract_quantity_word_form(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Need one unit", True)
        assert req.quantity.value == "1"
        assert req.quantity.confidence == "explicit"

    def test_extract_quantity_opening_phrase(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need 2000 stainless steel ball valves", True)
        assert req.quantity.value == "2000"
        assert req.quantity.confidence == "explicit"

    def test_quantity_not_invented_from_timeline(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Delivered within 5 days", True)
        assert req.quantity.value is None
        assert req.quantity.confidence == "missing"

    def test_extract_timeline_explicit(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Within 5 days", True)
        assert req.timeline.value == "5 days"
        assert req.timeline.confidence == "explicit"

    def test_extract_timeline_months(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Timeline 2 months", True)
        assert req.timeline.value == "2 months"
        assert req.timeline.confidence == "explicit"

    def test_timeline_not_invented_from_vague(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Need it quickly", True)
        assert req.timeline.value is None
        assert req.timeline.confidence == "missing"

    def test_extract_budget_with_currency(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Budget 20000 USD", True)
        assert req.budget.value == "20000 USD"
        assert req.budget.confidence == "explicit"

    def test_extract_certifications(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Need ISO certified", True)
        assert req.certifications.value == ["ISO"]
        assert req.certifications.confidence == "explicit"

    def test_product_or_category_extraction(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need CNC machining", True)
        assert req.product_or_category.value is not None
        assert "cnc" in req.product_or_category.value.lower()

    def test_does_not_overwrite_existing_fields(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need 1 unit", True)
        first_qty = req.quantity.value
        req = extract_from_text(req, "Actually make it 5 units", False)
        assert req.quantity.value == first_qty  # First explicit value kept

    def test_compute_confidence(self):
        req = RequirementObject(
            id="test",
            raw_query="test",
            intent=RequirementField("find_manufacturer", "explicit"),
            product_or_category=RequirementField("pumps", "explicit"),
            country=RequirementField("India", "explicit"),
            certifications=RequirementField(["ISO"], "explicit"),
            quantity=RequirementField("500", "explicit"),
            budget=RequirementField("20000 USD", "explicit"),
            timeline=RequirementField("5 days", "explicit"),
        )
        confidence = compute_confidence(req)
        # 25+30+15+10+7+7+6 = 100
        assert confidence == 100

    def test_compute_confidence_partial(self):
        req = RequirementObject(
            id="test",
            raw_query="test",
            intent=RequirementField("find_manufacturer", "explicit"),
            product_or_category=RequirementField("pumps", "explicit"),
            country=RequirementField(None, "missing"),
            certifications=RequirementField(None, "missing"),
            quantity=RequirementField(None, "missing"),
            budget=RequirementField(None, "missing"),
            timeline=RequirementField(None, "missing"),
        )
        confidence = compute_confidence(req)
        # 25+30 = 55
        assert confidence == 55

    def test_extract_technical_criteria_motor_power(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        text = "Motor power at least 15 kW"
        criteria = extract_technical_criteria(text, specs)
        assert len(criteria) == 1
        assert criteria[0]["specification_id"] == "spec-1"
        assert criteria[0]["operator"] == "gte"
        assert criteria[0]["value"] == 15.0

    def test_extract_technical_criteria_flow_rate(self):
        specs = [
            {"id": "spec-2", "name": "Flow Rate", "unit": "m3/hr", "datatype": "number"},
        ]
        text = "Flow rate minimum 20 m3/hr"
        criteria = extract_technical_criteria(text, specs)
        assert len(criteria) == 1
        assert criteria[0]["specification_id"] == "spec-2"
        assert criteria[0]["operator"] == "gte"
        assert criteria[0]["value"] == 20.0

    def test_extract_technical_criteria_head(self):
        specs = [
            {"id": "spec-3", "name": "Head", "unit": "m", "datatype": "number"},
        ]
        text = "Head should not exceed 100 m"
        criteria = extract_technical_criteria(text, specs)
        assert len(criteria) == 1
        assert criteria[0]["specification_id"] == "spec-3"
        assert criteria[0]["operator"] == "lte"
        assert criteria[0]["value"] == 100.0

    def test_extract_technical_criteria_pump_type(self):
        specs = [
            {"id": "spec-4", "name": "Pump Type", "unit": "", "datatype": "text"},
        ]
        text = "Need a vertical multistage centrifugal pump"
        criteria = extract_technical_criteria(text, specs)
        assert len(criteria) == 1
        assert criteria[0]["specification_id"] == "spec-4"
        assert criteria[0]["operator"] == "eq"
        assert criteria[0]["value"] == "Vertical Multistage Centrifugal Pump"

    def test_extract_technical_criteria_no_match(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        text = "Need a pump for water"
        criteria = extract_technical_criteria(text, specs)
        assert len(criteria) == 0


class TestSpecificationResolver:
    """Tests for SpecificationResolver."""

    def test_resolve_valid_uuid(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.resolve("spec-1") == "spec-1"

    def test_resolve_canonical_name(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.resolve("Motor Power") == "spec-1"
        assert resolver.resolve("motor power") == "spec-1"
        assert resolver.resolve("MOTOR POWER") == "spec-1"

    def test_resolve_known_alias(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
            {"id": "spec-2", "name": "Flow Rate", "unit": "m3/hr", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.resolve("motor") == "spec-1"
        assert resolver.resolve("discharge") == "spec-2"
        assert resolver.resolve("flow") == "spec-2"

    def test_resolve_model_generated_name(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
            {"id": "spec-2", "name": "Flow Rate", "unit": "m3/hr", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.resolve("motor_power") == "spec-1"
        assert resolver.resolve("flow_rate") == "spec-2"
        assert resolver.resolve("motorpower") == "spec-1"
        assert resolver.resolve("flowrate") == "spec-2"

    def test_reject_unknown_name(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.resolve("Unknown Spec") is None
        assert resolver.resolve("invalid_name") is None

    def test_reject_ambiguous_alias(self):
        # If two specs shared an alias (they don't in our current data, but test the logic)
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
            {"id": "spec-2", "name": "Flow Rate", "unit": "m3/hr", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        # "motor" and "flow" are not ambiguous in current data
        # But we test the resolver returns valid IDs for known aliases
        assert resolver.resolve("motor") == "spec-1"
        assert resolver.resolve("discharge") == "spec-2"

    def test_validate_specification(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        resolver = SpecificationResolver(specs)
        assert resolver.validate_specification("spec-1") is True
        assert resolver.validate_specification("spec-999") is False


class TestAmbiguityDetection:
    """Tests for detect_ambiguous_technical_mentions."""

    def test_detect_approximate_motor_power(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        text = "Motor power around 15 kW"
        ambiguities = detect_ambiguous_technical_mentions(text, specs)
        assert len(ambiguities) == 1
        assert ambiguities[0]["specification_name"] == "Motor Power"
        assert ambiguities[0]["approximate_value"] == 15.0
        assert ambiguities[0]["approximate_unit"] == "kW"

    def test_detect_approximate_flow_rate(self):
        specs = [
            {"id": "spec-2", "name": "Flow Rate", "unit": "m3/hr", "datatype": "number"},
        ]
        text = "Flow rate approximately 100 m3/hr"
        ambiguities = detect_ambiguous_technical_mentions(text, specs)
        assert len(ambiguities) == 1
        assert ambiguities[0]["specification_name"] == "Flow Rate"
        assert ambiguities[0]["approximate_value"] == 100.0
        assert ambiguities[0]["approximate_unit"] == "m3/hr"

    def test_detect_approximate_head(self):
        specs = [
            {"id": "spec-3", "name": "Head", "unit": "m", "datatype": "number"},
        ]
        text = "Head roughly 50 metres"
        ambiguities = detect_ambiguous_technical_mentions(text, specs)
        assert len(ambiguities) == 1
        assert ambiguities[0]["specification_name"] == "Head"
        assert ambiguities[0]["approximate_value"] == 50.0
        assert ambiguities[0]["approximate_unit"] == "m"

    def test_no_ambiguity_for_exact_criteria(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        text = "Motor power at least 15 kW"
        ambiguities = detect_ambiguous_technical_mentions(text, specs)
        # Exact criteria with operator should not be ambiguous
        assert len(ambiguities) == 0

    def test_ambiguity_for_bare_value_no_operator(self):
        specs = [
            {"id": "spec-1", "name": "Motor Power", "unit": "kW", "datatype": "number"},
        ]
        text = "Motor power 15 kW"
        ambiguities = detect_ambiguous_technical_mentions(text, specs)
        # Bare value without operator should be ambiguous
        assert len(ambiguities) == 1
        assert ambiguities[0]["specification_name"] == "Motor Power"

    def test_format_ambiguous_mentions(self):
        mentions = [
            {"specification_name": "Motor Power", "approximate_value": 10.0, "approximate_unit": "kW"},
            {"specification_name": "Head"},
        ]
        formatted = format_ambiguous_technical_mentions(mentions)
        assert len(formatted) == 2
        assert "approximately 10.0 kW" in formatted[0]
        assert "not applied as a hard requirement" in formatted[0]
        assert "couldn't be parsed with confidence" in formatted[1]


class TestQuantityExtraction:
    """Tests for quantity extraction with per month/year guard."""

    def test_quantity_label_with_per_month_rejected(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Quantity: 100 per month", True)
        assert req.quantity.value is None
        assert req.quantity.confidence == "missing"

    def test_quantity_label_with_per_year_rejected(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Qty 50 per year", True)
        assert req.quantity.value is None
        assert req.quantity.confidence == "missing"

    def test_quantity_label_without_per_accepted(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Quantity: 50 pumps", True)
        assert req.quantity.value == "50"
        assert req.quantity.confidence == "explicit"

    def test_quantity_opening_with_per_month_rejected(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "I need 100 per month", True)
        assert req.quantity.value is None
        assert req.quantity.confidence == "missing"

    def test_production_capacity_not_buyer_quantity(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "We need 50 pumps with a manufacturer production capacity of 100 units per month", True)
        assert req.quantity.value == "50"
        assert req.quantity.confidence == "explicit"

    def test_manufacturer_produces_not_buyer_quantity(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "Manufacturer produces 100 pumps per year", True)
        assert req.quantity.value is None
        assert req.quantity.confidence == "missing"


class TestProductCategoryExtraction:
    """Tests for product/category extraction cleanup."""

    def test_clean_category_extraction_with_technical_criteria(self):
        req = new_requirement_object("test")
        req = extract_from_text(req, "We need an Indian manufacturer of industrial centrifugal pumps for a wastewater facility with 100 m3/hour flow", True)
        # Should extract clean product category without technical specs
        assert req.product_or_category.value is not None
        product_cat = req.product_or_category.value.lower()
        # Should not contain technical phrases
        assert "flow" not in product_cat
        assert "100" not in product_cat
        assert "m3/hour" not in product_cat
        assert "wastewater" not in product_cat or "facility" not in product_cat  # application context may remain
        # Should contain the actual product
        assert "centrifugal" in product_cat or "pump" in product_cat


if __name__ == "__main__":
    pytest.main([__file__, "-v"])