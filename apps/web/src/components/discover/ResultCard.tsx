import { Building2, CheckCircle2, ShieldCheck, Sparkles, Globe, XCircle, AlertCircle, CheckCircle } from "lucide-react";
import Link from "next/link";

import { FIELD_LABELS, type DiscoveryMatch, verificationLevelLabel } from "@/lib/discover";
import { ExplanationSection } from "@/components/discover/ExplanationSection";

const LEVEL_COLOR: Record<string, string> = {
  unverified: "text-level-unverified",
  email_verified: "text-level-email",
  business_verified: "text-level-business",
  factory_verified: "text-level-factory",
  premium_verified: "text-level-premium",
};

/** Renders only facts and match signals returned by the unified API. */
export function ResultCard({ match, query }: { match: DiscoveryMatch; query: string }) {
  const { result, verification, matchPreview } = match;
  const { company, product, offering } = result;
  const levelLabel = verificationLevelLabel(verification);
  const details = company
    ? [company.industry, company.city, company.country].filter(Boolean).join(" · ")
    : product
      ? [product.product_family, product.industry, `${product.offering_count} offering${product.offering_count === 1 ? "" : "s"}`]
          .filter(Boolean)
          .join(" · ")
      : "Details not yet provided";
  const isExternal = result.source_type === "external";
  const hasMatchPreview = matchPreview !== null;

  const content = (
    <>
      <div className="flex items-start gap-3.5">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-accent-subtle text-accent">
          <Building2 size={20} aria-hidden />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-medium text-ink">{result.display_name}</h3>
            <span className="rounded-full bg-surface px-2 py-0.5 text-[10px] font-medium capitalize text-ink-muted">
              {result.result_type}
            </span>
            {isExternal && (
              <span className="flex items-center gap-1 rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                <Globe size={10} aria-hidden /> {result.source_provider ?? "external"}
              </span>
            )}
            {company?.verification_status === "verified" && !hasMatchPreview && (
              <span className="flex items-center gap-1 rounded-full bg-success-subtle px-2 py-0.5 text-[10px] font-medium text-success">
                <ShieldCheck size={10} aria-hidden /> Verified
              </span>
            )}
            {hasMatchPreview && (
              <>
                <span className="flex items-center gap-1 rounded-full bg-blue-subtle px-2 py-0.5 text-[10px] font-medium text-blue">
                  <Sparkles size={10} aria-hidden /> Match Preview
                </span>
                {matchPreview!.criteria.criteria_pass.length > 0 && (
                  <span className="flex items-center gap-1 rounded-full bg-success-subtle px-2 py-0.5 text-[10px] font-medium text-success">
                    <CheckCircle size={10} aria-hidden /> {matchPreview!.criteria.criteria_pass.length} pass
                  </span>
                )}
                {matchPreview!.criteria.criteria_fail.length > 0 && (
                  <span className="flex items-center gap-1 rounded-full bg-destructive-subtle px-2 py-0.5 text-[10px] font-medium text-destructive">
                    <XCircle size={10} aria-hidden /> {matchPreview!.criteria.criteria_fail.length} fail
                  </span>
                )}
                {matchPreview!.criteria.criteria_unknown.length > 0 && (
                  <span className="flex items-center gap-1 rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                    <AlertCircle size={10} aria-hidden /> {matchPreview!.criteria.criteria_unknown.length} unknown
                  </span>
                )}
              </>
            )}
          </div>
          <p className="mt-0.5 text-sm text-ink-muted">{details || "Details not yet provided"}</p>
          {offering && <p className="mt-0.5 text-xs capitalize text-ink-faint">{offering.role.replaceAll("_", " ")}</p>}
          {isExternal && result.source_url && (
            <p className="mt-1 text-xs text-ink-faint">
              <span className="font-medium">Source: </span>
              <a href={result.source_url} target="_blank" rel="noopener noreferrer" className="underline hover:text-accent break-all max-w-full">
                {result.source_url}
              </a>
            </p>
          )}
        </div>
      </div>
      <div className="mt-4 flex items-start gap-2 rounded-lg bg-accent-subtle/60 px-3.5 py-2.5">
        <Sparkles size={14} className="mt-0.5 shrink-0 text-accent" aria-hidden />
        <p className="text-sm text-ink"><span className="font-medium">Matches “{query}”</span> on {result.matched_fields.map((f) => FIELD_LABELS[f]).join(", ").toLowerCase()}.</p>
      </div>
      {hasMatchPreview && (
        <div className="mt-3 border-t border-border pt-3 space-y-2">
          <p className="text-xs font-medium text-ink-muted">Technical Criteria Match</p>
          <div className="flex flex-wrap gap-1.5">
            {matchPreview!.criteria.criteria_pass.map((c, i) => (
              <span key={`pass-${i}`} className="flex items-center gap-1 rounded-full bg-success-subtle px-2 py-0.5 text-[10px] font-medium text-success">
                <CheckCircle size={9} aria-hidden /> {c.specification_name}
              </span>
            ))}
            {matchPreview!.criteria.criteria_fail.map((c, i) => (
              <span key={`fail-${i}`} className="flex items-center gap-1 rounded-full bg-destructive-subtle px-2 py-0.5 text-[10px] font-medium text-destructive">
                <XCircle size={9} aria-hidden /> {c.specification_name} ({c.reason === "value_mismatch" ? "mismatch" : "missing"})
              </span>
            ))}
            {matchPreview!.criteria.criteria_unknown.map((c, i) => (
              <span key={`unknown-${i}`} className="flex items-center gap-1 rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                <AlertCircle size={9} aria-hidden /> {c.specification_name} (no data)
              </span>
            ))}
          </div>
          {matchPreview!.location.country_match || matchPreview!.location.state_match || matchPreview!.location.city_match ? (
            <div className="mt-2 flex items-center gap-2 text-xs text-ink-muted">
              <span className="font-medium">Location:</span>
              {matchPreview!.location.requested_country && (
                <span className={matchPreview!.location.country_match ? "text-success" : "text-destructive"}>
                  {matchPreview!.location.candidate_country ?? "—"} / {matchPreview!.location.requested_country}
                </span>
              )}
              {matchPreview!.location.requested_state && (
                <span className={matchPreview!.location.state_match ? "text-success" : "text-destructive"}>
                  {matchPreview!.location.candidate_state ?? "—"} / {matchPreview!.location.requested_state}
                </span>
              )}
              {matchPreview!.location.requested_city && (
                <span className={matchPreview!.location.city_match ? "text-success" : "text-destructive"}>
                  {matchPreview!.location.candidate_city ?? "—"} / {matchPreview!.location.requested_city}
                </span>
              )}
            </div>
          ) : (
            matchPreview!.location.requested_country && (
              <p className="mt-2 text-xs text-ink-faint">Location requested: {matchPreview!.location.requested_country} — no match</p>
            )
          )}
          {matchPreview!.certifications.requested.length > 0 && (
            <div className="mt-2">
              <p className="text-xs font-medium text-ink-muted">Certifications</p>
              <div className="flex flex-wrap gap-1.5">
                {matchPreview!.certifications.requested.map((cert, i) => {
                  const found = matchPreview!.certifications.evidence_found.includes(cert);
                  const expired = matchPreview!.certifications.expired.includes(cert);
                  return (
                    <span key={i} className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      expired ? "bg-amber-subtle text-amber" : found ? "bg-success-subtle text-success" : "bg-surface text-ink-muted"
                    }`}>
                      {expired ? (
                        <>
                          <AlertCircle size={9} aria-hidden /> {cert} (expired)
                        </>
                      ) : found ? (
                        <>
                          <CheckCircle size={9} aria-hidden /> {cert}
                        </>
                      ) : (
                        <>
                          <XCircle size={9} aria-hidden /> {cert}
                        </>
                      )}
                    </span>
                  );
                })}
              </div>
            </div>
          )}
          {matchPreview!.trust && (
            <div className="mt-2 flex items-center gap-2 text-xs text-ink-muted">
              <span className="font-medium">Trust:</span>
              <span className={`font-medium ${LEVEL_COLOR[matchPreview!.trust.level]}`}>
                {matchPreview!.trust.level.replace("_", " ")} ({matchPreview!.trust.percentage}%)
              </span>
            </div>
          )}
        </div>
      )}
      <ExplanationSection
        explanation={result.explanation}
        scoreBreakdown={result.score_breakdown}
        resultType={result.result_type}
        sourceType={result.source_type}
        sourceProvider={result.source_provider}
        sourceUrl={result.source_url}
        matchedFields={result.matched_fields}
      />
      {company && !hasMatchPreview && (
        <div className="mt-3 flex items-center gap-2 text-xs text-ink-muted">
          {verification === null ? <span className="h-4 w-32 animate-pulse rounded bg-surface" aria-hidden /> : <>
            <CheckCircle2 size={13} className={LEVEL_COLOR[verification.level]} aria-hidden />
            <span><span className={`font-medium ${LEVEL_COLOR[verification.level]}`}>{levelLabel}</span> · {verification.percentage}% complete</span>
          </>}
        </div>
      )}
    </>
  );
  if (!company) return <div className="block rounded-xl border border-border bg-canvas p-5">{content}</div>;
  return <Link href={`/company/${company.slug}`} className="block rounded-xl border border-border bg-canvas p-5 transition-colors hover:border-accent">{content}</Link>;
}