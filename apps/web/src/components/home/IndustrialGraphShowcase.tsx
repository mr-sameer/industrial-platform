"use client";

import { Building2, Cpu, Package, ShieldCheck, type LucideIcon } from "lucide-react";
import { useState, type KeyboardEvent } from "react";

import { ProvenanceBadge } from "@/components/public/ProvenanceBadge";
import { cn } from "@/lib/cn";

type GraphLayerId = "companies" | "products" | "capabilities" | "evidence";

interface GraphLayer {
  id: GraphLayerId;
  title: string;
  shortLabel: string;
  icon: LucideIcon;
  summary: string;
  connectedTo: readonly string[];
  modeledFields: readonly string[];
}

const GRAPH_LAYERS: readonly GraphLayer[] = [
  {
    id: "companies",
    title: "Manufacturers & Suppliers",
    shortLabel: "Companies",
    icon: Building2,
    summary:
      "Verified business profiles indexed by role, operating geography, export readiness, and multi-tier verification standing.",
    connectedTo: ["Products & Offerings", "Manufacturing Capabilities", "Verification Records"],
    modeledFields: ["Company slug & identity", "Operating city / state / country", "Multi-tier verification score"],
  },
  {
    id: "products",
    title: "Products & Specifications",
    shortLabel: "Products",
    icon: Package,
    summary:
      "Structured component records mapped into deep industrial taxonomies with unit-typed physical specifications and active supplier offerings.",
    connectedTo: ["Manufacturers & Suppliers", "Category Taxonomy", "Attribute Evidence"],
    modeledFields: ["Hierarchical category path", "Typed specs & units", "Offering MOQ, lead time & capacity"],
  },
  {
    id: "capabilities",
    title: "Industrial Capabilities",
    shortLabel: "Capabilities",
    icon: Cpu,
    summary:
      "Production processes, tolerance disciplines, certifications, and commercial roles linked directly into filtered Discovery and matching.",
    connectedTo: ["Manufacturers & Suppliers", "Products & Specifications", "Requirement Criteria"],
    modeledFields: ["Process & role classification", "Capability vocabulary IDs", "Requirement-to-offering fit"],
  },
  {
    id: "evidence",
    title: "Evidence & Provenance",
    shortLabel: "Evidence",
    icon: ShieldCheck,
    summary:
      "Every attribute retains source origin, extraction method, confidence score, and review status without collapsing claims into verified facts.",
    connectedTo: ["Source Registry", "Raw Observations", "Conflict Resolution Queue"],
    modeledFields: ["Observed / Extracted / Claimed / Verified", "Reliability-weighted source citations", "Explicit open conflict tracking"],
  },
];

const NODE_COORDINATES: Record<GraphLayerId, { cx: number; cy: number }> = {
  companies: { cx: 120, cy: 76 },
  products: { cx: 400, cy: 76 },
  capabilities: { cx: 120, cy: 184 },
  evidence: { cx: 400, cy: 184 },
};

const GRAPH_CONNECTIONS: readonly [GraphLayerId, GraphLayerId][] = [
  ["companies", "products"],
  ["companies", "capabilities"],
  ["companies", "evidence"],
  ["products", "capabilities"],
  ["products", "evidence"],
  ["capabilities", "evidence"],
];

export function IndustrialGraphShowcase() {
  const [activeId, setActiveId] = useState<GraphLayerId>("companies");
  const activeLayer = GRAPH_LAYERS.find((layer) => layer.id === activeId) ?? GRAPH_LAYERS[0]!;

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      nextIndex = (index + 1) % GRAPH_LAYERS.length;
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      nextIndex = (index - 1 + GRAPH_LAYERS.length) % GRAPH_LAYERS.length;
    }
    if (nextIndex === null) return;
    event.preventDefault();
    const nextLayer = GRAPH_LAYERS[nextIndex];
    if (nextLayer) {
      setActiveId(nextLayer.id);
    }
  }

  return (
    <section
      id="industrial-graph"
      className="border-t border-border bg-canvas px-4 py-20 text-ink sm:px-6 lg:py-24"
    >
      <div className="mx-auto max-w-6xl">
        <div className="max-w-2xl">
          <p className="text-xs font-semibold uppercase tracking-[0.12em] text-accent">
            Connected Industrial Graph
          </p>
          <h2 className="mt-2 font-display text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
            How ForgeX links supply, specifications, and proof.
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-muted sm:text-base">
            Explore how manufacturers, product parameters, industrial capabilities, and field-level
            provenance resolve into one navigable intelligence model.
          </p>
        </div>

        <div className="mt-10 grid gap-8 lg:grid-cols-12 lg:items-start">
          <div
            role="tablist"
            aria-label="Industrial graph layers"
            className="flex flex-col gap-2.5 lg:col-span-5"
          >
            {GRAPH_LAYERS.map((layer, index) => {
              const Icon = layer.icon;
              const selected = layer.id === activeId;
              return (
                <button
                  key={layer.id}
                  id={`graph-tab-${layer.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls={`graph-panel-${layer.id}`}
                  onClick={() => setActiveId(layer.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, index)}
                  className={cn(
                    "flex w-full items-start gap-3.5 rounded-xl border px-4 py-3.5 text-left transition-all",
                    selected
                      ? "border-accent bg-accent-subtle shadow-sm"
                      : "border-border bg-surface hover:border-border-strong"
                  )}
                >
                  <span
                    className={cn(
                      "mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border",
                      selected
                        ? "border-accent bg-accent text-white"
                        : "border-border bg-canvas text-ink-muted"
                    )}
                  >
                    <Icon size={16} aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-ink">{layer.title}</p>
                    <p className="mt-1 text-xs leading-relaxed text-ink-muted">{layer.summary}</p>
                  </div>
                </button>
              );
            })}
          </div>

          <div
            id={`graph-panel-${activeLayer.id}`}
            role="tabpanel"
            aria-labelledby={`graph-tab-${activeLayer.id}`}
            className="rounded-2xl border border-border bg-surface p-5 sm:p-7 lg:col-span-7"
          >
            <div className="overflow-hidden rounded-xl border border-border bg-canvas p-3 sm:p-4">
              <svg
                viewBox="0 0 520 260"
                role="img"
                aria-label={`Architectural relationship schematic highlighting ${activeLayer.title}`}
                className="h-auto w-full"
              >
                {GRAPH_CONNECTIONS.map(([from, to]) => {
                  const p1 = NODE_COORDINATES[from];
                  const p2 = NODE_COORDINATES[to];
                  const isEdgeActive = from === activeId || to === activeId;
                  return (
                    <line
                      key={`${from}-${to}`}
                      x1={p1.cx}
                      y1={p1.cy}
                      x2={p2.cx}
                      y2={p2.cy}
                      stroke={isEdgeActive ? "#2f6fee" : "#d1d5db"}
                      strokeWidth={isEdgeActive ? 2 : 1.25}
                      strokeDasharray={isEdgeActive ? undefined : "4 4"}
                    />
                  );
                })}

                {GRAPH_LAYERS.map((layer) => {
                  const pos = NODE_COORDINATES[layer.id];
                  const isNodeActive = layer.id === activeId;
                  return (
                    <g key={layer.id}>
                      {isNodeActive && (
                        <rect
                          x={pos.cx - 88}
                          y={pos.cy - 28}
                          width={176}
                          height={56}
                          rx={12}
                          fill="rgba(47, 111, 238, 0.08)"
                        />
                      )}
                      <rect
                        x={pos.cx - 82}
                        y={pos.cy - 22}
                        width={164}
                        height={44}
                        rx={10}
                        fill={isNodeActive ? "#0b1220" : "#f7f8fa"}
                        stroke={isNodeActive ? "#2f6fee" : "#d1d5db"}
                        strokeWidth={isNodeActive ? 1.75 : 1}
                      />
                      <circle
                        cx={pos.cx - 60}
                        cy={pos.cy}
                        r={4.5}
                        fill={isNodeActive ? "#2f6fee" : "#9aa3b2"}
                      />
                      <text
                        x={pos.cx - 46}
                        y={pos.cy + 4}
                        fontSize="12"
                        fontWeight="600"
                        fill={isNodeActive ? "#f7f8fa" : "#0b1220"}
                      >
                        {layer.shortLabel}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>

            <div className="mt-5 grid gap-4 sm:grid-cols-2">
              <div className="rounded-xl border border-border bg-canvas p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                  Modeled structure
                </p>
                <ul className="mt-2.5 space-y-1.5 text-xs text-ink-muted">
                  {activeLayer.modeledFields.map((field) => (
                    <li key={field} className="flex items-center gap-2">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden />
                      <span>{field}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="rounded-xl border border-border bg-canvas p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                  Direct graph links
                </p>
                <ul className="mt-2.5 space-y-1.5 text-xs text-ink-muted">
                  {activeLayer.connectedTo.map((target) => (
                    <li key={target} className="flex items-center gap-2">
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-border-strong" aria-hidden />
                      <span>{target}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-4">
              <span className="text-xs font-medium text-ink-muted">Evidence discipline:</span>
              <ProvenanceBadge status="verified" compact />
              <ProvenanceBadge status="observed" compact />
              <ProvenanceBadge status="extracted" compact />
              <ProvenanceBadge status="claimed" compact />
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
