import type { CompanyDetail, VerificationDocumentPublic } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import DocumentsPage from "@/app/(app)/companies/[id]/documents/page";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1" }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-admin" as string | null,
  user: { id: "u1", role: "viewer" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const getCompanyMock = vi.hoisted(() => vi.fn());
const listDocumentsMock = vi.hoisted(() => vi.fn());
const uploadDocumentMock = vi.hoisted(() => vi.fn());
const replaceDocumentMock = vi.hoisted(() => vi.fn());
const deleteDocumentMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/company-verification", () => ({
  listDocuments: listDocumentsMock,
  uploadDocument: uploadDocumentMock,
  replaceDocument: replaceDocumentMock,
  deleteDocument: deleteDocumentMock,
}));

function makeCompany(myRole: CompanyDetail["my_role"] = "owner"): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: null,
    industry: "Valves",
    website: null,
    email: null,
    phone: null,
    year_established: null,
    company_size: null,
    gst_number: null,
    country: "India",
    state: "Tamil Nadu",
    city: "Coimbatore",
    status: "active",
    verification_status: "unverified",
    member_count: 1,
    my_role: myRole,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeDoc(overrides: Partial<VerificationDocumentPublic> = {}): VerificationDocumentPublic {
  return {
    id: "doc-1",
    document_type: "iso",
    file_type: "pdf",
    file_url: "https://files.example.com/iso-cert.pdf",
    status: "pending",
    uploaded_at: "2026-02-01T00:00:00Z",
    verified_at: null,
    review_note: null,
    expiry_date: "2027-12-31",
    version: 1,
    is_expired: false,
    ...overrides,
  };
}

describe("Company DocumentsPage", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    listDocumentsMock.mockReset();
    uploadDocumentMock.mockReset();
    replaceDocumentMock.mockReset();
    deleteDocumentMock.mockReset();
  });

  it("displays enabled expiry-date input, review status, expiry date, and rejection reason", async () => {
    const expiredDate = new Date("2025-01-15").toLocaleDateString();
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("owner"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listDocumentsMock.mockResolvedValue({
      success: true,
      data: [
        makeDoc({
          id: "doc-rej",
          document_type: "gst_certificate",
          status: "rejected",
          verified_at: "2026-02-03T00:00:00Z",
          review_note: "GSTIN registration address does not match certificate.",
          expiry_date: "2025-01-15",
          version: 2,
          is_expired: true,
        }),
      ],
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<DocumentsPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "GST Certificate" })).toBeTruthy());

    const expiryInput = screen.getByLabelText(/expiry date \(optional\)/i) as HTMLInputElement;
    expect(expiryInput.disabled).toBe(false);

    expect(screen.getByText("Rejected")).toBeTruthy();
    expect(screen.getByText("Expired")).toBeTruthy();
    expect(screen.getByText("v2")).toBeTruthy();
    expect(screen.getByText(`${expiredDate} (Expired)`)).toBeTruthy();
    expect(screen.getByText("GSTIN registration address does not match certificate.")).toBeTruthy();
    expect(screen.getByText(/upload a replacement version below/i)).toBeTruthy();
  });

  it("validates unsupported client files before upload and uploads valid PDFs cleanly", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("admin"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listDocumentsMock
      .mockResolvedValueOnce({
        success: true,
        data: [],
        meta: { requestId: "r2", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: [makeDoc({ document_type: "gst_certificate", version: 1, expiry_date: "2028-06-30" })],
        meta: { requestId: "r4", timestamp: "now" },
      });

    uploadDocumentMock.mockResolvedValue({
      success: true,
      data: makeDoc({ document_type: "gst_certificate", version: 1, expiry_date: "2028-06-30" }),
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<DocumentsPage />);

    await waitFor(() => expect(screen.getByText("No documents uploaded yet.")).toBeTruthy());

    const fileInput = screen.getByLabelText("Document file") as HTMLInputElement;
    const badFile = new File(["hello"], "notes.txt", { type: "text/plain" });
    fireEvent.change(fileInput, { target: { files: [badFile] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));

    expect(screen.getByText(/unsupported file format/i)).toBeTruthy();
    expect(uploadDocumentMock).not.toHaveBeenCalled();

    const pdfFile = new File(["%PDF-1.4"], "gst.pdf", { type: "application/pdf" });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    fireEvent.change(screen.getByLabelText(/expiry date \(optional\)/i), { target: { value: "2028-06-30" } });
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));

    await waitFor(() =>
      expect(uploadDocumentMock).toHaveBeenCalledWith("company-1", "gst_certificate", pdfFile, "token-admin", "2028-06-30")
    );
    await waitFor(() =>
      expect(screen.getByText(/uploaded gst certificate \(v1\) for review/i)).toBeTruthy()
    );
  });

  it("supports two-step soft delete and versioned replacement with optional expiry date", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("owner"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listDocumentsMock
      .mockResolvedValueOnce({
        success: true,
        data: [makeDoc({ id: "doc-1", document_type: "iso" })],
        meta: { requestId: "r2", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: [makeDoc({ id: "doc-1-v2", document_type: "iso", version: 2, expiry_date: "2029-12-31" })],
        meta: { requestId: "r4", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: [],
        meta: { requestId: "r6", timestamp: "now" },
      });
    replaceDocumentMock.mockResolvedValue({
      success: true,
      data: makeDoc({ id: "doc-1-v2", document_type: "iso", version: 2, expiry_date: "2029-12-31" }),
      meta: { requestId: "r3", timestamp: "now" },
    });
    deleteDocumentMock.mockResolvedValue({
      success: true,
      data: null,
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<DocumentsPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: "Replace" })).toBeTruthy());

    const replaceInput = screen.getByLabelText(/replacement file for iso certificate/i) as HTMLInputElement;
    const replaceExpiryInput = screen.getByLabelText(/replacement expiry date for iso certificate/i) as HTMLInputElement;
    const replacementPdf = new File(["%PDF-1.5"], "iso-v2.pdf", { type: "application/pdf" });
    fireEvent.change(replaceExpiryInput, { target: { value: "2029-12-31" } });
    fireEvent.change(replaceInput, { target: { files: [replacementPdf] } });
    fireEvent.click(screen.getByRole("button", { name: "Replace" }));

    await waitFor(() =>
      expect(replaceDocumentMock).toHaveBeenCalledWith("company-1", "doc-1", replacementPdf, "token-admin", "2029-12-31")
    );
    await waitFor(() => expect(screen.getByText(/uploaded replacement iso certificate \(v2\)/i)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(deleteDocumentMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(deleteDocumentMock).toHaveBeenCalledWith("company-1", "doc-1-v2", "token-admin"));
    await waitFor(() => expect(screen.getByText("Document deleted.")).toBeTruthy());
  });

  it("hides mutation controls from non-admin company members (editor/viewer)", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("editor"),
      meta: { requestId: "r5", timestamp: "now" },
    });
    listDocumentsMock.mockResolvedValue({
      success: true,
      data: [makeDoc()],
      meta: { requestId: "r6", timestamp: "now" },
    });

    render(<DocumentsPage />);

    await waitFor(() => expect(screen.getByText(/company owner or admin role required/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Upload" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Replace" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });
});
