import { AlertCircle, Info, Lock, RotateCw, Search } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";

export interface LoadingSkeletonProps {
  variant?: "cards" | "table" | "list";
  count?: number;
  label?: string;
  className?: string;
}

export function LoadingSkeleton({
  variant = "cards",
  count = 3,
  label = "Loading industrial intelligence…",
  className,
}: LoadingSkeletonProps) {
  const safeCount = Math.max(1, Math.min(12, count));

  return (
    <div role="status" aria-live="polite" className={cn("space-y-3", className)}>
      <span className="sr-only">{label}</span>
      {variant === "table" ? (
        <div className="overflow-hidden rounded-lg border border-border bg-canvas">
          {Array.from({ length: safeCount }).map((_, idx) => (
            <div
              key={idx}
              className="flex items-center gap-4 border-b border-border px-4 py-3 last:border-b-0"
            >
              <div className="h-3.5 w-1/4 animate-pulse rounded bg-surface-hover" />
              <div className="h-3.5 w-1/3 animate-pulse rounded bg-surface" />
              <div className="ml-auto h-3.5 w-20 animate-pulse rounded bg-surface-hover" />
            </div>
          ))}
        </div>
      ) : (
        Array.from({ length: safeCount }).map((_, idx) => (
          <div
            key={idx}
            className={cn(
              "animate-pulse rounded-xl border border-border bg-surface",
              variant === "cards" ? "h-28 p-4" : "h-16 p-3.5"
            )}
          >
            <div className="h-4 w-2/5 rounded bg-surface-hover" />
            <div className="mt-2.5 h-3 w-4/5 rounded bg-canvas" />
            {variant === "cards" && <div className="mt-2 h-3 w-1/2 rounded bg-canvas" />}
          </div>
        ))
      )}
    </div>
  );
}

export interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-xl border border-border bg-surface/60 px-6 py-12 text-center",
        className
      )}
    >
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-border-strong bg-canvas text-ink-muted">
        {icon ?? <Search size={18} aria-hidden />}
      </div>
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {description && <p className="mt-1 max-w-md text-sm text-ink-muted">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}

export function ErrorState({
  title = "Unable to load data",
  message,
  onRetry,
  retryLabel = "Try again",
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        "rounded-xl border border-danger/25 bg-danger-subtle px-5 py-4 text-ink",
        className
      )}
    >
      <div className="flex items-start gap-3">
        <AlertCircle size={18} className="mt-0.5 shrink-0 text-danger" aria-hidden />
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-ink">{title}</h3>
          <p className="mt-1 text-sm text-ink-muted">{message}</p>
          {onRetry && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={onRetry}
              className="mt-3"
            >
              <RotateCw size={13} aria-hidden />
              <span>{retryLabel}</span>
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export interface PartialResultBannerProps {
  title: string;
  description?: string;
  tone?: "warning" | "info";
  action?: ReactNode;
  className?: string;
}

export function PartialResultBanner({
  title,
  description,
  tone = "warning",
  action,
  className,
}: PartialResultBannerProps) {
  const isWarning = tone === "warning";

  return (
    <div
      role="status"
      className={cn(
        "flex flex-col gap-3 rounded-xl border px-4 py-3 sm:flex-row sm:items-center sm:justify-between",
        isWarning
          ? "border-amber/25 bg-amber-subtle text-ink"
          : "border-info/25 bg-info-subtle text-ink",
        className
      )}
    >
      <div className="flex items-start gap-2.5">
        {isWarning ? (
          <AlertCircle size={16} className="mt-0.5 shrink-0 text-amber" aria-hidden />
        ) : (
          <Info size={16} className="mt-0.5 shrink-0 text-info" aria-hidden />
        )}
        <div className="min-w-0">
          <p className="text-sm font-medium text-ink">{title}</p>
          {description && <p className="mt-0.5 text-xs text-ink-muted">{description}</p>}
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

function getSafeNextPath(nextPath?: string): string | null {
  if (!nextPath) return null;
  const trimmed = nextPath.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) {
    return null;
  }
  return trimmed;
}

export interface AuthGateCardProps {
  title: string;
  description: string;
  nextPath?: string;
  signInLabel?: string;
  registerLabel?: string;
  className?: string;
}

export function AuthGateCard({
  title,
  description,
  nextPath,
  signInLabel = "Sign in",
  registerLabel = "Create account",
  className,
}: AuthGateCardProps) {
  const safeNext = getSafeNextPath(nextPath);
  const querySuffix = safeNext ? `?next=${encodeURIComponent(safeNext)}` : "";

  return (
    <div
      className={cn(
        "rounded-xl border border-border-strong bg-surface px-5 py-5 text-ink",
        className
      )}
    >
      <div className="flex items-start gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border-strong bg-canvas text-accent">
          <Lock size={16} aria-hidden />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-ink">{title}</h3>
          <p className="mt-1 text-sm text-ink-muted">{description}</p>
          <div className="mt-4 flex flex-wrap items-center gap-2.5">
            <Button asChild size="sm">
              <Link href={`/login${querySuffix}`}>{signInLabel}</Link>
            </Button>
            <Button asChild variant="secondary" size="sm">
              <Link href={`/register${querySuffix}`}>{registerLabel}</Link>
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
