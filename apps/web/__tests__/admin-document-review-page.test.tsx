import type { PendingVerificationDocumentPublic, VerificationDocumentPublic } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AdminDocumentReviewPage from "@/app/(app)/admin/verification/[documentId]/page";

const pushMock = vi.fn();
const searchParamsState = vi.hoisted(() => ({
  companyId: "company-99" as string | null,
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ documentId: "doc-42" }),
  useSearchParams: () => ({
    get: (key: string) => (key === "companyId" ? searchParamsState.companyId : null),
  }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-admin" as string | null,
  user: { id: "u-admin", role: "admin" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const findDocumentMock = vi.hoisted(() => vi.fn());
const reviewDocumentMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/admin-verification", () => ({
  findDocumentForAdminReview: findDocumentMock,
  reviewDocument: reviewDocumentMock,
}));

function makePendingDoc(overrides: Partial<PendingVerificationDocumentPublic> = {}): PendingVerificationDocumentPublic {
  return {
    id: "doc-42",
    document_type: "factory_license",
    file_type: "pdf",
    file_url: "https://files.example.com/factory-license.pdf",
    status: "pending",
    uploaded_at: "2026-02-01T10:00:00Z",
    verified_at: null,
    review_note: null,
    expiry_date: "2028-03-15",
    version: 2,
    is_expired: false,
    company_id: "company-99",
    company_name: "Precision Valves Pvt Ltd",
    ...overrides,
  };
}

function makeReviewedDoc(overrides: Partial<VerificationDocumentPublic> = {}): VerificationDocumentPublic {
  return {
    id: "doc-42",
    document_type: "factory_license",
    file_type: "pdf",
    file_url: "https://files.example.com/factory-license.pdf",
    status: "verified",
    uploaded_at: "2026-02-01T10:00:00Z",
    verified_at: "2026-02-02T14:30:00Z",
    review_note: null,
    expiry_date: "2028-03-15",
    version: 2,
    is_expired: false,
    ...overrides,
  };
}

describe("AdminDocumentReviewPage", () => {
  afterEach(() => {
    pushMock.mockClear();
    findDocumentMock.mockReset();
    reviewDocumentMock.mockReset();
    searchParamsState.companyId = "company-99";
    authState.status = "authenticated";
    authState.accessToken = "token-admin";
    authState.user = { id: "u-admin", role: "admin" };
  });

  it("shows loading state while document data is fetching", () => {
    findDocumentMock.mockReturnValue(new Promise(() => {}));

    render(<AdminDocumentReviewPage />);

    expect(screen.getByRole("status", { name: "Loading" })).toBeTruthy();
  });

  it("redirects non-admin users without rendering controls or fetching document", async () => {
    authState.user = { id: "u-viewer", role: "viewer" };

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/dashboard"));
    expect(findDocumentMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /approve document/i })).toBeNull();
  });

  it("preserves full path and companyId query parameter on unauthenticated redirect", async () => {
    authState.status = "unauthenticated";
    authState.user = null;

    render(<AdminDocumentReviewPage />);

    await waitFor(() =>
      expect(pushMock).toHaveBeenCalledWith("/login?next=%2Fadmin%2Fverification%2Fdoc-42%3FcompanyId%3Dcompany-99")
    );
    expect(findDocumentMock).not.toHaveBeenCalled();
  });

  it("renders document details, company info, safe link, and toggles inline PDF preview", async () => {
    findDocumentMock.mockResolvedValue({
      success: true,
      data: makePendingDoc(),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "Factory License" })).toBeTruthy());
    expect(screen.getAllByText("Precision Valves Pvt Ltd").length).toBeGreaterThan(0);
    expect(screen.getByText("company-99")).toBeTruthy();
    expect(screen.getByText("doc-42")).toBeTruthy();

    const fileLink = screen.getByRole("link", { name: /open pdf in new tab/i });
    expect(fileLink.getAttribute("href")).toBe("https://files.example.com/factory-license.pdf");

    fireEvent.click(screen.getByRole("button", { name: /show inline pdf preview/i }));
    const frame = screen.getByTitle("Factory License PDF preview");
    expect(frame.getAttribute("src")).toBe("https://files.example.com/factory-license.pdf");
  });

  it("blocks unsafe non-http file URLs instead of rendering a link", async () => {
    findDocumentMock.mockResolvedValue({
      success: true,
      data: makePendingDoc({ file_url: "javascript:alert(1)" }),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "Factory License" })).toBeTruthy());
    expect(screen.queryByRole("link", { name: /open pdf/i })).toBeNull();
    expect(screen.getByText(/missing or invalid/i)).toBeTruthy();
  });

  it("shows not-found state when DOCUMENT_NOT_FOUND is returned", async () => {
    findDocumentMock.mockResolvedValue({
      success: false,
      error: { code: "DOCUMENT_NOT_FOUND", message: "Document not found." },
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "Document not found" })).toBeTruthy());
    expect(screen.getByRole("link", { name: /return to verification queue/i }).getAttribute("href")).toBe(
      "/admin/verification"
    );
  });

  it("shows error banner with Retry when loading fails", async () => {
    findDocumentMock
      .mockResolvedValueOnce({
        success: false,
        error: { code: "SERVER_ERROR", message: "Backend unavailable." },
        meta: { requestId: "r1", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: makePendingDoc(),
        meta: { requestId: "r2", timestamp: "now" },
      });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByText("Backend unavailable.")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Factory License" })).toBeTruthy());
  });

  it("requires confirmation before approving and refreshes document state on success", async () => {
    const verifiedDoc = makePendingDoc({ status: "verified", verified_at: "2026-02-02T14:30:00Z" });
    findDocumentMock
      .mockResolvedValueOnce({
        success: true,
        data: makePendingDoc(),
        meta: { requestId: "r1", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: verifiedDoc,
        meta: { requestId: "r3", timestamp: "now" },
      });

    reviewDocumentMock.mockResolvedValue({
      success: true,
      data: makeReviewedDoc({ status: "verified" }),
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: /approve document/i })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /approve document/i }));

    expect(reviewDocumentMock).not.toHaveBeenCalled();
    expect(screen.getByRole("region", { name: /confirm review decision/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /confirm approval/i }));

    await waitFor(() =>
      expect(reviewDocumentMock).toHaveBeenCalledWith("company-99", "doc-42", "approve", "token-admin", undefined)
    );
    await waitFor(() => expect(screen.getByText(/document approved and marked as verified/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: /approve document/i })).toBeNull();
  });

  it("requires a rejection reason before advancing to rejection confirmation", async () => {
    findDocumentMock.mockResolvedValue({
      success: true,
      data: makePendingDoc(),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: /reject document/i })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /reject document/i }));

    expect(screen.getByText(/please provide a rejection reason/i)).toBeTruthy();
    expect(screen.queryByRole("region", { name: /confirm review decision/i })).toBeNull();
    expect(reviewDocumentMock).not.toHaveBeenCalled();
  });

  it("submits rejection reason through confirmation and displays recorded reason", async () => {
    const rejectedPendingRow = makePendingDoc({
      status: "rejected",
      verified_at: "2026-02-02T14:30:00Z",
      review_note: "Stamp and signature are cropped off.",
    });

    findDocumentMock
      .mockResolvedValueOnce({
        success: true,
        data: makePendingDoc(),
        meta: { requestId: "r1", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: rejectedPendingRow,
        meta: { requestId: "r3", timestamp: "now" },
      });

    reviewDocumentMock.mockResolvedValue({
      success: true,
      data: makeReviewedDoc({
        status: "rejected",
        review_note: "Stamp and signature are cropped off.",
      }),
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByLabelText(/reviewer note \/ rejection reason/i)).toBeTruthy());
    fireEvent.change(screen.getByLabelText(/reviewer note \/ rejection reason/i), {
      target: { value: "  Stamp and signature are cropped off.  " },
    });

    fireEvent.click(screen.getByRole("button", { name: /reject document/i }));
    expect(screen.getByRole("region", { name: /confirm review decision/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /confirm rejection/i }));

    await waitFor(() =>
      expect(reviewDocumentMock).toHaveBeenCalledWith(
        "company-99",
        "doc-42",
        "reject",
        "token-admin",
        "Stamp and signature are cropped off."
      )
    );
    await waitFor(() => expect(screen.getByText(/document rejected and feedback recorded/i)).toBeTruthy());
    expect(screen.getByText(/rejection reason: stamp and signature are cropped off/i)).toBeTruthy();
  });

  it("renders read-only decision state when document is already verified", async () => {
    findDocumentMock.mockResolvedValue({
      success: true,
      data: makePendingDoc({ status: "verified", verified_at: "2026-02-02T14:30:00Z" }),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminDocumentReviewPage />);

    await waitFor(() => expect(screen.getByText(/decision recorded: verified/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: /approve document/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /reject document/i })).toBeNull();
  });
});
