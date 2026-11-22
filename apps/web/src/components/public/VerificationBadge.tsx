import { VERIFICATION_LEVEL_LABELS, type VerificationLevel } from "@platform/shared-types";
import { Award, Building2, Factory, MailCheck, Shield, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/cn";

const LEVEL_STYLES: Record<VerificationLevel, { classes: string; icon: LucideIcon }> = {
  unverified: {
    classes: "border-border-strong bg-surface text-level-unverified",
    icon: Shield,
  },
  email_verified: {
    classes: "border-accent/25 bg-accent-subtle text-level-email",
    icon: MailCheck,
  },
  business_verified: {
    classes: "border-indigo/30 bg-surface text-level-business",
    icon: Building2,
  },
  factory_verified: {
    classes: "border-violet/30 bg-surface text-level-factory",
    icon: Factory,
  },
  premium_verified: {
    classes: "border-warning/30 bg-warning-subtle text-level-premium",
    icon: Award,
  },
};

export interface VerificationBadgeProps {
  level: VerificationLevel;
  percentage?: number | null;
  showPercentage?: boolean;
  className?: string;
}

export function VerificationBadge({
  level,
  percentage,
  showPercentage = true,
  className,
}: VerificationBadgeProps) {
  const style = LEVEL_STYLES[level] ?? LEVEL_STYLES.unverified;
  const Icon = style.icon;
  const label = VERIFICATION_LEVEL_LABELS[level] ?? VERIFICATION_LEVEL_LABELS.unverified;
  const clampedPct =
    typeof percentage === "number" && Number.isFinite(percentage)
      ? Math.max(0, Math.min(100, Math.round(percentage)))
      : null;

  return (
    <span
      data-verification-level={level}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        style.classes,
        className
      )}
    >
      <Icon size={12} aria-hidden />
      <span>{label}</span>
      {showPercentage && clampedPct !== null && (
        <span className="font-mono text-[11px] tabular-nums opacity-85">{clampedPct}%</span>
      )}
    </span>
  );
}
