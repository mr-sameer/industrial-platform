import { ArrowRight } from "lucide-react";
import Link from "next/link";

const PILLARS = [
  {
    eyebrow: "01 · Search-First",
    title: "Ask directly, skip the directory maze",
    description:
      "Start with a part name, standard, capability, or sourcing goal rather than navigating fragmented supplier categories.",
  },
  {
    eyebrow: "02 · Evidence Discipline",
    title: "Verification separate from observation",
    description:
      "Observed, extracted, self-reported, and independently verified records stay distinct with clear source citations.",
  },
  {
    eyebrow: "03 · Structured Fit",
    title: "From broad discovery to technical match",
    description:
      "Move cleanly from live search results into requirement criteria checking and side-by-side company evaluation.",
  },
] as const;

export function WhyForgeX() {
  return (
    <section className="border-t border-border bg-surface px-4 py-20 text-ink sm:px-6 lg:py-24">
      <div className="mx-auto max-w-6xl space-y-14">
        <div className="grid gap-8 md:grid-cols-3">
          {PILLARS.map((pillar) => (
            <div key={pillar.eyebrow} className="border-t-2 border-border-strong pt-5">
              <p className="font-mono text-xs font-medium text-accent">{pillar.eyebrow}</p>
              <h3 className="mt-2.5 font-display text-lg font-semibold text-ink">{pillar.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-muted">{pillar.description}</p>
            </div>
          ))}
        </div>

        <div className="flex flex-col justify-between gap-6 rounded-2xl border border-studio-border bg-studio px-6 py-8 text-ink-inverse sm:flex-row sm:items-center sm:px-10 sm:py-10">
          <div className="max-w-xl">
            <h2 className="font-display text-xl font-semibold tracking-tight sm:text-2xl">
              Ready to search or verify your industrial presence?
            </h2>
            <p className="mt-2 text-sm text-ink-inverse-muted">
              Query suppliers freely with Discovery, or register to verify capabilities, documents,
              and product specifications.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/discover"
              className="inline-flex items-center gap-1.5 rounded-md bg-accent px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
            >
              <span>Search Discovery</span>
              <ArrowRight size={14} aria-hidden />
            </Link>
            <Link
              href="/register"
              className="inline-flex items-center rounded-md border border-studio-border bg-studio-surface px-4 py-2 text-sm font-medium text-ink-inverse transition-colors hover:border-accent"
            >
              List your company
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
