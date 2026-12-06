const DEFAULT_DEV_API_BASE =
  process.env.NODE_ENV === "production" ? "" : "http://localhost:8000";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || DEFAULT_DEV_API_BASE;

const ALLOWED_DOCUMENT_PATH_RE =
  /^\/api\/v1\/(?:companies\/[0-9a-fA-F-]{36}\/documents\/[0-9a-fA-F-]{36}\/download|documents\/source-documents\/uploads\/[a-zA-Z0-9._-]+)$/;

export class DocumentDownloadError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "DocumentDownloadError";
    this.status = status;
    this.code = code;
  }
}

/**
 * Resolve and validate an authenticated backend document download path.
 * Explicitly rejects legacy unauthenticated `/uploads/*` URLs, path traversal,
 * and cross-origin or non-API URLs.
 */
export function resolveDocumentDownloadUrl(
  fileUrlOrPath: string,
  apiBaseOverride?: string
): string {
  const trimmed = (fileUrlOrPath || "").trim();
  if (!trimmed || trimmed.includes("..") || trimmed.includes("\\")) {
    throw new DocumentDownloadError(
      "Invalid document download path.",
      400,
      "INVALID_DOCUMENT_URL"
    );
  }
  if (!ALLOWED_DOCUMENT_PATH_RE.test(trimmed)) {
    throw new DocumentDownloadError(
      "Document download requires a protected API endpoint path.",
      400,
      "UNSUPPORTED_DOCUMENT_URL"
    );
  }
  const base = (apiBaseOverride ?? API_BASE).replace(/\/$/, "");
  return `${base}${trimmed}`;
}

export function extractFilenameFromContentDisposition(
  headerValue: string | null,
  fallback = "document"
): string {
  if (!headerValue) return fallback;
  const match = /filename="?([a-zA-Z0-9._-]+)"?/i.exec(headerValue);
  return match?.[1] || fallback;
}

export interface DownloadedDocument {
  blob: Blob;
  filename: string;
  contentType: string;
}

/**
 * Fetch a private verification or admin source document using Bearer JWT auth.
 * Unauthenticated or guest callers are rejected before issuing a network call.
 */
export async function downloadProtectedDocument(
  fileUrlOrPath: string,
  accessToken: string | null | undefined,
  apiBaseOverride?: string
): Promise<DownloadedDocument> {
  if (!accessToken || !accessToken.trim()) {
    throw new DocumentDownloadError(
      "Authentication is required to download private documents.",
      401,
      "AUTH_REQUIRED"
    );
  }

  const url = resolveDocumentDownloadUrl(fileUrlOrPath, apiBaseOverride);
  const response = await fetch(url, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken.trim()}`,
    },
  });

  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    let message = `Unable to download document (HTTP ${response.status}).`;
    try {
      const json = (await response.json()) as {
        error?: { code?: string; message?: string };
        detail?: { code?: string; message?: string } | string;
      };
      if (json?.error?.code) code = json.error.code;
      if (json?.error?.message) message = json.error.message;
      else if (typeof json?.detail === "object" && json.detail?.message) {
        if (json.detail.code) code = json.detail.code;
        message = json.detail.message;
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new DocumentDownloadError(message, response.status, code);
  }

  const blob = await response.blob();
  const contentType =
    response.headers.get("content-type") || "application/octet-stream";
  const filename = extractFilenameFromContentDisposition(
    response.headers.get("content-disposition")
  );
  return { blob, filename, contentType };
}
