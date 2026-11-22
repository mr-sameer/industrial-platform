"use client";

import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/cn";

interface LatticeNode {
  x: number;
  y: number;
  z: number;
  baseSize: number;
  isHub: boolean;
  phase: number;
}

interface LatticeEdge {
  a: number;
  b: number;
  highlighted: boolean;
}

interface SignalPulse {
  edgeIndex: number;
  speed: number;
  offset: number;
}

interface ProjectedPoint {
  x: number;
  y: number;
  scale: number;
  depth: number;
}

function createRng(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state += 0x6d2b79f5;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function buildLattice(nodeCount: number): {
  nodes: LatticeNode[];
  edges: LatticeEdge[];
  pulses: SignalPulse[];
} {
  const rand = createRng(42071);
  const nodes: LatticeNode[] = [];

  for (let i = 0; i < nodeCount; i += 1) {
    const angle = (i / nodeCount) * Math.PI * 2 + rand() * 0.42;
    // Bias nodes into an outer orbital band so center hero copy remains quiet.
    const radius = 0.56 + rand() * 0.56;
    const x = Math.cos(angle) * radius * 1.45;
    const y = Math.sin(angle) * radius * 0.78 + (rand() - 0.5) * 0.25;
    const z = (rand() - 0.5) * 1.25;
    const isHub = i % 7 === 0;
    nodes.push({
      x,
      y,
      z,
      baseSize: isHub ? 2.6 : 1.3 + rand() * 0.9,
      isHub,
      phase: rand() * Math.PI * 2,
    });
  }

  const edges: LatticeEdge[] = [];
  const edgeThreshold = nodeCount <= 24 ? 0.92 : 0.76;

  for (let i = 0; i < nodes.length; i += 1) {
    const ni = nodes[i]!;
    let degree = 0;
    for (let j = i + 1; j < nodes.length; j += 1) {
      if (degree >= 3) break;
      const nj = nodes[j]!;
      const dx = ni.x - nj.x;
      const dy = ni.y - nj.y;
      const dz = ni.z - nj.z;
      const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
      if (dist <= edgeThreshold) {
        edges.push({
          a: i,
          b: j,
          highlighted: ni.isHub || nj.isHub,
        });
        degree += 1;
      }
    }
  }

  const pulses: SignalPulse[] = [];
  const highlightedIndices = edges
    .map((edge, index) => (edge.highlighted ? index : -1))
    .filter((index) => index >= 0);

  const pulsePool = highlightedIndices.length > 0 ? highlightedIndices : edges.map((_, i) => i);
  const pulseCount = Math.min(4, pulsePool.length);
  for (let i = 0; i < pulseCount; i += 1) {
    pulses.push({
      edgeIndex: pulsePool[Math.floor((i * pulsePool.length) / pulseCount)] ?? 0,
      speed: 0.18 + i * 0.04,
      offset: i * 0.27,
    });
  }

  return { nodes, edges, pulses };
}

function projectNode(
  node: LatticeNode,
  cosY: number,
  sinY: number,
  cosX: number,
  sinX: number,
  width: number,
  height: number
): ProjectedPoint {
  const rx = node.x * cosY - node.z * sinY;
  const rz = node.x * sinY + node.z * cosY;
  const ry = node.y * cosX - rz * sinX;
  const rz2 = node.y * sinX + rz * cosX;

  const cameraDist = 3.1;
  const depth = rz2 + cameraDist;
  const scale = cameraDist / Math.max(0.8, depth);
  const spread = Math.min(width, height * 1.35) * 0.48;

  return {
    x: width * 0.5 + rx * spread * scale,
    y: height * 0.5 + ry * spread * scale,
    scale,
    depth,
  };
}

const FALLBACK_NODES = [
  { cx: 140, cy: 130, r: 4, hub: true },
  { cx: 290, cy: 86, r: 2.5, hub: false },
  { cx: 480, cy: 70, r: 4, hub: true },
  { cx: 740, cy: 84, r: 2.5, hub: false },
  { cx: 940, cy: 76, r: 4, hub: true },
  { cx: 1090, cy: 140, r: 3, hub: false },
  { cx: 1040, cy: 360, r: 4, hub: true },
  { cx: 880, cy: 460, r: 3, hub: false },
  { cx: 610, cy: 480, r: 4, hub: true },
  { cx: 340, cy: 465, r: 2.5, hub: false },
  { cx: 150, cy: 375, r: 4, hub: true },
  { cx: 245, cy: 255, r: 2.5, hub: false },
  { cx: 975, cy: 245, r: 2.5, hub: false },
] as const;

const FALLBACK_EDGES: readonly [number, number][] = [
  [0, 1],
  [1, 2],
  [2, 3],
  [3, 4],
  [4, 5],
  [5, 12],
  [12, 6],
  [6, 7],
  [7, 8],
  [8, 9],
  [9, 10],
  [10, 11],
  [11, 0],
  [1, 11],
  [3, 12],
  [7, 12],
  [9, 11],
];

export interface IndustrialNetworkCanvasProps {
  className?: string;
}

export function IndustrialNetworkCanvas({ className }: IndustrialNetworkCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [canvasUnavailable, setCanvasUnavailable] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    let ctx: CanvasRenderingContext2D | null = null;
    try {
      ctx = canvas.getContext("2d");
    } catch {
      ctx = null;
    }
    if (!ctx) {
      setCanvasUnavailable(true);
      return;
    }

    const motionQuery =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : null;
    const finePointer =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(pointer: fine)").matches
        : false;

    let width = Math.max(container.clientWidth || 1024, 320);
    let height = Math.max(container.clientHeight || 560, 420);
    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    let lattice = buildLattice(width < 640 ? 22 : 42);

    const resizeCanvas = () => {
      const nextWidth = Math.max(container.clientWidth || 1024, 320);
      const nextHeight = Math.max(container.clientHeight || 560, 420);
      const bucketChanged = (width < 640) !== (nextWidth < 640);
      width = nextWidth;
      height = nextHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      if (bucketChanged) {
        lattice = buildLattice(width < 640 ? 22 : 42);
      }
    };

    resizeCanvas();

    let isIntersecting = true;
    let isDocumentVisible = typeof document !== "undefined" ? !document.hidden : true;
    let prefersReduced = motionQuery ? motionQuery.matches : false;
    let rafId: number | null = null;
    let startTime = performance.now();
    let pointerX = 0;
    let pointerY = 0;
    let smoothedPointerX = 0;
    let smoothedPointerY = 0;

    const renderFrame = (now: number) => {
      if (!ctx) return;
      const elapsedSeconds = prefersReduced ? 0 : (now - startTime) * 0.001;
      smoothedPointerX += (pointerX - smoothedPointerX) * 0.05;
      smoothedPointerY += (pointerY - smoothedPointerY) * 0.05;

      const rotY = elapsedSeconds * 0.09 + smoothedPointerX * 0.22;
      const rotX = 0.22 + Math.sin(elapsedSeconds * 0.06) * 0.06 + smoothedPointerY * 0.14;
      const cosY = Math.cos(rotY);
      const sinY = Math.sin(rotY);
      const cosX = Math.cos(rotX);
      const sinX = Math.sin(rotX);

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const projected = lattice.nodes.map((node) =>
        projectNode(node, cosY, sinY, cosX, sinX, width, height)
      );

      // Draw structural relationships first
      ctx.lineWidth = 1;
      for (const edge of lattice.edges) {
        const pa = projected[edge.a];
        const pb = projected[edge.b];
        if (!pa || !pb) continue;
        const depthAlpha = Math.max(0.1, Math.min(0.45, (pa.scale + pb.scale) * 0.24));
        ctx.strokeStyle = edge.highlighted
          ? `rgba(47, 111, 238, ${Math.min(0.52, depthAlpha * 1.15).toFixed(3)})`
          : `rgba(148, 163, 184, ${Math.min(0.28, depthAlpha * 0.62).toFixed(3)})`;
        ctx.beginPath();
        ctx.moveTo(pa.x, pa.y);
        ctx.lineTo(pb.x, pb.y);
        ctx.stroke();
      }

      // Travel subtle data signal pulses along highlighted edges
      if (!prefersReduced) {
        for (const pulse of lattice.pulses) {
          const edge = lattice.edges[pulse.edgeIndex];
          if (!edge) continue;
          const pa = projected[edge.a];
          const pb = projected[edge.b];
          if (!pa || !pb) continue;
          const progress = (elapsedSeconds * pulse.speed + pulse.offset) % 1;
          const px = pa.x + (pb.x - pa.x) * progress;
          const py = pa.y + (pb.y - pa.y) * progress;

          ctx.fillStyle = "rgba(96, 165, 250, 0.85)";
          ctx.beginPath();
          ctx.arc(px, py, 1.8, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Draw nodes with gentle depth sizing
      for (let i = 0; i < lattice.nodes.length; i += 1) {
        const node = lattice.nodes[i]!;
        const p = projected[i]!;
        const radius = node.baseSize * p.scale;
        const alpha = Math.max(0.25, Math.min(0.9, p.scale * 0.72));

        if (node.isHub) {
          const halo = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, radius * 5.2);
          halo.addColorStop(0, "rgba(47, 111, 238, 0.38)");
          halo.addColorStop(1, "rgba(47, 111, 238, 0)");
          ctx.fillStyle = halo;
          ctx.beginPath();
          ctx.arc(p.x, p.y, radius * 5.2, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = `rgba(96, 165, 250, ${Math.min(0.95, alpha * 1.05).toFixed(3)})`;
        } else {
          ctx.fillStyle = `rgba(148, 163, 184, ${Math.min(0.75, alpha * 0.8).toFixed(3)})`;
        }

        ctx.beginPath();
        ctx.arc(p.x, p.y, radius, 0, Math.PI * 2);
        ctx.fill();
      }
    };

    const stopLoop = () => {
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    };

    const tick = (now: number) => {
      renderFrame(now);
      if (!prefersReduced && isIntersecting && isDocumentVisible) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = null;
      }
    };

    const syncPlayback = () => {
      if (prefersReduced) {
        stopLoop();
        renderFrame(startTime);
        return;
      }
      if (isIntersecting && isDocumentVisible) {
        if (rafId === null) {
          startTime = performance.now();
          rafId = requestAnimationFrame(tick);
        }
      } else {
        stopLoop();
      }
    };

    syncPlayback();

    const handleVisibility = () => {
      isDocumentVisible = !document.hidden;
      syncPlayback();
    };
    document.addEventListener("visibilitychange", handleVisibility);

    const handleMotionChange = (event: MediaQueryListEvent) => {
      prefersReduced = event.matches;
      syncPlayback();
    };
    motionQuery?.addEventListener?.("change", handleMotionChange);

    const handlePointerMove = (event: PointerEvent) => {
      if (prefersReduced) return;
      const rect = container.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      pointerX = ((event.clientX - rect.left) / rect.width - 0.5) * 2;
      pointerY = ((event.clientY - rect.top) / rect.height - 0.5) * 2;
    };
    if (finePointer) {
      container.addEventListener("pointermove", handlePointerMove, { passive: true });
    }

    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            resizeCanvas();
            if (prefersReduced) renderFrame(startTime);
          })
        : null;
    resizeObserver?.observe(container);

    const handleWindowResize = () => {
      resizeCanvas();
      if (prefersReduced) renderFrame(startTime);
    };
    if (!resizeObserver) {
      window.addEventListener("resize", handleWindowResize);
    }

    const intersectionObserver =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            (entries) => {
              const entry = entries[0];
              isIntersecting = entry ? entry.isIntersecting : true;
              syncPlayback();
            },
            { threshold: 0.05 }
          )
        : null;
    intersectionObserver?.observe(container);

    return () => {
      stopLoop();
      document.removeEventListener("visibilitychange", handleVisibility);
      motionQuery?.removeEventListener?.("change", handleMotionChange);
      if (finePointer) {
        container.removeEventListener("pointermove", handlePointerMove);
      }
      resizeObserver?.disconnect();
      if (!resizeObserver) {
        window.removeEventListener("resize", handleWindowResize);
      }
      intersectionObserver?.disconnect();
    };
  }, []);

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      className={cn("pointer-events-none absolute inset-0 overflow-hidden", className)}
    >
      {/* Subtle architectural blueprint grid */}
      <div
        className="absolute inset-0 opacity-[0.07]"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgba(148, 163, 184, 0.35) 1px, transparent 1px), linear-gradient(to bottom, rgba(148, 163, 184, 0.35) 1px, transparent 1px)",
          backgroundSize: "56px 56px",
        }}
      />

      {canvasUnavailable ? (
        <svg
          viewBox="0 0 1200 560"
          preserveAspectRatio="xMidYMid slice"
          className="absolute inset-0 h-full w-full opacity-75"
        >
          {FALLBACK_EDGES.map(([aIdx, bIdx]) => {
            const a = FALLBACK_NODES[aIdx];
            const b = FALLBACK_NODES[bIdx];
            if (!a || !b) return null;
            return (
              <line
                key={`${aIdx}-${bIdx}`}
                x1={a.cx}
                y1={a.cy}
                x2={b.cx}
                y2={b.cy}
                stroke={a.hub || b.hub ? "rgba(47, 111, 238, 0.35)" : "rgba(148, 163, 184, 0.2)"}
                strokeWidth="1"
              />
            );
          })}
          {FALLBACK_NODES.map((node, index) => (
            <circle
              key={index}
              cx={node.cx}
              cy={node.cy}
              r={node.r}
              fill={node.hub ? "#2f6fee" : "#94a3b8"}
              fillOpacity={node.hub ? 0.78 : 0.45}
            />
          ))}
        </svg>
      ) : (
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
      )}

      {/* Center quiet-zone scrim so headline & search remain unmistakable */}
      <div
        className="absolute inset-0"
        style={{
          background:
            "radial-gradient(ellipse 50% 44% at 50% 45%, rgba(7, 13, 25, 0.86) 0%, rgba(7, 13, 25, 0.36) 62%, rgba(7, 13, 25, 0) 100%)",
        }}
      />
    </div>
  );
}
