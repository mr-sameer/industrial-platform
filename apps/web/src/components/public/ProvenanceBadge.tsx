import {
  AlertTriangle,
  Clock,
  Cpu,
  Eye,
  FileText,
  Globe,
  HelpCircle,
  ShieldCheck,
  XCircle,
  type LucideIcon,
} from "lucide-react";

import { cn } from "@/lib/cn";
import type { ProvenanceStatus } from "@/types/api-extensions";

export type ProvenanceBadgeStatus = ProvenanceStatus | "external_unverified" | "unknown";

interface ProvenanceStyle {
  label: string;
  description: string;
  classes: string;
  icon: LucideIcon;
}

const PROVENANCE_CONFIG: Record<ProvenanceBadgeStatus, ProvenanceStyle> = {
  verified: {
    label: "Verified",
    description: "Independently verified through ForgeX review.",
    classes: "bg-success-subtle text-success border-success/20",
    icon: ShieldCheck,
  },
  observed: {
    label: "Observed",
    description: "Directly observed from source material (not verified).",
    classes: "bg-info-subtle text-info border-info/20",
    icon: Eye,
  },
  extracted: {
    label: "Extracted",
    description: "Structured extraction from source material (not verified).",
    classes: "bg-blue-subtle text-blue border-blue/20",
    icon: Cpu,
  },
  claimed: {
    label: "Self-reported",
    description: "Submitted directly by the company (not independently verified).",
    classes: "bg-amber-subtle text-amber border-amber/20",
    icon: FileText,
  },
  under_review: {
    label: "Under review",
    description: "Queued for verification review.",
    classes: "bg-warning-subtle text-warning border-warning/20",
    icon: Clock,
  },
  rejected: {
    label: "Rejected",
    description: "Rejected during verification review.",
    classes: "bg-danger-subtle text-danger border-danger/20",
    icon: XCircle,
  },
  expired: {
    label: "Expired",
    description: "Supporting evidence has expired and requires renewal.",
    classes: "bg-warning-subtle text-warning border-warning/20",
    icon: AlertTriangle,
  },
  external_unverified: {
    label: "External · Unverified",
    description: "External web result not yet reviewed or verified on ForgeX.",
    classes: "bg-amber-subtle text-amber border-amber/20",
    icon: Globe,
  },
  unknown: {
    label: "Unverified",
    description: "Provenance status unavailable.",
    classes: "bg-surface text-ink-muted border-border-strong",
    icon: HelpCircle,
  },
};

export interface ProvenanceBadgeProps {
  status: ProvenanceBadgeStatus;
  compact?: boolean;
  className?: string;
}

/**
 * Renders honest provenance attribution without collapsing observed,
 * extracted, claimed, or external records into verified state.
 */
export function ProvenanceBadge({
  status,
  compact = false,
  className,
}: ProvenanceBadgeProps) {
  const config = PROVENANCE_CONFIG[status] ?? PROVENANCE_CONFIG.unknown;
  const Icon = config.icon;

  return (
    <span
      data-provenance-status={status}
      title={config.description}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border font-medium",
        compact ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-0.5 text-xs",
        config.classes,
        className
      )}
    >
      <Icon size={compact ? 11 : 12} aria-hidden />
      <span>{config.label}</span>
    </span>
  );
}
