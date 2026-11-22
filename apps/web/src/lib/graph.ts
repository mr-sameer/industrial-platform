/**
 * Industrial Knowledge Graph API client — Module 5F / 8C / Migration 0023.
 * Talks directly to `/api/v1/graph/*` routes (RequireAdmin on the backend).
 * Supports both Company (`subject_type: "company"`) and Factory (`subject_type: "factory"`)
 * GraphRelationship subjects independently.
 */
import type { ApiResponse, Capability } from "@platform/shared-types";

import { apiFetch } from "@/lib/api-client";

export type GraphEntityType = "company" | "factory" | "capability";
export type GraphSubjectType = "company" | "factory";
export type GraphRelationshipType = "owns" | "operates" | "has_capability";
export type GraphProvenanceStatus =
  | "observed"
  | "extracted"
  | "verified"
  | "claimed"
  | "under_review"
  | "rejected"
  | "expired";
export type GraphRelationshipCreateStatus = "observed" | "extracted" | "claimed";

export interface FactoryCreateRequest {
  company_id: string;
  name: string;
  country?: string | null;
  state?: string | null;
  city?: string | null;
}

export type FactoryUpdateRequest = FactoryCreateRequest;

export interface FactoryPublic {
  id: string;
  company_id: string;
  name: string;
  country: string | null;
  state: string | null;
  city: string | null;
  created_at: string;
  updated_at: string;
}

export interface FactoryCertification {
  id?: string;
  name?: string;
  [key: string]: unknown;
}

export interface CapabilityCreateRequest {
  name: string;
}

export interface CapabilityUpdateRequest {
  name: string;
}

export interface CompanyCapabilitySyncResponse {
  company_id: string;
  capabilities: string[];
  added: string[];
}

export interface CompanySubjectRelationshipCreateRequest {
  subject_type: "company";
  company_subject_id: string;
  factory_subject_id?: null;
  relationship_type: GraphRelationshipType;
  object_type: GraphEntityType;
  factory_object_id?: string | null;
  capability_object_id?: string | null;
  status?: GraphRelationshipCreateStatus;
  confidence?: number;
  raw_observation_id?: string | null;
}

export interface FactorySubjectRelationshipCreateRequest {
  subject_type: "factory";
  factory_subject_id: string;
  company_subject_id?: null;
  relationship_type: "has_capability";
  object_type: "capability";
  capability_object_id: string;
  factory_object_id?: null;
  status?: GraphRelationshipCreateStatus;
  confidence?: number;
  raw_observation_id?: string | null;
}

export type GraphRelationshipCreateRequest =
  | CompanySubjectRelationshipCreateRequest
  | FactorySubjectRelationshipCreateRequest;

export interface GraphRelationshipPublic {
  id: string;
  subject_type: GraphEntityType;
  company_subject_id: string | null;
  factory_subject_id: string | null;
  relationship_type: GraphRelationshipType;
  object_type: GraphEntityType;
  factory_object_id: string | null;
  capability_object_id: string | null;
  status: GraphProvenanceStatus;
  confidence: number;
  raw_observation_id: string | null;
  verified_by: string | null;
  verified_at: string | null;
  review_note: string | null;
  conflict_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface OfferingEdgePublic {
  offering_id: string;
  company_id: string;
  product_id: string;
  relationship_type: string;
  moq: string | null;
  lead_time: string | null;
  capacity: string | null;
  country: string | null;
  status: string;
}

export interface CompanyGraphView {
  company_id: string;
  offering_edges: OfferingEdgePublic[];
  relationship_edges: GraphRelationshipPublic[];
}

function authHeaders(accessToken: string): HeadersInit {
  return { Authorization: `Bearer ${accessToken}` };
}

// ---- Factory CRUD & Queries ----

export function createFactory(payload: FactoryCreateRequest, accessToken: string) {
  return apiFetch<FactoryPublic>("/api/v1/graph/factories", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function getFactory(factoryId: string, accessToken: string) {
  return apiFetch<FactoryPublic>(`/api/v1/graph/factories/${factoryId}`, {
    headers: authHeaders(accessToken),
  });
}

export function updateFactory(
  factoryId: string,
  payload: FactoryUpdateRequest,
  accessToken: string
) {
  return apiFetch<FactoryPublic>(`/api/v1/graph/factories/${factoryId}`, {
    method: "PATCH",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function deleteFactory(factoryId: string, accessToken: string): Promise<ApiResponse<null>> {
  return apiFetch<null>(`/api/v1/graph/factories/${factoryId}`, {
    method: "DELETE",
    headers: authHeaders(accessToken),
  });
}

export function listCompanyFactories(companyId: string, accessToken: string) {
  return apiFetch<FactoryPublic[]>(`/api/v1/graph/companies/${companyId}/factories`, {
    headers: authHeaders(accessToken),
  });
}

export function listFactoryCapabilities(factoryId: string, accessToken: string) {
  return apiFetch<Capability[]>(`/api/v1/graph/factories/${factoryId}/capabilities`, {
    headers: authHeaders(accessToken),
  });
}

export function listFactoryCertifications(factoryId: string, accessToken: string) {
  return apiFetch<FactoryCertification[]>(`/api/v1/graph/factories/${factoryId}/certifications`, {
    headers: authHeaders(accessToken),
  });
}

export function listFactoryRelationships(factoryId: string, accessToken: string) {
  return apiFetch<GraphRelationshipPublic[]>(`/api/v1/graph/factories/${factoryId}/relationships`, {
    headers: authHeaders(accessToken),
  });
}

// ---- Capabilities & Sync ----

export function listGraphCapabilities(accessToken: string) {
  return apiFetch<Capability[]>("/api/v1/graph/capabilities", {
    headers: authHeaders(accessToken),
  });
}

export function createGraphCapability(payload: CapabilityCreateRequest, accessToken: string) {
  return apiFetch<Capability>("/api/v1/graph/capabilities", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function updateGraphCapability(
  capabilityId: string,
  payload: CapabilityUpdateRequest,
  accessToken: string
) {
  return apiFetch<Capability>(`/api/v1/graph/capabilities/${capabilityId}`, {
    method: "PATCH",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function deleteGraphCapability(
  capabilityId: string,
  accessToken: string
): Promise<ApiResponse<null>> {
  return apiFetch<null>(`/api/v1/graph/capabilities/${capabilityId}`, {
    method: "DELETE",
    headers: authHeaders(accessToken),
  });
}

export function syncCompanyCapabilities(companyId: string, accessToken: string) {
  return apiFetch<CompanyCapabilitySyncResponse>(
    `/api/v1/graph/companies/${companyId}/sync-capabilities`,
    {
      method: "POST",
      headers: authHeaders(accessToken),
    }
  );
}

// ---- Relationships ----

export function createGraphRelationship(
  payload: GraphRelationshipCreateRequest,
  accessToken: string
) {
  const body =
    payload.subject_type === "factory"
      ? {
          ...payload,
          subject_type: "factory" as const,
          company_subject_id: null,
          factory_subject_id: payload.factory_subject_id,
        }
      : {
          ...payload,
          subject_type: "company" as const,
          company_subject_id: payload.company_subject_id,
          factory_subject_id: null,
        };

  return apiFetch<GraphRelationshipPublic>("/api/v1/graph/relationships", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(body),
  });
}

export function getGraphRelationship(relationshipId: string, accessToken: string) {
  return apiFetch<GraphRelationshipPublic>(`/api/v1/graph/relationships/${relationshipId}`, {
    headers: authHeaders(accessToken),
  });
}

export function verifyGraphRelationship(relationshipId: string, accessToken: string) {
  return apiFetch<GraphRelationshipPublic>(`/api/v1/graph/relationships/${relationshipId}/verify`, {
    method: "POST",
    headers: authHeaders(accessToken),
  });
}

export function rejectGraphRelationship(relationshipId: string, note: string, accessToken: string) {
  return apiFetch<GraphRelationshipPublic>(`/api/v1/graph/relationships/${relationshipId}/reject`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify({ note }),
  });
}

export function getCompanyGraphView(companyId: string, accessToken: string) {
  return apiFetch<CompanyGraphView>(`/api/v1/graph/companies/${companyId}/view`, {
    headers: authHeaders(accessToken),
  });
}
