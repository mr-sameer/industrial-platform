import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DocumentDownloadError,
  downloadProtectedDocument,
  extractFilenameFromContentDisposition,
  resolveDocumentDownloadUrl,
} from "./documents";

describe("Razemind authenticated document download helper (V2.3-A1)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("accepts protected company verification and admin source document API paths only", () => {
    const compPath =
      "/api/v1/companies/11111111-2222-3333-4444-555555555555/documents/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/download";
    expect(resolveDocumentDownloadUrl(compPath, "https://api.razemind.example")).toBe(
      `https://api.razemind.example${compPath}`
    );

    const adminPath =
      "/api/v1/documents/source-documents/uploads/a1b2c3d4e5f6-pump-spec.pdf";
    expect(resolveDocumentDownloadUrl(adminPath, "https://api.razemind.example")).toBe(
      `https://api.razemind.example${adminPath}`
    );
  });

  it("rejects legacy unauthenticated /uploads URLs, traversal, and arbitrary origins", () => {
    for (const unsafeUrl of [
      "/uploads/companies/11111111-2222-3333-4444-555555555555/documents/secret.pdf",
      "http://localhost:8000/uploads/source-documents/uploads/secret.pdf",
      "/api/v1/documents/source-documents/uploads/../../.env",
      "https://evil.example/api/v1/documents/source-documents/uploads/file.pdf",
      "javascript:alert(1)",
      "",
    ]) {
      expect(() =>
        resolveDocumentDownloadUrl(unsafeUrl, "https://api.razemind.example")
      ).toThrow(DocumentDownloadError);
    }
  });

  it("blocks unauthenticated or guest download attempts before issuing a network call", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const validPath =
      "/api/v1/companies/11111111-2222-3333-4444-555555555555/documents/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/download";

    await expect(
      downloadProtectedDocument(validPath, null, "https://api.razemind.example")
    ).rejects.toMatchObject({ status: 401, code: "AUTH_REQUIRED" });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("downloads protected documents with Bearer authorization and parses safe filename", async () => {
    const pdfBlob = new Blob(["%PDF-1.4\n%%EOF"], { type: "application/pdf" });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({
        "content-type": "application/pdf",
        "content-disposition": 'attachment; filename="123456-iso-cert.pdf"',
      }),
      blob: async () => pdfBlob,
    } as Response);

    const validPath =
      "/api/v1/companies/11111111-2222-3333-4444-555555555555/documents/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/download";
    const result = await downloadProtectedDocument(
      validPath,
      "jwt-access-token",
      "https://api.razemind.example"
    );

    expect(fetchSpy).toHaveBeenCalledWith(
      `https://api.razemind.example${validPath}`,
      expect.objectContaining({
        method: "GET",
        headers: { Authorization: "Bearer jwt-access-token" },
      })
    );
    expect(result.filename).toBe("123456-iso-cert.pdf");
    expect(result.contentType).toBe("application/pdf");
    expect(result.blob).toBe(pdfBlob);
  });

  it("surfaces 403/404 authorization and missing-resource API errors cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: false,
      status: 404,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({
        success: false,
        error: { code: "DOCUMENT_NOT_FOUND", message: "No such document on this company." },
      }),
    } as Response);

    const validPath =
      "/api/v1/companies/11111111-2222-3333-4444-555555555555/documents/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/download";

    await expect(
      downloadProtectedDocument(validPath, "jwt-access-token", "https://api.razemind.example")
    ).rejects.toMatchObject({
      status: 404,
      code: "DOCUMENT_NOT_FOUND",
      message: "No such document on this company.",
    });

    expect(extractFilenameFromContentDisposition(null, "fallback.pdf")).toBe(
      "fallback.pdf"
    );
  });
});
