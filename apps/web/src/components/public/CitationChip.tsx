import { ExternalLink, Globe } from "lucide-react";

import { ProvenanceBadge, type ProvenanceBadgeStatus } from "@/components/public/ProvenanceBadge";
import { cn } from "@/lib/cn";

export function sanitizeHttpUrl(rawUrl?: string | null): string | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function extractHostname(safeUrl: string): string {
  try {
    return new URL(safeUrl).hostname.replace(/^www\./i, "");
  } catch {
    return safeUrl;
  }
}

function formatObservedDate(rawDate?: string | null): string | null {
  if (!rawDate) return null;
  const parsed = Date.parse(rawDate);
  if (Number.isNaN(parsed)) return null;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(new Date(parsed));
}

export interface CitationChipProps {
  url?: string | null;
  label?: string;
  provenanceStatus?: ProvenanceBadgeStatus;
  observedAt?: string | null;
  className?: string;
}

export function CitationChip({
  url,
  label,
  provenanceStatus,
  observedAt,
  className,
}: CitationChipProps) {
  const safeUrl = sanitizeHttpUrl(url);
  const displayLabel = label?.trim() || (safeUrl ? extractHostname(safeUrl) : "Source unavailable");
  const formattedDate = formatObservedDate(observedAt);

  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1.5", className)}>
      {safeUrl ? (
        <a
          href={safeUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex max-w-[18rem] items-center gap-1.5 rounded-full border border-border-strong bg-surface px-2.5 py-0.5 text-xs font-medium text-ink transition-colors hover:border-accent/40 hover:bg-accent-subtle hover:text-accent-hover"
        >
          <Globe size={11} className="shrink-0 text-ink-muted" aria-hidden />
          <span className="truncate">{displayLabel}</span>
          <ExternalLink size={11} className="shrink-0 text-ink-muted" aria-hidden />
        </a>
      ) : (
        <span className="inline-flex max-w-[18rem] items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-0.5 text-xs text-ink-muted">
          <Globe size={11} className="shrink-0 text-ink-faint" aria-hidden />
          <span className="truncate">{displayLabel}</span>
        </span>
      )}
      {provenanceStatus && <ProvenanceBadge status={provenanceStatus} compact />}
      {formattedDate && (
        <span className="font-mono text-[11px] text-ink-faint tabular-nums">{formattedDate}</span>
      )}
    </span>
  );
}
