/**
 * Taxonomy Lookup API client — Stage 2.5A / Milestone 2 (`/api/v1/taxonomy/*`).
 * Provides canonical manufacturing processes, materials, industry applications,
 * certification types, and specification aliases for selectors and forms.
 */
import { apiFetch } from "@/lib/api-client";

export interface TaxonomyItem {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface CertificationTaxonomyItem extends TaxonomyItem {
  issuer?: string | null;
  issuing_body?: string | null;
  short_name?: string | null;
}

export interface TaxonomyPage<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface TaxonomySearchParams {
  q?: string;
  page?: number;
  page_size?: number;
}

export interface TaxonomyCreateRequest {
  name: string;
  description?: string | null;
}

export interface CertificationCreateRequest {
  name: string;
  description?: string | null;
  issuing_body?: string;
  issuer?: string;
}

export interface SpecificationAlias {
  id: string;
  specification_id: string;
  alias: string;
  created_at: string;
}

export interface SpecificationAliasCreateRequest {
  alias: string;
}

function authHeaders(accessToken: string): HeadersInit {
  return { Authorization: `Bearer ${accessToken}` };
}

function buildQuery(params: TaxonomySearchParams): string {
  const query = new URLSearchParams();
  if (params.q && params.q.trim()) query.set("q", params.q.trim());
  if (params.page !== undefined) query.set("page", String(params.page));
  if (params.page_size !== undefined) query.set("page_size", String(params.page_size));
  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

// ---- Manufacturing Processes ----

export function listProcesses(params: TaxonomySearchParams = {}) {
  return apiFetch<TaxonomyPage<TaxonomyItem>>(`/api/v1/taxonomy/processes${buildQuery(params)}`);
}

export function getProcess(processId: string) {
  return apiFetch<TaxonomyItem>(`/api/v1/taxonomy/processes/${processId}`);
}

export function createProcess(payload: TaxonomyCreateRequest, accessToken: string) {
  return apiFetch<TaxonomyItem>("/api/v1/taxonomy/processes", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

// ---- Materials ----

export function listMaterials(params: TaxonomySearchParams = {}) {
  return apiFetch<TaxonomyPage<TaxonomyItem>>(`/api/v1/taxonomy/materials${buildQuery(params)}`);
}

export function getMaterial(materialId: string) {
  return apiFetch<TaxonomyItem>(`/api/v1/taxonomy/materials/${materialId}`);
}

export function createMaterial(payload: TaxonomyCreateRequest, accessToken: string) {
  return apiFetch<TaxonomyItem>("/api/v1/taxonomy/materials", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

// ---- Industry Applications ----

export function listIndustries(params: TaxonomySearchParams = {}) {
  return apiFetch<TaxonomyPage<TaxonomyItem>>(`/api/v1/taxonomy/industries${buildQuery(params)}`);
}

export function getIndustry(industryId: string) {
  return apiFetch<TaxonomyItem>(`/api/v1/taxonomy/industries/${industryId}`);
}

export function createIndustry(payload: TaxonomyCreateRequest, accessToken: string) {
  return apiFetch<TaxonomyItem>("/api/v1/taxonomy/industries", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

// ---- Certification Types ----

export function listCertifications(params: TaxonomySearchParams = {}) {
  return apiFetch<TaxonomyPage<CertificationTaxonomyItem>>(
    `/api/v1/taxonomy/certifications${buildQuery(params)}`
  );
}

export function getCertification(certificationId: string) {
  return apiFetch<CertificationTaxonomyItem>(`/api/v1/taxonomy/certifications/${certificationId}`);
}

export function createCertification(payload: CertificationCreateRequest, accessToken: string) {
  return apiFetch<CertificationTaxonomyItem>("/api/v1/taxonomy/certifications", {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify({
      name: payload.name,
      description: payload.description ?? null,
      issuing_body: payload.issuing_body ?? payload.issuer ?? "",
    }),
  });
}

// ---- Specification Aliases ----

export function listSpecificationAliases(specId: string) {
  return apiFetch<SpecificationAlias[]>(`/api/v1/taxonomy/specifications/${specId}/aliases`);
}

export function createSpecificationAlias(
  specId: string,
  payload: SpecificationAliasCreateRequest,
  accessToken: string
) {
  return apiFetch<SpecificationAlias>(`/api/v1/taxonomy/specifications/${specId}/aliases`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify({
      specification_id: specId,
      alias: payload.alias,
    }),
  });
}

export function deleteSpecificationAlias(
  specId: string,
  aliasId: string,
  accessToken: string
) {
  return apiFetch<null>(`/api/v1/taxonomy/specifications/${specId}/aliases/${aliasId}`, {
    method: "DELETE",
    headers: authHeaders(accessToken),
  });
}
