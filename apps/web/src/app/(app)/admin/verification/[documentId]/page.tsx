"use client";

import type { DocumentStatus, PendingVerificationDocumentPublic } from "@platform/shared-types";
import { DOCUMENT_TYPE_LABELS } from "@platform/shared-types";
import { AlertTriangle, CheckCircle2, ExternalLink, FileText, ShieldCheck, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequirePlatformAdmin } from "@/hooks/useRequirePlatformAdmin";
import { findDocumentForAdminReview, reviewDocument } from "@/lib/admin-verification";
import { formatDisplayDate, formatDisplayDateTime, isSafeHttpUrl } from "@/lib/url-safety";

const STATUS_BADGE_VARIANT: Record<DocumentStatus, BadgeVariant> = {
  pending: "warning",
  verified: "success",
  rejected: "danger",
  expired: "danger",
};

const STATUS_LABELS: Record<DocumentStatus, string> = {
  pending: "Pending Review",
  verified: "Verified",
  rejected: "Rejected",
  expired: "Expired",
};

function AdminDocumentReviewContent() {
  const params = useParams<{ documentId: string }>();
  const searchParams = useSearchParams();
  const companyIdParam = searchParams?.get("companyId");
  const redirectPath = companyIdParam
    ? `/admin/verification/${params.documentId}?companyId=${encodeURIComponent(companyIdParam)}`
    : `/admin/verification/${params.documentId}`;

  const auth = useRequirePlatformAdmin(redirectPath);

  const [doc, setDoc] = useState<PendingVerificationDocumentPublic | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);

  const [showPdfPreview, setShowPdfPreview] = useState(false);
  const [imagePreviewFailed, setImagePreviewFailed] = useState(false);

  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | null>(null);
  const [pendingDecision, setPendingDecision] = useState<"approve" | "reject" | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [decisionSuccess, setDecisionSuccess] = useState<string | null>(null);

  const loadDocument = useCallback(
    async (options?: { background?: boolean }) => {
      if (!auth.accessToken || !params.documentId) return;
      if (!options?.background) {
        setLoading(true);
        setLoadError(null);
        setNotFound(false);
      }

      const res = await findDocumentForAdminReview(params.documentId, auth.accessToken, companyIdParam);

      if (!options?.background) {
        setLoading(false);
      }

      if (res.success) {
        setDoc(res.data);
        setImagePreviewFailed(false);
        return;
      }

      if (!options?.background) {
        if (res.error.code === "DOCUMENT_NOT_FOUND") {
          setNotFound(true);
        } else {
          setLoadError(res.error.message);
        }
      }
    },
    [auth.accessToken, companyIdParam, params.documentId]
  );

  useEffect(() => {
    if (auth.status === "authenticated" && auth.user?.role === "admin") {
      loadDocument();
    }
  }, [auth.status, auth.user, loadDocument]);

  if (auth.status === "loading") return <PageLoading />;
  if (auth.status !== "authenticated" || auth.user?.role !== "admin") return null;

  if (loading) return <PageLoading />;

  if (notFound) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p>
          <Link href="/admin/verification" className="text-sm text-accent hover:text-accent-hover">
            &larr; Back to verification queue
          </Link>
        </p>
        <div className="mt-6 rounded-lg border border-border bg-canvas p-8 text-center">
          <h1 className="font-display text-lg font-semibold text-ink">Document not found</h1>
          <p className="mt-2 text-sm text-ink-muted">
            The requested verification document could not be found or no longer exists in the verification queue.
          </p>
          <Button asChild variant="secondary" className="mt-4">
            <Link href="/admin/verification">Return to verification queue</Link>
          </Button>
        </div>
      </main>
    );
  }

  if (loadError || !doc) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p>
          <Link href="/admin/verification" className="text-sm text-accent hover:text-accent-hover">
            &larr; Back to verification queue
          </Link>
        </p>
        <div role="alert" className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-canvas p-5">
          <p className="text-sm text-danger">{loadError ?? "Unable to load document details."}</p>
          <Button type="button" variant="secondary" size="sm" onClick={() => loadDocument()}>
            Retry
          </Button>
        </div>
      </main>
    );
  }

  const safeFileUrl = isSafeHttpUrl(doc.file_url) ? doc.file_url : null;
  const uploadedLabel = formatDisplayDateTime(doc.uploaded_at);
  const verifiedLabel = formatDisplayDateTime(doc.verified_at);
  const expiryLabel = formatDisplayDate(doc.expiry_date);
  const canReview = doc.status === "pending";

  function requestDecision(decision: "approve" | "reject") {
    setSubmitError(null);
    setDecisionSuccess(null);
    if (decision === "reject" && note.trim().length === 0) {
      setNoteError("Please provide a rejection reason before rejecting this document.");
      return;
    }
    setNoteError(null);
    setPendingDecision(decision);
  }

  async function confirmDecision() {
    if (!auth.accessToken || !doc || !pendingDecision) return;
    const trimmedNote = note.trim();
    if (pendingDecision === "reject" && trimmedNote.length === 0) {
      setNoteError("Please provide a rejection reason before rejecting this document.");
      setPendingDecision(null);
      return;
    }

    setSubmitting(true);
    setSubmitError(null);

    const res = await reviewDocument(
      doc.company_id,
      doc.id,
      pendingDecision,
      auth.accessToken,
      pendingDecision === "reject" ? trimmedNote : undefined
    );

    setSubmitting(false);

    if (!res.success) {
      setSubmitError(res.error.message);
      if (res.error.code === "DOCUMENT_NOT_PENDING") {
        setPendingDecision(null);
        await loadDocument({ background: true });
      }
      return;
    }

    const updatedDoc: PendingVerificationDocumentPublic = {
      ...doc,
      ...res.data,
    };
    setDoc(updatedDoc);
    setPendingDecision(null);
    setDecisionSuccess(
      pendingDecision === "approve"
        ? "Document approved and marked as verified."
        : "Document rejected and feedback recorded."
    );
    await loadDocument({ background: true });
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href="/admin/verification" className="text-sm text-accent hover:text-accent-hover">
          &larr; Back to verification queue
        </Link>
        <Badge variant="neutral">Platform Admin Review</Badge>
      </div>

      <header className="mt-4 flex flex-wrap items-start justify-between gap-4 border-b border-border pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="font-display text-xl font-semibold text-ink">
              {DOCUMENT_TYPE_LABELS[doc.document_type]}
            </h1>
            <Badge variant={STATUS_BADGE_VARIANT[doc.status]}>{STATUS_LABELS[doc.status]}</Badge>
            <Badge variant="neutral">v{doc.version}</Badge>
            {doc.is_expired && <Badge variant="danger">Expired</Badge>}
          </div>
          <p className="mt-1 text-sm text-ink-muted">
            Submitted by <strong className="font-medium text-ink">{doc.company_name}</strong>
          </p>
        </div>
      </header>

      {decisionSuccess && (
        <div
          role="status"
          className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-success/40 bg-success-subtle px-4 py-3 text-sm text-success"
        >
          <span className="inline-flex items-center gap-2 font-medium">
            <CheckCircle2 size={16} aria-hidden />
            {decisionSuccess}
          </span>
          <Link href="/admin/verification" className="font-medium underline hover:no-underline">
            Return to queue
          </Link>
        </div>
      )}

      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-3">
        <section className="rounded-lg border border-border bg-canvas p-5 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
              <FileText size={16} aria-hidden />
              Document File &amp; Preview
            </h2>
            {safeFileUrl && (
              <a
                href={safeFileUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:text-accent-hover"
              >
                {doc.file_type === "pdf" ? "Open PDF in new tab" : "Open file in new tab"}
                <ExternalLink size={14} aria-hidden />
              </a>
            )}
          </div>

          <p className="mt-2 rounded-md border border-border bg-surface px-3 py-2 text-xs text-ink-muted">
            Compliance documents contain sensitive company registration evidence. Previewed from the configured
            backend storage URL; dedicated authenticated file streaming is pending backend support.
          </p>

          {!safeFileUrl && (
            <div role="alert" className="mt-4 rounded-md border border-danger/40 bg-danger-subtle p-4 text-sm text-danger">
              Document file URL is missing or invalid and cannot be safely opened.
            </div>
          )}

          {safeFileUrl && doc.file_type === "image" && (
            <div className="mt-4">
              {!imagePreviewFailed ? (
                /* eslint-disable-next-line @next/next/no-img-element -- external/uploaded document URL */
                <img
                  src={safeFileUrl}
                  alt={`${doc.company_name} ${DOCUMENT_TYPE_LABELS[doc.document_type]}`}
                  className="max-h-[480px] w-full rounded-md border border-border bg-surface object-contain"
                  onError={() => setImagePreviewFailed(true)}
                />
              ) : (
                <div className="rounded-md border border-border bg-surface p-6 text-center text-sm text-ink-muted">
                  Unable to render inline image preview. Use &ldquo;Open file in new tab&rdquo; to inspect the file.
                </div>
              )}
            </div>
          )}

          {safeFileUrl && doc.file_type === "pdf" && (
            <div className="mt-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface p-4">
                <p className="text-sm text-ink-muted">
                  PDF compliance evidence ({DOCUMENT_TYPE_LABELS[doc.document_type]}).
                </p>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setShowPdfPreview((prev) => !prev)}
                >
                  {showPdfPreview ? "Hide inline PDF preview" : "Show inline PDF preview"}
                </Button>
              </div>
              {showPdfPreview && (
                <iframe
                  src={safeFileUrl}
                  title={`${DOCUMENT_TYPE_LABELS[doc.document_type]} PDF preview`}
                  className="h-[480px] w-full rounded-md border border-border bg-surface"
                />
              )}
            </div>
          )}
        </section>

        <aside className="space-y-6">
          <section className="rounded-lg border border-border bg-canvas p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
              <ShieldCheck size={16} aria-hidden />
              Document &amp; Company Metadata
            </h2>
            <dl className="mt-4 space-y-3 text-sm">
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Company</dt>
                <dd className="mt-0.5 font-medium text-ink">{doc.company_name}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Company ID</dt>
                <dd className="mt-0.5 break-all font-mono text-xs text-ink-muted">{doc.company_id}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Document ID</dt>
                <dd className="mt-0.5 break-all font-mono text-xs text-ink-muted">{doc.id}</dd>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Type</dt>
                  <dd className="mt-0.5 text-ink">{DOCUMENT_TYPE_LABELS[doc.document_type]}</dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Format &amp; Version</dt>
                  <dd className="mt-0.5 text-ink">
                    {doc.file_type.toUpperCase()} · v{doc.version}
                  </dd>
                </div>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Uploaded</dt>
                <dd className="mt-0.5 text-ink">{uploadedLabel ?? "Unknown"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Expiry date</dt>
                <dd className={`mt-0.5 ${doc.is_expired ? "font-medium text-danger" : "text-ink"}`}>
                  {expiryLabel ? `${expiryLabel}${doc.is_expired ? " (Expired)" : ""}` : "Not set"}
                </dd>
              </div>
              {verifiedLabel && (
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Reviewed</dt>
                  <dd className="mt-0.5 text-ink">{verifiedLabel}</dd>
                </div>
              )}
              {doc.review_note && (
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-ink-muted">Recorded review note</dt>
                  <dd className="mt-1 rounded-md border border-border bg-surface p-2.5 text-xs text-ink">
                    {doc.review_note}
                  </dd>
                </div>
              )}
            </dl>
          </section>

          <section className="rounded-lg border border-border bg-canvas p-5">
            <h2 className="text-sm font-semibold text-ink">Review Decision</h2>

            {!canReview ? (
              <div className="mt-3 rounded-md border border-border bg-surface p-4 text-sm text-ink-muted">
                <p className="font-medium text-ink">
                  Decision recorded: {STATUS_LABELS[doc.status]}
                </p>
                <p className="mt-1 text-xs text-ink-muted">
                  This document has already been processed and can no longer be approved or rejected.
                </p>
                {doc.status === "rejected" && doc.review_note && (
                  <p className="mt-2 rounded border border-danger/30 bg-danger-subtle px-3 py-2 text-xs text-danger">
                    Rejection reason: {doc.review_note}
                  </p>
                )}
              </div>
            ) : (
              <div className="mt-3 space-y-4">
                <Textarea
                  id="review_note"
                  label="Reviewer note / rejection reason"
                  rows={3}
                  maxLength={2000}
                  placeholder="Add an explanation if rejecting this document (visible to company admins)..."
                  value={note}
                  error={noteError ?? undefined}
                  onChange={(e) => {
                    setNote(e.target.value);
                    if (noteError) setNoteError(null);
                  }}
                />
                <p className="text-xs text-ink-muted">
                  Required when rejecting a document. Rejection notes are saved for the company; on approval,
                  the backend clears review notes.
                </p>

                {submitError && (
                  <p role="alert" className="text-sm text-danger">
                    {submitError}
                  </p>
                )}

                {!pendingDecision ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="primary"
                      disabled={submitting}
                      onClick={() => requestDecision("approve")}
                    >
                      <CheckCircle2 size={15} aria-hidden />
                      Approve document
                    </Button>
                    <Button
                      type="button"
                      variant="danger"
                      disabled={submitting}
                      onClick={() => requestDecision("reject")}
                    >
                      <XCircle size={15} aria-hidden />
                      Reject document
                    </Button>
                  </div>
                ) : (
                  <div
                    role="region"
                    aria-label="Confirm review decision"
                    className="rounded-md border border-border-strong bg-surface p-4"
                  >
                    <p className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                      <AlertTriangle size={15} className="text-warning" aria-hidden />
                      {pendingDecision === "approve" ? "Confirm approval" : "Confirm rejection"}
                    </p>
                    <p className="mt-1 text-xs text-ink-muted">
                      You are about to {pendingDecision}{" "}
                      <strong className="text-ink">{DOCUMENT_TYPE_LABELS[doc.document_type]}</strong> (v{doc.version})
                      for <strong className="text-ink">{doc.company_name}</strong>.
                    </p>
                    {pendingDecision === "reject" && (
                      <p className="mt-2 rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink">
                        Reason: {note.trim()}
                      </p>
                    )}
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant={pendingDecision === "approve" ? "primary" : "danger"}
                        size="sm"
                        disabled={submitting}
                        onClick={confirmDecision}
                      >
                        {submitting
                          ? "Submitting…"
                          : pendingDecision === "approve"
                            ? "Confirm approval"
                            : "Confirm rejection"}
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        disabled={submitting}
                        onClick={() => setPendingDecision(null)}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>
        </aside>
      </div>
    </main>
  );
}

export default function AdminDocumentReviewPage() {
  return (
    <Suspense fallback={<PageLoading />}>
      <AdminDocumentReviewContent />
    </Suspense>
  );
}
