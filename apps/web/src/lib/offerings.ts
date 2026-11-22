/**
 * Company Offering API client — Phase 4B / Milestone 2 (`/api/v1/companies/{id}/offerings`).
 * An Offering models the commercial relationship between one Company and one
 * canonical Product, carrying the Company's role for that product.
 */
import type {
  ApiMeta,
  ApiResponse,
  Offering,
  OfferingPage,
  OfferingRole,
  OfferingStatus,
  ProductStatus,
} from "@platform/shared-types";

import { apiFetch } from "@/lib/api-client";
import { getCompanyGraphView } from "@/lib/graph";
import { getProductOfferings } from "@/lib/products";

export const OFFERING_ROLES: OfferingRole[] = [
  "manufacturer",
  "supplier",
  "distributor",
  "exporter",
  "service_provider",
];

export const OFFERING_ROLE_LABELS: Record<OfferingRole, string> = {
  manufacturer: "Manufacturer",
  supplier: "Supplier",
  distributor: "Distributor",
  exporter: "Exporter",
  service_provider: "Service Provider",
};

export interface OfferingCreateRequest {
  product_id: string;
  role: OfferingRole;
  moq?: string | null;
  lead_time?: string | null;
  capacity?: string | null;
  country?: string | null;
}

export interface OfferingUpdateRequest {
  role?: OfferingRole;
  moq?: string | null;
  lead_time?: string | null;
  capacity?: string | null;
  country?: string | null;
  status?: OfferingStatus;
}

export interface CompanyOfferingsListParams {
  page?: number;
  page_size?: number;
  role?: OfferingRole;
  status?: OfferingStatus;
}

export interface CompanyProductSummary {
  product_id: string;
  name: string;
  slug: string;
  role: OfferingRole;
  status: ProductStatus;
}

export interface CompanyOfferingsListResult {
  items: Offering[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  source: "company_api" | "graph";
  truncated: boolean;
}

const PRODUCT_FETCH_CONCURRENCY = 8;

function authHeaders(accessToken: string): HeadersInit {
  return { Authorization: `Bearer ${accessToken}` };
}

export function createOffering(companyId: string, payload: OfferingCreateRequest, accessToken: string) {
  return apiFetch<Offering>(`/api/v1/companies/${companyId}/offerings`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export function updateOffering(
  companyId: string,
  offeringId: string,
  payload: OfferingUpdateRequest,
  accessToken: string
) {
  return apiFetch<Offering>(`/api/v1/companies/${companyId}/offerings/${offeringId}`, {
    method: "PATCH",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
}

export async function deleteOffering(
  companyId: string,
  offeringId: string,
  accessToken: string
): Promise<ApiResponse<null>> {
  return apiFetch<null>(`/api/v1/companies/${companyId}/offerings/${offeringId}`, {
    method: "DELETE",
    headers: authHeaders(accessToken),
  });
}

export function getCompanyOffering(companyId: string, offeringId: string, accessToken: string) {
  return apiFetch<Offering>(`/api/v1/companies/${companyId}/offerings/${offeringId}`, {
    headers: authHeaders(accessToken),
  });
}

export function listCompanyProducts(companyId: string, accessToken: string) {
  return apiFetch<CompanyProductSummary[]>(`/api/v1/companies/${companyId}/products`, {
    headers: authHeaders(accessToken),
  });
}

async function fetchCompanyOfferingsForProducts(
  companyId: string,
  productIds: string[]
): Promise<{ items: Offering[] }> {
  const collected = new Map<string, Offering>();

  for (let i = 0; i < productIds.length; i += PRODUCT_FETCH_CONCURRENCY) {
    const batch = productIds.slice(i, i + PRODUCT_FETCH_CONCURRENCY);
    const responses = await Promise.all(batch.map((productId) => getProductOfferings(productId, 1, 100)));

    for (const res of responses) {
      if (!res.success) continue;
      for (const offering of res.data.items) {
        if (offering.company.id === companyId) {
          collected.set(offering.id, offering);
        }
      }
    }
  }

  return { items: Array.from(collected.values()) };
}

/**
 * Retrieves company-scoped offerings directly via `GET /api/v1/companies/{id}/offerings`
 * (supports company members and offerings on draft products, with role/status filtering
 * and pagination). Falls back to platform-admin graph view only if a platform admin is
 * not a member of the company (`FORBIDDEN`).
 */
export async function listOfferingsForCompany(
  companyId: string,
  options: {
    accessToken: string;
    isPlatformAdmin?: boolean;
    params?: CompanyOfferingsListParams;
  }
): Promise<ApiResponse<CompanyOfferingsListResult>> {
  let meta: ApiMeta = { requestId: "n/a", timestamp: new Date().toISOString() };
  const query = new URLSearchParams();
  if (options.params?.page !== undefined) query.set("page", String(options.params.page));
  if (options.params?.page_size !== undefined) query.set("page_size", String(options.params.page_size));
  if (options.params?.role) query.set("role", options.params.role);
  if (options.params?.status) query.set("status", options.params.status);
  const qs = query.toString();

  const res = await apiFetch<OfferingPage>(
    `/api/v1/companies/${companyId}/offerings${qs ? `?${qs}` : ""}`,
    { headers: authHeaders(options.accessToken) }
  );

  if (res.success) {
    meta = res.meta;
    return {
      success: true,
      data: {
        items: res.data.items,
        total: res.data.total,
        page: res.data.page,
        page_size: res.data.page_size,
        total_pages: res.data.total_pages,
        source: "company_api",
        truncated: res.data.page < res.data.total_pages,
      },
      meta,
    };
  }

  if (options.isPlatformAdmin && res.error.code === "FORBIDDEN") {
    const viewRes = await getCompanyGraphView(companyId, options.accessToken);
    if (viewRes.success) {
      meta = viewRes.meta;
      const productIds = Array.from(new Set(viewRes.data.offering_edges.map((edge) => edge.product_id)));
      const { items } = await fetchCompanyOfferingsForProducts(companyId, productIds);
      return {
        success: true,
        data: {
          items,
          total: items.length,
          page: 1,
          page_size: items.length || 20,
          total_pages: 1,
          source: "graph",
          truncated: false,
        },
        meta,
      };
    }
  }

  return { success: false, error: res.error, meta: res.meta };
}
