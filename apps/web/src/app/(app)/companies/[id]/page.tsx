"use client";

import type { CompanyBrandingPublic, CompanyDetail } from "@platform/shared-types";
import { ArrowRight, Factory as FactoryIcon, FileCheck2, Package, ShieldCheck, Wrench } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { CompanySubNav } from "@/components/company/CompanySubNav";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import { getBranding } from "@/lib/company-verification";
import { formatDisplayDate, isSafeHttpUrl } from "@/lib/url-safety";

/**
 * Company Dashboard — Module 3A (updated in Milestone 1 to display uploaded
 * company branding when present, with safe fallback to initial-letter monogram).
 */
export default function CompanyDashboardPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}`);
  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [branding, setBranding] = useState<CompanyBrandingPublic | null>(null);
  const [logoLoadFailed, setLogoLoadFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchCompany = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);
    setLogoLoadFailed(false);

    const [companySettled, brandingSettled] = await Promise.allSettled([
      getCompany(params.id, auth.accessToken),
      getBranding(params.id, auth.accessToken),
    ]);

    if (companySettled.status === "fulfilled") {
      if (companySettled.value.success) {
        setCompany(companySettled.value.data);
      } else {
        setError(companySettled.value.error.message);
      }
    } else {
      setError("Unable to load company profile.");
    }

    if (brandingSettled.status === "fulfilled" && brandingSettled.value.success) {
      setBranding(brandingSettled.value.data);
    } else {
      setBranding(null);
    }

    setLoading(false);
  }, [auth.accessToken, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") fetchCompany();
  }, [auth.status, fetchCompany]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  if (error) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
        <Link href="/companies" className="mt-2 inline-block text-sm text-accent hover:text-accent-hover">
          Back to your companies
        </Link>
      </main>
    );
  }

  if (!company) return null;

  const candidateLogoUrl = branding?.logo_thumbnail_url ?? branding?.logo_url ?? null;
  const safeLogoUrl = isSafeHttpUrl(candidateLogoUrl) && !logoLoadFailed ? candidateLogoUrl : null;
  const createdLabel = formatDisplayDate(company.created_at) ?? company.created_at;

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <CompanySubNav companyId={company.id} activeSection="overview" />
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-4">
          {safeLogoUrl ? (
            /* eslint-disable-next-line @next/next/no-img-element -- external/uploaded branding URL, matches branding page */
            <img
              src={safeLogoUrl}
              alt={`${company.name} logo`}
              width={64}
              height={64}
              className="h-16 w-16 shrink-0 rounded-lg border border-border bg-surface object-cover"
              onError={() => setLogoLoadFailed(true)}
            />
          ) : (
            <div
              className="flex h-16 w-16 shrink-0 items-center justify-center rounded-lg bg-surface text-2xl font-bold text-ink-faint"
              aria-hidden
            >
              {company.name.charAt(0).toUpperCase()}
            </div>
          )}
          <div>
            <h1 className="font-display text-xl font-semibold text-ink">{company.name}</h1>
            <p className="text-sm text-ink-muted">{company.industry ?? "Industry not set"}</p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button asChild variant="secondary">
            <Link href={`/companies/${company.id}/verification`}>Verification</Link>
          </Button>
          <Button asChild variant="secondary">
            <Link href={`/companies/${company.id}/settings`}>Settings</Link>
          </Button>
        </div>
      </div>

      <div className="mt-6 grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-4">
        <div className="rounded-lg border border-border bg-canvas p-5">
          <h4 className="text-sm font-semibold text-ink">Location</h4>
          <p className="mt-1 text-sm text-ink-muted">
            {[company.city, company.state, company.country].filter(Boolean).join(", ") || "Not set"}
          </p>
        </div>
        <div className="rounded-lg border border-border bg-canvas p-5">
          <h4 className="text-sm font-semibold text-ink">Members</h4>
          <p className="mt-1 text-sm text-ink-muted">{company.member_count}</p>
        </div>
        <div className="rounded-lg border border-border bg-canvas p-5">
          <h4 className="text-sm font-semibold text-ink">Verification status</h4>
          <Badge variant={company.verification_status === "verified" ? "success" : "neutral"} className="mt-2">
            {company.verification_status === "verified" ? "Verified" : "Unverified"}
          </Badge>
        </div>
        <div className="rounded-lg border border-border bg-canvas p-5">
          <h4 className="text-sm font-semibold text-ink">Created</h4>
          <p className="mt-1 text-sm text-ink-muted">{createdLabel}</p>
        </div>
      </div>

      {company.description && (
        <div className="mt-6">
          <h3 className="text-sm font-semibold text-ink">About</h3>
          <p className="mt-1 text-sm text-ink-muted">{company.description}</p>
        </div>
      )}

      <section className="mt-8 border-t border-border pt-6" aria-label="Industrial Profile Workspace">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-ink">Industrial Profile &amp; Supply Graph</h2>
          <p className="mt-1 text-xs text-ink-muted">
            ForgeX separates a company&apos;s legal entity, its product offerings, its physical factory locations,
            its verified capabilities, and its compliance verification evidence.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Link
            href={`/companies/${company.id}/offerings`}
            className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent"
          >
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                <Package size={16} className="text-accent" aria-hidden />
                Product Offerings
              </div>
              <p className="mt-1 text-xs text-ink-muted">
                Manage canonical products this company offers as manufacturer, supplier, distributor, or exporter.
              </p>
            </div>
            <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-accent group-hover:text-accent-hover">
              Manage offerings
              <ArrowRight size={13} aria-hidden />
            </span>
          </Link>

          <Link
            href={`/companies/${company.id}/factories`}
            className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent"
          >
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                <FactoryIcon size={16} className="text-accent" aria-hidden />
                Physical Factories
              </div>
              <p className="mt-1 text-xs text-ink-muted">
                Track physical manufacturing plant sites independently from the company&apos;s registered HQ.
              </p>
            </div>
            <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-accent group-hover:text-accent-hover">
              View factories
              <ArrowRight size={13} aria-hidden />
            </span>
          </Link>

          <Link
            href={`/companies/${company.id}/capabilities`}
            className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent"
          >
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                <Wrench size={16} className="text-accent" aria-hidden />
                Manufacturing Capabilities
              </div>
              <p className="mt-1 text-xs text-ink-muted">
                Review self-reported claims alongside verified Knowledge Graph capability relationships.
              </p>
            </div>
            <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-accent group-hover:text-accent-hover">
              Manage capabilities
              <ArrowRight size={13} aria-hidden />
            </span>
          </Link>

          <Link
            href={`/companies/${company.id}/documents`}
            className="group flex flex-col justify-between rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent"
          >
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                <FileCheck2 size={16} className="text-accent" aria-hidden />
                Documents &amp; Verification
              </div>
              <p className="mt-1 text-xs text-ink-muted">
                Upload registration certificates, track review notes, and monitor verification readiness.
              </p>
            </div>
            <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-accent group-hover:text-accent-hover">
              Manage documents
              <ArrowRight size={13} aria-hidden />
            </span>
          </Link>
        </div>

        <p className="mt-4 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1">
            <ShieldCheck size={14} className="text-ink-faint" aria-hidden />
            Need to add a new product first?
          </span>
          <Link href="/products" className="font-medium text-accent hover:text-accent-hover">
            Browse Canonical Product Catalog &rarr;
          </Link>
        </p>
      </section>

      <p className="mt-8 text-sm text-ink-muted">
        Your role here: <strong className="text-ink">{company.my_role}</strong> · Public profile:{" "}
        <Link href={`/company/${company.slug}`} className="text-accent hover:text-accent-hover">
          /company/{company.slug}
        </Link>
      </p>
    </main>
  );
}
