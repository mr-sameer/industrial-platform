"use client";

import type { ConversationStructuredBlock } from "@platform/shared-types";
import {
  Building2,
  CheckCircle2,
  ClipboardList,
  ExternalLink,
  Factory,
  Globe,
  Layers,
  MapPin,
  Package,
  Scale,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import React from "react";

interface IntelligenceBlocksProps {
  blocks: ConversationStructuredBlock[];
  onFollowUp?: (prompt: string) => void;
  disabled?: boolean;
}

interface DiscoveryItem {
  id: string;
  result_type: string;
  name: string;
  slug?: string | null;
  company_name?: string | null;
  product_name?: string | null;
  country?: string | null;
  city?: string | null;
  industry?: string | null;
  role?: string | null;
  offering_count?: number;
  verified?: boolean;
  verification_status?: string;
  source_type?: string;
  source_provider?: string | null;
  source_url?: string | null;
  relevance_score?: number;
}

function safeHttpUrl(raw?: string | null): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

function unwrapScalarText(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed ? trimmed : null;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  if (typeof value === "object" && !Array.isArray(value)) {
    const rec = value as Record<string, unknown>;
    if ("value" in rec) {
      const inner = unwrapScalarText(rec.value);
      if (!inner) return null;
      const unit = typeof rec.unit === "string" && rec.unit.trim() ? ` ${rec.unit.trim()}` : "";
      return `${inner}${unit}`;
    }
    if ("label" in rec) {
      return unwrapScalarText(rec.label);
    }
  }
  return null;
}

function unwrapStringList(value: unknown): string[] {
  if (value === null || value === undefined) return [];
  if (Array.isArray(value)) {
    const items: string[] = [];
    for (const item of value) {
      const text = unwrapScalarText(item);
      if (text && !items.includes(text)) {
        items.push(text);
      }
    }
    return items;
  }
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed ? [trimmed] : [];
  }
  if (typeof value === "object") {
    const rec = value as Record<string, unknown>;
    if ("value" in rec) {
      return unwrapStringList(rec.value);
    }
  }
  return [];
}

function normalizeConfidencePercent(value: unknown): number {
  const num = Number(value);
  if (!Number.isFinite(num) || num <= 0) return 0;
  const pct = num > 1 ? Math.round(num) : Math.round(num * 100);
  return Math.max(0, Math.min(100, pct));
}

function VerificationPill({
  verified,
  status,
  isExternal = false,
}: {
  verified?: boolean;
  status?: string;
  isExternal?: boolean;
}) {
  if (isExternal) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[var(--rm-badge-brand-bg)] px-2 py-0.5 font-spec text-[11px] font-medium text-[var(--rm-badge-brand-text)]">
        <Globe className="h-3 w-3" />
        External Lead · Unverified
      </span>
    );
  }
  if (verified) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[var(--rm-badge-verified-bg)] px-2 py-0.5 font-spec text-[11px] font-medium text-[var(--rm-badge-verified-text)]">
        <ShieldCheck className="h-3 w-3" />
        Verified Canonical
      </span>
    );
  }
  const label =
    status === "catalog_record"
      ? "Catalog Record"
      : "Internal Catalog · Unverified";
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--rm-border-subtle)] bg-[var(--rm-badge-guidance-bg)] px-2 py-0.5 font-spec text-[11px] font-medium text-[var(--rm-badge-guidance-text)]">
      <ShieldAlert className="h-3 w-3 opacity-75" />
      {label}
    </span>
  );
}

function DiscoveryBlock({
  payload,
  onFollowUp,
  disabled,
}: {
  payload: Record<string, unknown>;
  onFollowUp?: (prompt: string) => void;
  disabled?: boolean;
}) {
  const internal = asArray<DiscoveryItem>(payload.internal_results);
  const external = asArray<DiscoveryItem>(payload.external_leads);
  const coverageStatus = String(payload.coverage_status || "none");
  const coverageReason = String(payload.coverage_reason || "");
  const externalNotice = payload.external_notice
    ? String(payload.external_notice)
    : null;
  const query = String(payload.query || "");

  const companyNames = internal
    .filter((i) => i.result_type === "company")
    .map((i) => i.name);
  const productNames = internal
    .filter((i) => i.result_type === "product")
    .map((i) => i.name);

  return (
    <section
      aria-label="Industrial discovery results"
      className="rounded-2xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-4 shadow-[var(--rm-shadow-card)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rm-border-subtle)] pb-3">
        <div className="flex items-center gap-2">
          <Building2 className="h-4 w-4 text-[var(--rm-accent-primary)]" />
          <h3 className="font-heading text-xs font-bold uppercase tracking-wider text-[var(--rm-text-primary)]">
            Catalog Discovery{query ? ` · ${query}` : ""}
          </h3>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 font-spec text-[11px] font-semibold ${
            coverageStatus === "sufficient"
              ? "bg-[var(--rm-badge-verified-bg)] text-[var(--rm-badge-verified-text)]"
              : "bg-[var(--rm-badge-guidance-bg)] text-[var(--rm-badge-guidance-text)]"
          }`}
        >
          {internal.length} internal record{internal.length === 1 ? "" : "s"} ·{" "}
          {coverageStatus}
        </span>
      </div>

      {coverageReason && (
        <p className="mt-2.5 text-xs leading-relaxed text-[var(--rm-text-secondary)]">
          {coverageReason}
        </p>
      )}

      {internal.length > 0 && (
        <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
          {internal.slice(0, 6).map((item) => {
            const location = [item.city, item.country].filter(Boolean).join(", ");
            return (
              <div
                key={`${item.result_type}-${item.id}`}
                className="flex flex-col justify-between rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] p-3"
              >
                <div>
                  <div className="flex flex-wrap items-start justify-between gap-1.5">
                    <span className="font-heading text-[13.5px] font-semibold text-[var(--rm-text-primary)]">
                      {item.name}
                    </span>
                    <span className="rounded-md bg-[var(--rm-bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[var(--rm-text-muted)]">
                      {item.result_type}
                    </span>
                  </div>

                  <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-spec text-xs text-[var(--rm-text-secondary)]">
                    {location && (
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3 w-3 opacity-70" />
                        {location}
                      </span>
                    )}
                    {item.role && (
                      <span className="capitalize">{item.role.replace("_", " ")}</span>
                    )}
                    {item.industry && <span>{item.industry}</span>}
                    {typeof item.offering_count === "number" && item.offering_count > 0 && (
                      <span>
                        {item.offering_count} offering{item.offering_count === 1 ? "" : "s"}
                      </span>
                    )}
                  </div>
                </div>

                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--rm-border-subtle)] pt-2">
                  <VerificationPill
                    verified={item.verified}
                    status={item.verification_status}
                  />
                  {onFollowUp && (
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() =>
                        onFollowUp(
                          item.result_type === "company"
                            ? `Research ${item.name} — products, verification status, and offerings`
                            : `Show specifications and suppliers for ${item.name}`
                        )
                      }
                      className="font-heading text-[11px] font-semibold text-[var(--rm-text-link)] transition hover:underline disabled:opacity-50"
                    >
                      Inspect →
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {onFollowUp && (companyNames.length >= 2 || productNames.length >= 2) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {productNames.length >= 2 && (
            <button
              type="button"
              disabled={disabled}
              onClick={() =>
                onFollowUp(`Compare ${productNames[0]} vs ${productNames[1]}`)
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] px-2.5 py-1 font-heading text-[11px] font-semibold text-[var(--rm-text-primary)] transition hover:border-[var(--rm-border-focus)] disabled:opacity-50"
            >
              <Scale className="h-3 w-3 text-[var(--rm-accent-primary)]" />
              Compare top two products
            </button>
          )}
          {companyNames.length >= 2 && (
            <button
              type="button"
              disabled={disabled}
              onClick={() =>
                onFollowUp(`Compare ${companyNames[0]} vs ${companyNames[1]}`)
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] px-2.5 py-1 font-heading text-[11px] font-semibold text-[var(--rm-text-primary)] transition hover:border-[var(--rm-border-focus)] disabled:opacity-50"
            >
              <Scale className="h-3 w-3 text-[var(--rm-accent-primary)]" />
              Compare top two companies
            </button>
          )}
        </div>
      )}

      {external.length > 0 && (
        <div className="mt-3.5 border-t border-[var(--rm-border-subtle)] pt-3">
          <div className="mb-2 flex items-center gap-1.5 font-heading text-[11px] font-bold uppercase tracking-wider text-[var(--rm-badge-brand-text)]">
            <Globe className="h-3.5 w-3.5" />
            External Web Discovery (Unverified Leads)
          </div>
          <div className="space-y-2">
            {external.map((lead) => {
              const href = safeHttpUrl(lead.source_url);
              return (
                <div
                  key={`ext-${lead.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="truncate font-heading text-xs font-semibold text-[var(--rm-text-primary)]">
                      {lead.name}
                    </div>
                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-[var(--rm-text-link)] hover:underline"
                      >
                        <span className="truncate max-w-[260px]">{href}</span>
                        <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                    )}
                  </div>
                  <VerificationPill isExternal />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {externalNotice && (
        <p className="mt-3 rounded-lg bg-[var(--rm-bg-subtle)] px-3 py-2 font-spec text-[11px] leading-relaxed text-[var(--rm-text-muted)]">
          {externalNotice}
        </p>
      )}
    </section>
  );
}

function CompanyDossierBlock({
  payload,
  onFollowUp,
  disabled,
}: {
  payload: Record<string, unknown>;
  onFollowUp?: (prompt: string) => void;
  disabled?: boolean;
}) {
  const found = Boolean(payload.found);
  if (!found) {
    const queried = String(payload.queried_name || "Requested company");
    const notice = String(
      payload.notice ||
        "Company not found in Razemind's verified internal catalog."
    );
    return (
      <section
        aria-label="Company intelligence lookup notice"
        className="rounded-2xl border border-[var(--rm-status-warning-border)] bg-[var(--rm-status-warning-bg)] p-4 text-xs text-[var(--rm-status-warning-text)]"
      >
        <div className="flex items-center gap-2 font-heading font-semibold">
          <Building2 className="h-4 w-4 shrink-0" />
          <span>Company Catalog Check · {queried}</span>
        </div>
        <p className="mt-1.5 leading-relaxed">{notice}</p>
      </section>
    );
  }

  const company = asRecord(payload.company);
  const verification = asRecord(payload.verification);
  const offerings = asArray<Record<string, unknown>>(payload.offerings);
  const factories = asArray<Record<string, unknown>>(payload.factories);
  const provenance = asRecord(payload.provenance);
  const missingReqs = asArray<{ key?: string; label?: string }>(
    verification.missing_requirements
  ).filter((m) => Boolean(m && typeof m.label === "string"));

  const pct = Number(verification.percentage || 0);
  const vLevel = String(verification.level || "L0");
  const isVerified = company.verification_status === "verified";
  const location = [company.city, company.state, company.country]
    .filter(Boolean)
    .join(", ");
  const websiteHref = safeHttpUrl(
    typeof company.website === "string" ? company.website : null
  );

  return (
    <section
      aria-label="Company intelligence dossier"
      className="rounded-2xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-4 shadow-[var(--rm-shadow-card)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--rm-border-subtle)] pb-3">
        <div>
          <div className="flex items-center gap-2">
            <Building2 className="h-4 w-4 text-[var(--rm-accent-primary)]" />
            <h3 className="font-heading text-sm font-bold text-[var(--rm-text-primary)]">
              {String(company.name || "Company")}
            </h3>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 font-spec text-xs text-[var(--rm-text-secondary)]">
            {location && (
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3 w-3 opacity-70" />
                {location}
              </span>
            )}
            {Boolean(company.industry) && (
              <span>{String(company.industry)}</span>
            )}
            {websiteHref && (
              <a
                href={websiteHref}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[var(--rm-text-link)] hover:underline"
              >
                Website <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>
        </div>
        <VerificationPill
          verified={isVerified}
          status={String(company.verification_status || "unverified")}
        />
      </div>

      {/* Verification & Provenance Strip */}
      <div className="mt-3 grid gap-2.5 sm:grid-cols-3">
        <div className="rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] p-2.5">
          <div className="font-spec text-[11px] text-[var(--rm-text-muted)]">
            Verification Readiness
          </div>
          <div className="mt-1 flex items-baseline gap-1.5 font-mono text-sm font-semibold text-[var(--rm-text-primary)]">
            <span>{pct}%</span>
            <span className="text-[11px] font-normal text-[var(--rm-text-muted)]">
              ({vLevel})
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[var(--rm-bg-subtle)]">
            <div
              className="h-full rounded-full bg-[var(--rm-verified-sage)]"
              style={{ width: `${Math.min(100, Math.max(4, pct))}%` }}
            />
          </div>
        </div>

        <div className="rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] p-2.5">
          <div className="font-spec text-[11px] text-[var(--rm-text-muted)]">
            Active Offerings
          </div>
          <div className="mt-1 flex items-center gap-1.5 font-mono text-sm font-semibold text-[var(--rm-text-primary)]">
            <Package className="h-3.5 w-3.5 text-[var(--rm-accent-primary)]" />
            <span>{offerings.length}</span>
          </div>
          <div className="mt-0.5 font-spec text-[11px] text-[var(--rm-text-muted)]">
            {factories.length > 0
              ? `${factories.length} factory site${factories.length === 1 ? "" : "s"}`
              : "No factory sites recorded"}
          </div>
        </div>

        <div className="rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] p-2.5">
          <div className="font-spec text-[11px] text-[var(--rm-text-muted)]">
            Provenance Lineage
          </div>
          <div className="mt-1 flex items-center gap-1.5 font-mono text-sm font-semibold text-[var(--rm-text-primary)]">
            <CheckCircle2 className="h-3.5 w-3.5 text-[var(--rm-verified-sage)]" />
            <span>{Number(provenance.total_records || 0)} records</span>
          </div>
          <div className="mt-0.5 font-spec text-[11px] text-[var(--rm-text-muted)]">
            {Number(provenance.verified_records || 0)} verified
          </div>
        </div>
      </div>

      {offerings.length > 0 && (
        <div className="mt-3.5">
          <div className="mb-1.5 font-heading text-[11px] font-bold uppercase tracking-wider text-[var(--rm-text-muted)]">
            Active Product Portfolio
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {offerings.slice(0, 6).map((o) => (
              <div
                key={String(o.offering_id)}
                className="flex items-center justify-between gap-2 rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate font-spec text-xs font-semibold text-[var(--rm-text-primary)]">
                    {String(o.product_name || "Product")}
                  </div>
                  <div className="font-spec text-[11px] text-[var(--rm-text-muted)]">
                    <span className="capitalize">
                      {String(o.role || "").replace("_", " ")}
                    </span>
                    {o.category ? ` · ${String(o.category)}` : ""}
                  </div>
                </div>
                {onFollowUp && Boolean(o.product_name) && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onFollowUp(
                        `Show specifications and suppliers for ${String(o.product_name)}`
                      )
                    }
                    className="shrink-0 font-heading text-[11px] font-semibold text-[var(--rm-text-link)] hover:underline disabled:opacity-50"
                  >
                    Specs →
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {factories.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 font-spec text-xs text-[var(--rm-text-secondary)]">
          <Factory className="h-3.5 w-3.5 text-[var(--rm-accent-primary)]" />
          {factories.map((f, idx) => (
            <span
              key={`factory-${idx}`}
              className="rounded-md bg-[var(--rm-bg-card)] px-2 py-0.5 text-[11px]"
            >
              {String(f.name || "Facility")}
              {f.country ? ` (${String(f.country)})` : ""}
            </span>
          ))}
        </div>
      )}

      {missingReqs.length > 0 && (
        <div className="mt-3 rounded-xl bg-[var(--rm-bg-subtle)] px-3 py-2 font-spec text-[11px] text-[var(--rm-text-muted)]">
          <span className="font-semibold text-[var(--rm-text-secondary)]">
            Verification gaps:
          </span>{" "}
          {missingReqs.map((m) => m.label).join(" · ")}
        </div>
      )}
    </section>
  );
}

function ProductDossierBlock({
  payload,
  onFollowUp,
  disabled,
}: {
  payload: Record<string, unknown>;
  onFollowUp?: (prompt: string) => void;
  disabled?: boolean;
}) {
  const product = asRecord(payload.product);
  const specs = asArray<Record<string, unknown>>(payload.specifications);
  const suppliers = asArray<Record<string, unknown>>(payload.suppliers);

  return (
    <section
      aria-label="Product specification intelligence"
      className="rounded-2xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-4 shadow-[var(--rm-shadow-card)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--rm-border-subtle)] pb-3">
        <div>
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[var(--rm-accent-primary)]" />
            <h3 className="font-heading text-sm font-bold text-[var(--rm-text-primary)]">
              {String(product.name || "Product")}
            </h3>
          </div>
          <div className="mt-1 font-spec text-xs text-[var(--rm-text-secondary)]">
            {[product.category, product.industry].filter(Boolean).join(" · ") ||
              "Industrial Catalog Item"}
          </div>
        </div>
        <span className="rounded-full bg-[var(--rm-badge-guidance-bg)] px-2.5 py-0.5 font-spec text-[11px] font-medium text-[var(--rm-badge-guidance-text)]">
          {suppliers.length} active supplier{suppliers.length === 1 ? "" : "s"}
        </span>
      </div>

      <div className="mt-3">
        <div className="mb-1.5 font-heading text-[11px] font-bold uppercase tracking-wider text-[var(--rm-text-muted)]">
          Recorded Specifications
        </div>
        {specs.length > 0 ? (
          <div className="grid gap-2 sm:grid-cols-2">
            {specs.map((s, idx) => (
              <div
                key={`spec-${idx}`}
                className="flex items-center justify-between rounded-lg border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-3 py-1.5 font-spec text-xs"
              >
                <span className="text-[var(--rm-text-secondary)]">
                  {String(s.name)}
                </span>
                <span className="font-mono font-medium text-[var(--rm-text-primary)]">
                  {String(s.value)} {s.unit ? String(s.unit) : ""}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <p className="rounded-lg bg-[var(--rm-bg-card)] px-3 py-2 font-spec text-xs text-[var(--rm-text-muted)]">
            No verified specification attributes recorded in the canonical catalog yet.
          </p>
        )}
      </div>

      {suppliers.length > 0 && (
        <div className="mt-3.5">
          <div className="mb-1.5 font-heading text-[11px] font-bold uppercase tracking-wider text-[var(--rm-text-muted)]">
            Active Suppliers &amp; Offerings
          </div>
          <div className="space-y-1.5">
            {suppliers.map((sup, idx) => (
              <div
                key={`sup-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-3 py-2"
              >
                <div>
                  <span className="font-spec text-xs font-semibold text-[var(--rm-text-primary)]">
                    {String(sup.company_name || "Supplier")}
                  </span>
                  <span className="ml-2 font-spec text-[11px] capitalize text-[var(--rm-text-muted)]">
                    {String(sup.role || "").replace("_", " ")}
                    {sup.country ? ` · ${String(sup.country)}` : ""}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <VerificationPill
                    verified={sup.verification_status === "verified"}
                    status={String(sup.verification_status || "unverified")}
                  />
                  {onFollowUp && Boolean(sup.company_name) && (
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() =>
                        onFollowUp(
                          `Research ${String(sup.company_name)} — products, verification status, and offerings`
                        )
                      }
                      className="font-heading text-[11px] font-semibold text-[var(--rm-text-link)] hover:underline disabled:opacity-50"
                    >
                      Dossier →
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}

function ComparisonBlock({ payload }: { payload: Record<string, unknown> }) {
  const title = String(payload.title || "Side-by-Side Comparison");
  const entities = asArray<{
    id: string;
    name: string;
    subtitle?: string;
    verified?: boolean;
  }>(payload.entities);
  const rows = asArray<{
    criterion: string;
    values?: Record<string, unknown>;
  }>(payload.rows);
  const note = payload.missing_evidence_note
    ? String(payload.missing_evidence_note)
    : null;

  if (entities.length === 0) return null;

  return (
    <section
      aria-label="Canonical comparison matrix"
      className="rounded-2xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-4 shadow-[var(--rm-shadow-card)]"
    >
      <div className="mb-3 flex items-center gap-2">
        <Scale className="h-4 w-4 text-[var(--rm-accent-primary)]" />
        <h3 className="font-heading text-xs font-bold uppercase tracking-wider text-[var(--rm-text-primary)]">
          {title}
        </h3>
      </div>

      <div className="overflow-x-auto rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)]">
        <table className="w-full border-collapse text-left font-spec text-xs">
          <thead>
            <tr className="border-b border-[var(--rm-border-subtle)] bg-[var(--rm-bg-table-header)]">
              <th className="px-3 py-2.5 font-heading font-semibold text-[var(--rm-text-secondary)]">
                Criterion
              </th>
              {entities.map((ent) => (
                <th
                  key={ent.id}
                  className="px-3 py-2.5 font-heading font-semibold text-[var(--rm-text-primary)]"
                >
                  <div>{ent.name}</div>
                  {ent.subtitle && (
                    <div className="mt-0.5 font-spec text-[11px] font-normal text-[var(--rm-text-muted)]">
                      {ent.subtitle}
                    </div>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, idx) => (
              <tr
                key={`cmp-row-${idx}`}
                className="border-b border-[var(--rm-border-subtle)] last:border-b-0"
              >
                <td className="px-3 py-2 font-medium text-[var(--rm-text-secondary)]">
                  {row.criterion}
                </td>
                {entities.map((ent) => {
                  const val =
                    unwrapScalarText(row.values?.[ent.id]) ||
                    "No verified evidence";
                  const isMissing = val === "No verified evidence";
                  return (
                    <td
                      key={`${idx}-${ent.id}`}
                      className={`px-3 py-2 ${
                        isMissing
                          ? "italic text-[var(--rm-text-muted)]"
                          : "text-[var(--rm-text-primary)]"
                      }`}
                    >
                      {val}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {note && (
        <p className="mt-2.5 font-spec text-[11px] leading-relaxed text-[var(--rm-text-muted)]">
          {note}
        </p>
      )}
    </section>
  );
}

function RequirementSummaryBlock({
  payload,
}: {
  payload: Record<string, unknown>;
}) {
  const category = unwrapScalarText(payload.category);
  const productType = unwrapScalarText(
    payload.product_type ?? payload.productOrCategory
  );
  const location =
    unwrapScalarText(payload.location) ||
    [unwrapScalarText(payload.city), unwrapScalarText(payload.country)]
      .filter(Boolean)
      .join(", ") ||
    null;
  const specs = asRecord(payload.specifications);
  const certs = unwrapStringList(payload.certifications);
  const source = unwrapScalarText(payload.source) || "deterministic";
  const confidencePct = normalizeConfidencePercent(payload.overall_confidence);

  const specEntries = Object.entries(specs)
    .map(([k, val]) => [k, unwrapScalarText(val)] as const)
    .filter((entry): entry is readonly [string, string] => Boolean(entry[1]));

  return (
    <section
      aria-label="Extracted sourcing requirement summary"
      className="rounded-2xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-4 shadow-[var(--rm-shadow-card)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ClipboardList className="h-4 w-4 text-[var(--rm-accent-primary)]" />
          <h3 className="font-heading text-xs font-bold uppercase tracking-wider text-[var(--rm-text-primary)]">
            Extracted Technical Criteria
          </h3>
        </div>
        <span className="rounded-full bg-[var(--rm-badge-brand-bg)] px-2.5 py-0.5 font-mono text-[11px] text-[var(--rm-badge-brand-text)]">
          {source} · {confidencePct}% confidence
        </span>
      </div>

      <div className="mt-2.5 flex flex-wrap gap-1.5 font-spec text-xs">
        {category && (
          <span className="rounded-lg border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-2.5 py-1 text-[var(--rm-text-primary)]">
            <span className="text-[var(--rm-text-muted)]">Category:</span>{" "}
            {category}
          </span>
        )}
        {productType && (
          <span className="rounded-lg border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-2.5 py-1 text-[var(--rm-text-primary)]">
            <span className="text-[var(--rm-text-muted)]">Equipment:</span>{" "}
            {productType}
          </span>
        )}
        {location && (
          <span className="rounded-lg border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-2.5 py-1 text-[var(--rm-text-primary)]">
            <span className="text-[var(--rm-text-muted)]">Location:</span>{" "}
            {location}
          </span>
        )}
        {specEntries.map(([key, val]) => (
          <span
            key={key}
            className="rounded-lg border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] px-2.5 py-1 font-mono text-[11px] text-[var(--rm-text-primary)]"
          >
            {key}: {val}
          </span>
        ))}
        {certs.map((cert) => (
          <span
            key={cert}
            className="rounded-lg bg-[var(--rm-badge-verified-bg)] px-2.5 py-1 text-[11px] font-medium text-[var(--rm-badge-verified-text)]"
          >
            Cert: {cert}
          </span>
        ))}
      </div>
    </section>
  );
}

export function IntelligenceBlocks({
  blocks,
  onFollowUp,
  disabled = false,
}: IntelligenceBlocksProps) {
  const safeBlocks = asArray<ConversationStructuredBlock>(blocks);
  if (safeBlocks.length === 0) return null;

  return (
    <div className="mb-3.5 space-y-3">
      {safeBlocks.map((block, index) => {
        if (!block || typeof block !== "object") return null;
        const safePayload = asRecord(block.payload);
        const key = `${block.type}-${index}`;
        if (block.type === "discovery") {
          return (
            <DiscoveryBlock
              key={key}
              payload={safePayload}
              onFollowUp={onFollowUp}
              disabled={disabled}
            />
          );
        }
        if (block.type === "company_dossier") {
          return (
            <CompanyDossierBlock
              key={key}
              payload={safePayload}
              onFollowUp={onFollowUp}
              disabled={disabled}
            />
          );
        }
        if (block.type === "product_dossier") {
          return (
            <ProductDossierBlock
              key={key}
              payload={safePayload}
              onFollowUp={onFollowUp}
              disabled={disabled}
            />
          );
        }
        if (block.type === "comparison") {
          return <ComparisonBlock key={key} payload={safePayload} />;
        }
        if (block.type === "requirement_summary") {
          return <RequirementSummaryBlock key={key} payload={safePayload} />;
        }
        return null;
      })}
    </div>
  );
}
