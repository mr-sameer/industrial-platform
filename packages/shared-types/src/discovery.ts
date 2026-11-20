import type { VerificationStatus } from "./company";
import type { OfferingRole, OfferingVerificationStatus } from "./product";

export type DiscoveryResultType = "company" | "product" | "offering";
export type DiscoveryMatchedField = "name" | "industry" | "city" | "state" | "country" | "product";

export interface DiscoveryCompanySummary {
  id: string;
  name: string;
  slug: string;
  industry: string | null;
  country: string | null;
  city: string | null;
  verification_status: VerificationStatus;
}

export interface DiscoveryProductSummary {
  id: string;
  name: string;
  slug: string;
  industry: string | null;
  product_family: string | null;
  offering_count: number;
}

export interface DiscoveryOfferingSummary {
  id: string;
  role: OfferingRole;
  country: string | null;
  verification_status: OfferingVerificationStatus;
  company: DiscoveryCompanySummary;
  product: DiscoveryProductSummary;
}

export type DiscoverySourceType = "internal" | "external";

// ---- D4 Phase 4.3: Explanation types ----

export interface ExplanationTermFieldContribution {
  term: string;
  field: string;
  match_type: string;
  points: number;
}

export interface ExplanationTrustInfo {
  score: number;
  level: string;
  role_in_ranking: string;
  note: string;
}

export interface ExplanationRankingFactors {
  relevance_score: number;
  type_priority: number;
  trust_level: number;
  external_position: number | null;
}

export interface ExplanationSourceMatch {
  field: string; // "title" or "snippet"
  matched_terms: string[];
}

export interface Explanation {
  term_field_contributions: ExplanationTermFieldContribution[];
  trust: ExplanationTrustInfo;
  ranking_factors: ExplanationRankingFactors;
  source_matches: ExplanationSourceMatch[] | null;
}

// ---- Match Preview (P0-3B) ----

export interface DiscoveryCriteriaPreview {
  criteria_pass: Array<{ specification_name: string; candidate_value: string }>;
  criteria_fail: Array<{ specification_name: string; reason: "missing_evidence" | "value_mismatch" }>;
  criteria_unknown: Array<{ specification_name: string; reason: "no_product_attribute" }>;
}

export interface DiscoveryLocationPreview {
  country_match: boolean;
  state_match: boolean;
  city_match: boolean;
  requested_country: string | null;
  requested_state: string | null;
  requested_city: string | null;
  candidate_country: string | null;
  candidate_state: string | null;
  candidate_city: string | null;
}

export interface DiscoveryCertificationPreview {
  requested: string[];
  evidence_found: string[];
  expired: string[];
}

export interface DiscoveryTrustPreview {
  level: string;
  percentage: number;
}

export interface DiscoveryEvidencePreview {
  location: Array<Record<string, unknown>>;
  certifications: Array<Record<string, unknown>>;
}

export interface DiscoveryMatchPreview {
  criteria: DiscoveryCriteriaPreview;
  location: DiscoveryLocationPreview;
  certifications: DiscoveryCertificationPreview;
  trust: DiscoveryTrustPreview;
  evidence: DiscoveryEvidencePreview;
}

export interface DiscoveryResult {
  result_type: DiscoveryResultType;
  id: string;
  display_name: string;
  matched_fields: DiscoveryMatchedField[];
  relevance_score: number;
  score_breakdown: Record<string, number>;
  trust_score: number;
  trust_level: number;
  explanation: Explanation | null;
  company: DiscoveryCompanySummary | null;
  product: DiscoveryProductSummary | null;
  offering: DiscoveryOfferingSummary | null;
  source_type: DiscoverySourceType;
  source_provider: string | null;
  source_url: string | null;
  retrieved_at: string | null;
  match_preview: DiscoveryMatchPreview | null;
}

export interface DiscoveryExternalLead {
  id: string;
  display_name: string;
  matched_fields: DiscoveryMatchedField[];
  relevance_score: number;
  source_provider: string;
  source_url: string;
  retrieved_at: string;
}

export interface DiscoveryPage {
  query: string;
  results: DiscoveryResult[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  more_results_may_exist: boolean;
  external_leads: DiscoveryExternalLead[];
  // D2: Internal-first orchestration explainability
  internal_coverage_status?: string | null;  // "sufficient" | "insufficient" | "none"
  internal_coverage_reason?: string | null;
  external_search_status?: string | null;   // "success" | "skipped" | "failed" | "disabled"
  external_search_error?: string | null;
  external_search_provider?: string | null;
  // D4: Applied structured filters (for transparency)
  applied_filters?: Record<string, string | null> | null;
}

// ---- Discovery Suggestions (D4 Phase 2) ----

export interface DiscoverySuggestion {
  text: string;
  type: "company" | "product" | "industry" | "category" | "phrase";
  source: "internal";
  metadata?: {
    company_id?: string;
    product_id?: string;
    industry?: string;
    category_id?: string;
  };
}

export interface DiscoverySuggestionsResponse {
  query: string;
  suggestions: DiscoverySuggestion[];
  total: number;
}

// ---- Saved Searches (D4 Phase 3) ----

export interface SavedSearchFilters {
  country?: string | null;
  state?: string | null;
  city?: string | null;
  category_id?: string | null;
  role?: string | null;
  capability_ids?: string[] | null;
}

export interface SavedSearchCreate {
  name: string;
  query: string;
  filters?: SavedSearchFilters;
}

export interface SavedSearchDetail {
  id: string;
  name: string;
  query: string;
  filters: SavedSearchFilters;
  created_at: string;
  updated_at: string;
  // D6-1D: Category hierarchy info for frontend tree expansion
  category_path?: string;
  category_ancestors?: string[];
}

export interface SavedSearchListResponse {
  items: SavedSearchDetail[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}