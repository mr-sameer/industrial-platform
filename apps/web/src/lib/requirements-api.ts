/**
 * Requirement Intelligence & Matching API client functions — wires the
 * Consult UI to the real Module 7A-1/7A-2 backend. Mirrors
 * lib/companies.ts's conventions exactly (plain Bearer auth, no BFF —
 * same reasoning as that file's own docstring). Both endpoints require
 * an authenticated caller (see apps/api/app/api/v1/requirements.py's
 * own docstring: anonymous submission was deliberately not built
 * there) — the access token is passed in explicitly by the call site,
 * never read from this module.
 */
import type {
  ApiResponse,
  RequirementCreateRequest,
  RequirementDetail,
  RequirementMatchesResponse,
  RequirementObject,
  DiscoveryPage,
} from "@platform/shared-types";

import { apiFetch } from "@/lib/api-client";

function authHeaders(accessToken: string): HeadersInit {
  return { Authorization: `Bearer ${accessToken}` };
}

export interface RequirementExtractRequest {
  text: string;
  existingRequirement?: Partial<RequirementObject>;
  product_category_id?: string;
}

export interface RequirementExtractResponse {
  extraction: {
    intent: RequirementObject["intent"] | null;
    productOrCategory: RequirementObject["productOrCategory"] | null;
    country: RequirementObject["country"] | null;
    city: RequirementObject["city"] | null;
    certifications: RequirementObject["certifications"] | null;
    quantity: RequirementObject["quantity"] | null;
    budget: RequirementObject["budget"] | null;
    timeline: RequirementObject["timeline"] | null;
    technicalCriteria: RequirementObject["technicalCriteria"];
  };
  ambiguities: Array<{ field: string; reason: string; suggestions?: string[] }>;
  unrecognized: string[];
  source: "deterministic" | "nemotron" | "hybrid";
  overallConfidence: number;
}

const inFlightExtractions = new Map<string, Promise<ApiResponse<RequirementExtractResponse>>>();

export function createRequirement(payload: RequirementCreateRequest, accessToken: string) {
  return apiFetch<RequirementDetail>("/api/v1/requirements", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function getRequirementMatches(requirementId: string, accessToken: string) {
  return apiFetch<RequirementMatchesResponse>(`/api/v1/requirements/${requirementId}/matches`, {
    headers: authHeaders(accessToken),
  });
}

/**
 * Calls POST /api/v1/requirements/extract with bounded 429 Retry-After backoff
 * and single-flight deduplication for identical in-flight payloads to prevent
 * bursting the Nemotron rate limit.
 */
export function extractRequirement(payload: RequirementExtractRequest, accessToken: string) {
  const dedupKey = `${accessToken}:${payload.product_category_id ?? ""}:${payload.text.trim()}`;
  const existing = inFlightExtractions.get(dedupKey);
  if (existing) {
    return existing;
  }

  const request = apiFetch<RequirementExtractResponse>("/api/v1/requirements/extract", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
    retryOnRateLimit: { maxRetries: 2, baseDelayMs: 1000, maxDelayMs: 10_000 },
  }).finally(() => {
    inFlightExtractions.delete(dedupKey);
  });

  inFlightExtractions.set(dedupKey, request);
  return request;
}

export function discoverFromRequirement(requirementId: string, accessToken: string) {
  return apiFetch<DiscoveryPage>(`/api/v1/discovery/from-requirement/${requirementId}`, {
    headers: authHeaders(accessToken),
  });
}

export function discoverFromRequirementMatchPreview(requirementId: string, accessToken: string) {
  return apiFetch<DiscoveryPage>(`/api/v1/discovery/from-requirement/${requirementId}/match-preview`, {
    headers: authHeaders(accessToken),
  });
}
