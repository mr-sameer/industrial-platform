"use client";

import { ChevronDown, ChevronUp, Target, Trophy, Sparkles, Globe, FileText } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/cn";
import type { Explanation, ExplanationTermFieldContribution, ExplanationTrustInfo, ExplanationRankingFactors, ExplanationSourceMatch } from "@platform/shared-types";

const MATCH_TYPE_LABELS: Record<string, string> = {
  exact: "Exact match",
  prefix: "Prefix match",
  word: "Word match",
  substring: "Substring match",
  fuzzy: "Fuzzy match",
};

const MATCH_TYPE_COLORS: Record<string, string> = {
  exact: "text-success",
  prefix: "text-blue",
  word: "text-indigo",
  substring: "text-amber",
  fuzzy: "text-ink-muted",
};

const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  industry: "Industry",
  city: "City",
  state: "State",
  country: "Country",
  product: "Product",
  title: "Title",
  snippet: "Snippet",
};

const RANKING_FACTOR_LABELS: Record<string, { label: string; description: string }> = {
  relevance_score: { label: "Relevance", description: "How well the result matches your query terms" },
  type_priority: { label: "Type priority", description: "Result type weighting (company > product > offering)" },
  trust_level: { label: "Trust tiebreaker", description: "Verification level used only when relevance scores are equal" },
  external_position: { label: "External position", description: "Position in external search results" },
};

interface ExplanationSectionProps {
  explanation: Explanation | null;
  scoreBreakdown: Record<string, number>;
  resultType: "company" | "product" | "offering";
  sourceType: "internal" | "external";
  sourceProvider?: string | null;
  sourceUrl?: string | null;
  matchedFields: string[];
}

function formatMatchType(matchType: string): string {
  return MATCH_TYPE_LABELS[matchType] || matchType;
}

function formatField(field: string): string {
  return FIELD_LABELS[field] || field;
}

function getMatchTypeColor(matchType: string): string {
  return MATCH_TYPE_COLORS[matchType] || "text-ink-muted";
}

export function ExplanationSection({
  explanation,
  scoreBreakdown,
  resultType,
  sourceType,
  sourceProvider,
  sourceUrl,
  matchedFields,
}: ExplanationSectionProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  if (!explanation) {
    return (
      <div className="mt-4 rounded-lg border border-border bg-surface p-4">
        <p className="text-sm text-ink-muted">
          No detailed explanation available for this result.
        </p>
      </div>
    );
  }

  const hasTermContributions = explanation.term_field_contributions.length > 0;
  const hasSourceMatches = explanation.source_matches && explanation.source_matches.length > 0;
  const hasScoreBreakdown = Object.keys(scoreBreakdown).length > 0;

  return (
    <div className="mt-4 rounded-lg border border-border bg-surface overflow-hidden">
      <button
        type="button"
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full flex items-center justify-between gap-4 p-4 text-left transition-colors hover:bg-surface-hover focus:outline-none focus:ring-2 focus:ring-accent focus:ring-offset-2 focus:ring-offset-surface"
        aria-expanded={isExpanded}
      >
        <div className="flex items-center gap-2">
          <Sparkles size={16} className="text-accent" aria-hidden />
          <span className="font-medium text-ink">Explanation</span>
          {(hasTermContributions || hasSourceMatches || hasScoreBreakdown) && (
            <span className="flex items-center justify-center rounded-full bg-accent-subtle px-2 py-0.5 text-[10px] font-medium text-accent">
              {[
                ...(hasTermContributions ? [explanation.term_field_contributions.length] : []),
                ...(hasSourceMatches ? [explanation.source_matches!.length] : []),
                ...(hasScoreBreakdown ? [1] : []),
              ].reduce((a, b) => a + b, 0)} details
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {isExpanded ? (
            <ChevronUp size={16} className="text-ink-muted" aria-hidden />
          ) : (
            <ChevronDown size={16} className="text-ink-muted" aria-hidden />
          )}
        </div>
      </button>

      {isExpanded && (
        <div className="border-t border-border p-4 space-y-4 animate-slide-down">
          {hasTermContributions && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Target size={14} className="text-accent" aria-hidden />
                Why this matched
              </h4>
              <div className="space-y-2">
                {explanation.term_field_contributions.map((contrib, index) => (
                  <div
                    key={index}
                    className="flex items-center gap-3 rounded-lg border border-border bg-canvas p-3"
                  >
                    <div className="flex items-center justify-center w-8 h-8 rounded-full bg-accent-subtle text-accent">
                      <span className="text-[10px] font-mono">{contrib.points}</span>
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-ink">
                        <span className="font-medium">{formatField(contrib.field)}</span>{" "}
                        matched <span className="font-medium">&ldquo;{contrib.term}&rdquo;</span> as{" "}
                        <span className={cn("font-medium", getMatchTypeColor(contrib.match_type))}>
                          {formatMatchType(contrib.match_type)}
                        </span>
                      </p>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        Contributed {contrib.points} point{contrib.points !== 1 ? "s" : ""} to relevance score
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {hasScoreBreakdown && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Trophy size={14} className="text-amber" aria-hidden />
                Score breakdown
              </h4>
              <div className="space-y-2">
                {Object.entries(scoreBreakdown).map(([key, value]) => (
                  <div
                    key={key}
                    className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium capitalize text-ink">{key.replace(/_/g, " ")}</span>
                    </div>
                    <div className="flex items-center gap-2 text-right">
                      <span className="text-sm font-mono text-accent">{value}</span>
                      <span className="text-[10px] text-ink-muted">points</span>
                    </div>
                  </div>
                ))}
                <div className="flex items-center justify-between rounded-lg bg-accent-subtle/50 px-3 py-2 text-sm font-medium">
                  <span className="text-ink">Total relevance</span>
                  <span className="font-mono text-accent">
                    {Object.values(scoreBreakdown).reduce((a, b) => a + b, 0)}
                  </span>
                </div>
              </div>
            </section>
          )}

          {explanation.ranking_factors && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Trophy size={14} className="text-blue" aria-hidden />
                Ranking factors
              </h4>
              <div className="space-y-2">
                {Object.entries(explanation.ranking_factors).map(([key, value]) => {
                  const factorInfo = RANKING_FACTOR_LABELS[key];
                  if (!factorInfo || value === null) return null;
                  return (
                    <div
                      key={key}
                      className="flex items-start gap-3 rounded-lg border border-border bg-canvas p-3"
                    >
                      <div className="flex items-center justify-center w-8 h-8 rounded-full bg-blue-subtle text-blue">
                        {key === "relevance_score" ? (
                          <Target size={12} />
                        ) : key === "type_priority" ? (
                          <Trophy size={12} />
                        ) : key === "trust_level" ? (
                          <Sparkles size={12} />
                        ) : (
                          <Globe size={12} />
                        )}
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-ink">{factorInfo.label}</p>
                        <p className="mt-0.5 text-xs text-ink-muted">{factorInfo.description}</p>
                        <p className="mt-1 text-sm font-mono text-blue">Value: {value}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {explanation.trust && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Sparkles size={14} className="text-violet" aria-hidden />
                Trust & verification
              </h4>
              <div className="space-y-2">
                <div className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-ink">Trust level</span>
                  </div>
                  <div className="flex items-center gap-2 text-right">
                    <span className="text-sm font-mono text-violet">{explanation.trust.level.replace("_", " ")}</span>
                    <span className="text-[10px] text-ink-muted">(score: {explanation.trust.score})</span>
                  </div>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-ink">Trust score</span>
                  </div>
                  <div className="flex items-center gap-2 text-right">
                    <span className="text-sm font-mono text-violet">{explanation.trust.score}</span>
                  </div>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-ink">Role in ranking</span>
                  </div>
                  <div className="flex items-center gap-2 text-right">
                    <span className="text-sm font-medium text-ink-muted capitalize">{explanation.trust.role_in_ranking.replace(/_/g, " ")}</span>
                  </div>
                </div>
                <p className="text-xs text-ink-muted">{explanation.trust.note}</p>
              </div>
            </section>
          )}

          {hasSourceMatches && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Globe size={14} className="text-amber" aria-hidden />
                External source matches
              </h4>
              <div className="space-y-2">
                {explanation.source_matches!.map((match, index) => (
                  <div
                    key={index}
                    className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3"
                  >
                    <div className="flex items-center gap-2">
                      <FileText size={14} className="text-amber" aria-hidden />
                      <span className="text-sm font-medium capitalize text-ink">{match.field}</span>
                    </div>
                    <div className="flex items-center gap-2 text-right">
                      <span className="text-sm font-mono text-amber">{match.matched_terms.join(", ")}</span>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {(sourceProvider || sourceUrl) && sourceType === "external" && (
            <section>
              <h4 className="flex items-center gap-2 mb-3 text-sm font-medium text-ink-muted">
                <Globe size={14} className="text-amber" aria-hidden />
                Source provenance
              </h4>
              <div className="space-y-2">
                {sourceProvider && (
                  <div className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-ink">Provider</span>
                    </div>
                    <div className="flex items-center gap-2 text-right">
                      <span className="text-sm font-mono text-amber">{sourceProvider}</span>
                    </div>
                  </div>
                )}
                {sourceUrl && (
                  <div className="flex items-center justify-between rounded-lg border border-border bg-canvas p-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-sm font-medium text-ink">Source URL</span>
                    </div>
                    <div className="flex items-center gap-2 text-right min-w-0">
                      <a
                        href={sourceUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-sm text-amber underline hover:text-accent truncate max-w-xs"
                      >
                        {sourceUrl}
                      </a>
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}