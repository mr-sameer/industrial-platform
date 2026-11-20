"""
Requirement Extraction Service — Orchestrates Nemotron + deterministic extraction.
Implements conflict resolution, validation, and deterministic fallback.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.services.deterministic_extraction import (
    extract_from_text,
    new_requirement_object,
    compute_confidence,
    to_dict,
    extract_technical_criteria,
    detect_ambiguous_technical_mentions,
    format_ambiguous_technical_mentions,
    SpecificationResolver,
    RequirementObject as DetRequirementObject,
)

logger = logging.getLogger(__name__)


class RequirementExtractionService:
    """
    Orchestrates requirement extraction with deterministic + Nemotron hybrid approach.
    Deterministic extraction is the baseline; Nemotron fills gaps with validated output.
    """

    def __init__(self):
        pass

    async def extract(
        self,
        text: str,
        existing_requirement: dict | None = None,
        specifications: list[dict] | None = None,
    ) -> dict:
        """
        Extract requirement fields from text using deterministic + Nemotron hybrid.
        Returns merged result with provenance tracking.

        Args:
            text: The buyer's natural language query
            existing_requirement: Previously extracted fields to build upon
            specifications: Category specifications for technical criteria extraction
        """
        # First, run deterministic extraction (always runs, always available)
        # If existing_requirement is provided, use it as the base for deterministic extraction
        if existing_requirement:
            base_req = self._dict_to_requirement_object(existing_requirement, text)
        else:
            base_req = new_requirement_object(text)
        deterministic_obj = extract_from_text(base_req, text, is_first_message=not bool(existing_requirement))

        # Extract technical criteria if specifications are provided
        if specifications:
            tech_criteria = extract_technical_criteria(text, specifications)
            deterministic_obj.technical_criteria = tech_criteria

        deterministic_obj.overall_confidence = compute_confidence(deterministic_obj)
        deterministic_dict = to_dict(deterministic_obj)

        # Run ambiguity detection on deterministic extraction if specs provided
        deterministic_ambiguities = []
        if specifications:
            det_ambiguities = detect_ambiguous_technical_mentions(text, specifications)
            if det_ambiguities:
                deterministic_ambiguities = format_ambiguous_technical_mentions(det_ambiguities)

        # If Nemotron disabled, return deterministic result
        settings = get_settings()
        if not settings.enable_nemotron_extraction:
            result = self._format_result(deterministic_dict, "deterministic")
            if deterministic_ambiguities:
                result["ambiguities"].extend(deterministic_ambiguities)
            return result

        # Try Nemotron extraction
        nemotron_result = None
        try:
            nemotron_result = await self._call_nemotron(text, existing_requirement)
        except Exception as e:
            # Log but don't fail - fall back to deterministic
            logger.warning(f"Nemotron extraction failed: {e}")

        if nemotron_result is None:
            return self._format_result(deterministic_dict, "deterministic")

        # Merge results with conflict resolution
        merged_dict = self._merge_extractions(
            deterministic_obj, nemotron_result, existing_requirement, specifications
        )
        return self._format_result(merged_dict, "hybrid")

    def _dict_to_requirement_object(self, req_dict: dict, raw_query: str) -> "DetRequirementObject":
        """Convert a requirement dict (from API) to a RequirementObject for deterministic extraction."""
        from app.services.deterministic_extraction import RequirementObject, RequirementField
        
        obj = RequirementObject(
            id=req_dict.get("id", ""),
            raw_query=raw_query,
        )
        
        # Map API fields to RequirementObject fields
        field_mapping = {
            "intent": ("intent", lambda v: v.get("type") if v else None),
            "productOrCategory": ("product_or_category", lambda v: v.get("value") if v else None),
            "country": ("country", lambda v: v.get("value") if v else None),
            "city": ("city", lambda v: v.get("value") if v else None),
            "certifications": ("certifications", lambda v: v.get("value") if v else None),
            "quantity": ("quantity", lambda v: v.get("value") if v else None),
            "budget": ("budget", lambda v: v.get("value") if v else None),
            "timeline": ("timeline", lambda v: v.get("value") if v else None),
        }
        
        for api_field, (obj_field, extractor) in field_mapping.items():
            if api_field in req_dict and req_dict[api_field] is not None:
                value = extractor(req_dict[api_field])
                confidence = req_dict[api_field].get("confidence", "explicit") if req_dict[api_field] else "missing"
                setattr(obj, obj_field, RequirementField(value, confidence))
        
        # Handle technical criteria
        if "technicalCriteria" in req_dict and req_dict["technicalCriteria"]:
            obj.technical_criteria = req_dict["technicalCriteria"]
        
        return obj

    async def _call_nemotron(self, text: str, existing_requirement: dict | None = None) -> dict | None:
        """Call Nemotron and parse response. Returns None on any failure."""
        from app.services.nemotron_client import NemotronClient, NemotronConfig, NemotronRequest

        settings = get_settings()
        if not settings.nemotron_api_key:
            return None

        config = NemotronConfig(
            api_key=settings.nemotron_api_key,
            base_url=settings.nemotron_base_url,
            model=settings.nemotron_model,
            timeout_seconds=settings.nemotron_timeout_seconds,
        )
        client = NemotronClient(config=config)

        try:
            request = NemotronRequest(
                text=text,
                existing_requirement=existing_requirement,
            )
            response = await client.extract(request)
            await client.close()
            return self._nemotron_response_to_dict(response, text)
        except Exception as e:
            logger.warning(f"Nemotron extraction failed: {e}")
            return None

    def _nemotron_response_to_dict(self, response, raw_query: str = "") -> dict:
        """Convert NemotronResponse to dict format matching deterministic output."""
        def field_to_dict(field_obj: Any | None) -> dict | None:
            if field_obj is None:
                return None
            if isinstance(field_obj, dict):
                return field_obj
            # NemotronResponse fields are objects with value/confidence
            return {"value": getattr(field_obj, "value", None), "confidence": getattr(field_obj, "confidence", "missing")}

        def criteria_to_list(criteria: list | None) -> list:
            if not criteria:
                return []
            result = []
            for c in criteria:
                if isinstance(c, dict):
                    # Already a dict (from json_object response), ensure it has confidence
                    if "confidence" not in c:
                        c = {**c, "confidence": "explicit"}
                    result.append(c)
                else:
                    result.append({
                        "specification_id": getattr(c, "specification_id", None),
                        "operator": getattr(c, "operator", None),
                        "value": getattr(c, "value", None),
                        "confidence": getattr(c, "confidence", "missing"),
                    })
            return result

        return {
            "intent": field_to_dict(response.intent),
            "productOrCategory": field_to_dict(response.product_or_category),
            "country": field_to_dict(response.country),
            "city": field_to_dict(response.city),
            "certifications": field_to_dict(response.certifications),
            "quantity": field_to_dict(response.quantity),
            "budget": field_to_dict(response.budget),
            "timeline": field_to_dict(response.timeline),
            "technicalCriteria": criteria_to_list(response.technical_criteria),
            "ambiguities": response.ambiguities or [],
            "unrecognized": response.unrecognized or [],
            "overallConfidence": response.overall_confidence or 0.0,
            "raw_query": raw_query,
        }

    def _normalize_field_value(self, field_value: Any, field_name: str = "") -> dict | None:
        """
        Normalize a field value from Nemotron to the standard dict format.
        Handles various output shapes from the model.
        """
        if field_value is None:
            return None
        if isinstance(field_value, dict):
            # Already in expected format, ensure confidence exists
            if "confidence" not in field_value and "value" in field_value:
                return {**field_value, "confidence": "explicit"}
            # For intent field, ensure "type" key exists (deterministic uses "type")
            if field_name == "intent" and "value" in field_value and "type" not in field_value:
                return {**field_value, "type": field_value["value"]}
            return field_value
        if isinstance(field_value, list):
            # List-valued field (e.g., certifications) - wrap in standard format
            return {"value": field_value, "confidence": "explicit"}
        if isinstance(field_value, (str, int, float, bool)):
            # Primitive value - wrap in standard format
            return {"value": field_value, "confidence": "explicit"}
        # Unknown type - log and return None
        logger.warning(f"Unknown field value type: {type(field_value)} = {field_value}")
        return None

    def _get_field_confidence(self, field_value: Any) -> str:
        """Extract confidence from a normalized field value."""
        if not field_value or not isinstance(field_value, dict):
            return "missing"
        return field_value.get("confidence", "missing")

    def _get_field_value(self, field_value: Any, field_name: str = "") -> Any:
        """Extract value from a normalized field value."""
        if not field_value or not isinstance(field_value, dict):
            return None
        # Intent uses "type" as value key, others use "value"
        if field_name == "intent":
            return field_value.get("type")
        return field_value.get("value")

    def _merge_extractions(
        self,
        deterministic_obj: DetRequirementObject,
        nemotron_dict: dict,
        existing_requirement: dict | None = None,
        specifications: list[dict] | None = None,
    ) -> dict:
        """
        Merge deterministic and Nemotron results with conflict resolution.

        Rules:
        - Deterministic is ground truth; never overwritten
        - Nemotron fills gaps (missing -> explicit/inferred)
        - Conflicts: deterministic wins, Nemotron marked as ambiguous
        - Invalid Nemotron suggestions (bad spec IDs, operators) are rejected
        - Nemotron spec identifiers are resolved to canonical UUIDs using SpecificationResolver
        """
        # Start with deterministic result as base
        merged = to_dict(deterministic_obj)

        # Track ambiguities for UI
        ambiguities = list(nemotron_dict.get("ambiguities", []))
        unrecognized = list(nemotron_dict.get("unrecognized", []))

        # Fields that Nemotron can fill (matching the dict keys)
        fillable_fields = [
            "intent", "productOrCategory", "country", "city",
            "certifications", "quantity", "budget", "timeline",
        ]

        for field in fillable_fields:
            det_value = merged.get(field)
            nemo_raw = nemotron_dict.get(field)
            nemo_value = self._normalize_field_value(nemo_raw, field)

            # Check if deterministic has a confident value
            det_confidence = det_value.get("confidence") if det_value else "missing"
            det_has_confident = det_confidence in ("explicit", "inferred") and self._get_field_value(det_value, field) is not None

            nemo_confidence = self._get_field_confidence(nemo_value)
            nemo_has_confident = nemo_confidence in ("explicit", "inferred") and self._get_field_value(nemo_value, field) is not None

            if det_has_confident:
                # Deterministic already has a confident value - keep it
                if nemo_has_confident:
                    det_val = self._get_field_value(det_value, field)
                    nemo_val = self._get_field_value(nemo_value, field)
                    if det_val != nemo_val:
                        # Conflict! Deterministic wins, mark as ambiguous
                        logger.info(f"Conflict in {field}: deterministic={det_val} vs nemotron={nemo_val}")
                        ambiguities.append({
                            "field": field,
                            "reason": f"Deterministic extraction found '{det_val}' but Nemotron suggested '{nemo_val}'",
                            "suggestions": [str(det_val), str(nemo_val)] if det_val and nemo_val else [],
                        })
                continue

            # Deterministic doesn't have this field or has low confidence
            # Use Nemotron if it has explicit/inferred confidence
            if nemo_has_confident:
                merged[field] = nemo_value

        # Technical criteria need special handling - validate against known specs
        # (exclude from fillable_fields to avoid normalizing invalid criteria)
        nemo_criteria = nemotron_dict.get("technicalCriteria", [])
        if nemo_criteria and specifications:
            # Create resolver for this category's specifications
            resolver = SpecificationResolver(specifications)
            
            validated_criteria = self._validate_technical_criteria(nemo_criteria, resolver)
            if validated_criteria:
                # Merge with deterministic criteria, avoiding duplicates by spec_id
                det_criteria = merged.get("technicalCriteria", [])
                det_spec_ids = {c.get("specification_id") for c in det_criteria}
                for nc in validated_criteria:
                    if nc.get("specification_id") not in det_spec_ids:
                        det_criteria.append(nc)
                merged["technicalCriteria"] = det_criteria
            
            # Also run ambiguity detection on Nemotron's output to catch any
            # approximate values it may have extracted
            nemo_ambiguities = detect_ambiguous_technical_mentions(
                nemotron_dict.get("raw_query", ""), specifications
            )
            if nemo_ambiguities:
                formatted = format_ambiguous_technical_mentions(nemo_ambiguities)
                # Avoid duplicates with deterministic ambiguities
                for fa in formatted:
                    if fa not in ambiguities:
                        ambiguities.append(fa)

        merged["ambiguities"] = ambiguities
        merged["unrecognized"] = unrecognized
        merged["overallConfidence"] = max(
            merged.get("overallConfidence", 0),
            nemotron_dict.get("overallConfidence", 0)
        )

        return merged

    def _validate_technical_criteria(self, criteria: list, resolver: SpecificationResolver | None = None) -> list:
        """Validate Nemotron's technical criteria - check required fields, operator/value compatibility, and resolve spec IDs."""
        validated = []
        for c in criteria:
            if not isinstance(c, dict):
                continue
            # Require all required fields
            spec_id = c.get("specification_id")
            operator = c.get("operator")
            value = c.get("value")
            confidence = c.get("confidence")

            if not spec_id or not operator or value is None or confidence not in ("explicit", "inferred"):
                logger.warning(f"Skipping invalid Nemotron criterion: missing required fields: {c}")
                continue

            # Validate operator
            valid_operators = {"eq", "gte", "lte", "range", "in"}
            if operator not in valid_operators:
                logger.warning(f"Skipping Nemotron criterion with invalid operator '{operator}': {c}")
                continue

            # Validate value shape for operator
            if operator == "range":
                if not isinstance(value, list) or len(value) != 2:
                    logger.warning(f"Skipping Nemotron criterion: 'range' requires [min, max]: {c}")
                    continue
                if not all(isinstance(v, (int, float)) for v in value):
                    logger.warning(f"Skipping Nemotron criterion: 'range' bounds must be numeric: {c}")
                    continue
            elif operator == "in":
                if not isinstance(value, list) or len(value) < 1:
                    logger.warning(f"Skipping Nemotron criterion: 'in' requires non-empty list: {c}")
                    continue
            elif operator in ("gte", "lte", "eq"):
                if isinstance(value, list):
                    logger.warning(f"Skipping Nemotron criterion: '{operator}' requires single value, not list: {c}")
                    continue

            # Resolve specification ID using resolver if available
            if resolver:
                resolved_spec_id = resolver.resolve(spec_id)
                if not resolved_spec_id:
                    logger.warning(f"Skipping Nemotron criterion: could not resolve specification_id '{spec_id}': {c}")
                    continue
                # Also validate the spec exists in this category
                if not resolver.validate_specification(resolved_spec_id):
                    logger.warning(f"Skipping Nemotron criterion: specification_id '{resolved_spec_id}' not in category: {c}")
                    continue
                c = {**c, "specification_id": resolved_spec_id}
            else:
                # No resolver - just validate the spec_id is a valid UUID format
                try:
                    import uuid
                    uuid.UUID(spec_id)
                except ValueError:
                    logger.warning(f"Skipping Nemotron criterion: invalid specification_id format '{spec_id}': {c}")
                    continue

            validated.append(c)
        return validated

    def _format_result(self, requirement_dict: dict, source: str) -> dict:
        """Format final result with provenance tracking."""
        return {
            "extraction": {
                "intent": requirement_dict.get("intent"),
                "productOrCategory": requirement_dict.get("productOrCategory"),
                "country": requirement_dict.get("country"),
                "city": requirement_dict.get("city"),
                "certifications": requirement_dict.get("certifications"),
                "quantity": requirement_dict.get("quantity"),
                "budget": requirement_dict.get("budget"),
                "timeline": requirement_dict.get("timeline"),
                "technicalCriteria": requirement_dict.get("technicalCriteria", []),
            },
            "ambiguities": requirement_dict.get("ambiguities", []),
            "unrecognized": requirement_dict.get("unrecognized", []),
            "source": source,
            "overallConfidence": requirement_dict.get("overallConfidence", 0),
        }


requirement_extraction_service = RequirementExtractionService()