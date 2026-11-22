import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

const VARIANT_CLASSES = {
  neutral: "bg-surface text-ink-muted border-border-strong",
  accent: "bg-accent-subtle text-accent-hover border-transparent",
  success: "bg-success-subtle text-success border-transparent",
  warning: "bg-warning-subtle text-warning border-transparent",
  danger: "bg-danger-subtle text-danger border-transparent",
  info: "bg-info-subtle text-info border-transparent",
  amber: "bg-amber-subtle text-amber border-transparent",
  outline: "bg-transparent text-ink border-border-strong",
} as const;

export type BadgeVariant = keyof typeof VARIANT_CLASSES;

export function Badge({
  children,
  variant = "neutral",
  className,
}: {
  children: ReactNode;
  variant?: BadgeVariant;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        VARIANT_CLASSES[variant],
        className
      )}
    >
      {children}
    </span>
  );
}
