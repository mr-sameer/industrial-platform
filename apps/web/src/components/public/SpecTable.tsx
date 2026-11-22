import type { ReactNode } from "react";

import { CitationChip } from "@/components/public/CitationChip";
import { ProvenanceBadge, type ProvenanceBadgeStatus } from "@/components/public/ProvenanceBadge";
import { EmptyState } from "@/components/public/StateBlock";
import { cn } from "@/lib/cn";

export interface SpecTableRow {
  id: string;
  name: string;
  value: string | null | undefined;
  unit?: string | null;
  provenanceStatus?: ProvenanceBadgeStatus;
  sourceLabel?: string;
  sourceUrl?: string | null;
  observedAt?: string | null;
  action?: ReactNode;
}

export interface SpecTableProps {
  rows: readonly SpecTableRow[];
  caption?: string;
  emptyTitle?: string;
  emptyDescription?: string;
  showProvenance?: boolean;
  showSource?: boolean;
  className?: string;
}

export function SpecTable({
  rows,
  caption,
  emptyTitle = "No specifications available",
  emptyDescription,
  showProvenance,
  showSource,
  className,
}: SpecTableProps) {
  if (rows.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} className={className} />;
  }

  const displayProvenance = showProvenance ?? rows.some((row) => row.provenanceStatus !== undefined);
  const displaySource = showSource ?? rows.some((row) => Boolean(row.sourceUrl || row.sourceLabel));
  const displayActions = rows.some((row) => row.action !== undefined);

  return (
    <div className={cn("overflow-x-auto rounded-lg border border-border bg-canvas", className)}>
      <table className="w-full border-collapse text-left text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="border-b border-border bg-surface text-xs font-semibold uppercase tracking-wider text-ink-muted">
          <tr>
            <th scope="col" className="px-4 py-2.5">
              Specification
            </th>
            <th scope="col" className="px-4 py-2.5">
              Value
            </th>
            {displayProvenance && (
              <th scope="col" className="px-4 py-2.5">
                Provenance
              </th>
            )}
            {displaySource && (
              <th scope="col" className="px-4 py-2.5">
                Source
              </th>
            )}
            {displayActions && (
              <th scope="col" className="px-4 py-2.5 text-right">
                Evidence
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((row) => {
            const trimmedValue = typeof row.value === "string" ? row.value.trim() : "";
            const hasValue = trimmedValue.length > 0;

            return (
              <tr key={row.id} className="transition-colors hover:bg-surface/50">
                <th scope="row" className="px-4 py-3 font-medium text-ink">
                  {row.name}
                </th>
                <td className="px-4 py-3">
                  {hasValue ? (
                    <span className="font-mono text-sm text-ink tabular-nums">
                      {trimmedValue}
                      {row.unit ? (
                        <span className="ml-1.5 text-xs text-ink-muted">{row.unit}</span>
                      ) : null}
                    </span>
                  ) : (
                    <span className="italic text-ink-faint">Unknown</span>
                  )}
                </td>
                {displayProvenance && (
                  <td className="px-4 py-3">
                    {row.provenanceStatus ? (
                      <ProvenanceBadge status={row.provenanceStatus} compact />
                    ) : (
                      <ProvenanceBadge status="unknown" compact />
                    )}
                  </td>
                )}
                {displaySource && (
                  <td className="px-4 py-3">
                    {row.sourceUrl || row.sourceLabel ? (
                      <CitationChip
                        url={row.sourceUrl}
                        label={row.sourceLabel}
                        observedAt={row.observedAt}
                      />
                    ) : (
                      <span className="text-xs text-ink-faint">No citation recorded</span>
                    )}
                  </td>
                )}
                {displayActions && <td className="px-4 py-3 text-right">{row.action ?? null}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
