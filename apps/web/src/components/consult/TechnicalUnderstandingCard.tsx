import { AlertTriangle, CheckCircle2 } from "lucide-react";

export interface TechnicalUnderstanding {
  criteria: string[];
  ambiguous: string[];
  unsupported: string[];
  regionalPreference: string[];
}

export function hasTechnicalUnderstandingContent(u: TechnicalUnderstanding): boolean {
  return u.criteria.length > 0 || u.ambiguous.length > 0 || u.unsupported.length > 0 || u.regionalPreference.length > 0;
}

/**
 * Requirement Intelligence V2 — the completeness gate (real buyer
 * validation finding): a buyer's "3 companies match your requirement"
 * headline previously implied the ENTIRE requirement was checked, even
 * when this same understanding object was showing amber warnings for
 * a technical constraint the buyer explicitly stated. The matcher
 * itself was never dishonest — every returned candidate's own
 * signals.criteria only ever lists what it actually checked — but the
 * headline sitting above the results list made no such distinction.
 *
 * `ambiguous` outranks `unsupported` here on purpose: an ambiguous
 * mention means the buyer stated a real, in-schema technical
 * requirement (Flow Rate, Head, Motor Power, Pump Type) that ForgeX
 * simply couldn't parse with confidence — the returned list may or may
 * not actually satisfy it, so the strongest warning applies regardless
 * of how many results came back. `unsupported` means the buyer asked
 * about a concept ForgeX has no specification for at all (material,
 * duty rating) — a known, permanent gap rather than an open question
 * about THIS search's own results, so it gets the softer, still-honest
 * "here's what was actually checked" framing instead of blocking the
 * headline outright.
 */
export type MatchCompletenessState = "fully_evaluated" | "partially_evaluated" | "cannot_safely_qualify";

/**
 * Requirement Intelligence V3 — names the three completeness states
 * explicitly (previously implicit inside describeMatchCompleteness's
 * own if/else) so "what was actually checked" is a real, distinct
 * concept the rest of the app can reason about, not just wording.
 */
export function assessMatchCompleteness(understanding: TechnicalUnderstanding): MatchCompletenessState {
  if (understanding.ambiguous.length > 0) return "cannot_safely_qualify";
  if (understanding.unsupported.length > 0) return "partially_evaluated";
  return "fully_evaluated";
}

export function describeMatchCompleteness(matchCount: number, understanding: TechnicalUnderstanding): string {
  switch (assessMatchCompleteness(understanding)) {
    case "cannot_safely_qualify":
      return "ForgeX cannot safely qualify suppliers yet because some technical requirements could not be verified.";
    case "partially_evaluated":
      return `${matchCount} products match the criteria ForgeX could verify — some parts of your requirement aren't tracked yet.`;
    case "fully_evaluated":
      // Unchanged from the pre-existing, already-tested copy (never
      // grammar-corrected to "1 company matches" here) — this branch is
      // reached only when nothing ambiguous/unsupported was found, so
      // it's exactly the same "N companies match your requirement."
      // string the page always rendered before this gate existed.
      return `${matchCount} companies match your requirement.`;
  }
}

/**
 * The technical-criteria half of "what ForgeX understood" — see
 * RequirementCard for the intent/product/country/certification half.
 * Split into its own card because these fields are only knowable once
 * a category has resolved and its real specifications are fetched (see
 * consult/page.tsx's handleSearch), unlike RequirementCard's fields,
 * which are all known before "Search now" is ever clicked.
 *
 * Real buyer pilot finding this exists to fix: a buyer's explicit
 * "Flow rate: minimum 15 m3/hr" / "Head: at least 150 m" / "Motor
 * power: should not exceed 15 kW" were silently dropped by the old,
 * narrower extractor with zero indication anywhere in the UI — the
 * buyer had no way to know their stated hard requirements never
 * reached the matcher. Every row here is either a green check (a real
 * criterion that reached the backend) or an amber warning (something
 * the buyer said that did NOT reach the backend, and why) — never a
 * silent gap.
 */
export function TechnicalUnderstandingCard({ understanding }: { understanding: TechnicalUnderstanding }) {
  const { criteria, ambiguous, unsupported, regionalPreference } = understanding;
  if (!hasTechnicalUnderstandingContent(understanding)) return null;

  return (
    <div className="rounded-xl border border-border bg-canvas p-5 shadow-popover">
      <h3 className="mb-3 text-sm font-semibold text-ink">ForgeX understood</h3>
      <div className="flex flex-col gap-2">
        {criteria.map((line) => (
          <div key={line} className="flex items-start gap-1.5 text-sm text-ink">
            <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-success" aria-hidden />
            <span>{line}</span>
          </div>
        ))}
        {regionalPreference.length > 0 && (
          <div className="flex items-start gap-1.5 text-sm text-ink-muted">
            <AlertTriangle size={13} className="mt-0.5 shrink-0 text-warning" aria-hidden />
            <span>
              Regional preference noted: {regionalPreference.join(", ")} — not applied as a filter yet, since ForgeX
              only matches on a single country/state/city today.
            </span>
          </div>
        )}
        {ambiguous.map((line) => (
          <div key={line} className="flex items-start gap-1.5 text-sm text-ink-muted">
            <AlertTriangle size={13} className="mt-0.5 shrink-0 text-warning" aria-hidden />
            <span>{line}</span>
          </div>
        ))}
        {unsupported.map((label) => (
          <div key={label} className="flex items-start gap-1.5 text-sm text-ink-muted">
            <AlertTriangle size={13} className="mt-0.5 shrink-0 text-warning" aria-hidden />
            <span>{label} requirement is not currently matchable — ForgeX doesn&apos;t track this yet.</span>
          </div>
        ))}
      </div>
    </div>
  );
}
