"""
Deterministic Requirement Extraction — Python port of frontend lib/requirement.ts.

Pure rule-based extraction from free text — no NLP, no LLM. Every rule is a
simple, explainable, auditable check (keyword list, regex, text strip).
Fields this function can't confidently extract are left as "missing" rather
than guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.schemas.requirement import CriterionOperator


@dataclass
class RequirementField:
    """A requirement field with its confidence level."""
    value: Any | None = None
    confidence: str = "missing"  # "explicit" | "inferred" | "missing"


@dataclass
class RequirementObject:
    """The requirement object built by deterministic extraction."""
    id: str
    raw_query: str
    intent: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    product_or_category: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    country: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    city: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    certifications: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    quantity: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    budget: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    timeline: RequirementField = field(default_factory=lambda: RequirementField(None, "missing"))
    technical_criteria: list[dict] = field(default_factory=list)
    overall_confidence: int = 0


# ---- Keyword tables (mirroring frontend) ----

ROLE_KEYWORDS: dict[str, list[str]] = {
    "find_manufacturer": ["manufacturer", "manufacture", "produce", "producer", "factory"],
    "find_supplier": ["supplier", "supply"],
    "find_distributor": ["distributor", "distribute", "distribution"],
    "find_exporter": ["exporter", "export"],
    "find_company": [],
}

KNOWN_COUNTRIES = [
    "india", "china", "germany", "usa", "united states", "japan",
    "italy", "france", "uk", "united kingdom", "south korea",
    "vietnam", "taiwan", "mexico", "brazil", "turkey", "spain",
    "poland", "thailand", "indonesia",
]

KNOWN_CERTIFICATIONS: dict[str, str] = {
    "iso": "ISO",
    "ce": "CE",
    "bis": "BIS",
    "gst": "GST Certificate",
    "msme": "MSME",
}

KNOWN_CITIES = [
    "new delhi", "delhi", "mumbai", "bengaluru", "bangalore",
    "pune", "chennai", "kolkata", "hyderabad", "ahmedabad",
    "gurugram", "gurgaon", "noida", "surat", "jaipur",
]

KNOWN_STATES = [
    "gujarat", "maharashtra", "karnataka", "tamil nadu", "west bengal",
    "telangana", "haryana", "uttar pradesh", "rajasthan", "punjab",
]

FILLER_PREFIXES = [
    "i need", "i want", "need", "looking for", "i'm looking for",
    "im looking for", "find", "find me", "source", "sourcing",
    "we need", "we want", "we are looking for", "we're looking for",
]

WORD_NUMBERS: dict[str, str] = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20",
}

CURRENCY_PATTERN = r"(?:USD|INR|EUR|GBP|Rs\.?|₹|\$|€)"
NUMBER_WORD_PATTERN = r"(?:\d{1,3}(?:,\d{3})*|\d+|" + "|".join(WORD_NUMBERS.keys()) + ")"

QUANTITY_UNIT_PATTERN = re.compile(
    rf"\b({NUMBER_WORD_PATTERN})\s+(?:units?|pieces?|pcs?)(?!\s+per\s+(?:month|year|week|day|hour|minute))\b",
    re.IGNORECASE
)
QUANTITY_LABEL_PATTERN = re.compile(
    rf"\b(?:quantity|qty)\s*(?:of|is|:)?\s*({NUMBER_WORD_PATTERN})(?!\s+per\s+(?:month|year|week|day|hour|minute))\b",
    re.IGNORECASE
)
QUANTITY_HEDGE_PATTERN = r"(?:(?:about|around|approximately|roughly)\s+)?"
QUANTITY_DISALLOWED_SUFFIX_PATTERN = r"(?!\s*(?:mm|cm|km|kg|mg|kw|hp|volts?|watts?|models?|per\s+(?:month|year|week|day|hour|minute))\b)"
# Pattern for "50 pumps", "10 centrifugal pumps" - number followed by optional adjective then product noun
# This is distinct from production capacity ("produce 50 pumps per month")
QUANTITY_PRODUCT_PATTERN = re.compile(
    rf"\b({NUMBER_WORD_PATTERN})\s+(?:[a-z]+\s+)?(?:pumps?|valves?|compressors?|motors?|generators?|transformers?)(?!\s+per\s+(?:month|year|week|day|hour|minute))\b",
    re.IGNORECASE
)
QUANTITY_OPENING_PATTERN = re.compile(
    rf"^(?:{'|'.join(FILLER_PREFIXES)})\s+{QUANTITY_HEDGE_PATTERN}({NUMBER_WORD_PATTERN}){QUANTITY_DISALLOWED_SUFFIX_PATTERN}\b",
    re.IGNORECASE
)
QUANTITY_VERB_PATTERN = re.compile(
    rf"\b(?:produce|manufacture|supply|deliver|provide|make)\s+({NUMBER_WORD_PATTERN}){QUANTITY_DISALLOWED_SUFFIX_PATTERN}\b",
    re.IGNORECASE
)

TIMELINE_PATTERN = re.compile(
    rf"\b(?:within\s+)?({NUMBER_WORD_PATTERN})\s+(days?|weeks?|months?|years?|hours?)\b",
    re.IGNORECASE
)

BUDGET_PATTERN = re.compile(
    rf"\bbudget\s*(?:of|is|:)?\s*({CURRENCY_PATTERN})?\s*({NUMBER_WORD_PATTERN})\s*({CURRENCY_PATTERN})?\b",
    re.IGNORECASE
)

LOCATION_ROLE_WORDS = r"(?:plant|site|facility|unit|factory|works)"
GENERIC_LOCATION_STOPWORDS = {
    "our", "the", "this", "that", "my", "its", "new", "main", "primary", "a", "an",
}

GTE_OPERATOR_PHRASES = [
    "at least", "minimum of", "minimum", "greater than", "more than",
    "above", "not less than", ">=", "must be at least", "should be at least",
]
LTE_OPERATOR_PHRASES = [
    "at most", "maximum", "max", "less than", "fewer than", "below",
    "should not exceed", "not exceeding", "no more than", "not more than",
    "should not go beyond", "not beyond", "up to", "<=",
    "must not exceed", "must not go beyond", "cannot exceed", "shall not exceed",
]
EQ_OPERATOR_PHRASES = [
    "is", "equals", "equal to", "=", "==", "of",
]

TECHNICAL_SPEC_ALIASES: dict[str, list[str]] = {
    "Motor Power": ["motor power", "motor capacity", "power of motor", "motor"],
    "Flow Rate": ["flow rate", "discharge", "flow"],
    "Head": ["head", "total head"],
}

# Normalized model-generated specification names (snake_case variants the model may produce)
MODEL_SPEC_NAME_MAP: dict[str, str] = {
    "motor_power": "Motor Power",
    "motorpower": "Motor Power",
    "flow_rate": "Flow Rate",
    "flowrate": "Flow Rate",
    "head": "Head",
    "pump_type": "Pump Type",
    "pumptype": "Pump Type",
}

TECHNICAL_SPEC_UNIT_VARIANTS: dict[str, list[str]] = {
    "Motor Power": ["kW", "kilowatt", "kilowatts"],
    "Flow Rate": [
        "m³/hr", "m3/hr", "m3/hour", "cubic meters per hour", "cubic metres per hour",
        "cubic meter per hour", "cubic metre per hour",
    ],
    "Head": ["m", "metre", "metres", "meter", "meters"],
}

PUMP_TYPE_PHRASE_TO_CANONICAL: dict[str, str] = {
    "vertical multistage centrifugal pump": "Vertical Multistage Centrifugal Pump",
    "vertical multistage centrifugal": "Vertical Multistage Centrifugal Pump",
    "vertical multistage pump": "Vertical Multistage Centrifugal Pump",
    "multistage pump": "Vertical Multistage Centrifugal Pump",
    "centrifugal pump": "Vertical Multistage Centrifugal Pump",
    "centrifugal": "Vertical Multistage Centrifugal Pump",
    "submersible motor pumpset": "Submersible Motor Pumpset",
    "submersible motor pump": "Submersible Motor Pumpset",
    "submersible pump": "Submersible Motor Pumpset",
    "submersible": "Submersible Motor Pumpset",
    "tube well pump": "Submersible Motor Pumpset",
    "borewell pump": "Submersible Motor Pumpset",
    "bore well pump": "Submersible Motor Pumpset",
}

TECHNICAL_NUMBER_PATTERN = r"\d+(?:\.\d+)?"
ALIAS_OPERATOR_SEPARATOR = r"\s*(?:[:\\-—,]\s*)?"


def title_case(s: str) -> str:
    return re.sub(r"\b\w", lambda m: m.group().upper(), s)


def number_token_to_digits(token: str) -> str:
    return WORD_NUMBERS.get(token.lower(), token)


def escape_regex(s: str) -> str:
    return re.sub(r"[.*+?^${}()|[\]\\]", r"\\$&", s)


def extract_generic_city_mention(text: str) -> str | None:
    """Extract city from patterns like 'our Nashik plant' or 'plant at Nashik'."""
    patterns = [
        re.compile(rf"\b([A-Z][a-zA-Z]+)\s+{LOCATION_ROLE_WORDS}\b"),
        re.compile(rf"\b{LOCATION_ROLE_WORDS}\s+(?:in|at)\s+([A-Z][a-zA-Z]+)\b"),
    ]
    for pattern in patterns:
        match = pattern.search(text)
        if not match:
            continue
        candidate = match.group(1)
        lower = candidate.lower()
        if lower in GENERIC_LOCATION_STOPWORDS:
            continue
        if lower in [s.lower() for s in KNOWN_STATES]:
            continue
        return candidate
    return None


def match_quantity(text: str) -> re.Match | None:
    return (
        QUANTITY_UNIT_PATTERN.search(text) or
        QUANTITY_LABEL_PATTERN.search(text) or
        QUANTITY_OPENING_PATTERN.search(text) or
        QUANTITY_VERB_PATTERN.search(text) or
        QUANTITY_PRODUCT_PATTERN.search(text)
    )


def operator_fragment(phrase: str) -> str:
    if re.match(r"^[<>]=$", phrase):
        return escape_regex(phrase)
    return rf"\b{escape_regex(phrase).replace(' ', r'\s+')}\b"


def is_alias_optional_unit(unit: str | None) -> bool:
    return unit is not None and len(unit) > 1


def singularize(word: str) -> str:
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(?:s|x|z|ch|sh)es$", word):
        return word[:-2]
    if word.endswith("ss") or word.endswith("us"):
        return word
    if word.endswith("s"):
        return word[:-1]
    return word


def normalize_category_words(text: str) -> list[str]:
    return [singularize(w) for w in re.findall(r"[a-z0-9]+", text.lower())]


def word_sequence_present(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    if n == 0 or n > len(haystack):
        return False
    for i in range(len(haystack) - n + 1):
        if all(haystack[i + j] == needle[j] for j in range(n)):
            return True
    return False


# ---- Specification Resolver ----

class SpecificationResolver:
    """
    Resolves specification identifiers to canonical UUIDs within a product category.
    
    Accepts:
    - Database UUIDs (passed through unchanged if valid)
    - Canonical specification names (e.g., "Motor Power")
    - Known aliases (e.g., "motor power", "discharge")
    - Normalized model-generated names (e.g., "flow_rate", "motorpower")
    
    Rejects:
    - Unknown specification identifiers
    - Ambiguous alias matches (multiple specs match)
    - Specifications from wrong category
    """
    
    def __init__(self, specifications: list[dict]):
        """
        Initialize resolver with category specifications.
        
        Args:
            specifications: List of spec dicts with id, name, unit, datatype
        """
        self._specs_by_id: dict[str, dict] = {}
        self._specs_by_name: dict[str, dict] = {}
        self._alias_to_spec: dict[str, str] = {}  # alias_lower -> spec_id
        self._model_name_to_spec: dict[str, str] = {}  # normalized_model_name -> spec_id
        
        for spec in specifications:
            spec_id = str(spec.get("id", ""))
            spec_name = spec.get("name", "")
            if not spec_id or not spec_name:
                continue
            
            self._specs_by_id[spec_id] = spec
            self._specs_by_name[spec_name.lower()] = spec
            
            # Map known aliases
            aliases = TECHNICAL_SPEC_ALIASES.get(spec_name, [])
            for alias in aliases:
                alias_lower = alias.lower()
                if alias_lower in self._alias_to_spec:
                    # Ambiguous alias - maps to multiple specs
                    self._alias_to_spec[alias_lower] = "__AMBIGUOUS__"
                else:
                    self._alias_to_spec[alias_lower] = spec_id
            
            # Map model-generated names
            for model_name, canonical_name in MODEL_SPEC_NAME_MAP.items():
                if canonical_name.lower() == spec_name.lower():
                    self._model_name_to_spec[model_name] = spec_id
    
    def resolve(self, identifier: str) -> str | None:
        """
        Resolve an identifier to a specification UUID.
        
        Args:
            identifier: UUID, canonical name, alias, or model-generated name
            
        Returns:
            Specification UUID if resolved unambiguously, None otherwise
        """
        if not identifier:
            return None
        
        identifier_stripped = identifier.strip()
        if not identifier_stripped:
            return None
        
        # 1. Check if it's already a valid UUID in our category
        if identifier_stripped in self._specs_by_id:
            return identifier_stripped
        
        # 2. Check canonical name (case-insensitive)
        lower = identifier_stripped.lower()
        if lower in self._specs_by_name:
            return self._specs_by_name[lower]["id"]
        
        # 3. Check known aliases
        if lower in self._alias_to_spec:
            resolved = self._alias_to_spec[lower]
            if resolved == "__AMBIGUOUS__":
                return None  # Ambiguous alias
            return resolved
        
        # 4. Check model-generated names (snake_case, etc.)
        if lower in self._model_name_to_spec:
            return self._model_name_to_spec[lower]
        
        # 5. Try normalized form (remove underscores, spaces)
        normalized = lower.replace("_", "").replace(" ", "")
        if normalized in self._model_name_to_spec:
            return self._model_name_to_spec[normalized]
        
        # Check normalized against canonical names
        for name, spec in self._specs_by_name.items():
            if name.replace(" ", "") == normalized:
                return spec["id"]
        
        return None
    
    def validate_specification(self, spec_id: str) -> bool:
        """Check if a specification ID exists in this category."""
        return spec_id in self._specs_by_id
    
    def get_specification(self, spec_id: str) -> dict | None:
        """Get specification details by UUID."""
        return self._specs_by_id.get(spec_id)
    
    def get_all_spec_ids(self) -> set[str]:
        """Get all valid specification IDs in this category."""
        return set(self._specs_by_id.keys())


# ---- Main extraction function ----

def extract_from_text(existing: RequirementObject, text: str, is_first_message: bool = False) -> RequirementObject:
    """Deterministic extraction from free text. Only narrows, never overwrites."""
    next_obj = RequirementObject(
        id=existing.id,
        raw_query=existing.raw_query,
        intent=RequirementField(existing.intent.value, existing.intent.confidence),
        product_or_category=RequirementField(existing.product_or_category.value, existing.product_or_category.confidence),
        country=RequirementField(existing.country.value, existing.country.confidence),
        city=RequirementField(existing.city.value, existing.city.confidence),
        certifications=RequirementField(existing.certifications.value, existing.certifications.confidence),
        quantity=RequirementField(existing.quantity.value, existing.quantity.confidence),
        budget=RequirementField(existing.budget.value, existing.budget.confidence),
        timeline=RequirementField(existing.timeline.value, existing.timeline.confidence),
        technical_criteria=list(existing.technical_criteria),
        overall_confidence=existing.overall_confidence,
    )
    lower = text.lower()
    quantity_raw_token = None

    # Intent
    if next_obj.intent.confidence == "missing":
        for intent_type, keywords in ROLE_KEYWORDS.items():
            if any(kw in lower for kw in keywords):
                next_obj.intent = RequirementField(intent_type, "explicit")
                break

    # Country
    if next_obj.country.value is None:
        for country in KNOWN_COUNTRIES:
            if country in lower:
                next_obj.country = RequirementField(title_case(country), "explicit")
                break

    # City
    if next_obj.city.value is None:
        for city in KNOWN_CITIES:
            if re.search(rf"\b{re.escape(city)}\b", text, re.IGNORECASE):
                next_obj.city = RequirementField(title_case(city), "explicit")
                break
        else:
            generic = extract_generic_city_mention(text)
            if generic:
                next_obj.city = RequirementField(generic, "explicit")

    # Quantity
    if next_obj.quantity.value is None:
        quantity_match = match_quantity(text)
        if quantity_match:
            quantity_raw_token = quantity_match.group(1)
            next_obj.quantity = RequirementField(number_token_to_digits(quantity_match.group(1)), "explicit")

    # Timeline
    if next_obj.timeline.value is None:
        timeline_match = TIMELINE_PATTERN.search(text)
        if timeline_match:
            next_obj.timeline = RequirementField(
                f"{number_token_to_digits(timeline_match.group(1))} {timeline_match.group(2).lower()}",
                "explicit"
            )

    # Budget
    if next_obj.budget.value is None:
        budget_match = BUDGET_PATTERN.search(text)
        if budget_match:
            currency = (budget_match.group(1) or budget_match.group(3) or "").upper().rstrip(".")
            amount = number_token_to_digits(budget_match.group(2))
            next_obj.budget = RequirementField(f"{amount} {currency}" if currency else amount, "explicit")

    # Certifications
    if next_obj.certifications.value is None:
        found = [
            label for key, label in KNOWN_CERTIFICATIONS.items()
            if re.search(rf"\b{re.escape(key)}\b", text, re.IGNORECASE)
        ]
        if found:
            next_obj.certifications = RequirementField(found, "explicit")

    # Product/Category (first message only)
    if is_first_message and next_obj.product_or_category.value is None:
        remainder = text.strip()
        for prefix in FILLER_PREFIXES:
            if remainder.lower().startswith(prefix):
                remainder = remainder[len(prefix):].strip()
                break

        # Strip recognized fields from remainder
        for keywords in ROLE_KEYWORDS.values():
            for kw in keywords:
                remainder = re.sub(rf"\b{kw}s?\b", "", remainder, flags=re.IGNORECASE).strip()

        if next_obj.country.value:
            remainder = re.sub(rf"\b(?:in|near|at)\s+{re.escape(next_obj.country.value)}\b", "", remainder, flags=re.IGNORECASE).strip()
            remainder = re.sub(rf"\b{re.escape(next_obj.country.value)}\b", "", remainder, flags=re.IGNORECASE).strip()

        if next_obj.city.value:
            remainder = re.sub(rf"\b(?:in|near|at)\s+{re.escape(next_obj.city.value)}\b", "", remainder, flags=re.IGNORECASE).strip()
            remainder = re.sub(rf"\b{re.escape(next_obj.city.value)}\b", "", remainder, flags=re.IGNORECASE).strip()

        if next_obj.quantity.value:
            remainder = QUANTITY_UNIT_PATTERN.sub("", remainder).strip()
            remainder = QUANTITY_LABEL_PATTERN.sub("", remainder).strip()
            remainder = QUANTITY_OPENING_PATTERN.sub("", remainder).strip()
            remainder = QUANTITY_PRODUCT_PATTERN.sub("", remainder).strip()
            if quantity_raw_token:
                remainder = re.sub(rf"\b{re.escape(quantity_raw_token)}\b", "", remainder, flags=re.IGNORECASE).strip()

        if next_obj.timeline.value:
            remainder = TIMELINE_PATTERN.sub("", remainder).strip()

        if next_obj.budget.value:
            remainder = BUDGET_PATTERN.sub("", remainder).strip()

        if next_obj.certifications.value:
            for key in KNOWN_CERTIFICATIONS:
                remainder = re.sub(
                    rf"\b{re.escape(key)}(?:[- ]?(?:certified|approved|compliant))?\b",
                    "", remainder, flags=re.IGNORECASE
                ).strip()

        # Strip production capacity indicators (e.g., "per month", "per year") to avoid
        # conflating manufacturer capacity with buyer order quantity
        remainder = re.sub(r"\bper\s+(?:month|year|week|day)\b", "", remainder, flags=re.IGNORECASE).strip()

        # Strip technical specification aliases to avoid polluting product/category
        for aliases in TECHNICAL_SPEC_ALIASES.values():
            for alias in aliases:
                remainder = re.sub(rf"\b{re.escape(alias)}\b", "", remainder, flags=re.IGNORECASE).strip()

        # Strip operator phrases (gte/lte/eq) to avoid polluting product/category
        for op_phrase in GTE_OPERATOR_PHRASES + LTE_OPERATOR_PHRASES + EQ_OPERATOR_PHRASES:
            remainder = re.sub(rf"\b{re.escape(op_phrase)}\b", "", remainder, flags=re.IGNORECASE).strip()

        # Strip units that are part of technical specifications
        for unit_variants in TECHNICAL_SPEC_UNIT_VARIANTS.values():
            for unit in unit_variants:
                remainder = re.sub(rf"\b{re.escape(unit)}\b", "", remainder, flags=re.IGNORECASE).strip()

        # Strip bare numbers that look like technical values (number followed by unit already stripped)
        # This catches cases like "100" in "flow rate 100 m3/hr" after "m3/hr" is stripped
        remainder = re.sub(rf"\b{TECHNICAL_NUMBER_PATTERN}\b", "", remainder, flags=re.IGNORECASE).strip()

        # Strip connective clauses
        remainder = re.sub(
            r"\b(preferably|delivered|and i need it \w+|quantity|qty|budget|timeline|who can|that can|which can)\b",
            "", remainder, flags=re.IGNORECASE
        ).strip()

        # Strip application context phrases (e.g., "for a wastewater facility", "for irrigation application")
        remainder = re.sub(
            r"\bfor\s+(?:a\s+)?(?:wastewater|water|irrigation|industrial|commercial|residential|agricultural)\s+(?:facility|plant|application|use|purpose)\b",
            "", remainder, flags=re.IGNORECASE
        ).strip()
        remainder = re.sub(
            r"\bfor\s+(?:a\s+)?\w+\s+(?:facility|plant|application|use)\b",
            "", remainder, flags=re.IGNORECASE
        ).strip()

        # Strip leading articles first
        remainder = re.sub(r"^(?:a|an|the)\s+", "", remainder, flags=re.IGNORECASE).strip()

        # Strip leading prepositions and "with" at the end
        remainder = re.sub(r"^(?:for|with|to)\s+", "", remainder, flags=re.IGNORECASE).strip()
        remainder = re.sub(r"\s+(?:with|for)\s*$", "", remainder, flags=re.IGNORECASE).strip()
        remainder = re.sub(r",(?:\s*,)+", ",", remainder).strip()
        remainder = re.sub(r"\s+(in|for|from|at|near)\s*$", "", remainder, flags=re.IGNORECASE).strip()
        remainder = re.sub(r"^[,\s]+|[,\s]+$", "", remainder).strip()
        remainder = re.sub(r"[.,!?]+$", "", remainder).strip()
        remainder = re.sub(r"\s{2,}", " ", remainder).strip()

        if len(remainder) >= 2:
            next_obj.product_or_category = RequirementField(remainder, "explicit")

    return next_obj


def new_requirement_object(raw_query: str) -> RequirementObject:
    import uuid
    return RequirementObject(
        id=str(uuid.uuid4()),
        raw_query=raw_query,
    )


# ---- Technical criteria extraction ----

def extract_technical_criteria(text: str, specs: list[dict]) -> list[dict]:
    """
    Extract technical criteria from text against known specifications.
    Returns list of criterion dicts with specification_id, operator, value, confidence.
    """
    criteria = []
    lower = text.lower()

    for spec in specs:
        spec_name = spec.get("name", "")
        spec_id = spec.get("id")
        spec_unit = spec.get("unit")
        spec_datatype = spec.get("datatype")

        # For text datatypes (like Pump Type), unit can be empty
        if not spec_id or (not spec_unit and spec_datatype != "text"):
            continue

        aliases = TECHNICAL_SPEC_ALIASES.get(spec_name, [])
        unit_variants = TECHNICAL_SPEC_UNIT_VARIANTS.get(spec_name, [spec_unit])

        # Track if we already found a criterion for this spec
        found_for_spec = False

        # Build combined regex for this spec
        for alias in aliases:
            if found_for_spec:
                break
            alias_escaped = escape_regex(alias)

            # Check for gte/lte operators - multiple word orders like TypeScript version
            for op_phrase in GTE_OPERATOR_PHRASES + LTE_OPERATOR_PHRASES:
                if found_for_spec:
                    break
                op = "gte" if op_phrase in GTE_OPERATOR_PHRASES else "lte"
                op_frag = operator_fragment(op_phrase)

                for unit_var in unit_variants:
                    unit_escaped = escape_regex(unit_var)
                    # Pattern A: alias + operator + number + unit (e.g., "flow rate minimum 80 m3/hr")
                    pattern_a = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}{op_frag}\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                    # Pattern B: operator + number + unit + alias (e.g., "minimum 80 m3/hr flow rate")
                    pattern_b = rf"{op_frag}\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\s+{alias_escaped}\b"
                    # Pattern C: operator + alias + of + number + unit (e.g., "minimum flow rate of 80 m3/hr")
                    pattern_c = rf"{op_frag}\s+{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}(?:of\s+)?({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                    # Pattern D: alias + number + unit + operator (e.g., "flow rate 80 m3/hr minimum")
                    pattern_d = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\s*{op_frag}\b"

                    for pattern in [pattern_a, pattern_b, pattern_c, pattern_d]:
                        match = re.search(pattern, text, re.IGNORECASE)
                        if match:
                            criteria.append({
                                "specification_id": spec_id,
                                "operator": op,
                                "value": float(match.group(1)),
                                "confidence": "explicit",
                            })
                            found_for_spec = True
                            break
                    if found_for_spec:
                        break

            # Check for range (min-max) - handles "between X and Y unit", "from X to Y unit", "X-Y unit"
            if not found_for_spec:
                for unit_var in unit_variants:
                    unit_escaped = escape_regex(unit_var)
                    # Pattern 1: "between X and Y unit"
                    pattern = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}between\s+({TECHNICAL_NUMBER_PATTERN})\s+and\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                    match = re.search(pattern, text, re.IGNORECASE)
                    if not match:
                        # Pattern 2: "from X to Y unit"
                        pattern = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}from\s+({TECHNICAL_NUMBER_PATTERN})\s+to\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                        match = re.search(pattern, text, re.IGNORECASE)
                    if not match:
                        # Pattern 3: "X-Y unit" or "X–Y unit" (with hyphen/en-dash)
                        pattern = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}({TECHNICAL_NUMBER_PATTERN})\s*[-–]\s*({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                        match = re.search(pattern, text, re.IGNORECASE)
                    if match:
                        low = float(match.group(1))
                        high = float(match.group(2))
                        if low <= high:  # validate order
                            criteria.append({
                                "specification_id": spec_id,
                                "operator": "range",
                                "value": [low, high],
                                "confidence": "explicit",
                            })
                            found_for_spec = True
                            break

            # Check for equality with explicit operator (alias + "is/equals" + number + unit)
            if not found_for_spec:
                for op_phrase in EQ_OPERATOR_PHRASES:
                    if found_for_spec:
                        break
                    op_frag = operator_fragment(op_phrase)
                    for unit_var in unit_variants:
                        unit_escaped = escape_regex(unit_var)
                        # Pattern A: alias + "is/equals" + number + unit (e.g., "flow rate is 100 m3/hr")
                        pattern_a = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}{op_frag}\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                        # Pattern B: "is/equals" + number + unit + alias (e.g., "is 100 m3/hr flow rate")
                        pattern_b = rf"{op_frag}\s+({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\s+{alias_escaped}\b"
                        # Pattern C: "is/equals" + alias + of + number + unit (e.g., "is flow rate of 100 m3/hr")
                        pattern_c = rf"{op_frag}\s+{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}(?:of\s+)?({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                        # Pattern D: alias + number + unit + "is/equals" (e.g., "flow rate 100 m3/hr is")
                        pattern_d = rf"{alias_escaped}{ALIAS_OPERATOR_SEPARATOR}({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\s*{op_frag}\b"

                        for pattern in [pattern_a, pattern_b, pattern_c, pattern_d]:
                            match = re.search(pattern, text, re.IGNORECASE)
                            if match:
                                criteria.append({
                                    "specification_id": spec_id,
                                    "operator": "eq",
                                    "value": float(match.group(1)),
                                    "confidence": "explicit",
                                })
                                found_for_spec = True
                                break
                        if found_for_spec:
                            break

            # Check for equality (bare number + unit, alias-optional for distinctive units)
            # Only if no operator-based match was found
            # Exclude hedge-word-qualified values (around, approximately, etc.)
            if not found_for_spec and is_alias_optional_unit(spec_unit):
                for unit_var in unit_variants:
                    unit_escaped = escape_regex(unit_var)
                    # Pattern for bare number + unit, but we'll filter out hedge-word-prefixed matches
                    pattern = rf"({TECHNICAL_NUMBER_PATTERN})\s*{unit_escaped}\b"
                    for match in re.finditer(pattern, text, re.IGNORECASE):
                        # Check if preceded by hedge word
                        start = match.start()
                        preceding_text = text[max(0, start-30):start].lower()
                        if re.search(rf"{HEDGE_WORD_PATTERN}\s*$", preceding_text):
                            continue  # Skip hedge-word-qualified values
                        criteria.append({
                            "specification_id": spec_id,
                            "operator": "eq",
                            "value": float(match.group(1)),
                            "confidence": "inferred",  # Bare value without operator is inferred, not explicit
                        })
                        found_for_spec = True
                        break
                    if found_for_spec:
                        break

        # Pump Type (text, eq)
        if spec_name == "Pump Type" and spec_datatype == "text" and not found_for_spec:
            for phrase, canonical in PUMP_TYPE_PHRASE_TO_CANONICAL.items():
                if re.search(rf"\b{escape_regex(phrase)}\b", text, re.IGNORECASE):
                    criteria.append({
                        "specification_id": spec_id,
                        "operator": "eq",
                        "value": canonical,
                        "confidence": "explicit",
                    })
                    break

    return criteria


# ---- Ambiguity Detection ----

HEDGE_WORD_PATTERN = r"(?:about|around|approximately|roughly)"


def _find_approximate_value(
    text: str,
    aliases: list[str],
    unit_alternation: str,
    alias_optional: bool,
) -> float | None:
    """Find a hedge-word-qualified numeric value for a specification."""
    candidates = [*aliases, None] if alias_optional else aliases
    for alias in candidates:
        prefix = (
            rf"\b{escape_regex(alias)}\b{ALIAS_OPERATOR_SEPARATOR}(?:of\s+)?"
            if alias
            else ""
        )
        pattern = re.compile(
            rf"{prefix}{HEDGE_WORD_PATTERN}\s+({TECHNICAL_NUMBER_PATTERN})\s*(?:{unit_alternation})\b",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match:
            return float(match.group(1))
    return None


def detect_ambiguous_technical_mentions(text: str, specs: list[dict]) -> list[dict]:
    """
    Detect technical mentions that were stated but couldn't be parsed as explicit criteria.
    
    Returns list of ambiguity dicts with:
    - specification_name: The name of the specification
    - approximate_value: The approximate value if detected (e.g., "around 10 kW")
    - approximate_unit: The unit of the approximate value
    """
    # First get all successfully resolved criteria
    resolved_criteria = extract_technical_criteria(text, specs)
    # Only explicit-confidence criteria count as resolved for ambiguity detection
    resolved_spec_ids = {c.get("specification_id") for c in resolved_criteria if c.get("confidence") == "explicit"}
    
    ambiguities = []
    
    for spec in specs:
        spec_id = spec.get("id")
        spec_name = spec.get("name", "")
        spec_unit = spec.get("unit")
        spec_datatype = spec.get("datatype")
        
        if not spec_id or spec_id in resolved_spec_ids:
            continue
        
        # Pump Type (text)
        if spec_name == "Pump Type" and spec_datatype == "text":
            if re.search(r"\bpump type\b", text, re.IGNORECASE):
                ambiguities.append({"specification_name": spec_name})
            continue
        
        # Numeric specifications
        if spec_datatype != "number":
            continue
        
        aliases = TECHNICAL_SPEC_ALIASES.get(spec_name, [])
        unit_variants = TECHNICAL_SPEC_UNIT_VARIANTS.get(spec_name, [spec_unit] if spec_unit else [])
        
        if not aliases or not unit_variants:
            continue
        
        # Verify the spec's actual unit is in our recognized variants
        if not spec_unit or not any(
            u.lower() == spec_unit.lower() for u in unit_variants
        ):
            continue
        
        # Check if alias is present (or unit is alias-optional like kW, m3/hr)
        alias_present = any(
            re.search(rf"\b{escape_regex(alias)}\b", text, re.IGNORECASE)
            for alias in aliases
        ) or is_alias_optional_unit(spec_unit)
        
        # Check if a value with the spec's unit is present
        value_present = any(
            re.search(
                rf"{TECHNICAL_NUMBER_PATTERN}\s*{escape_regex(u).replace(' ', r'\s+')}\b",
                text,
                re.IGNORECASE,
            )
            for u in unit_variants
        )
        
        if alias_present and value_present:
            unit_alternation = "|".join(
                escape_regex(u).replace(" ", r"\s+") for u in unit_variants
            )
            approximate_value = _find_approximate_value(
                text, aliases, unit_alternation, is_alias_optional_unit(spec_unit)
            )
            if approximate_value is not None:
                ambiguities.append({
                    "specification_name": spec_name,
                    "approximate_value": approximate_value,
                    "approximate_unit": spec_unit,
                })
            else:
                ambiguities.append({"specification_name": spec_name})
    
    return ambiguities


def format_ambiguous_technical_mentions(mentions: list[dict]) -> list[str]:
    """Format ambiguous mentions for display."""
    formatted = []
    for m in mentions:
        if "approximate_value" in m and m["approximate_value"] is not None:
            unit = f" {m['approximate_unit']}" if m.get("approximate_unit") else ""
            formatted.append(
                f"{m['specification_name']}: approximately {m['approximate_value']}{unit} noted — "
                f"not applied as a hard requirement (only an exact bound like \"at least\"/\"no more than\" is)."
            )
        else:
            formatted.append(
                f"{m['specification_name']} was mentioned but couldn't be parsed with confidence "
                f"— not applied as a requirement. Try restating it, e.g. \"at least\" / \"no more than\" a number and unit."
            )
    return formatted


def compute_confidence(req: RequirementObject) -> int:
    """Compute overall confidence score 0-100."""
    weights = [
        (req.intent.confidence, 25),
        (req.product_or_category.confidence, 30),
        (req.country.confidence, 15),
        (req.certifications.confidence, 10),
        (req.quantity.confidence, 7),
        (req.budget.confidence, 7),
        (req.timeline.confidence, 6),
    ]
    score = 0
    for confidence, weight in weights:
        if confidence == "explicit":
            score += weight
        elif confidence == "inferred":
            score += int(weight * 0.6)
    return min(100, round(score))


def to_dict(req: RequirementObject) -> dict:
    """Convert RequirementObject to dict for API response."""
    return {
        "intent": {"type": req.intent.value, "confidence": req.intent.confidence} if req.intent.value else None,
        "productOrCategory": {"value": req.product_or_category.value, "confidence": req.product_or_category.confidence} if req.product_or_category.value is not None else {"value": None, "confidence": req.product_or_category.confidence},
        "country": {"value": req.country.value, "confidence": req.country.confidence} if req.country.value is not None else {"value": None, "confidence": req.country.confidence},
        "city": {"value": req.city.value, "confidence": req.city.confidence} if req.city.value is not None else {"value": None, "confidence": req.city.confidence},
        "certifications": {"value": req.certifications.value, "confidence": req.certifications.confidence} if req.certifications.value is not None else {"value": None, "confidence": req.certifications.confidence},
        "quantity": {"value": req.quantity.value, "confidence": req.quantity.confidence} if req.quantity.value is not None else {"value": None, "confidence": req.quantity.confidence},
        "budget": {"value": req.budget.value, "confidence": req.budget.confidence} if req.budget.value is not None else {"value": None, "confidence": req.budget.confidence},
        "timeline": {"value": req.timeline.value, "confidence": req.timeline.confidence} if req.timeline.value is not None else {"value": None, "confidence": req.timeline.confidence},
        "technicalCriteria": req.technical_criteria,
        "overallConfidence": req.overall_confidence,
    }