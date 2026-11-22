"use client";

import type {
  CompanyRole,
  DocumentStatus,
  DocumentType,
  VerificationDocumentPublic,
} from "@platform/shared-types";
import { DOCUMENT_TYPE_LABELS } from "@platform/shared-types";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import { deleteDocument, listDocuments, replaceDocument, uploadDocument } from "@/lib/company-verification";
import { formatDisplayDate, isSafeHttpUrl } from "@/lib/url-safety";

const DOCUMENT_TYPES = Object.keys(DOCUMENT_TYPE_LABELS) as DocumentType[];
const MAX_DOCUMENT_BYTES = 15 * 1024 * 1024;
const ALLOWED_MIME_TYPES = new Set([
  "application/pdf",
  "image/jpeg",
  "image/png",
  "image/webp",
]);
const ALLOWED_EXTENSIONS = /\.(pdf|jpe?g|png|webp)$/i;

const STATUS_BADGE_VARIANT: Record<DocumentStatus, BadgeVariant> = {
  pending: "warning",
  verified: "success",
  rejected: "danger",
  expired: "danger",
};

const STATUS_LABELS: Record<DocumentStatus, string> = {
  pending: "Pending review",
  verified: "Verified",
  rejected: "Rejected",
  expired: "Expired",
};

function validateClientFile(file: File | undefined): string | null {
  if (!file) return "Select a PDF, JPEG, PNG, or WEBP file first.";
  const hasAllowedMime = file.type ? ALLOWED_MIME_TYPES.has(file.type) : false;
  const hasAllowedExtension = ALLOWED_EXTENSIONS.test(file.name);
  if (!hasAllowedMime && !hasAllowedExtension) {
    return "Unsupported file format. Upload a PDF, JPEG, PNG, or WEBP file.";
  }
  if (file.size === 0) {
    return "Selected file is empty.";
  }
  if (file.size > MAX_DOCUMENT_BYTES) {
    return "File exceeds the 15 MB upload limit.";
  }
  return null;
}

/**
 * Documents — Module 3B (completed in Milestone 1 with RBAC visibility, client
 * validation, review status & rejection notes, expiry display, and honest
 * disabled expiry-date input status).
 */
export default function DocumentsPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/documents`);
  const [documents, setDocuments] = useState<VerificationDocumentPublic[] | null>(null);
  const [myRole, setMyRole] = useState<CompanyRole | null>(null);
  const [documentType, setDocumentType] = useState<DocumentType>("gst_certificate");
  const [uploadExpiryDate, setUploadExpiryDate] = useState("");
  const [replaceExpiryDates, setReplaceExpiryDates] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [replacingId, setReplacingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const replaceInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const fetchInitialData = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);

    const [companySettled, docsSettled] = await Promise.allSettled([
      getCompany(params.id, auth.accessToken),
      listDocuments(params.id, auth.accessToken),
    ]);

    if (companySettled.status === "fulfilled" && companySettled.value.success) {
      setMyRole(companySettled.value.data.my_role);
    }

    if (docsSettled.status === "fulfilled") {
      if (docsSettled.value.success) {
        setDocuments(docsSettled.value.data);
      } else {
        setError(docsSettled.value.error.message);
      }
    } else {
      setError("Unable to load verification documents.");
    }

    setLoading(false);
  }, [auth.accessToken, params.id]);

  const refreshDocumentsOnly = useCallback(async () => {
    if (!auth.accessToken) return;
    const res = await listDocuments(params.id, auth.accessToken);
    if (res.success) {
      setDocuments(res.data);
    } else {
      setError(res.error.message);
    }
  }, [auth.accessToken, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") fetchInitialData();
  }, [auth.status, fetchInitialData]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  const canManage = myRole === "owner" || myRole === "admin";

  async function handleUpload() {
    if (!canManage || !auth.accessToken) return;
    const file = fileInputRef.current?.files?.[0];
    const validationError = validateClientFile(file);
    if (validationError || !file) {
      setStatusMessage(null);
      setError(validationError ?? "Select a file to upload.");
      return;
    }

    setUploading(true);
    setError(null);
    setStatusMessage(null);

    const trimmedExpiry = uploadExpiryDate.trim();
    const result = trimmedExpiry
      ? await uploadDocument(params.id, documentType, file, auth.accessToken, trimmedExpiry)
      : await uploadDocument(params.id, documentType, file, auth.accessToken);
    setUploading(false);

    if (!result.success) {
      setError(result.error.message);
      return;
    }

    if (fileInputRef.current) fileInputRef.current.value = "";
    setUploadExpiryDate("");
    setStatusMessage(`Uploaded ${DOCUMENT_TYPE_LABELS[documentType]} (v${result.data.version}) for review.`);
    await refreshDocumentsOnly();
  }

  async function handleReplace(documentId: string) {
    if (!canManage || !auth.accessToken) return;
    const input = replaceInputRefs.current[documentId];
    const file = input?.files?.[0];
    const validationError = validateClientFile(file);
    if (validationError || !file) {
      setStatusMessage(null);
      setError(validationError ?? "Select a replacement file first.");
      return;
    }

    setReplacingId(documentId);
    setError(null);
    setStatusMessage(null);

    const trimmedReplaceExpiry = (replaceExpiryDates[documentId] ?? "").trim();
    const result = trimmedReplaceExpiry
      ? await replaceDocument(params.id, documentId, file, auth.accessToken, trimmedReplaceExpiry)
      : await replaceDocument(params.id, documentId, file, auth.accessToken);
    setReplacingId(null);

    if (!result.success) {
      setError(result.error.message);
      return;
    }

    if (input) input.value = "";
    if (trimmedReplaceExpiry) {
      setReplaceExpiryDates((prev) => {
        const next = { ...prev };
        delete next[documentId];
        return next;
      });
    }
    setStatusMessage(
      `Uploaded replacement ${DOCUMENT_TYPE_LABELS[result.data.document_type]} (v${result.data.version}) for review.`
    );
    await refreshDocumentsOnly();
  }

  async function handleDelete(documentId: string) {
    if (!canManage || !auth.accessToken) return;
    setDeletingId(documentId);
    setError(null);
    setStatusMessage(null);

    const result = await deleteDocument(params.id, documentId, auth.accessToken);
    setDeletingId(null);

    if (!result.success) {
      setError(result.error.message);
      return;
    }

    setConfirmDeleteId(null);
    setStatusMessage("Document deleted.");
    await refreshDocumentsOnly();
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <p>
        <Link href={`/companies/${params.id}/verification`} className="text-sm text-accent hover:text-accent-hover">
          &larr; Back to verification
        </Link>
      </p>
      <h1 className="mt-2 font-display text-xl font-semibold text-ink">Documents</h1>
      <p className="mt-1 text-sm text-ink-muted">
        Upload registration and quality certificates. Platform administrators review each version before verification.
      </p>

      {!canManage && myRole !== null && (
        <div className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-ink-muted">
          You have view-only access to verification documents (company Owner or Admin role required to upload, replace, or delete).
        </div>
      )}

      {canManage && (
        <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Upload a document</h2>
          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Select
              label="Document type"
              id="document_type"
              value={documentType}
              onChange={(e) => setDocumentType(e.target.value as DocumentType)}
            >
              {DOCUMENT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {DOCUMENT_TYPE_LABELS[t]}
                </option>
              ))}
            </Select>

            <Input
              id="upload_expiry_date"
              label="Expiry date (optional)"
              type="date"
              value={uploadExpiryDate}
              onChange={(e) => setUploadExpiryDate(e.target.value)}
            />
          </div>

          <p className="mt-2 text-xs text-ink-muted">
            Optional expiration date (YYYY-MM-DD) for certificates with validity periods (e.g. ISO, GST, factory
            licenses).
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <label htmlFor="upload_document_file" className="sr-only">
              Document file
            </label>
            <input
              id="upload_document_file"
              ref={fileInputRef}
              type="file"
              accept="application/pdf,image/jpeg,image/png,image/webp"
              className="text-sm text-ink-muted"
            />
            <Button type="button" disabled={uploading} onClick={handleUpload}>
              {uploading ? "Uploading…" : "Upload"}
            </Button>
          </div>
          <p className="mt-2 text-xs text-ink-muted">PDF, JPEG, PNG, or WEBP, up to 15 MB.</p>
        </section>
      )}

      {error && (
        <div role="alert" className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3">
          <p className="text-sm text-danger">{error}</p>
          {documents === null && (
            <Button type="button" variant="secondary" size="sm" onClick={fetchInitialData}>
              Retry
            </Button>
          )}
        </div>
      )}

      {statusMessage && (
        <p role="status" className="mt-4 rounded-lg border border-success/30 bg-success-subtle px-4 py-3 text-sm text-success">
          {statusMessage}
        </p>
      )}

      {documents !== null && documents.length === 0 && (
        <div className="mt-4 rounded-lg border border-border bg-canvas p-8 text-center">
          <p className="text-sm text-ink-muted">No documents uploaded yet.</p>
        </div>
      )}

      {documents !== null && documents.length > 0 && (
        <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2">
          {documents.map((doc) => {
            const uploadedLabel = formatDisplayDate(doc.uploaded_at);
            const verifiedLabel = formatDisplayDate(doc.verified_at);
            const expiryLabel = formatDisplayDate(doc.expiry_date);
            const safeUrl = isSafeHttpUrl(doc.file_url) ? doc.file_url : null;
            const isConfirmingDelete = confirmDeleteId === doc.id;

            return (
              <article key={doc.id} className="flex flex-col justify-between rounded-lg border border-border bg-canvas p-5">
                <div>
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <h3 className="text-sm font-semibold text-ink">{DOCUMENT_TYPE_LABELS[doc.document_type]}</h3>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant={STATUS_BADGE_VARIANT[doc.status]}>{STATUS_LABELS[doc.status]}</Badge>
                      <Badge variant="neutral">v{doc.version}</Badge>
                      {doc.is_expired && doc.status !== "expired" && <Badge variant="danger">Expired</Badge>}
                    </div>
                  </div>

                  <dl className="mt-3 space-y-1 text-xs text-ink-muted">
                    <div className="flex justify-between gap-2">
                      <dt>Format</dt>
                      <dd className="font-medium text-ink">{doc.file_type.toUpperCase()}</dd>
                    </div>
                    {uploadedLabel && (
                      <div className="flex justify-between gap-2">
                        <dt>Uploaded</dt>
                        <dd>{uploadedLabel}</dd>
                      </div>
                    )}
                    {verifiedLabel && (
                      <div className="flex justify-between gap-2">
                        <dt>Reviewed</dt>
                        <dd>{verifiedLabel}</dd>
                      </div>
                    )}
                    <div className="flex justify-between gap-2">
                      <dt>Expiry date</dt>
                      <dd className={doc.is_expired ? "font-medium text-danger" : ""}>
                        {expiryLabel ? `${expiryLabel}${doc.is_expired ? " (Expired)" : ""}` : "Not set"}
                      </dd>
                    </div>
                  </dl>

                  {doc.review_note && (
                    <div
                      className={`mt-3 rounded-md border px-3 py-2 text-xs ${
                        doc.status === "rejected"
                          ? "border-danger/30 bg-danger-subtle text-danger"
                          : "border-border bg-surface text-ink"
                      }`}
                    >
                      <p className="font-semibold">
                        {doc.status === "rejected" ? "Rejection reason" : "Reviewer note"}
                      </p>
                      <p className="mt-0.5">{doc.review_note}</p>
                      {doc.status === "rejected" && canManage && (
                        <p className="mt-1 opacity-90">
                          Upload a replacement version below to submit a new copy for review.
                        </p>
                      )}
                    </div>
                  )}

                  <p className="mt-3">
                    {safeUrl ? (
                      <a
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-sm font-medium text-accent hover:text-accent-hover"
                      >
                        View file
                      </a>
                    ) : (
                      <span className="text-xs text-ink-muted">File URL unavailable</span>
                    )}
                  </p>
                </div>

                {canManage && (
                  <div className="mt-4 space-y-2 border-t border-border pt-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <label htmlFor={`replace-expiry-${doc.id}`} className="text-xs text-ink-muted">
                        New expiry (optional)
                      </label>
                      <input
                        id={`replace-expiry-${doc.id}`}
                        aria-label={`Replacement expiry date for ${DOCUMENT_TYPE_LABELS[doc.document_type]}`}
                        type="date"
                        value={replaceExpiryDates[doc.id] ?? ""}
                        onChange={(e) =>
                          setReplaceExpiryDates((prev) => ({
                            ...prev,
                            [doc.id]: e.target.value,
                          }))
                        }
                        className="h-8 rounded-md border border-border-strong bg-canvas px-2 text-xs text-ink"
                      />
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <label htmlFor={`replace-file-${doc.id}`} className="sr-only">
                        Replacement file for {DOCUMENT_TYPE_LABELS[doc.document_type]}
                      </label>
                      <input
                        id={`replace-file-${doc.id}`}
                        ref={(el) => {
                          replaceInputRefs.current[doc.id] = el;
                        }}
                        type="file"
                        accept="application/pdf,image/jpeg,image/png,image/webp"
                        className="max-w-[160px] text-xs text-ink-muted"
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        disabled={replacingId === doc.id || deletingId === doc.id}
                        onClick={() => handleReplace(doc.id)}
                      >
                        {replacingId === doc.id ? "Replacing…" : "Replace"}
                      </Button>

                      {!isConfirmingDelete ? (
                        <Button
                          type="button"
                          variant="danger"
                          size="sm"
                          disabled={replacingId === doc.id || deletingId === doc.id}
                          onClick={() => setConfirmDeleteId(doc.id)}
                        >
                          Delete
                        </Button>
                      ) : (
                        <div className="flex items-center gap-1.5">
                          <Button
                            type="button"
                            variant="danger"
                            size="sm"
                            disabled={deletingId === doc.id}
                            onClick={() => handleDelete(doc.id)}
                          >
                            {deletingId === doc.id ? "Deleting…" : "Confirm delete"}
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            disabled={deletingId === doc.id}
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            Cancel
                          </Button>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </main>
  );
}
