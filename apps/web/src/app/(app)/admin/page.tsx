"use client";

import { ArrowRight, Package, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequirePlatformAdmin } from "@/hooks/useRequirePlatformAdmin";
import { listPendingDocuments } from "@/lib/admin-verification";

/**
 * Platform Admin Landing Hub — resolves `/admin` breadcrumbs cleanly and
 * directs platform admins to the operational Verification Queue.
 */
export default function AdminHomePage() {
  const auth = useRequirePlatformAdmin("/admin");
  const [pendingTotal, setPendingTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchSummary = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);
    const res = await listPendingDocuments(auth.accessToken, {
      page: 1,
      pageSize: 1,
      status: "pending",
    });
    setLoading(false);
    if (res.success) {
      setPendingTotal(res.data.total);
    } else {
      setError(res.error.message);
    }
  }, [auth.accessToken]);

  useEffect(() => {
    if (auth.status === "authenticated" && auth.user?.role === "admin") {
      fetchSummary();
    }
  }, [auth.status, auth.user, fetchSummary]);

  if (auth.status === "loading") return <PageLoading />;
  if (auth.status !== "authenticated" || auth.user?.role !== "admin") return null;

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">Admin Operations</h1>
          <p className="mt-1 text-sm text-ink-muted">
            Platform administration tools for compliance verification and evidence review.
          </p>
        </div>
        <Badge variant="accent">Platform Admin</Badge>
      </div>

      {error && (
        <div role="alert" className="mt-6 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-canvas p-4">
          <p className="text-sm text-danger">{error}</p>
          <Button type="button" variant="secondary" size="sm" onClick={fetchSummary}>
            Retry
          </Button>
        </div>
      )}

      <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Link
          href="/admin/verification"
          className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-5 transition-colors hover:border-border-strong hover:bg-surface"
        >
          <div>
            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex h-9 w-9 items-center justify-center rounded-md bg-accent-subtle text-accent">
                <ShieldCheck size={18} aria-hidden />
              </span>
              {loading ? (
                <Badge variant="neutral">Loading…</Badge>
              ) : pendingTotal !== null ? (
                <Badge variant={pendingTotal > 0 ? "warning" : "success"}>
                  {pendingTotal} pending
                </Badge>
              ) : null}
            </div>
            <h2 className="mt-4 text-base font-semibold text-ink">Document Verification Queue</h2>
            <p className="mt-1 text-sm text-ink-muted">
              Inspect submitted compliance certificates, verify evidence files, and record approval or rejection decisions.
            </p>
          </div>
          <span className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-accent group-hover:text-accent-hover">
            Open verification queue
            <ArrowRight size={15} aria-hidden />
          </span>
        </Link>

        <Link
          href="/products"
          className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-5 transition-colors hover:border-border-strong hover:bg-surface"
        >
          <div>
            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex h-9 w-9 items-center justify-center rounded-md bg-accent-subtle text-accent">
                <Package size={18} aria-hidden />
              </span>
              <Badge variant="neutral">Catalog</Badge>
            </div>
            <h2 className="mt-4 text-base font-semibold text-ink">Canonical Product Catalog</h2>
            <p className="mt-1 text-sm text-ink-muted">
              Manage canonical industrial products, category hierarchies, technical specifications, and company
              offerings.
            </p>
          </div>
          <span className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-accent group-hover:text-accent-hover">
            Open product catalog
            <ArrowRight size={15} aria-hidden />
          </span>
        </Link>
      </div>
    </main>
  );
}
