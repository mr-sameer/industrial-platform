/**
 * Admin Verification Queue API client — Phase 2B-1. Same direct-to-FastAPI
 * pattern as lib/company-verification.ts (see that file's docstring for
 * why no BFF is needed here) — a new file rather than adding to
 * company-verification.ts, since these two calls are platform-admin-only
 * and cross-company, unlike everything else in that file (always scoped
 * to a single, already-known company_id).
 */
import type {
  ApiMeta,
  ApiResponse,
  DocumentStatus,
  PendingVerificationDocumentPage,
  PendingVerificationDocumentPublic,
  VerificationDocumentPublic,
} from "@platform/shared-types";

import { apiFetch } from "@/lib/api-client";

const REVIEW_STATUS_BUCKETS: DocumentStatus[] = ["pending", "verified", "rejected", "expired"];
const ADMIN_LOOKUP_PAGE_SIZE = 100;
const MAX_PAGES_PER_STATUS = 10;

function authHeaders(accessToken: string): HeadersInit {
  return { Authorization: `Bearer ${accessToken}` };
}

/**
 * GET /companies/documents/pending — the queue's data source (Phase 2A).
 * `status` defaults to "pending" on the backend when omitted; passed
 * explicitly here whenever the caller wants a specific queue view
 * (e.g. reviewing what's already been decided).
 */
export function listPendingDocuments(
  accessToken: string,
  options: { page?: number; pageSize?: number; status?: DocumentStatus } = {}
) {
  const { page = 1, pageSize = 20, status } = options;
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (status) query.set("status", status);
  return apiFetch<PendingVerificationDocumentPage>(`/api/v1/companies/documents/pending?${query.toString()}`, {
    headers: authHeaders(accessToken),
  });
}

/**
 * POST /companies/{company_id}/documents/{document_id}/review — approve
 * or reject a pending document. Requires both company_id and document_id
 * (the backend resolves the document by that pair together — see
 * document_service.get_document_or_none — so a mismatched company_id
 * 404s rather than acting on/leaking a different company's document).
 * `note` is only meaningful on "reject" — the backend always clears
 * review_note to null on "approve" regardless of what's sent.
 */
export function reviewDocument(
  companyId: string,
  documentId: string,
  decision: "approve" | "reject",
  accessToken: string,
  note?: string
) {
  return apiFetch<VerificationDocumentPublic>(`/api/v1/companies/${companyId}/documents/${documentId}/review`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(note !== undefined ? { decision, note } : { decision }),
  });
}

export function getAdminDocumentForReview(documentId: string, accessToken: string) {
  return apiFetch<VerificationDocumentPublic>(
    `/api/v1/companies/admin/verification/documents/${documentId}`,
    { headers: authHeaders(accessToken) }
  );
}

/**
 * Resolves a single document for the platform-admin review screen using the
 * existing cross-company queue endpoint (`GET /companies/documents/pending`)
 * across all status buckets, since no standalone admin single-document GET
 * endpoint exists yet.
 */
export async function findDocumentForAdminReview(
  documentId: string,
  accessToken: string,
  companyId?: string | null
): Promise<ApiResponse<PendingVerificationDocumentPublic>> {
  let lastMeta: ApiMeta = { requestId: "n/a", timestamp: new Date().toISOString() };

  for (const status of REVIEW_STATUS_BUCKETS) {
    let page = 1;
    let maxPages = 1;

    while (page <= maxPages) {
      const res = await listPendingDocuments(accessToken, {
        status,
        page,
        pageSize: ADMIN_LOOKUP_PAGE_SIZE,
      });
      if (!res.success) return res;

      lastMeta = res.meta;
      const match = res.data.items.find((item) => item.id === documentId);
      if (match) {
        if (companyId && match.company_id !== companyId) {
          return {
            success: false,
            error: {
              code: "DOCUMENT_NOT_FOUND",
              message: "Document not found for the specified company.",
            },
            meta: res.meta,
          };
        }
        return { success: true, data: match, meta: res.meta };
      }

      maxPages = Math.min(res.data.total_pages || 1, MAX_PAGES_PER_STATUS);
      page += 1;
    }
  }

  return {
    success: false,
    error: {
      code: "DOCUMENT_NOT_FOUND",
      message: "Document not found or no longer available.",
    },
    meta: lastMeta,
  };
}
