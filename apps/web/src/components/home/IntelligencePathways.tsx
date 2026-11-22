import { ArrowRight, Compass, Sparkles } from "lucide-react";
import Link from "next/link";

export function IntelligencePathways() {
  return (
    <section
      id="pathways"
      className="border-t border-border bg-surface px-4 py-20 text-ink sm:px-6 lg:py-24"
    >
      <div className="mx-auto max-w-6xl">
        <div className="max-w-2xl">
          <p className="text-xs font-semibold uppercase tracking-[0.12em] text-accent">
            Core Entry Pathways
          </p>
          <h2 className="mt-2 font-display text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
            Instant retrieval or structured requirement matching.
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-muted sm:text-base">
            Move seamlessly between fast industrial search and engineering requirement analysis
            without switching platforms.
          </p>
        </div>

        <div className="mt-10 grid gap-6 md:grid-cols-2">
          <article className="flex flex-col justify-between rounded-2xl border border-border bg-canvas p-6 transition-colors hover:border-border-strong sm:p-8">
            <div>
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-surface text-accent">
                  <Compass size={18} aria-hidden />
                </span>
                <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Search &amp; Retrieval
                </span>
              </div>

              <h3 className="mt-5 font-display text-xl font-semibold text-ink">
                Industrial Discovery
              </h3>
              <p className="mt-2.5 text-sm leading-relaxed text-ink-muted">
                Query across indexed companies, products, categories, manufacturing capabilities, and
                geographic locations with transparent internal coverage and external web leads.
              </p>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-5">
              <Link
                href="/discover"
                className="inline-flex items-center gap-1.5 rounded-md bg-accent px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
              >
                <span>Open Discovery</span>
                <ArrowRight size={14} aria-hidden />
              </Link>
              <Link
                href="/discover?q=hydraulic%20pumps"
                className="text-xs font-medium text-ink-muted transition-colors hover:text-accent"
              >
                Sample: hydraulic pumps
              </Link>
            </div>
          </article>

          <article className="flex flex-col justify-between rounded-2xl border border-border bg-canvas p-6 transition-colors hover:border-border-strong sm:p-8">
            <div>
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-surface text-accent">
                  <Sparkles size={18} aria-hidden />
                </span>
                <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Specification Intelligence
                </span>
              </div>

              <h3 className="mt-5 font-display text-xl font-semibold text-ink">
                Requirement Consultation
              </h3>
              <p className="mt-2.5 text-sm leading-relaxed text-ink-muted">
                Describe quantities, technical criteria, tolerances, and compliance requirements in
                plain language to match qualified suppliers backed by cited evidence.
              </p>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-5">
              <Link
                href="/consult"
                className="inline-flex items-center gap-1.5 rounded-md border border-border-strong bg-canvas px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-surface"
              >
                <span>Start Requirement Matching</span>
                <ArrowRight size={14} aria-hidden />
              </Link>
              <Link
                href="/consult?q=ISO%20certified%20stainless%20steel%20valve%20manufacturer"
                className="text-xs font-medium text-ink-muted transition-colors hover:text-accent"
              >
                Sample: ISO valve sourcing
              </Link>
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}
