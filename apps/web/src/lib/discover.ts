import type { DiscoveryMatchedField, DiscoveryPage, DiscoveryResult, DiscoveryExternalLead, VerificationScorePublic, DiscoveryMatchPreview, DiscoverySuggestion, DiscoverySuggestionsResponse, SavedSearchDetail, SavedSearchListResponse, SavedSearchCreate, Explanation, Capability } from "@platform/shared-types";
import { VERIFICATION_LEVEL_LABELS } from "@platform/shared-types";

import { apiFetch } from "@/lib/api-client";
import { getPublicVerification } from "@/lib/company-verification";

export type { DiscoveryExternalLead, DiscoverySuggestion, SavedSearchDetail, SavedSearchCreate, Explanation, Capability };

export interface DiscoveryMatch {
  result: DiscoveryResult;
  verification: VerificationScorePublic | null;
  matchPreview: DiscoveryMatchPreview | null;
}

export const FIELD_LABELS: Record<DiscoveryMatchedField, string> = {
  name: "Name",
  industry: "Industry",
  city: "City",
  state: "State",
  country: "Country",
  product: "Product",
};

/** One browser request; the API owns retrieval, ranking, and pagination. */
export async function discover(
  query: string,
  page: number,
  pageSize: number,
  filters?: {
    country?: string;
    state?: string;
    city?: string;
    category_id?: string;
    role?: string;
    roles?: string[];
    capability_ids?: string[];
  }
): Promise<{
  results: DiscoveryMatch[];
  total: number;
  totalPages: number;
  externalLeads: DiscoveryExternalLead[];
  appliedFilters: Record<string, string | null> | null | undefined;
  internalCoverageStatus: string | null | undefined;
  internalCoverageReason: string | null | undefined;
  externalSearchStatus: string | null | undefined;
  externalSearchError: string | null | undefined;
  externalSearchProvider: string | null | undefined;
}> {
  const trimmed = query.trim();
  if (trimmed.length < 2) return { results: [], total: 0, totalPages: 1, externalLeads: [], appliedFilters: null, internalCoverageStatus: undefined, internalCoverageReason: undefined, externalSearchStatus: undefined, externalSearchError: undefined, externalSearchProvider: undefined };

  const params = new URLSearchParams({ q: trimmed, page: String(page), page_size: String(pageSize) });
  if (filters?.country) params.set("country", filters.country);
  if (filters?.state) params.set("state", filters.state);
  if (filters?.city) params.set("city", filters.city);
  if (filters?.category_id) params.set("category_id", filters.category_id);
  if (filters?.role) params.set("role", filters.role);
  if (filters?.roles && filters.roles.length > 0) {
    filters.roles.forEach((r) => params.append("roles", r));
  }
  if (filters?.capability_ids && filters.capability_ids.length > 0) {
    filters.capability_ids.forEach((id) => params.append("capability_ids", id));
  }
  
  const response = await apiFetch<DiscoveryPage>(`/api/v1/discovery?${params.toString()}`);
  if (!response.success) return { results: [], total: 0, totalPages: 1, externalLeads: [], appliedFilters: null, internalCoverageStatus: undefined, internalCoverageReason: undefined, externalSearchStatus: undefined, externalSearchError: undefined, externalSearchProvider: undefined };
  
  return {
    results: response.data.results.map((result) => ({ 
      result, 
      verification: null,
      matchPreview: result.match_preview ?? null,
    })),
    total: response.data.total,
    totalPages: response.data.total_pages,
    externalLeads: response.data.external_leads || [],
    appliedFilters: response.data.applied_filters,
    internalCoverageStatus: response.data.internal_coverage_status,
    internalCoverageReason: response.data.internal_coverage_reason,
    externalSearchStatus: response.data.external_search_status,
    externalSearchError: response.data.external_search_error,
    externalSearchProvider: response.data.external_search_provider,
  };
}

/** Get autocomplete suggestions from ForgeX's internal industrial knowledge. */
export async function getSuggestions(
  query: string
): Promise<{ suggestions: DiscoverySuggestion[]; total: number }> {
  const trimmed = query.trim();
  if (trimmed.length < 2) return { suggestions: [], total: 0 };

  const params = new URLSearchParams({ q: trimmed });
  const response = await apiFetch<DiscoverySuggestionsResponse>(`/api/v1/discovery/suggestions?${params.toString()}`);
  if (!response.success) return { suggestions: [], total: 0 };
  
  return {
    suggestions: response.data.suggestions,
    total: response.data.total,
  };
}

/** Discovery with match preview from a persisted requirement. */
export async function discoverFromRequirementMatchPreview(
  requirementId: string,
  page: number,
  pageSize: number
): Promise<{
  results: DiscoveryMatch[];
  total: number;
  totalPages: number;
  externalLeads: DiscoveryExternalLead[];
  internalCoverageStatus: string | null | undefined;
  internalCoverageReason: string | null | undefined;
  externalSearchStatus: string | null | undefined;
  externalSearchError: string | null | undefined;
  externalSearchProvider: string | null | undefined;
}> {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  const response = await apiFetch<DiscoveryPage>(`/api/v1/discovery/from-requirement/${requirementId}/match-preview?${params.toString()}`);
  if (!response.success) return { results: [], total: 0, totalPages: 1, externalLeads: [], internalCoverageStatus: undefined, internalCoverageReason: undefined, externalSearchStatus: undefined, externalSearchError: undefined, externalSearchProvider: undefined };
  
  return {
    results: response.data.results.map((result) => ({ 
      result, 
      verification: null,
      matchPreview: result.match_preview ?? null,
    })),
    total: response.data.total,
    totalPages: response.data.total_pages,
    externalLeads: response.data.external_leads || [],
    internalCoverageStatus: response.data.internal_coverage_status,
    internalCoverageReason: response.data.internal_coverage_reason,
    externalSearchStatus: response.data.external_search_status,
    externalSearchError: response.data.external_search_error,
    externalSearchProvider: response.data.external_search_provider,
  };
}

/** Trust enrichment is presentation-only, not core Discovery retrieval. */
export async function enrichWithVerification(matches: DiscoveryMatch[]): Promise<DiscoveryMatch[]> {
  return Promise.all(
    matches.map(async (match) => {
      if (!match.result.company) return match;
      const response = await getPublicVerification(match.result.company.slug);
      return { ...match, verification: response.success ? response.data : null };
    })
  );
}

export function verificationLevelLabel(verification: VerificationScorePublic | null): string | null {
  if (!verification) return null;
  return VERIFICATION_LEVEL_LABELS[verification.level];
}

/** Save a Discovery search with current query and filters. */
export async function createSavedSearch(
  payload: SavedSearchCreate,
  accessToken: string
): Promise<{ ok: true; data: SavedSearchDetail } | { ok: false; message: string }> {
  const response = await apiFetch<SavedSearchDetail>("/api/v1/discovery/saved", {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.success) return { ok: false, message: response.error?.message || "Failed to save search" };
  return { ok: true, data: response.data };
}

/** List the current user's saved searches. */
export async function listSavedSearches(
  accessToken: string,
  page: number = 1,
  pageSize: number = 20
): Promise<{ ok: true; data: SavedSearchListResponse } | { ok: false; message: string }> {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  const response = await apiFetch<SavedSearchListResponse>(`/api/v1/discovery/saved?${params.toString()}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (!response.success) return { ok: false, message: response.error?.message || "Failed to list saved searches" };
  return { ok: true, data: response.data };
}

/** Get a single saved search by ID. */
export async function getSavedSearch(
  savedSearchId: string,
  accessToken: string
): Promise<{ ok: true; data: SavedSearchDetail } | { ok: false; message: string }> {
  const response = await apiFetch<SavedSearchDetail>(`/api/v1/discovery/saved/${savedSearchId}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (!response.success) return { ok: false, message: response.error?.message || "Saved search not found" };
  return { ok: true, data: response.data };
}

/** Delete a saved search. */
export async function deleteSavedSearch(
  savedSearchId: string,
  accessToken: string
): Promise<{ ok: true } | { ok: false; message: string }> {
  const response = await apiFetch<null>(`/api/v1/discovery/saved/${savedSearchId}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (!response.success) return { ok: false, message: response.error?.message || "Failed to delete saved search" };
  return { ok: true };
}

/** Get public list of capabilities for Discovery filter. */
export async function getCapabilities(): Promise<Capability[]> {
  const response = await apiFetch<Capability[]>("/api/v1/discovery/capabilities");
  if (!response.success) return [];
  return response.data;
}