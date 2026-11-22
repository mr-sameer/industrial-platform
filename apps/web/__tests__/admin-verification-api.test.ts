import { afterEach, describe, expect, it, vi } from "vitest";

import {
  findDocumentForAdminReview,
  getAdminDocumentForReview,
  listPendingDocuments,
  reviewDocument,
} from "@/lib/admin-verification";

/**
 * Phase 2B-1: the admin verification queue's API client. Same
 * fetch-mocking convention as __tests__/company-slug-base-url.test.ts —
 * stub global fetch, inspect the actual request fetch() was called
 * with, rather than asserting on lib/admin-verification.ts's return
 * value (which is just apiFetch's existing, already-tested envelope
 * handling).
 */
function okResponse(data: unknown = {}) {
  return {
    status: 200,
    json: async () => ({ success: true, data, meta: { requestId: "x", timestamp: "now" } }),
  };
}

describe("lib/admin-verification", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe("listPendingDocuments", () => {
    it("defaults to page=1, page_size=20, and no status filter", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await listPendingDocuments("token-abc");

      const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(url).toBe("http://localhost:8000/api/v1/companies/documents/pending?page=1&page_size=20");
      expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-abc");
    });

    it("passes page/pageSize/status through as page/page_size/status query params", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await listPendingDocuments("token-abc", { page: 3, pageSize: 50, status: "rejected" });

      const calledUrl = fetchMock.mock.calls[0]?.[0] as string;
      const query = new URL(calledUrl).searchParams;
      expect(query.get("page")).toBe("3");
      expect(query.get("page_size")).toBe("50");
      expect(query.get("status")).toBe("rejected");
    });

    it("omits the status query param entirely when not supplied (backend defaults to pending)", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await listPendingDocuments("token-abc", { page: 2 });

      const calledUrl = fetchMock.mock.calls[0]?.[0] as string;
      expect(new URL(calledUrl).searchParams.has("status")).toBe(false);
    });
  });

  describe("reviewDocument", () => {
    it("posts {decision:'approve'} with no note field when approving without one", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await reviewDocument("company-1", "doc-1", "approve", "token-abc");

      const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(url).toBe("http://localhost:8000/api/v1/companies/company-1/documents/doc-1/review");
      expect(init.method).toBe("POST");
      expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-abc");
      expect(JSON.parse(init.body as string)).toEqual({ decision: "approve" });
    });

    it("posts {decision:'reject', note} when rejecting with a reason", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await reviewDocument("company-1", "doc-1", "reject", "token-abc", "Certificate is illegible.");

      const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(JSON.parse(init.body as string)).toEqual({
        decision: "reject",
        note: "Certificate is illegible.",
      });
    });

    it("targets the correct company_id/document_id pair in the URL", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse());
      vi.stubGlobal("fetch", fetchMock);

      await reviewDocument("company-xyz", "doc-789", "approve", "token-abc");

      const calledUrl = fetchMock.mock.calls[0]?.[0] as string;
      expect(calledUrl).toBe("http://localhost:8000/api/v1/companies/company-xyz/documents/doc-789/review");
    });
  });

  describe("findDocumentForAdminReview", () => {
    const sampleDoc = {
      id: "doc-42",
      document_type: "iso",
      file_type: "pdf",
      file_url: "https://example.com/iso.pdf",
      status: "verified",
      uploaded_at: "2026-01-10T00:00:00Z",
      verified_at: "2026-01-12T00:00:00Z",
      review_note: null,
      expiry_date: "2028-01-01",
      version: 2,
      is_expired: false,
      company_id: "company-99",
      company_name: "Apex Alloys Ltd",
    };

    it("locates a document across non-pending status buckets when already reviewed", async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(okResponse({ items: [], total: 0, page: 1, page_size: 100, total_pages: 1 }))
        .mockResolvedValueOnce(
          okResponse({ items: [sampleDoc], total: 1, page: 1, page_size: 100, total_pages: 1 })
        );
      vi.stubGlobal("fetch", fetchMock);

      const res = await findDocumentForAdminReview("doc-42", "token-abc", "company-99");

      expect(res.success).toBe(true);
      if (res.success) {
        expect(res.data.company_name).toBe("Apex Alloys Ltd");
        expect(res.data.version).toBe(2);
      }
      expect(fetchMock).toHaveBeenCalledTimes(2);
      const secondUrl = new URL(fetchMock.mock.calls[1]?.[0] as string);
      expect(secondUrl.searchParams.get("status")).toBe("verified");
      expect(secondUrl.searchParams.get("page_size")).toBe("100");
    });

    it("rejects mismatched companyId query parameters", async () => {
      const fetchMock = vi.fn().mockResolvedValueOnce(
        okResponse({ items: [sampleDoc], total: 1, page: 1, page_size: 100, total_pages: 1 })
      );
      vi.stubGlobal("fetch", fetchMock);

      const res = await findDocumentForAdminReview("doc-42", "token-abc", "wrong-company");

      expect(res.success).toBe(false);
      if (!res.success) {
        expect(res.error.code).toBe("DOCUMENT_NOT_FOUND");
      }
    });

    it("returns DOCUMENT_NOT_FOUND when all status buckets are empty", async () => {
      const fetchMock = vi.fn().mockResolvedValue(
        okResponse({ items: [], total: 0, page: 1, page_size: 100, total_pages: 1 })
      );
      vi.stubGlobal("fetch", fetchMock);

      const res = await findDocumentForAdminReview("missing-doc", "token-abc");

      expect(res.success).toBe(false);
      if (!res.success) {
        expect(res.error.code).toBe("DOCUMENT_NOT_FOUND");
      }
      expect(fetchMock).toHaveBeenCalledTimes(4);
    });
  });

  describe("getAdminDocumentForReview", () => {
    it("queries /api/v1/companies/admin/verification/documents/{documentId} with Bearer token", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okResponse({ id: "doc-42", status: "pending" }));
      vi.stubGlobal("fetch", fetchMock);

      await getAdminDocumentForReview("doc-42", "token-admin");

      const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(url).toBe("http://localhost:8000/api/v1/companies/admin/verification/documents/doc-42");
      expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-admin");
    });
  });
});
