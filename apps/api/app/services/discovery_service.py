"""Deterministic, public Discovery orchestration.

This is intentionally a read-only composition over the canonical Company,
Product, and Offering tables.  It keeps the current Discovery semantics
(company identity fields plus product-name expansion) on the server while
also returning the matching public Product and Offering records directly.

Gate 3: Optional external search via Serper. When enabled and configured,
external web results are merged with internal DB results. External leads
are distinguished from canonical internal records via source_type metadata.

D2: Internal-first orchestration. Searches internal knowledge first,
assesses coverage, and invokes external search only when coverage is
insufficient.

D3: External lead persistence. Useful external discoveries are persisted
as RawObservation + EntityResolutionCandidate, integrating with the
existing Entity Resolution and Provenance infrastructure.

P0-3B: Match preview — evaluates requirement criteria against discovered
suppliers without running full matching/ranking.
"""

import hashlib
import json
import math
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timezone
from enum import Enum
from urllib.parse import urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.verification_rules import VerificationLevel
from app.db.redis_client import get_redis_client, prefix_redis_key
from app.models.company import Company, CompanyStatus
from app.models.entity_resolution_candidate import EntityResolutionCandidate, ResolutionState
from app.models.offering import Offering, OfferingStatus
from app.models.product import Product, ProductStatus
from app.models.provenance_record import ProvenanceRecord, ProvenanceStatus
from app.models.raw_observation import RawObservation
from app.models.requirement import CriterionOperator, Requirement, RequirementSpecificationCriterion
from app.models.source_registry import CollectionMethod, SourceClass, SourceRegistry
from app.models.verification_document import DocumentStatus, DocumentType, VerificationDocument
from app.schemas.discovery import (
    DiscoveryMatchedField,
    DiscoveryResultType,
    Explanation,
    ExplanationTermFieldContribution,
    ExplanationTrustInfo,
    ExplanationRankingFactors,
    ExplanationSourceMatch,
)
from app.services import verification_score_service
from app.services.external_search.interface import SearchRequest, SearchResult
from app.services.external_search.serper_adapter import SerperAdapter, SerperConfig
from app.services.provenance_service import create_raw_observation, get_source
from app.services.entity_resolution_service import generate_candidate_for_observation
from app.services.graph_service import find_companies_by_capability
from app.services.product_service import get_category_descendant_ids
from app.schemas.provenance import RawObservationCreate

_CANDIDATE_CEILING = 500
_TYPE_TIE_BREAK = {
    DiscoveryResultType.COMPANY: 0,
    DiscoveryResultType.PRODUCT: 1,
    DiscoveryResultType.OFFERING: 2,
}

# Coverage assessment thresholds (configurable via constants, not magic numbers)
_MIN_RESULTS_FOR_SUFFICIENT = 3           # At least this many results for "sufficient"
_MIN_HIGH_RELEVANCE_FOR_SUFFICIENT = 1    # At least this many results with relevance >= threshold
_HIGH_RELEVANCE_THRESHOLD = 25            # Relevance score considered "high" (new weighted scale)

# ---- D4 Phase 4.1: Relevance Scoring Constants (hypotheses, tunable) ----
# Match type weights
_COMPANY_NAME_EXACT      = 30
_COMPANY_NAME_PREFIX     = 20
_COMPANY_NAME_WORD       = 12
_COMPANY_NAME_SUBSTRING  = 5
_COMPANY_INDUSTRY_EXACT  = 15
_COMPANY_INDUSTRY_PREFIX = 10
_COMPANY_INDUSTRY_WORD   = 6
_COMPANY_INDUSTRY_SUBSTRING = 3
_COMPANY_LOCATION_COUNTRY = 8
_COMPANY_LOCATION_STATE   = 5
_COMPANY_LOCATION_CITY    = 3

_PRODUCT_NAME_EXACT      = 30
_PRODUCT_NAME_PREFIX     = 20
_PRODUCT_NAME_WORD       = 12
_PRODUCT_NAME_SUBSTRING  = 5
_PRODUCT_INDUSTRY_EXACT  = 10
_PRODUCT_INDUSTRY_PREFIX = 7
_PRODUCT_INDUSTRY_WORD   = 4
_PRODUCT_INDUSTRY_SUBSTRING = 2

_OFFERING_ROLE_MATCH = 5
_OFFERING_COUNTRY_MATCH = 4

_TRUST_MAX = 8  # maps verification 0-100% -> 0-8

_EXTERNAL_BASE_SCORE = 1  # always below minimum internal

# D3: External lead persistence constants
_SERPER_SOURCE_NAME = "Serper Web Search"
_SERPER_SOURCE_CLASS = SourceClass.THIRD_PARTY_STRUCTURED
_SERPER_COLLECTION_METHOD = CollectionMethod.API
_SERPER_RELIABILITY_WEIGHT = 0.3  # Lower than human-curated sources

# D4 Phase 2: Suggestion constants
_SUGGEST_MIN_QUERY_LENGTH = 2
_SUGGEST_MAX_RESULTS = 5
_SUGGEST_MAX_QUERY_LENGTH = 200

# External search cache constants
_EXTERNAL_SEARCH_CACHE_TTL_SECONDS = 3600  # 1 hour cache TTL
_EXTERNAL_SEARCH_CACHE_KEY_PREFIX = "discovery:external:"


def _content_hash_of(raw_content: dict[str, object]) -> str:
    """Deterministic hash for RawObservation idempotency."""
    canonical = json.dumps(raw_content, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---- D4 Phase 4.1: Relevance Scoring Helpers ----

def _split_query_terms(query: str) -> list[str]:
    """Split query into lowercase terms for matching."""
    return [t for t in query.lower().split() if t]


_ROLE_SYNONYMS: dict[str, str] = {
    "manufacturer": "manufacturer",
    "manufacturers": "manufacturer",
    "supplier": "supplier",
    "suppliers": "supplier",
    "distributor": "distributor",
    "distributors": "distributor",
    "exporter": "exporter",
    "exporters": "exporter",
    "service provider": "service_provider",
    "service providers": "service_provider",
}

_COUNTRY_SYNONYMS: dict[str, str] = {
    "india": "India",
    "usa": "USA",
    "united states": "USA",
    "united states of america": "USA",
    "germany": "Germany",
    "china": "China",
    "japan": "Japan",
    "south korea": "South Korea",
    "korea": "South Korea",
    "italy": "Italy",
    "france": "France",
    "united kingdom": "United Kingdom",
    "uk": "United Kingdom",
    "great britain": "United Kingdom",
}


def _parse_query_intent(query: str) -> tuple[str, list[str] | None, str | None]:
    """
    Parse query for role and country intent.

    Returns (cleaned_query, inferred_roles, inferred_country).
    Role words are removed from the query when recognized as intent.
    Country words are removed from the query when recognized as intent.
    Multiple roles are preserved in the order they appear in the query.
    Conjunctions ("and", ",") between role terms are also removed.
    Prepositions ("of", "for") connecting roles to products are also removed
    when they appear immediately after a recognized role term.
    Multiple countries connected by "and" are all extracted.
    """
    normalized = query.strip()
    if not normalized:
        return normalized, None, None

    # Split terms and strip trailing punctuation for matching
    raw_terms = normalized.lower().split()
    # Strip common trailing punctuation for matching
    _PUNCTUATION_STRIP = {',', ';', ':', '.', '?', '!'}
    terms = [t.rstrip(''.join(_PUNCTUATION_STRIP)) for t in raw_terms]
    if not terms:
        return normalized, None, None

    # Country prepositions that indicate a location follows
    _COUNTRY_PREPOSITIONS = {"in", "from", "near", "around", "at", "by"}
    # Conjunctions that can connect role terms
    _CONJUNCTIONS = {"and", ","}
    # Product prepositions that connect roles to products (removed when after recognized role)
    _PRODUCT_PREPOSITIONS = {"of", "for"}

    # Track which raw terms have commas for conjunction detection
    term_has_comma = [t.endswith(',') for t in raw_terms]

    # First pass: identify all role term indices and their connections
    role_term_indices: list[int] = []  # indices of terms that are role synonyms
    for i, term in enumerate(terms):
        if term in _ROLE_SYNONYMS:
            role_term_indices.append(i)

    # Determine which role terms are part of a role intent sequence
    # A role term is an intent if:
    # - at boundary (start/end of query)
    # - before a country preposition FOLLOWED BY a recognized country
    # - before a recognized country name
    # - connected via conjunction ("and", ",") to another role intent term
    inferred_roles: list[str] = []
    role_indices: list[int] = []
    conjunction_indices: list[int] = []  # Track conjunctions between role intents for removal

    for i in role_term_indices:
        term = terms[i]
        
        # Check if this role is connected to another role via conjunction
        is_connected = False
        # Check connection to previous role
        if i > 0:
            # Check for "and" conjunction
            if terms[i - 1] in _CONJUNCTIONS:
                # Look back for previous role term
                j = i - 2
                while j >= 0 and terms[j] in _CONJUNCTIONS:
                    j -= 1
                if j >= 0 and j in role_term_indices:
                    is_connected = True
                    conjunction_indices.append(i - 1)  # Mark "and" for removal
            # Check for comma conjunction (comma attached to previous term)
            elif term_has_comma[i - 1]:
                # Previous term has comma, so it's connected to this role
                if (i - 1) in role_term_indices:
                    is_connected = True
                    conjunction_indices.append(i - 1)  # Mark previous term's comma for removal
        
        # Check connection to next role
        if i + 1 < len(terms):
            # Check for "and" conjunction
            if terms[i + 1] in _CONJUNCTIONS:
                j = i + 2
                while j < len(terms) and terms[j] in _CONJUNCTIONS:
                    j += 1
                if j < len(terms) and j in role_term_indices:
                    is_connected = True
                    conjunction_indices.append(i + 1)  # Mark "and" for removal
            # Check for comma conjunction (comma attached to current term)
            elif term_has_comma[i]:
                # Current term has comma, so it's connected to next role
                if (i + 1) in role_term_indices:
                    is_connected = True
                    conjunction_indices.append(i)  # Mark current term's comma for removal

        is_at_boundary = i == 0 or i == len(terms) - 1
        # Check if before country preposition FOLLOWED BY actual country
        is_before_country_preposition = False
        if i + 2 < len(terms) and terms[i + 1] in _COUNTRY_PREPOSITIONS:
            # Check if the preposition is followed by a country
            for country_key in sorted(_COUNTRY_SYNONYMS.keys(), key=len, reverse=True):
                country_words = country_key.split()
                if i + 2 + len(country_words) <= len(terms) and terms[i + 2:i + 2 + len(country_words)] == country_words:
                    is_before_country_preposition = True
                    break
        is_before_country = False
        if i + 1 < len(terms):
            for country_key in sorted(_COUNTRY_SYNONYMS.keys(), key=len, reverse=True):
                country_words = country_key.split()
                if i + 1 + len(country_words) <= len(terms) and terms[i + 1:i + 1 + len(country_words)] == country_words:
                    is_before_country = True
                    break

        if is_at_boundary or is_before_country_preposition or is_before_country or is_connected:
            inferred_roles.append(_ROLE_SYNONYMS[term])
            role_indices.append(i)

    # Deduplicate roles while preserving order
    seen = set()
    inferred_roles = [r for r in inferred_roles if not (r in seen or seen.add(r))]

    # Check for country intent (multi-word countries)
    # Also track preposition indices for removal
    inferred_countries: list[str] = []  # Support multiple countries
    country_indices: list[int] = []
    preposition_indices: list[int] = []
    product_preposition_indices: list[int] = []  # Prepositions after roles (of, for)

    # Sort countries by length (longest first) to match multi-word countries first
    sorted_countries = sorted(_COUNTRY_SYNONYMS.keys(), key=len, reverse=True)

    # First pass: find all country matches (including those connected by "and")
    i = 0
    while i < len(terms):
        matched = False
        for country_key in sorted_countries:
            country_words = country_key.split()
            if i + len(country_words) <= len(terms) and terms[i:i + len(country_words)] == country_words:
                country_name = _COUNTRY_SYNONYMS[country_key]
                if country_name not in inferred_countries:
                    inferred_countries.append(country_name)
                for j in range(len(country_words)):
                    country_indices.append(i + j)
                # Also mark the preposition before the country for removal (if present)
                if i > 0 and terms[i - 1] in _COUNTRY_PREPOSITIONS:
                    preposition_indices.append(i - 1)
                # Also mark "and" before country if it connects to previous country
                if i > 0 and terms[i - 1] == "and":
                    # Check if previous terms formed a country
                    for pk in sorted_countries:
                        pw = pk.split()
                        if i - 1 - len(pw) >= 0 and terms[i - 1 - len(pw):i - 1] == pw:
                            conjunction_indices.append(i - 1)  # Mark "and" for removal
                            break
                i += len(country_words)
                matched = True
                break
        if not matched:
            i += 1

    inferred_country = inferred_countries[0] if inferred_countries else None

    # Mark product prepositions (of, for) that appear immediately after a recognized role
    for i in role_indices:
        if i + 1 < len(terms) and terms[i + 1] in _PRODUCT_PREPOSITIONS:
            product_preposition_indices.append(i + 1)

    # Build cleaned query by removing role, country, preposition, conjunction, and product preposition words
    remove_indices = set(role_indices + country_indices + preposition_indices + conjunction_indices + product_preposition_indices)
    cleaned_terms = [raw_terms[i] for i in range(len(raw_terms)) if i not in remove_indices]

    # If all terms were removed (e.g., "manufacturers near Japan" -> role + preposition + country),
    # keep the original query minus the intent tokens to preserve some searchable content
    if not cleaned_terms and raw_terms:
        # Keep non-intent terms (not recognized as role, country, preposition, or conjunction)
        intent_indices = set(role_indices + country_indices + preposition_indices + conjunction_indices + product_preposition_indices)
        remaining = [raw_terms[i] for i in range(len(raw_terms)) if i not in intent_indices]
        if remaining:
            cleaned_terms = remaining[:1]  # Keep at most one term
        else:
            cleaned_terms = []  # All terms were intent, return empty

    cleaned_query = " ".join(cleaned_terms)

    return cleaned_query, inferred_roles if inferred_roles else None, inferred_country


def _match_type_score(term: str, target: str,
                      exact_w: int, prefix_w: int, word_w: int, substring_w: int) -> tuple[int, str]:
    """Return (score, match_type) for a single term against a target string."""
    if not term or not target:
        return 0, "none"
    t = target.lower()
    if term == t:
        return exact_w, "exact"
    if t.startswith(term):
        return prefix_w, "prefix"
    if f" {term} " in f" {t} " or t.startswith(f"{term} ") or t.endswith(f" {term}"):
        return word_w, "word"
    if term in t:
        return substring_w, "substring"
    return 0, "none"


def _best_match_score(terms: list[str], target: str,
                      exact_w: int, prefix_w: int, word_w: int, substring_w: int) -> tuple[int, str]:
    """Best match score across all query terms against a single target field."""
    if not terms or not target:
        return 0, "none"
    best_score = 0
    best_type = "none"
    for term in terms:
        score, mtype = _match_type_score(term, target, exact_w, prefix_w, word_w, substring_w)
        if score > best_score:
            best_score = score
            best_type = mtype
    return best_score, best_type


def _get_term_field_contributions(terms: list[str], target: str, field_name: str,
                                   exact_w: int, prefix_w: int, word_w: int, substring_w: int) -> list[dict]:
    """Get per-term contributions for a single field. Returns list of contributions for terms that matched."""
    if not terms or not target:
        return []
    contributions = []
    for term in terms:
        score, mtype = _match_type_score(term, target, exact_w, prefix_w, word_w, substring_w)
        if score > 0:
            contributions.append({
                "term": term,
                "field": field_name,
                "match_type": mtype,
                "points": score
            })
    return contributions


def _build_explanation(contributions: list[dict], trust_score: int, trust_level: int, source_type: str) -> Explanation:
    """Build an Explanation object from term-field contributions and trust info."""
    # Determine trust level string
    if trust_level == 1:
        trust_level_str = "verified"
    elif trust_level == 0:
        trust_level_str = "unverified"
    else:
        trust_level_str = "no_company"

    # Build term-field contributions
    term_field_contributions = [
        ExplanationTermFieldContribution(
            term=c["term"],
            field=c["field"],
            match_type=c["match_type"],
            points=c["points"]
        )
        for c in contributions
    ]

    # Trust info
    trust_info = ExplanationTrustInfo(
        score=trust_score,
        level=trust_level_str,
        role_in_ranking="tie_breaker_only",
        note="Trust score used only as tie-breaker when relevance scores are equal; never compensates for lower textual relevance"
    )

    # Ranking factors
    ranking_factors = ExplanationRankingFactors(
        relevance_score=0,  # Will be set by caller
        type_priority=0,    # Will be set by caller
        trust_level=trust_level,
        external_position=None
    )

    # Source matches for external results
    source_matches = None
    if source_type == "external":
        source_matches = [
            ExplanationSourceMatch(
                field="title",
                matched_terms=[]
            )
        ]

    return Explanation(
        term_field_contributions=term_field_contributions,
        trust=trust_info,
        ranking_factors=ranking_factors,
        source_matches=source_matches
    )


def _term_matches_any(terms: list[str], target: str) -> bool:
    """True if any term is a substring of target (for boolean filter match checks)."""
    if not terms or not target:
        return False
    t = target.lower()
    return any(term in t for term in terms)


def _normalize_loc(value: str | None) -> str | None:
    """Normalize location value for comparison."""
    if value is None:
        return None
    return value.strip().lower()


def _trust_score(company: Company | None, trust_cache: dict[uuid.UUID, tuple[int, int]] | None = None) -> int:
    """Map verification status to 0-8 trust score. Only used as tie-breaker.
    
    Uses request-scoped trust_cache for memoization. If cache is provided,
    uses cached value; otherwise computes directly (for backward compatibility).
    """
    if company is None:
        return 0
    if trust_cache is not None and company.id in trust_cache:
        return trust_cache[company.id][0]
    # Use the coarse verification_status as proxy; detailed level requires verification_score_service
    # which is async. This is a fast sync approximation.
    if company.verification_status.value == "verified":
        return _TRUST_MAX
    return 0


def _trust_level_order(company: Company | None, trust_cache: dict[uuid.UUID, tuple[int, int]] | None = None) -> int:
    """Return verification level order for deterministic tie-breaking (higher = better).
    
    Uses request-scoped trust_cache for memoization. If cache is provided,
    uses cached value; otherwise computes directly.
    """
    if company is None:
        return -1
    if trust_cache is not None and company.id in trust_cache:
        return trust_cache[company.id][1]
    if company.verification_status.value == "verified":
        return 1
    return 0


def _get_or_compute_trust(company: Company | None, trust_cache: dict[uuid.UUID, tuple[int, int]]) -> tuple[int, int]:
    """Get or compute trust score and level for a company, memoizing in trust_cache.
    
    Returns (trust_score, trust_level).
    """
    if company is None:
        return (0, -1)
    if company.id in trust_cache:
        return trust_cache[company.id]
    # Compute trust based on verification_status (binary: unverified/verified)
    if company.verification_status.value == "verified":
        trust_score = _TRUST_MAX
        trust_level = 1
    else:
        trust_score = 0
        trust_level = 0
    trust_cache[company.id] = (trust_score, trust_level)
    return (trust_score, trust_level)


def _score_company(company: Company, terms: list[str], trust_cache: dict[uuid.UUID, tuple[int, int]] | None = None) -> tuple[int, dict[str, int], list[dict]]:
    """Compute textual relevance score for a Company candidate. Returns (score, breakdown, contributions).
    
    Trust is computed and included in breakdown for info, but NOT added to total score.
    Trust is only used as a tie-breaker via _sort_key.
    """
    breakdown = {}
    contributions = []
    total = 0

    # Name match (includes slug for exact)
    name_score, name_type = _best_match_score(
        terms, company.name,
        _COMPANY_NAME_EXACT, _COMPANY_NAME_PREFIX, _COMPANY_NAME_WORD, _COMPANY_NAME_SUBSTRING
    )
    # Also check slug for exact match
    slug_exact = any(t == company.slug.lower() for t in terms)
    if slug_exact and _COMPANY_NAME_EXACT > name_score:
        name_score = _COMPANY_NAME_EXACT
        name_type = "exact"
    if name_score > 0:
        breakdown["name"] = name_score
        total += name_score
        contributions.extend(_get_term_field_contributions(
            terms, company.name, "name",
            _COMPANY_NAME_EXACT, _COMPANY_NAME_PREFIX, _COMPANY_NAME_WORD, _COMPANY_NAME_SUBSTRING
        ))

    # Industry match
    if company.industry:
        ind_score, ind_type = _best_match_score(
            terms, company.industry,
            _COMPANY_INDUSTRY_EXACT, _COMPANY_INDUSTRY_PREFIX, _COMPANY_INDUSTRY_WORD, _COMPANY_INDUSTRY_SUBSTRING
        )
        if ind_score > 0:
            breakdown["industry"] = ind_score
            total += ind_score
            contributions.extend(_get_term_field_contributions(
                terms, company.industry, "industry",
                _COMPANY_INDUSTRY_EXACT, _COMPANY_INDUSTRY_PREFIX, _COMPANY_INDUSTRY_WORD, _COMPANY_INDUSTRY_SUBSTRING
            ))

    # Location matches (textual only, no filter boosts)
    for field, value, weight in [
        ("country", company.country, _COMPANY_LOCATION_COUNTRY),
        ("state", company.state, _COMPANY_LOCATION_STATE),
        ("city", company.city, _COMPANY_LOCATION_CITY),
    ]:
        if value and _term_matches_any(terms, value.lower()):
            breakdown[field] = weight
            total += weight
            contributions.extend(_get_term_field_contributions(
                terms, value, field,
                weight, weight, weight, weight  # location uses same weight for all match types
            ))

    # Trust score (for info in breakdown only, NOT added to total)
    trust_score, trust_level = _get_or_compute_trust(company, trust_cache) if trust_cache else _get_or_compute_trust(company, {})
    if trust_score > 0:
        breakdown["trust"] = trust_score

    return total, breakdown, contributions


def _score_product(product: Product, terms: list[str], offering_count: int) -> tuple[int, dict[str, int], list[dict]]:
    """Compute textual relevance score for a Product candidate. Returns (score, breakdown, contributions)."""
    breakdown = {}
    contributions = []
    total = 0

    # Name match
    name_score, _ = _best_match_score(
        terms, product.name,
        _PRODUCT_NAME_EXACT, _PRODUCT_NAME_PREFIX, _PRODUCT_NAME_WORD, _PRODUCT_NAME_SUBSTRING
    )
    if name_score > 0:
        breakdown["name"] = name_score
        total += name_score
        contributions.extend(_get_term_field_contributions(
            terms, product.name, "name",
            _PRODUCT_NAME_EXACT, _PRODUCT_NAME_PREFIX, _PRODUCT_NAME_WORD, _PRODUCT_NAME_SUBSTRING
        ))

    # Industry match
    if product.industry:
        ind_score, _ = _best_match_score(
            terms, product.industry,
            _PRODUCT_INDUSTRY_EXACT, _PRODUCT_INDUSTRY_PREFIX, _PRODUCT_INDUSTRY_WORD, _PRODUCT_INDUSTRY_SUBSTRING
        )
        if ind_score > 0:
            breakdown["industry"] = ind_score
            total += ind_score
            contributions.extend(_get_term_field_contributions(
                terms, product.industry, "industry",
                _PRODUCT_INDUSTRY_EXACT, _PRODUCT_INDUSTRY_PREFIX, _PRODUCT_INDUSTRY_WORD, _PRODUCT_INDUSTRY_SUBSTRING
            ))

    # Offering depth bonus (capped)
    if offering_count >= 5:
        bonus = min(3 * (offering_count // 5), 6)
        breakdown["offering_depth"] = bonus
        total += bonus
        # No term contributions for offering depth bonus

    return total, breakdown, contributions


def _score_offering(offering: Offering, product: Product, company: Company | None,
                    terms: list[str], offering_count: int, trust_cache: dict[uuid.UUID, tuple[int, int]] | None = None) -> tuple[int, dict[str, int], list[dict]]:
    """
    Compute relevance score for an Offering candidate.
    Formula: Product relevance (full) + Company location (weighted) + Offering-specific signals.
    No company name/industry double-counting. Trust is NOT added to score (tie-breaker only).
    """
    breakdown = {}
    contributions = []
    total = 0

    # Product component (full weight)
    prod_score, prod_breakdown, prod_contributions = _score_product(product, terms, offering_count)
    for k, v in prod_breakdown.items():
        breakdown[f"product_{k}"] = v
    contributions.extend([{**c, "field": f"product_{c['field']}"} for c in prod_contributions])
    total += prod_score

    # Company component: location only (no name/industry double-count, trust is tie-breaker only)
    if company:
        # Trust (for info in breakdown only, NOT added to total)
        trust_score, trust_level = _get_or_compute_trust(company, trust_cache) if trust_cache else _get_or_compute_trust(company, {})
        if trust_score > 0:
            breakdown["company_trust"] = trust_score

        # Location match on company fields (textual)
        for field, value, weight in [
            ("country", company.country, _COMPANY_LOCATION_COUNTRY),
            ("state", company.state, _COMPANY_LOCATION_STATE),
            ("city", company.city, _COMPANY_LOCATION_CITY),
        ]:
            if value and _term_matches_any(terms, value.lower()):
                key = f"company_{field}"
                breakdown[key] = weight
                total += weight
                contributions.extend(_get_term_field_contributions(
                    terms, value, f"company_{field}",
                    weight, weight, weight, weight
                ))

    # Offering-specific signals
    # Role textual match
    if _term_matches_any(terms, offering.role.value):
        breakdown["role"] = _OFFERING_ROLE_MATCH
        total += _OFFERING_ROLE_MATCH
        contributions.extend(_get_term_field_contributions(
            terms, offering.role.value, "role",
            _OFFERING_ROLE_MATCH, _OFFERING_ROLE_MATCH, _OFFERING_ROLE_MATCH, _OFFERING_ROLE_MATCH
        ))

    # Offering country textual match
    if offering.country and _term_matches_any(terms, offering.country.lower()):
        breakdown["offering_country"] = _OFFERING_COUNTRY_MATCH
        total += _OFFERING_COUNTRY_MATCH
        contributions.extend(_get_term_field_contributions(
            terms, offering.country, "offering_country",
            _OFFERING_COUNTRY_MATCH, _OFFERING_COUNTRY_MATCH, _OFFERING_COUNTRY_MATCH, _OFFERING_COUNTRY_MATCH
        ))

    return total, breakdown, contributions


def _sort_key(candidate: "DiscoveryCandidate") -> tuple:
    """
    Deterministic sort key for ranking.
    Primary: -relevance_score (higher first)
    Tie-breakers:
      1. result_type priority (COMPANY > PRODUCT > OFFERING > EXTERNAL)
      2. verification level (verified > unverified) - ONLY when relevance equal
      3. offering_count (for PRODUCT/OFFERING)
      4. created_at (older first)
      5. id (absolute determinism)
    """
    type_prio = _TYPE_TIE_BREAK.get(candidate.result_type, 99)
    # Use cached trust_level from candidate (populated during scoring)
    trust_level = candidate.trust_level
    offering_ct = candidate.offering_count if candidate.result_type in (
        DiscoveryResultType.PRODUCT, DiscoveryResultType.OFFERING) else 0
    # created_at from company or product
    created = candidate.company.created_at if candidate.company else (
        candidate.product.created_at if candidate.product else datetime.max.replace(tzinfo=UTC)
    )
    return (
        -candidate.relevance_score,
        type_prio,
        -trust_level,
        -offering_ct,
        created,
        str(candidate.id),
    )


# D4 Phase 2: Discovery Suggestions
async def get_suggestions(
    db: AsyncSession,
    query: str,
    max_results: int = _SUGGEST_MAX_RESULTS,
) -> list[dict[str, object]]:
    """
    Get autocomplete suggestions from internal industrial knowledge.
    
    Sources (in priority order):
    1. Company names (prefix match on name)
    2. Product names (prefix match on name)
    3. Company industries (distinct, prefix match)
    4. Product industries (distinct, prefix match)
    5. Product categories (via category name, prefix match)
    
    Returns max_results suggestions, deduplicated and ranked by relevance.
    """
    if not query or len(query.strip()) < _SUGGEST_MIN_QUERY_LENGTH:
        return []
    
    if len(query) > _SUGGEST_MAX_QUERY_LENGTH:
        return []
    
    normalized = query.strip().lower()
    like_prefix = f"{normalized}%"
    
    suggestions: list[dict[str, object]] = []
    seen_texts: set[str] = set()
    
    def add_suggestion(text: str, type_: str, metadata: dict[str, object] | None = None) -> bool:
        """Add suggestion if not duplicate. Returns True if added."""
        if text.lower() in seen_texts:
            return False
        if len(text) > 100:  # Sanity limit
            return False
        seen_texts.add(text.lower())
        suggestion = {
            "text": text,
            "type": type_,
            "source": "internal",
        }
        if metadata:
            suggestion["metadata"] = metadata
        suggestions.append(suggestion)
        return True
    
    # 1. Company names (highest priority - specific companies)
    company_result = await db.execute(
        select(Company.name, Company.id, Company.industry)
        .where(
            Company.status == CompanyStatus.ACTIVE,
            Company.name.ilike(like_prefix),
        )
        .order_by(Company.name.asc())
        .limit(max_results)
    )
    for name, company_id, industry in company_result.all():
        if add_suggestion(name, "company", {"company_id": str(company_id), "industry": industry}):
            if len(suggestions) >= max_results:
                return suggestions
    
    # 2. Product names (specific products)
    product_result = await db.execute(
        select(Product.name, Product.id, Product.industry, Product.category_id)
        .where(
            Product.status == ProductStatus.PUBLISHED,
            Product.name.ilike(like_prefix),
        )
        .order_by(Product.name.asc())
        .limit(max_results)
    )
    for name, product_id, industry, category_id in product_result.all():
        if add_suggestion(name, "product", {"product_id": str(product_id), "industry": industry, "category_id": str(category_id)}):
            if len(suggestions) >= max_results:
                return suggestions
    
    # 3. Company industries (distinct)
    industry_result = await db.execute(
        select(Company.industry)
        .where(
            Company.status == CompanyStatus.ACTIVE,
            Company.industry.is_not(None),
            Company.industry.ilike(like_prefix),
        )
        .distinct()
        .order_by(Company.industry.asc())
        .limit(max_results)
    )
    for (industry,) in industry_result.all():
        if industry and add_suggestion(industry, "industry", {"industry": industry}):
            if len(suggestions) >= max_results:
                return suggestions
    
    # 4. Product industries (distinct)
    product_industry_result = await db.execute(
        select(Product.industry)
        .where(
            Product.status == ProductStatus.PUBLISHED,
            Product.industry.is_not(None),
            Product.industry.ilike(like_prefix),
        )
        .distinct()
        .order_by(Product.industry.asc())
        .limit(max_results)
    )
    for (industry,) in product_industry_result.all():
        if industry and add_suggestion(industry, "industry", {"industry": industry}):
            if len(suggestions) >= max_results:
                return suggestions
    
    # 5. Product categories - need to join with product_categories table
    # Only if we still have room and query is short enough for category completion
    if len(suggestions) < max_results and len(normalized) <= 50:
        from app.models.product_category import ProductCategory
        category_result = await db.execute(
            select(ProductCategory.name, ProductCategory.id)
            .where(
                ProductCategory.name.ilike(like_prefix),
            )
            .order_by(ProductCategory.name.asc())
            .limit(max_results)
        )
        for name, category_id in category_result.all():
            if add_suggestion(name, "category", {"category_id": str(category_id)}):
                if len(suggestions) >= max_results:
                    return suggestions
    
    return suggestions[:max_results]


async def _ensure_serper_source(db: AsyncSession) -> SourceRegistry:
    """Ensure Serper source registry entry exists. Returns existing or creates new."""
    # Try to find existing Serper source
    result = await db.execute(
        select(SourceRegistry).where(SourceRegistry.name == _SERPER_SOURCE_NAME)
    )
    existing = result.scalar_one_or_none()
    if existing:
        return existing

    # Create new Serper source registry entry
    source = SourceRegistry(
        name=_SERPER_SOURCE_NAME,
        source_class=_SERPER_SOURCE_CLASS,
        description=(
            "Automated web search via Serper.dev Google Search API. "
            "Results are external leads, unverified, for human review via Entity Resolution."
        ),
        base_url="https://google.serper.dev",
        reliability_weight=_SERPER_RELIABILITY_WEIGHT,
        collection_method=_SERPER_COLLECTION_METHOD,
        geographic_scope="global",
        is_active=True,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source


async def _persist_external_lead(
    db: AsyncSession,
    source: SourceRegistry,
    candidate: "DiscoveryCandidate",
    query: str,
) -> tuple[RawObservation | None, EntityResolutionCandidate | None]:
    """
    Persist a single external lead as RawObservation + EntityResolutionCandidate.

    Returns (raw_observation, entity_resolution_candidate).
    Returns (None, None) if persistence fails (e.g., missing required data).

    Idempotent: same source_id + external_reference + content_hash will not create duplicates.
    """
    if not candidate.source_url:
        return None, None

    # Prepare raw content from the external lead
    raw_content: dict[str, object] = {
        "query": query,
        "title": candidate.display_name,
        "url": candidate.source_url,
        "snippet": " ".join(mf.value for mf in candidate.matched_fields) if candidate.matched_fields else "",
        "source_provider": candidate.source_provider,
        "retrieved_at": candidate.retrieved_at,
        "domain": candidate.domain if hasattr(candidate, "domain") else None,
        "matched_fields": [mf.value for mf in candidate.matched_fields],
        "relevance_score": candidate.relevance_score,
        "source_type": "external_lead",
    }

    content_hash = _content_hash_of(raw_content)

    # Check idempotency: same source + external_reference + content_hash
    existing_result = await db.execute(
        select(RawObservation).where(
            RawObservation.source_id == source.id,
            RawObservation.external_reference == candidate.source_url,
            RawObservation.content_hash == content_hash,
        )
    )
    existing_obs = existing_result.scalar_one_or_none()

    if existing_obs:
        # Check if ER candidate already exists for this observation
        er_result = await db.execute(
            select(EntityResolutionCandidate).where(
                EntityResolutionCandidate.raw_observation_id == existing_obs.id
            )
        )
        existing_er = er_result.scalar_one_or_none()
        return existing_obs, existing_er

    # Create RawObservation
    retrieved_at = None
    if candidate.retrieved_at:
        try:
            retrieved_at = datetime.fromisoformat(candidate.retrieved_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            retrieved_at = datetime.now(UTC)

    observation = await create_raw_observation(
        db,
        RawObservationCreate(
            source_id=source.id,
            external_reference=candidate.source_url,
            raw_content=raw_content,
            content_hash=_content_hash_of(raw_content),
            collection_method_used=source.collection_method,
            collected_at=retrieved_at or datetime.now(UTC),
        ),
    )

    # Create EntityResolutionCandidate via existing service
    # This will extract identity from raw_content and run matching
    er_candidate = await generate_candidate_for_observation(db, observation.id)

    return observation, er_candidate


async def _persist_external_leads(
    db: AsyncSession,
    candidates: list["DiscoveryCandidate"],
    query: str,
) -> tuple[int, int]:
    """
    Persist all external leads as RawObservation + EntityResolutionCandidate.

    Returns (observations_created, candidates_created).
    """
    if not candidates:
        return 0, 0

    source = await _ensure_serper_source(db)

    observations_created = 0
    candidates_created = 0

    for candidate in candidates:
        if candidate.source_type != "external":
            continue

        obs, er = await _persist_external_lead(db, source, candidate, query)
        if obs:
            observations_created += 1
        if er:
            candidates_created += 1

    return observations_created, candidates_created


class InternalCoverageStatus(str, Enum):
    """Assessment of whether internal results sufficiently answer the query."""
    SUFFICIENT = "sufficient"      # Internal results adequately answer the query
    INSUFFICIENT = "insufficient"  # Some results but not enough to answer confidently
    NONE = "none"                  # No internal results found


class ExternalSearchStatus(str, Enum):
    """Status of external search invocation."""
    SUCCESS = "success"            # External search completed successfully
    SKIPPED = "skipped"            # Not attempted (internal sufficient or disabled)
    FAILED = "failed"              # Attempted but failed (provider error, timeout, etc.)
    DISABLED = "disabled"          # Feature flag off or API key missing


@dataclass(frozen=True)
class CoverageAssessment:
    """Assessment of internal knowledge coverage for a query."""
    status: InternalCoverageStatus
    internal_result_count: int
    max_relevance_score: int
    has_high_relevance_results: bool  # Any result with relevance_score >= 2
    missing_entity_types: list[str]   # e.g., ["company", "product"] if none found
    reason: str                       # Human-readable explanation


@dataclass(frozen=True)
class ExternalSearchResult:
    """Result of external search invocation."""
    status: ExternalSearchStatus
    candidates: list["DiscoveryCandidate"]
    error: str | None = None
    provider: str | None = None


# Reused from requirement_matching_service for consistent criterion evaluation
def _parse_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _evaluate_criterion(
    criterion: RequirementSpecificationCriterion, candidate_value: str | None
) -> tuple[bool, str | None]:
    """
    Evaluate a criterion against a candidate value.
    Returns (matched, reason) where reason is None if matched,
    or "missing_evidence" / "value_mismatch" if not matched.
    """
    if candidate_value is None:
        return False, "missing_evidence"
    operator = criterion.operator
    requirement_value = criterion.value

    if operator == CriterionOperator.EQ:
        if isinstance(requirement_value, str):
            matched = candidate_value.strip().lower() == requirement_value.strip().lower()
            return matched, None if matched else "value_mismatch"
        parsed = _parse_float(candidate_value)
        matched = parsed is not None and parsed == float(requirement_value)
        return matched, None if matched else "value_mismatch"

    if operator in (CriterionOperator.GTE, CriterionOperator.LTE):
        parsed = _parse_float(candidate_value)
        if parsed is None:
            return False, "value_mismatch"
        threshold = float(requirement_value)
        if operator == CriterionOperator.GTE:
            matched = parsed >= threshold
        else:
            matched = parsed <= threshold
        return matched, None if matched else "value_mismatch"

    if operator == CriterionOperator.RANGE:
        parsed = _parse_float(candidate_value)
        if parsed is None:
            return False, "value_mismatch"
        low, high = float(requirement_value[0]), float(requirement_value[1])
        matched = low <= parsed <= high
        return matched, None if matched else "value_mismatch"

    if operator == CriterionOperator.IN:
        options = requirement_value if isinstance(requirement_value, list) else [requirement_value]
        string_options = [o for o in options if isinstance(o, str)]
        if string_options:
            matched = candidate_value.strip().lower() in {o.strip().lower() for o in string_options}
            return matched, None if matched else "value_mismatch"
        parsed = _parse_float(candidate_value)
        if parsed is None:
            return False, "value_mismatch"
        matched = any(parsed == float(o) for o in options)
        return matched, None if matched else "value_mismatch"

    return False, "value_mismatch"  # pragma: no cover — exhaustive over CriterionOperator


_COUNTRY_ALIASES: dict[str, str] = {
    "india": "in",
    "in": "in",
}


def _normalize_country(value: str) -> str:
    key = value.strip().lower()
    return _COUNTRY_ALIASES.get(key, key)


def _location_fact(offering: Offering, company: Company) -> dict[str, str | None]:
    return {
        "country": offering.country or company.country,
        "state": company.state,
        "city": company.city,
    }


def _score_location(
    requirement: Requirement, offering: Offering, company: Company
) -> tuple[dict, dict, dict]:
    """Returns (location_match, requested, candidate)"""
    requested = {
        "country": requirement.country,
        "state": requirement.state,
        "city": requirement.city,
    }
    if not any(v is not None for v in requested.values()):
        return (
            {"country_match": False, "state_match": False, "city_match": False},
            requested,
            {},
        )

    candidate = _location_fact(offering, company)

    country_matched = (
        requirement.country is not None
        and candidate["country"] is not None
        and _normalize_country(requirement.country) == _normalize_country(candidate["country"])
    )

    state_matched = (
        country_matched
        and requirement.state is not None
        and candidate["state"] is not None
        and requirement.state.strip().lower() == candidate["state"].strip().lower()
    )

    city_matched = (
        state_matched
        and requirement.city is not None
        and candidate["city"] is not None
        and requirement.city.strip().lower() == candidate["city"].strip().lower()
    )

    location_match = {
        "country_match": country_matched,
        "state_match": state_matched,
        "city_match": city_matched,
    }
    return location_match, requested, candidate


async def _fetch_certification_preview(
    db: AsyncSession, company_ids: set[uuid.UUID], requirement: Requirement
) -> dict[uuid.UUID, dict]:
    """Fetch certification preview for companies."""
    if not company_ids:
        return {}

    # Get VERIFIED, non-deleted, non-expired documents
    result = await db.execute(
        select(VerificationDocument).where(
            VerificationDocument.company_id.in_(company_ids),
            VerificationDocument.status == DocumentStatus.VERIFIED,
            VerificationDocument.is_deleted.is_(False),
        )
    )
    docs_by_company: dict[uuid.UUID, list[VerificationDocument]] = {}
    for doc in result.scalars().all():
        if doc.is_expired:
            continue
        docs_by_company.setdefault(doc.company_id, []).append(doc)

    requested = requirement.certifications or []
    trust_contributing_types = {
        DocumentType.BUSINESS_REGISTRATION,
        DocumentType.FACTORY_LICENSE,
        DocumentType.ISO,
        DocumentType.CE,
        DocumentType.BIS,
    }

    by_company: dict[uuid.UUID, dict] = {}
    for company_id in company_ids:
        company_docs = docs_by_company.get(company_id, [])
        verified_types = {d.document_type for d in company_docs}
        evidence_found = [
            cert for cert in requested if _corresponding_document_types(cert) & verified_types
        ]
        expired = []
        # Check for expired docs that would have matched
        result_expired = await db.execute(
            select(VerificationDocument).where(
                VerificationDocument.company_id == company_id,
                VerificationDocument.status == DocumentStatus.VERIFIED,
                VerificationDocument.is_deleted.is_(False),
            )
        )
        for doc in result_expired.scalars().all():
            if doc.is_expired:
                doc_type_label = doc.document_type.value.replace("_", " ").upper()
                if doc_type_label in requested:
                    expired.append(doc_type_label)

        by_company[company_id] = {
            "requested": requested,
            "evidence_found": evidence_found,
            "expired": expired,
        }
    return by_company


# Document type label matching (reused from requirement_matching_service)
_WORD_PATTERN = __import__('re').compile(r"[a-z0-9]+")

_DOCUMENT_TYPE_LABELS: dict[DocumentType, frozenset[str]] = {
    DocumentType.ISO: frozenset({"iso"}),
    DocumentType.CE: frozenset({"ce"}),
    DocumentType.BIS: frozenset({"bis"}),
    DocumentType.GST_CERTIFICATE: frozenset({"gst"}),
    DocumentType.MSME: frozenset({"msme"}),
    DocumentType.FACTORY_LICENSE: frozenset({"factory license"}),
    DocumentType.IMPORT_EXPORT_CODE: frozenset({"iec", "import export code"}),
    DocumentType.BUSINESS_REGISTRATION: frozenset({"business registration"}),
}


def _normalize_words(text: str) -> list[str]:
    return _WORD_PATTERN.findall(text.lower())


def _label_present(requirement_words: list[str], label: str) -> bool:
    label_words = _normalize_words(label)
    if not label_words:
        return False
    n = len(label_words)
    if n == 1:
        return label_words[0] in requirement_words
    return any(
        requirement_words[i : i + n] == label_words for i in range(len(requirement_words) - n + 1)
    )


def _corresponding_document_types(requirement_certification: str) -> set[DocumentType]:
    words = _normalize_words(requirement_certification)
    return {
        doc_type
        for doc_type, labels in _DOCUMENT_TYPE_LABELS.items()
        if any(_label_present(words, label) for label in labels)
    }


@dataclass(frozen=True)
class DiscoveryCandidate:
    result_type: DiscoveryResultType
    id: uuid.UUID
    display_name: str
    matched_fields: list[DiscoveryMatchedField]
    company: Company | None = None
    product: Product | None = None
    offering: Offering | None = None
    offering_count: int = 0
    # External search provenance (Gate 3)
    source_type: str = "internal"  # "internal" | "external"
    source_provider: str | None = None
    source_url: str | None = None
    retrieved_at: str | None = None
    # D4 Phase 4.1: Relevance scoring
    relevance_score: int = 0
    score_breakdown: dict[str, int] | None = None
    # D4 Phase 4.2: Trust scoring (tie-breaker only)
    trust_score: int = 0
    trust_level: int = 0  # 1 = verified, 0 = unverified, -1 = no company
    # D4 Phase 4.3: Explainability
    explanation_data: list[dict] | None = None
    explanation: Explanation | None = None

    def __post_init__(self):
        if self.score_breakdown is None:
            object.__setattr__(self, "score_breakdown", {})
        if self.explanation_data is None:
            object.__setattr__(self, "explanation_data", [])
        if self.explanation is None:
            object.__setattr__(self, "explanation", None)


async def _offering_counts(db: AsyncSession, product_ids: set[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not product_ids:
        return {}
    result = await db.execute(
        select(Offering.product_id, func.count(Offering.id))
        .where(Offering.product_id.in_(product_ids), Offering.status == OfferingStatus.ACTIVE)
        .group_by(Offering.product_id)
    )
    return {product_id: count for product_id, count in result.all()}


def _assess_internal_coverage(candidates: list["DiscoveryCandidate"], query: str) -> CoverageAssessment:
    """
    Assess whether internal results sufficiently answer the discovery query.

    Coverage criteria:
    - SUFFICIENT: At least _MIN_RESULTS_FOR_SUFFICIENT results AND at least
      _MIN_HIGH_RELEVANCE_FOR_SUFFICIENT high-relevance results (score >= _HIGH_RELEVANCE_THRESHOLD)
    - INSUFFICIENT: Some results but below thresholds
    - NONE: Zero results

    This is a heuristic, not a guarantee. The thresholds are conservative
    to avoid unnecessary external calls while ensuring useful results.
    """
    if not candidates:
        # Identify what entity types the query might be looking for
        query_lower = query.lower()
        missing_types = []
        entity_keywords = {
            "company": ["company", "manufacturer", "supplier", "factory", "producer", "vendor"],
            "product": ["product", "item", "goods", "equipment", "machine", "part"],
            "offering": ["offering", "supply", "available", "selling"],
        }
        for etype, keywords in entity_keywords.items():
            if any(kw in query_lower for kw in keywords):
                missing_types.append(etype)
        if not missing_types:
            missing_types = ["company", "product"]  # Default assumption

        return CoverageAssessment(
            status=InternalCoverageStatus.NONE,
            internal_result_count=0,
            max_relevance_score=0,
            has_high_relevance_results=False,
            missing_entity_types=missing_types,
            reason="No internal results found for query",
        )

    total_results = len(candidates)
    max_score = max(c.relevance_score for c in candidates)
    high_relevance_count = sum(1 for c in candidates if c.relevance_score >= _HIGH_RELEVANCE_THRESHOLD)

    # Determine which entity types are represented in results
    found_types = set()
    for c in candidates:
        if c.result_type == DiscoveryResultType.COMPANY:
            found_types.add("company")
        elif c.result_type == DiscoveryResultType.PRODUCT:
            found_types.add("product")
        elif c.result_type == DiscoveryResultType.OFFERING:
            found_types.add("offering")

    # Check if query intent matches found types
    query_lower = query.lower()
    expected_types = set()
    entity_keywords = {
        "company": ["company", "manufacturer", "supplier", "factory", "producer", "vendor"],
        "product": ["product", "item", "goods", "equipment", "machine", "part"],
        "offering": ["offering", "supply", "available", "selling"],
    }
    for etype, keywords in entity_keywords.items():
        if any(kw in query_lower for kw in keywords):
            expected_types.add(etype)

    missing_types = [t for t in expected_types if t not in found_types]

    # Assess sufficiency
    is_sufficient = (
        total_results >= _MIN_RESULTS_FOR_SUFFICIENT
        and high_relevance_count >= _MIN_HIGH_RELEVANCE_FOR_SUFFICIENT
        and not missing_types  # All expected entity types found
    )

    if is_sufficient:
        status = InternalCoverageStatus.SUFFICIENT
        reason = f"Found {total_results} internal results with {high_relevance_count} high-relevance matches"
    elif total_results > 0:
        status = InternalCoverageStatus.INSUFFICIENT
        parts = [f"Only {total_results} internal result{'s' if total_results != 1 else ''}"]
        if high_relevance_count == 0:
            parts.append("no high-relevance matches")
        if missing_types:
            parts.append(f"missing expected types: {', '.join(missing_types)}")
        reason = "; ".join(parts)
    else:
        status = InternalCoverageStatus.NONE
        reason = "No internal results found"

    return CoverageAssessment(
        status=status,
        internal_result_count=total_results,
        max_relevance_score=max_score,
        has_high_relevance_results=high_relevance_count > 0,
        missing_entity_types=missing_types,
        reason=reason,
    )


async def _invoke_external_search(
    db: AsyncSession,
    query: str,
    filters: dict[str, str | list[str] | None] | None = None,
) -> ExternalSearchResult:
    """
    Invoke external search (Serper) when internal coverage is insufficient.
    Persists useful external leads as RawObservation + EntityResolutionCandidate.
    Uses Redis caching to avoid duplicate provider requests.

    Returns ExternalSearchResult with status and candidates.
    Never raises - all failures are captured in the result.
    """
    settings = get_settings()

    # Check feature flag
    if not settings.enable_external_search:
        return ExternalSearchResult(
            status=ExternalSearchStatus.DISABLED,
            candidates=[],
            error="External search disabled (ENABLE_EXTERNAL_SEARCH=false)",
        )

    # Check API key
    if not settings.serper_api_key:
        return ExternalSearchResult(
            status=ExternalSearchStatus.DISABLED,
            candidates=[],
            error="SERPER_API_KEY not configured",
        )

    # Build cache key and check Redis cache first
    cache_key = _build_external_cache_key(query, filters or {})
    cached_candidates = await _get_cached_external_results(cache_key)
    if cached_candidates is not None:
        # Cache hit - filter cached results by current filters if needed
        filtered_cached = _filter_external_by_filters(cached_cached, filters or {})
        return ExternalSearchResult(
            status=ExternalSearchStatus.SUCCESS,
            candidates=filtered_cached,
            provider="serper",
        )

    # Check feature flag
    if not settings.enable_external_search:
        return ExternalSearchResult(
            status=ExternalSearchStatus.DISABLED,
            candidates=[],
            error="External search disabled (ENABLE_EXTERNAL_SEARCH=false)",
        )

    # Check API key
    if not settings.serper_api_key:
        return ExternalSearchResult(
            status=ExternalSearchStatus.DISABLED,
            candidates=[],
            error="SERPER_API_KEY not configured",
        )

    # Create Serper adapter with conservative settings
    config = SerperConfig(
        api_key=settings.serper_api_key,
        base_url="https://google.serper.dev",
        timeout_seconds=8.0,
        connect_timeout_seconds=3.0,
        max_retries=0,  # Single attempt for Discovery latency budget
        retry_backoff_ms=0,
        max_results_per_request=10,
    )
    adapter = SerperAdapter(config=config)

    try:
        request = SearchRequest(
            query=query,
            max_results=10,
            safe_search=True,
        )
        response = await adapter.search(request)
        await adapter.close()

        if response.error or not response.results:
            error_msg = response.error or "No results returned"
            return ExternalSearchResult(
                status=ExternalSearchStatus.FAILED,
                candidates=[],
                error=f"Serper error: {error_msg}",
                provider="serper",
            )

        candidates = _convert_serper_results(response.results, query)

        # Filter external candidates by applicable filters BEFORE caching
        filtered_candidates = _filter_external_by_filters(candidates, filters or {})

        # Cache the filtered results
        try:
            await _cache_external_results(cache_key, filtered_candidates)
        except Exception:
            # Cache write failures should not break the search
            pass

        # D3: Persist external leads for future reuse
        try:
            obs_created, er_created = await _persist_external_leads(db, filtered_candidates, query)
            # Log persistence stats (could be used for metrics)
        except Exception as persist_error:
            # Log but don't fail the search - persistence is supplementary
            pass

        return ExternalSearchResult(
            status=ExternalSearchStatus.SUCCESS,
            candidates=filtered_candidates,
            provider="serper",
        )

    except Exception as e:
        # Graceful degradation - capture error but don't crash
        return ExternalSearchResult(
            status=ExternalSearchStatus.FAILED,
            candidates=[],
            error=f"Serper exception: {type(e).__name__}: {e}",
            provider="serper",
        )


def _filter_external_by_filters(
    candidates: list[DiscoveryCandidate],
    filters: dict[str, str | list[str] | None],
) -> list[DiscoveryCandidate]:
    """Filter external candidates by applicable structured filters.
    
    External leads only have title, snippet, and URL - we can only filter
    by what we can infer from these fields. Filters that require structured
    data (category, capability) cannot be applied to external leads.
    """
    if not filters:
        return candidates
    
    filtered = []
    for c in candidates:
        keep = True
        
        # Country filter: check if country appears in title/snippet/URL
        if filters.get("country"):
            country = str(filters["country"]).lower()
            text = f"{c.display_name} {c.source_url or ''}".lower()
            # Simple heuristic: check if country name appears
            if country not in text:
                # Also check common country codes
                country_codes = {
                    "india": ["india", "in ", ".in", "indian"],
                    "usa": ["usa", "united states", "us ", ".com", "american"],
                    "germany": ["germany", "de ", ".de", "german"],
                    "china": ["china", "cn ", ".cn", "chinese"],
                }
                matched = False
                for code in country_codes.get(country, [country]):
                    if code in text:
                        matched = True
                        break
                if not matched:
                    keep = False
        
        # Role filter: check if role appears in title/snippet
        if keep and filters.get("role") or filters.get("roles"):
            roles = filters.get("roles") or [filters.get("role")]
            if roles:
                role_terms = [str(r).lower() for r in roles]
                text = f"{c.display_name} {c.matched_fields}".lower()
                if not any(rt in text for rt in role_terms):
                    keep = False
        
        if keep:
            filtered.append(c)
    
    return filtered


def _build_external_cache_key(query: str, filters: dict[str, str | list[str] | None] | None) -> str:
    """Build a deterministic cache key for external search based on normalized query and applicable filters."""
    import json
    # Only include filters that external search can meaningfully use
    cacheable_filters = {}
    if filters:
        # Only include filters that external search can meaningfully use
        for key in ("country", "category_id", "role", "roles"):
            if filters.get(key):
                cacheable_filters[key] = filters[key]
    
    # Normalize query for cache key
    normalized_query = query.strip().lower()
    key_data = {"q": normalized_query, "filters": cacheable_filters}
    return prefix_redis_key(
        f"{_EXTERNAL_SEARCH_CACHE_KEY_PREFIX}{hashlib.sha256(json.dumps(key_data, sort_keys=True).encode()).hexdigest()[:32]}"
    )


async def _get_cached_external_results(cache_key: str) -> list[DiscoveryCandidate] | None:
    """Try to get cached external search results from Redis."""
    try:
        redis = get_redis_client()
        cached = await redis.get(cache_key)
        if cached:
            import json
            data = json.loads(cached)
            # Reconstruct DiscoveryCandidate objects from cached data
            candidates = []
            for item in data:
                # Reconstruct the candidate from stored dict
                candidate = DiscoveryCandidate(
                    result_type=DiscoveryResultType(item["result_type"]),
                    id=uuid.UUID(item["id"]),
                    display_name=item["display_name"],
                    matched_fields=[DiscoveryMatchedField(f) for f in item["matched_fields"]],
                    company=None,
                    product=None,
                    offering=None,
                    offering_count=item.get("offering_count", 0),
                    source_type=item["source_type"],
                    source_provider=item["source_provider"],
                    source_url=item.get("source_url"),
                    retrieved_at=item.get("retrieved_at"),
                    relevance_score=item.get("relevance_score", 0),
                    score_breakdown=item.get("score_breakdown", {}),
                    trust_score=item.get("trust_score", 0),
                    trust_level=item.get("trust_level", 0),
                    explanation_data=item.get("explanation_data"),
                )
                candidates.append(candidate)
            return candidates
    except Exception:
        # Cache read failures should not break the search
        pass
    return None


async def _cache_external_results(cache_key: str, candidates: list[DiscoveryCandidate]) -> None:
    """Cache external search results in Redis with TTL."""
    try:
        redis = get_redis_client()
        import json
        data = []
        for c in candidates:
            data.append({
                "result_type": c.result_type.value,
                "id": str(c.id),
                "display_name": c.display_name,
                "matched_fields": [f.value for f in c.matched_fields],
                "offering_count": c.offering_count,
                "source_type": c.source_type,
                "source_provider": c.source_provider,
                "source_url": c.source_url,
                "retrieved_at": c.retrieved_at,
                "relevance_score": c.relevance_score,
                "score_breakdown": c.score_breakdown,
                "trust_score": c.trust_score,
                "trust_level": c.trust_level,
                "explanation_data": c.explanation_data,
            })
        await redis.setex(cache_key, _EXTERNAL_SEARCH_CACHE_TTL_SECONDS, json.dumps(data))
    except Exception:
        # Cache write failures should not break the search
        pass


@dataclass(frozen=True)
class DiscoveryServiceResult:
    """Complete result from internal-first discovery orchestration."""
    candidates: list[DiscoveryCandidate]           # Paginated internal candidates
    total_internal: int                            # Total internal candidates (for pagination)
    more_results_may_exist: bool                   # Whether more internal results exist
    external_candidates: list[DiscoveryCandidate]  # External leads (unpaginated)
    coverage: CoverageAssessment                   # Internal coverage assessment
    external_search: ExternalSearchResult          # External search invocation result
    applied_filters: dict[str, str | None]         # Filters applied to this search


async def discover(
    db: AsyncSession,
    *,
    query: str,
    page: int,
    page_size: int,
    country: str | None = None,
    state: str | None = None,
    city: str | None = None,
    category_id: uuid.UUID | None = None,
    roles: list[str] | None = None,
    capability_ids: list[uuid.UUID] | None = None,
) -> DiscoveryServiceResult:
    """Internal-first discovery: search internal, assess coverage, invoke external if needed.

    Returns a DiscoveryServiceResult with all metadata for explainability.
    """
    normalized = query.strip()

    # Parse query for role and country intent
    cleaned_query, inferred_roles, inferred_country = _parse_query_intent(normalized)

    # Explicit filters take precedence over inferred values
    # Support multiple roles (list)
    explicit_roles: list[str] = []
    if roles is not None:
        explicit_roles.extend(roles)
    if inferred_roles:
        explicit_roles.extend(inferred_roles)
    # Deduplicate while preserving order
    seen = set()
    effective_roles = [r for r in explicit_roles if not (r in seen or seen.add(r))]
    effective_country = country if country is not None else inferred_country

    like = f"%{cleaned_query}%"
    query_terms = _split_query_terms(cleaned_query)

    # Build filter conditions for structured filters
    company_filters = [Company.status == CompanyStatus.ACTIVE]
    product_filters = [Product.status == ProductStatus.PUBLISHED]
    offering_filters = [
        Offering.status == OfferingStatus.ACTIVE,
        Company.status == CompanyStatus.ACTIVE,
        Product.status == ProductStatus.PUBLISHED,
    ]

    # Country filter: applies to Company.country and Offering.country
    # Explicit country filter takes precedence over inferred
    if effective_country:
        company_filters.append(Company.country.ilike(f"%{effective_country}%"))
        offering_filters.append(Offering.country.ilike(f"%{effective_country}%"))

    # State filter: applies to Company.state
    if state:
        company_filters.append(Company.state.ilike(f"%{state}%"))

    # City filter: applies to Company.city
    if city:
        company_filters.append(Company.city.ilike(f"%{city}%"))

    # Category filter: applies to Product.category_id (and thus Offering via Product)
    # Include all descendants of the selected category
    if category_id:
        descendant_ids = await get_category_descendant_ids(db, category_id, include_self=True)
        if descendant_ids:
            product_filters.append(Product.category_id.in_(descendant_ids))
            offering_filters.append(Product.category_id.in_(descendant_ids))

    # Role filter: applies to Offering.role
    # Support multiple roles with OR semantics (explicit roles take precedence over inferred)
    if effective_roles:
        # Use OR semantics for multiple roles
        role_conditions = [Offering.role == role for role in effective_roles]
        offering_filters.append(or_(*role_conditions))

    # Capability filter: applies to Company -> Capability via GraphRelationship HAS_CAPABILITY
    # OR semantics: company must have at least one of the specified capabilities
    # Only VERIFIED capability relationships qualify a company for public Discovery
    capability_company_ids: set[uuid.UUID] = set()
    if capability_ids:
        for cap_id in capability_ids:
            company_ids = await find_companies_by_capability(db, cap_id, verified_only=True)
            capability_company_ids.update(company_ids)
        if capability_company_ids:
            company_filters.append(Company.id.in_(capability_company_ids))

    # --- Step 1: Internal search ---
    company_result = await db.execute(
        select(Company)
        .where(
            *company_filters,
            or_(
                Company.name.ilike(like),
                Company.slug.ilike(like),
                Company.industry.ilike(like),
                Company.city.ilike(like),
                Company.state.ilike(like),
                Company.country.ilike(like),
            ),
        )
        .order_by(Company.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    direct_companies = list(company_result.scalars().all())

    product_result = await db.execute(
        select(Product)
        .where(*product_filters, Product.name.ilike(like))
        .order_by(Product.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    products = list(product_result.scalars().all())

    offering_result = await db.execute(
        select(Offering)
        .join(Company, Offering.company_id == Company.id)
        .join(Product, Offering.product_id == Product.id)
        .where(*offering_filters, Product.name.ilike(like))
        .options(selectinload(Offering.company), selectinload(Offering.product))
        .order_by(Offering.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    offerings = list(offering_result.scalars().all())

    more_results_may_exist = any(
        len(rows) > _CANDIDATE_CEILING for rows in (direct_companies, products, offerings)
    )
    direct_companies = direct_companies[:_CANDIDATE_CEILING]
    products = products[:_CANDIDATE_CEILING]
    offerings = offerings[:_CANDIDATE_CEILING]

    product_ids = {product.id for product in products} | {offering.product_id for offering in offerings}
    offering_counts = await _offering_counts(db, product_ids)

    # Request-scoped trust cache for memoization across direct companies and offerings
    trust_cache: dict[uuid.UUID, tuple[int, int]] = {}

    candidates: list[DiscoveryCandidate] = []
    company_candidates: dict[uuid.UUID, DiscoveryCandidate] = {}
    lower_query = normalized.lower()
    for company in direct_companies:
        fields: list[DiscoveryMatchedField] = []
        if lower_query in company.name.lower() or lower_query in company.slug.lower():
            fields.append(DiscoveryMatchedField.NAME)
        if company.industry and lower_query in company.industry.lower():
            fields.append(DiscoveryMatchedField.INDUSTRY)
        if company.city and lower_query in company.city.lower():
            fields.append(DiscoveryMatchedField.CITY)
        if company.state and lower_query in company.state.lower():
            fields.append(DiscoveryMatchedField.STATE)
        if company.country and lower_query in company.country.lower():
            fields.append(DiscoveryMatchedField.COUNTRY)
        # Score company with trust cache
        score, breakdown, contributions = _score_company(company, query_terms, trust_cache)
        trust_score, trust_level = trust_cache.get(company.id, (0, 0))
        company_candidates[company.id] = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=company.id,
            display_name=company.name,
            matched_fields=fields,
            company=company,
            relevance_score=score,
            score_breakdown=breakdown,
            trust_score=trust_score,
            trust_level=trust_level,
            explanation_data=contributions,
        )

    # Preserve the previous UI's product-to-company expansion, but do it
    # once here and merge it with an identity-field company match.
    for offering in offerings:
        existing = company_candidates.get(offering.company_id)
        if existing is None:
            # Score this company from offering's company
            score, breakdown, contributions = _score_company(offering.company, query_terms, trust_cache)
            trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0))
            company_candidates[offering.company_id] = DiscoveryCandidate(
                result_type=DiscoveryResultType.COMPANY,
                id=offering.company.id,
                display_name=offering.company.name,
                matched_fields=[DiscoveryMatchedField.PRODUCT],
                company=offering.company,
                product=offering.product,  # Include the matched product for explanation
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )
        elif DiscoveryMatchedField.PRODUCT not in existing.matched_fields:
            # Add PRODUCT match to existing - need to re-score
            new_fields = [*existing.matched_fields, DiscoveryMatchedField.PRODUCT]
            score, breakdown, contributions = _score_company(offering.company, query_terms, trust_cache)
            trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0))
            company_candidates[offering.company_id] = DiscoveryCandidate(
                result_type=existing.result_type,
                id=existing.id,
                display_name=existing.display_name,
                matched_fields=new_fields,
                company=existing.company,
                product=offering.product,  # Include the matched product for explanation
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )

    # Build company candidates list
    candidates = list(company_candidates.values())

    # Product candidates
    for product in products:
        score, breakdown, contributions = _score_product(product, query_terms, offering_counts.get(product.id, 0))
        candidates.append(
            DiscoveryCandidate(
                result_type=DiscoveryResultType.PRODUCT,
                id=product.id,
                display_name=product.name,
                matched_fields=[DiscoveryMatchedField.NAME],
                product=product,
                offering_count=offering_counts.get(product.id, 0),
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=0,
                trust_level=-1,
                explanation_data=contributions,
            )
        )

    # Offering candidates
    for offering in offerings:
        score, breakdown, contributions = _score_offering(
            offering, offering.product, offering.company, query_terms, offering_counts.get(offering.product_id, 0), trust_cache
        )
        trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0)) if offering.company else (0, 0)
        candidates.append(
            DiscoveryCandidate(
                result_type=DiscoveryResultType.OFFERING,
                id=offering.id,
                display_name=f"{offering.company.name} — {offering.product.name}",
                matched_fields=[DiscoveryMatchedField.PRODUCT],
                company=offering.company,
                product=offering.product,
                offering=offering,
                offering_count=offering_counts.get(offering.product_id, 0),
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )
        )

    # --- Step 2: Score and sort internal candidates BEFORE external merge ---
    internal_candidates = sorted(candidates, key=_sort_key)

    # --- Step 3: Assess internal coverage (uses scored candidates) ---
    coverage = _assess_internal_coverage(internal_candidates, normalized)

    # --- Step 4: Invoke external search if coverage insufficient ---
    external_search_result = ExternalSearchResult(
        status=ExternalSearchStatus.SKIPPED,
        candidates=[],
        error="Internal coverage sufficient; external search not needed",
    )
    if coverage.status in (InternalCoverageStatus.NONE, InternalCoverageStatus.INSUFFICIENT):
        # Build filters dict for external search caching and filtering
        external_filters = {
            "country": effective_country,
            "state": state,
            "city": city,
            "category_id": str(category_id) if category_id else None,
            "role": effective_roles[0] if effective_roles else None,
            "roles": effective_roles if effective_roles else None,
            "capability_ids": [str(cid) for cid in capability_ids] if capability_ids else None,
        }
        external_search_result = await _invoke_external_search(db, normalized, external_filters)

    # --- Step 5: Score and sort external candidates ---
    external_candidates = external_search_result.candidates
    # Create new candidates with external base score (frozen dataclass requires replace)
    score, breakdown = _EXTERNAL_BASE_SCORE, {"external_base": _EXTERNAL_BASE_SCORE}
    external_candidates = [
        replace(ext, relevance_score=score, score_breakdown=breakdown)
        for ext in external_candidates
    ]
    external_sorted = sorted(external_candidates, key=lambda c: (-c.relevance_score, str(c.id)))

    # Build Explanation objects for all internal candidates
    for cand in internal_candidates:
        if cand.explanation_data:
            explanation = _build_explanation(
                cand.explanation_data, cand.trust_score, cand.trust_level, "internal"
            )
            explanation.ranking_factors.relevance_score = cand.relevance_score
            type_prio = _TYPE_TIE_BREAK.get(cand.result_type, 99)
            explanation.ranking_factors.type_priority = type_prio
            object.__setattr__(cand, "explanation", explanation)

    # Build Explanation for external candidates
    for ext in external_sorted:
        if ext.explanation_data:
            explanation = _build_explanation(
                ext.explanation_data, ext.trust_score, ext.trust_level, "external"
            )
            explanation.ranking_factors.relevance_score = ext.relevance_score
            type_prio = _TYPE_TIE_BREAK.get(ext.result_type, 99)
            explanation.ranking_factors.type_priority = type_prio
            explanation.ranking_factors.external_position = len(internal_candidates) + external_sorted.index(ext) + 1
            object.__setattr__(ext, "explanation", explanation)

    # --- Step 6: Paginate internal candidates only ---
    total_internal = len(internal_candidates)
    start = (page - 1) * page_size
    paginated_candidates = internal_candidates[start : start + page_size]
    external_candidates_filtered = external_sorted  # all external, unpaginated

    # Track applied filters for response transparency
    # Use effective values (explicit filters take precedence over inferred)
    applied_filters = {
        "country": effective_country,
        "state": state,
        "city": city,
        "category_id": str(category_id) if category_id else None,
        "role": effective_roles[0] if effective_roles else None,
        "roles": effective_roles if effective_roles else None,
        "capability_ids": [str(cid) for cid in capability_ids] if capability_ids else None,
    }

    return DiscoveryServiceResult(
        candidates=paginated_candidates,
        total_internal=total_internal,
        more_results_may_exist=more_results_may_exist,
        external_candidates=external_candidates_filtered,
        coverage=coverage,
        external_search=external_search_result,
        applied_filters=applied_filters,
    )


async def _fetch_external_candidates(query: str) -> list[DiscoveryCandidate]:
    """Fetch external search results from Serper and convert to DiscoveryCandidates.

    Returns empty list if:
    - External search feature flag is disabled
    - SERPER_API_KEY is not configured
    - Serper request fails (graceful degradation)

    This is a legacy wrapper for backward compatibility.
    """
    # Legacy wrapper - cannot persist without db session
    # Returns candidates without persistence for backward compatibility
    settings = get_settings()

    if not settings.enable_external_search:
        return []

    if not settings.serper_api_key:
        return []

    # Create Serper adapter with conservative settings for Discovery integration
    config = SerperConfig(
        api_key=settings.serper_api_key,
        base_url="https://google.serper.dev",
        timeout_seconds=8.0,
        connect_timeout_seconds=3.0,
        max_retries=0,  # Single attempt for Discovery latency budget
        retry_backoff_ms=0,
        max_results_per_request=10,  # Cap external results
    )
    adapter = SerperAdapter(config=config)

    try:
        request = SearchRequest(
            query=query,
            max_results=10,
            safe_search=True,
        )
        response = await adapter.search(request)
        await adapter.close()

        if response.error or not response.results:
            return []

        return _convert_serper_results(response.results, query)

    except Exception:
        # Graceful degradation: any Serper failure falls back to internal-only results
        return []


def _convert_serper_results(results: tuple[SearchResult, ...], query: str) -> list[DiscoveryCandidate]:
    """Convert Serper SearchResults to DiscoveryCandidates with external provenance."""
    external_candidates: list[DiscoveryCandidate] = []
    seen_domains: set[str] = set()

    for result in results:
        # Deduplicate by domain (conservative)
        domain = result.domain or urlparse(result.url).netloc
        if domain in seen_domains:
            continue
        seen_domains.add(domain)

        # Build matched fields based on query terms appearing in title/snippet
        matched_fields: list[DiscoveryMatchedField] = []
        query_terms = query.lower().split()
        title_lower = result.title.lower()
        snippet_lower = result.snippet.lower()
        url_lower = result.url.lower()

        if any(term in title_lower for term in query_terms):
            matched_fields.append(DiscoveryMatchedField.NAME)
        if any(term in snippet_lower for term in query_terms):
            matched_fields.append(DiscoveryMatchedField.PRODUCT)

        # Extract domain for source tracking
        domain = result.domain or urlparse(result.url).netloc

        # Generate a UUID for external candidate (deterministic from URL for consistency)
        external_id = uuid.uuid5(uuid.NAMESPACE_URL, result.url)

        candidate = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,  # External leads treated as company leads
            id=external_id,
            display_name=result.title,
            matched_fields=matched_fields if matched_fields else [DiscoveryMatchedField.PRODUCT],
            company=None,  # External leads have no canonical Company record
            product=None,
            offering=None,
            offering_count=0,
            source_type="external",
            source_provider="serper",
            source_url=result.url,
            retrieved_at=result.retrieved_at.isoformat() if result.retrieved_at else datetime.now(timezone.utc).isoformat(),
        )

        external_candidates.append(candidate)

    return external_candidates


def _merge_candidates(
    internal: list[DiscoveryCandidate],
    external: list[DiscoveryCandidate],
) -> list[DiscoveryCandidate]:
    """Merge external candidates with internal candidates.

    Deduplication strategy:
    - Exact domain match (external domain == internal company website): prefer internal
    - Fuzzy name match: keep both but mark external as lead
    - No match: append external as new lead

    External candidates are appended after internal candidates to preserve
    internal ranking priority.
    """
    if not external:
        return internal

    # Build lookup for internal candidates by domain (from company website if available)
    internal_domains: set[str] = set()
    for c in internal:
        if c.company and c.company.website:
            try:
                domain = urlparse(c.company.website).netloc.lower()
                if domain:
                    internal_domains.add(domain)
            except Exception:
                pass

    # Filter external candidates: skip those whose domain matches an internal company website
    filtered_external: list[DiscoveryCandidate] = []
    for ext in external:
        ext_domain = ext.domain or (urlparse(ext.source_url).netloc.lower() if ext.source_url else None)
        if ext_domain and ext_domain in internal_domains:
            # External lead matches an internal company's website - skip to avoid duplication
            continue
        filtered_external.append(ext)

    # External candidates are already deduplicated by domain among themselves
    merged = list(internal)
    merged.extend(filtered_external)
    return merged


def total_pages(total: int, page_size: int) -> int:
    return max(1, math.ceil(total / page_size))


async def discover_from_requirement(
    db: AsyncSession,
    requirement,
    page: int = 1,
    page_size: int = 10,
) -> tuple[list[DiscoveryCandidate], int, bool, list[DiscoveryCandidate]]:
    """
    Discover suppliers using a persisted Requirement as the search source.

    Builds a structured query from the requirement's fields and reuses the
    existing discovery logic. Category is used as a real structured filter.
    
    Returns the legacy tuple format for API compatibility.
    """
    # Build the base text query from requirement fields
    query_parts = []
    if requirement.raw_query:
        query_parts.append(requirement.raw_query)
    if requirement.country:
        query_parts.append(requirement.country)
    if requirement.state:
        query_parts.append(requirement.state)
    if requirement.city:
        query_parts.append(requirement.city)
    if requirement.certifications:
        query_parts.extend(requirement.certifications)

    # Include technical criteria aliases to enrich discovery
    if requirement.criteria:
        for criterion in requirement.criteria:
            if criterion.specification:
                query_parts.append(criterion.specification.name)

    composed_query = " ".join(query_parts) if query_parts else "industrial"

    # If category is set, we need to filter by it
    if requirement.product_category_id:
        return await _discover_with_category_filter(
            db,
            query=composed_query,
            category_id=requirement.product_category_id,
            page=page,
            page_size=page_size,
        )

    # No category - use new internal-first discover logic
    result: DiscoveryServiceResult = await discover(db, query=composed_query, page=page, page_size=page_size)
    return result.candidates, result.total_internal, result.more_results_may_exist, result.external_candidates


async def _discover_with_category_filter(
    db: AsyncSession,
    *,
    query: str,
    category_id: uuid.UUID,
    page: int,
    page_size: int,
) -> tuple[list[DiscoveryCandidate], int, bool, list[DiscoveryCandidate]]:
    """
    Discovery with category filtering for internal results.
    Category is used as a real structured filter on Product.category_id.
    Uses the same weighted relevance scoring as discover().
    """
    normalized = query.strip()

    # Parse query for role and country intent
    cleaned_query, inferred_roles, inferred_country = _parse_query_intent(normalized)

    # Explicit filters - in this function there are no explicit filters passed
    # so we only use inferred values
    seen = set()
    effective_roles = [r for r in inferred_roles if not (r in seen or seen.add(r))] if inferred_roles else []
    effective_country = inferred_country

    like = f"%{cleaned_query}%"
    query_terms = _split_query_terms(cleaned_query)

    # Companies - same as discover but we don't filter companies by category directly
    # since companies aren't category-scoped. We'll filter via offerings/products.
    company_result = await db.execute(
        select(Company)
        .where(
            Company.status == CompanyStatus.ACTIVE,
            or_(
                Company.name.ilike(like),
                Company.slug.ilike(like),
                Company.industry.ilike(like),
                Company.city.ilike(like),
                Company.state.ilike(like),
                Company.country.ilike(like),
            ),
        )
        .order_by(Company.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    direct_companies = list(company_result.scalars().all())

    # Products - filtered by category AND name
    product_result = await db.execute(
        select(Product)
        .where(
            Product.status == ProductStatus.PUBLISHED,
            Product.category_id == category_id,
            Product.name.ilike(like),
        )
        .order_by(Product.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    products = list(product_result.scalars().all())

    # Offerings - filtered by category via product
    offering_result = await db.execute(
        select(Offering)
        .join(Company, Offering.company_id == Company.id)
        .join(Product, Offering.product_id == Product.id)
        .where(
            Offering.status == OfferingStatus.ACTIVE,
            Company.status == CompanyStatus.ACTIVE,
            Product.status == ProductStatus.PUBLISHED,
            Product.category_id == category_id,
            Product.name.ilike(like),
        )
        .options(selectinload(Offering.company), selectinload(Offering.product))
        .order_by(Offering.id.asc())
        .limit(_CANDIDATE_CEILING + 1)
    )
    offerings = list(offering_result.scalars().all())

    more_results_may_exist = any(
        len(rows) > _CANDIDATE_CEILING for rows in (direct_companies, products, offerings)
    )
    direct_companies = direct_companies[:_CANDIDATE_CEILING]
    products = products[:_CANDIDATE_CEILING]
    offerings = offerings[:_CANDIDATE_CEILING]

    product_ids = {product.id for product in products} | {offering.product_id for offering in offerings}
    offering_counts = await _offering_counts(db, product_ids)

    # Request-scoped trust cache for memoization
    trust_cache: dict[uuid.UUID, tuple[int, int]] = {}

    candidates: list[DiscoveryCandidate] = []
    company_candidates: dict[uuid.UUID, DiscoveryCandidate] = {}
    lower_query = normalized.lower()
    for company in direct_companies:
        fields: list[DiscoveryMatchedField] = []
        if lower_query in company.name.lower() or lower_query in company.slug.lower():
            fields.append(DiscoveryMatchedField.NAME)
        if company.industry and lower_query in company.industry.lower():
            fields.append(DiscoveryMatchedField.INDUSTRY)
        if company.city and lower_query in company.city.lower():
            fields.append(DiscoveryMatchedField.CITY)
        if company.state and lower_query in company.state.lower():
            fields.append(DiscoveryMatchedField.STATE)
        if company.country and lower_query in company.country.lower():
            fields.append(DiscoveryMatchedField.COUNTRY)
        # Score company with trust cache
        score, breakdown, contributions = _score_company(company, query_terms, trust_cache)
        trust_score, trust_level = trust_cache.get(company.id, (0, 0))
        company_candidates[company.id] = DiscoveryCandidate(
            result_type=DiscoveryResultType.COMPANY,
            id=company.id,
            display_name=company.name,
            matched_fields=fields,
            company=company,
            relevance_score=score,
            score_breakdown=breakdown,
            trust_score=trust_score,
            trust_level=trust_level,
            explanation_data=contributions,
        )

    # Preserve the previous UI's product-to-company expansion
    for offering in offerings:
        existing = company_candidates.get(offering.company_id)
        if existing is None:
            # Score this company from offering's company
            score, breakdown, contributions = _score_company(offering.company, query_terms, trust_cache)
            trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0))
            company_candidates[offering.company_id] = DiscoveryCandidate(
                result_type=DiscoveryResultType.COMPANY,
                id=offering.company.id,
                display_name=offering.company.name,
                matched_fields=[DiscoveryMatchedField.PRODUCT],
                company=offering.company,
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )
        elif DiscoveryMatchedField.PRODUCT not in existing.matched_fields:
            # Add PRODUCT match to existing - need to re-score
            new_fields = [*existing.matched_fields, DiscoveryMatchedField.PRODUCT]
            score, breakdown, contributions = _score_company(offering.company, query_terms, trust_cache)
            trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0))
            company_candidates[offering.company_id] = DiscoveryCandidate(
                result_type=existing.result_type,
                id=existing.id,
                display_name=existing.display_name,
                matched_fields=new_fields,
                company=existing.company,
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )

    # Build company candidates list
    candidates = list(company_candidates.values())

    # Product candidates
    for product in products:
        score, breakdown, contributions = _score_product(product, query_terms, offering_counts.get(product.id, 0))
        candidates.append(
            DiscoveryCandidate(
                result_type=DiscoveryResultType.PRODUCT,
                id=product.id,
                display_name=product.name,
                matched_fields=[DiscoveryMatchedField.NAME],
                product=product,
                offering_count=offering_counts.get(product.id, 0),
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=0,
                trust_level=-1,
                explanation_data=contributions,
            )
        )

    # Offering candidates
    for offering in offerings:
        score, breakdown, contributions = _score_offering(
            offering, offering.product, offering.company, query_terms, offering_counts.get(offering.product_id, 0), trust_cache
        )
        trust_score, trust_level = trust_cache.get(offering.company.id, (0, 0)) if offering.company else (0, 0)
        candidates.append(
            DiscoveryCandidate(
                result_type=DiscoveryResultType.OFFERING,
                id=offering.id,
                display_name=f"{offering.company.name} — {offering.product.name}",
                matched_fields=[DiscoveryMatchedField.PRODUCT],
                company=offering.company,
                product=offering.product,
                offering=offering,
                offering_count=offering_counts.get(offering.product_id, 0),
                relevance_score=score,
                score_breakdown=breakdown,
                trust_score=trust_score,
                trust_level=trust_level,
                explanation_data=contributions,
            )
        )

    # --- Step 2: Score and sort internal candidates BEFORE external merge ---
    internal_candidates = sorted(candidates, key=_sort_key)

    # --- Step 3: Assess internal coverage (uses scored candidates) ---
    coverage = _assess_internal_coverage(internal_candidates, normalized)

    # --- Step 4: Invoke external search if coverage insufficient ---
    external_search_result = ExternalSearchResult(
        status=ExternalSearchStatus.SKIPPED,
        candidates=[],
        error="Internal coverage sufficient; external search not needed",
    )
    if coverage.status in (InternalCoverageStatus.NONE, InternalCoverageStatus.INSUFFICIENT):
        # Build filters dict for external search caching and filtering
        external_filters = {
            "country": effective_country,
            "category_id": str(category_id) if category_id else None,
            "role": effective_roles[0] if effective_roles else None,
            "roles": effective_roles if effective_roles else None,
        }
        external_search_result = await _invoke_external_search(db, normalized, external_filters)

    # --- Step 5: Score and sort external candidates ---
    external_candidates = external_search_result.candidates
    score, breakdown = _EXTERNAL_BASE_SCORE, {"external_base": _EXTERNAL_BASE_SCORE}
    external_candidates = [
        replace(ext, relevance_score=score, score_breakdown=breakdown)
        for ext in external_candidates
    ]
    external_sorted = sorted(external_candidates, key=lambda c: (-c.relevance_score, str(c.id)))

    # --- Step 6: Merge (internal first, then external) ---
    merged = internal_candidates + external_sorted

    # --- Step 7: Paginate (internal only counted for total) ---
    total_internal = len(internal_candidates)
    start = (page - 1) * page_size
    paginated_candidates = merged[start : start + page_size]
    external_candidates_filtered = external_sorted  # all external, unpaginated

    return paginated_candidates, total_internal, more_results_may_exist, external_candidates_filtered


async def _fetch_location_evidence(
    db: AsyncSession, company_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[dict]]:
    """Fetch VERIFIED provenance records for company location fields (country, state, city)."""
    if not company_ids:
        return {}
    result = await db.execute(
        select(ProvenanceRecord, RawObservation.external_reference)
        .join(RawObservation, RawObservation.id == ProvenanceRecord.raw_observation_id)
        .where(
            ProvenanceRecord.company_id.in_(company_ids),
            ProvenanceRecord.field_name.in_(["country", "state", "city"]),
            ProvenanceRecord.status == ProvenanceStatus.VERIFIED,
        )
        .order_by(ProvenanceRecord.field_name)
    )
    by_company: dict[uuid.UUID, list[dict]] = {}
    for record, external_reference in result.all():
        by_company.setdefault(record.company_id, []).append(
            {
                "field_name": record.field_name,
                "value_observed": record.value_observed,
                "status": record.status.value,
                "source_url": external_reference,
                "verified_at": record.verified_at.isoformat() if record.verified_at else None,
                "extraction_method": record.extraction_method.value,
            }
        )
    return by_company


async def _fetch_certification_evidence(
    db: AsyncSession, company_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[dict]]:
    """Fetch VERIFIED VerificationDocuments for company certifications (non-expired)."""
    if not company_ids:
        return {}
    result = await db.execute(
        select(VerificationDocument)
        .where(
            VerificationDocument.company_id.in_(company_ids),
            VerificationDocument.status == DocumentStatus.VERIFIED,
            VerificationDocument.is_deleted.is_(False),
        )
        .order_by(VerificationDocument.document_type)
    )
    by_company: dict[uuid.UUID, list[dict]] = {}
    for doc in result.scalars().all():
        if doc.is_expired:
            continue
        by_company.setdefault(doc.company_id, []).append(
            {
                "field_name": doc.document_type.value,
                "value_observed": doc.document_type.value.replace("_", " ").upper(),
                "status": doc.status.value,
                # SECURITY (V2.3-A1): Never expose private VerificationDocument storage
                # paths or unauthenticated download URLs in public discovery responses.
                "source_url": None,
                "verified_at": doc.verified_at.isoformat() if doc.verified_at else None,
                "extraction_method": "manual",
            }
        )
    return by_company


async def build_match_previews(
    db: AsyncSession,
    candidates: list[DiscoveryCandidate],
    requirement: Requirement,
) -> list[DiscoveryCandidate]:
    """
    Build match previews for internal company candidates.
    Only adds match_preview to COMPANY-type candidates that have a company.
    External candidates get match_preview=None.
    """
    # Collect internal company IDs
    company_ids = {
        c.company.id for c in candidates
        if c.result_type == DiscoveryResultType.COMPANY and c.company is not None
    }

    if not company_ids:
        return candidates

    # Fetch product attributes for all products offered by these companies
    # First, get all offerings for these companies
    from app.models.offering import Offering, OfferingStatus
    from app.models.product import Product, ProductStatus

    offering_result = await db.execute(
        select(Offering)
        .join(Product, Offering.product_id == Product.id)
        .where(
            Offering.company_id.in_(company_ids),
            Offering.status == OfferingStatus.ACTIVE,
            Product.status == ProductStatus.PUBLISHED,
        )
        .options(selectinload(Offering.product))
    )
    offerings = list(offering_result.scalars().all())

    # Collect product IDs and specification IDs from requirement criteria
    product_ids = {o.product_id for o in offerings}
    specification_ids = {c.specification_id for c in requirement.criteria}

    # Fetch product attributes in batch
    attributes: dict[tuple[uuid.UUID, uuid.UUID], str] = {}
    if product_ids and specification_ids:
        attr_result = await db.execute(
            select(ProductAttribute).where(
                ProductAttribute.product_id.in_(product_ids),
                ProductAttribute.specification_id.in_(specification_ids),
            )
        )
        attributes = {(a.product_id, a.specification_id): a.value for a in attr_result.scalars().all()}

    # Fetch certification preview
    cert_preview = await _fetch_certification_preview(db, company_ids, requirement)

    # Fetch trust levels
    companies_by_id = {c.company.id: c.company for c in candidates if c.company is not None}
    trust_levels = await verification_score_service._company_documents(db, list(company_ids)[0]) if company_ids else {}
    # Use the existing verification_score_service.calculate for trust level
    trust_by_company = {}
    for company_id, company in companies_by_id.items():
        score = await verification_score_service.calculate(db, company)
        trust_by_company[company_id] = {"level": score.level.value, "percentage": score.percentage}

    # Fetch location evidence
    location_evidence_by_company = await _fetch_location_evidence(db, company_ids)
    certification_evidence_by_company = await _fetch_certification_evidence(db, company_ids)

    # Build match preview for each candidate
    for candidate in candidates:
        if candidate.result_type != DiscoveryResultType.COMPANY or candidate.company is None:
            # External candidates and non-company types get no match preview
            candidate.match_preview = None
            continue

        company_id = candidate.company.id
        company_offerings = [o for o in offerings if o.company_id == company_id]

        # Evaluate criteria
        criteria_pass = []
        criteria_fail = []
        criteria_unknown = []

        for criterion in requirement.criteria:
            spec_name = criterion.specification.name if criterion.specification else str(criterion.specification_id)
            # Check across all offerings' products for this criterion
            matched = False
            fail_reason = None
            for offering in company_offerings:
                candidate_value = attributes.get((offering.product_id, criterion.specification_id))
                eval_result, reason = _evaluate_criterion(criterion, candidate_value)
                if eval_result:
                    matched = True
                    criteria_pass.append({
                        "specification_name": spec_name,
                        "candidate_value": candidate_value,
                    })
                    break
                elif reason == "value_mismatch":
                    fail_reason = "value_mismatch"
                elif reason == "missing_evidence":
                    fail_reason = "missing_evidence"

            if not matched:
                if fail_reason == "value_mismatch":
                    criteria_fail.append({"specification_name": spec_name, "reason": "value_mismatch"})
                else:
                    criteria_unknown.append({"specification_name": spec_name, "reason": "no_product_attribute"})

        # Location preview
        location_match, requested_loc, candidate_loc = {}, {}, {}
        if company_offerings:
            # Use first offering for location
            location_match, requested_loc, candidate_loc = _score_location(requirement, company_offerings[0], candidate.company)

        # Certification preview
        cert_data = cert_preview.get(company_id, {"requested": [], "evidence_found": [], "expired": []})

        # Trust preview
        trust_data = trust_by_company.get(company_id, {"level": "unverified", "percentage": 0})

        # Evidence
        location_evidence = location_evidence_by_company.get(company_id, [])
        cert_evidence = certification_evidence_by_company.get(company_id, [])

        # Attach match preview to candidate
        from app.schemas.discovery import (
            DiscoveryMatchPreview, DiscoveryCriteriaPreview,
            DiscoveryLocationPreview, DiscoveryCertificationPreview,
            DiscoveryTrustPreview, DiscoveryEvidencePreview
        )
        candidate.match_preview = DiscoveryMatchPreview(
            criteria=DiscoveryCriteriaPreview(
                criteria_pass=criteria_pass,
                criteria_fail=criteria_fail,
                criteria_unknown=criteria_unknown,
            ),
            location=DiscoveryLocationPreview(
                country_match=location_match.get("country_match", False),
                state_match=location_match.get("state_match", False),
                city_match=location_match.get("city_match", False),
                requested_country=requested_loc.get("country"),
                requested_state=requested_loc.get("state"),
                requested_city=requested_loc.get("city"),
                candidate_country=candidate_loc.get("country"),
                candidate_state=candidate_loc.get("state"),
                candidate_city=candidate_loc.get("city"),
            ),
            certifications=DiscoveryCertificationPreview(
                requested=cert_data.get("requested", []),
                evidence_found=cert_data.get("evidence_found", []),
                expired=cert_data.get("expired", []),
            ),
            trust=DiscoveryTrustPreview(
                level=trust_data["level"],
                percentage=trust_data["percentage"],
            ),
            evidence=DiscoveryEvidencePreview(
                location=location_evidence,
                certifications=cert_evidence,
            ),
        )

    return candidates
