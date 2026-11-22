"use client";

import type { CompanySearchResult } from "@platform/shared-types";
import { ArrowRight, Building2, RotateCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { ProvenanceBadge } from "@/components/public/ProvenanceBadge";
import { LoadingSkeleton } from "@/components/public/StateBlock";
import { searchCompanies } from "@/lib/companies";

type LoadState = "loading" | "ready" | "error";

export function FeaturedCompanies() {
  const [companies, setCompanies] = useState<CompanySearchResult[]>([]);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoadState("loading");

    searchCompanies({ page: 1, page_size: 6, sort_by: "created_at", sort_order: "desc" })
      .then((result) => {
        if (cancelled) return;
        if (result.success) {
          setCompanies(result.data.items);
          setLoadState("ready");
        } else {
          setLoadState("error");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setLoadState("error");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [retryCount]);

  if (loadState === "ready" && companies.length === 0) {
    return null;
  }

  return (
    <section
      id="featured-companies"
      className="border-t border-border bg-canvas px-4 py-20 text-ink sm:px-6 lg:py-24"
    >
      <div className="mx-auto max-w-6xl">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-accent">
              Live Index
            </p>
            <h2 className="mt-2 font-display text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
              Companies indexed on ForgeX
            </h2>
          </div>

          <Link
            href="/discover"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-accent-hover transition-colors hover:text-accent"
          >
            <span>Explore via Discovery</span>
            <ArrowRight size={14} aria-hidden />
          </Link>
        </div>

        <div className="mt-8">
          {loadState === "loading" && (
            <LoadingSkeleton
              variant="list"
              count={3}
              label="Loading indexed industrial companies…"
            />
          )}

          {loadState === "error" && (
            <div
              role="status"
              className="flex flex-col gap-3 rounded-xl border border-border bg-surface px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <p className="text-sm text-ink-muted">
                Live company records are temporarily unavailable. Use Discovery search or retry loading.
              </p>
              <button
                type="button"
                onClick={() => setRetryCount((count) => count + 1)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-border-strong bg-canvas px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-surface-hover"
              >
                <RotateCw size={12} aria-hidden />
                <span>Retry</span>
              </button>
            </div>
          )}

          {loadState === "ready" && (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {companies.map((company) => {
                const location = [company.city, company.country].filter(Boolean).join(", ");
                return (
                  <Link
                    key={company.id}
                    href={`/company/${encodeURIComponent(company.slug)}`}
                    className="group flex flex-col justify-between rounded-xl border border-border bg-canvas p-5 transition-colors hover:border-border-strong hover:bg-surface"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-ink-muted group-hover:text-accent">
                          <Building2 size={15} aria-hidden />
                        </span>
                        {company.verification_status === "verified" ? (
                          <ProvenanceBadge status="verified" compact />
                        ) : (
                          <span className="text-[11px] font-medium text-ink-faint">
                            Listed profile
                          </span>
                        )}
                      </div>

                      <h3 className="mt-4 truncate font-display text-base font-semibold text-ink group-hover:text-accent-hover">
                        {company.name}
                      </h3>
                      <p className="mt-1 truncate text-xs text-ink-muted">
                        {company.industry || "Industrial supplier"}
                      </p>
                    </div>

                    <div className="mt-4 flex items-center justify-between border-t border-border pt-3 text-xs text-ink-faint">
                      <span className="truncate">{location || "Location on file"}</span>
                      <span className="shrink-0 font-medium text-ink-muted group-hover:text-accent">
                        Profile &rarr;
                      </span>
                    </div>
                  </Link>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
