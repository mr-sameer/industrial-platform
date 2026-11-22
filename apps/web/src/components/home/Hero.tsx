import Link from "next/link";

import { IndustrialNetworkCanvas } from "@/components/home/IndustrialNetworkCanvas";
import { IntelligentSearchComposer } from "@/components/public/IntelligentSearchComposer";

const STARTER_QUERIES = [
  "Stainless steel ball valves",
  "CNC precision machining",
  "Industrial centrifugal pumps",
] as const;

export function Hero() {
  return (
    <section className="relative overflow-hidden bg-studio text-ink-inverse">
      <IndustrialNetworkCanvas />

      <div className="relative mx-auto max-w-4xl px-4 pb-20 pt-16 text-center sm:px-6 sm:pb-28 sm:pt-24 lg:pt-28">
        <div className="inline-flex items-center gap-2 rounded-full border border-studio-border bg-studio-surface px-3 py-1 text-[11px] font-medium uppercase tracking-[0.14em] text-ink-inverse-muted">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden />
          <span>ForgeX Industrial Intelligence Engine</span>
        </div>

        <h1 className="mt-6 font-display text-4xl font-semibold tracking-tight text-ink-inverse sm:text-6xl lg:text-[4.25rem] lg:leading-[1.05]">
          Ask anything about Industry.
        </h1>

        <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-ink-inverse-muted sm:text-lg">
          Search interconnected manufacturers, engineered products, technical specifications, and
          evidence-backed capabilities across industrial supply networks.
        </p>

        <div className="mx-auto mt-9 w-full max-w-2xl text-left">
          <IntelligentSearchComposer
            variant="studio"
            placeholder="Ask about manufacturers, specs, materials, or industrial capabilities…"
          />
        </div>

        <div
          aria-label="Example industrial searches"
          className="mt-7 flex flex-wrap items-center justify-center gap-2"
        >
          <span className="text-xs text-ink-inverse-muted">Explore queries:</span>
          {STARTER_QUERIES.map((sample) => (
            <Link
              key={sample}
              href={`/discover?q=${encodeURIComponent(sample)}`}
              className="rounded-full border border-studio-border bg-studio-surface px-3 py-1 text-xs font-medium text-ink-inverse-muted transition-colors hover:border-accent hover:text-ink-inverse"
            >
              {sample}
            </Link>
          ))}
        </div>
      </div>
    </section>
  );
}
