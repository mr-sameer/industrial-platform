"use client";

import { Loader2, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";

import { RazemindIcon, RazemindWordmark } from "@/components/RazemindLogo";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { isPreviewBackendDisconnected } from "@/lib/conversations";

export default function LoginPage() {
  const { login } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewDisconnected, setPreviewDisconnected] = useState(
    process.env.NEXT_PUBLIC_PREVIEW_BACKEND_UNCONNECTED === "true"
  );

  useEffect(() => {
    setPreviewDisconnected(isPreviewBackendDisconnected());
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isPreviewBackendDisconnected()) {
      setError(
        "Authentication is unavailable in frontend preview mode until the shared HTTPS FastAPI backend is connected."
      );
      return;
    }
    if (!email.trim() || !password) return;
    setError(null);
    setSubmitting(true);
    const res = await login({ email: email.trim(), password });
    setSubmitting(false);
    if (res.ok) {
      router.push("/");
    } else {
      setError(res.message);
    }
  };

  return (
    <main className="relative flex min-h-screen items-center justify-center bg-[var(--rm-bg-sidebar)] px-4 py-8 text-[var(--rm-text-primary)] transition-colors duration-150">
      <div className="absolute right-4 top-4">
        <button
          type="button"
          onClick={toggleTheme}
          aria-label={
            theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
          }
          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] text-[var(--rm-text-secondary)] shadow-[var(--rm-shadow-card)] transition hover:bg-[var(--rm-bg-card-hover)] hover:text-[var(--rm-text-primary)]"
        >
          {theme === "dark" ? (
            <Sun className="h-4 w-4" />
          ) : (
            <Moon className="h-4 w-4" />
          )}
        </button>
      </div>

      <div className="w-full max-w-sm rounded-2xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] p-7 shadow-[var(--rm-shadow-composer)]">
        <div className="mb-6 flex flex-col items-center text-center">
          <RazemindIcon size={44} variant="auto" />
          <div className="mt-3.5">
            <RazemindWordmark height={24} />
          </div>
          <h1 className="mt-3 font-heading text-lg font-bold tracking-tight text-[var(--rm-text-primary)]">
            Sign in to your workspace
          </h1>
          <p className="mt-1 text-xs text-[var(--rm-text-muted)]">
            Industrial &amp; Company Intelligence
          </p>
        </div>

        {previewDisconnected && (
          <div
            role="status"
            className="mb-4 rounded-xl border border-[var(--rm-status-warning-border)] bg-[var(--rm-status-warning-bg)] px-3.5 py-2.5 text-xs text-[var(--rm-status-warning-text)]"
          >
            <span className="font-heading font-semibold">Preview Mode:</span>{" "}
            Sign-in is unavailable until the shared HTTPS backend is connected.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-[var(--rm-status-error-border)] bg-[var(--rm-status-error-bg)] px-3.5 py-2.5 text-xs text-[var(--rm-status-error-text)]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="email"
              className="mb-1.5 block text-xs font-medium text-[var(--rm-text-secondary)]"
            >
              Work email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-canvas)] px-3.5 py-2.5 text-sm text-[var(--rm-text-primary)] placeholder:text-[var(--rm-text-muted)] transition focus:border-[var(--rm-border-focus)] focus:outline-none focus:ring-4 focus:ring-[var(--rm-focus-ring)]"
              placeholder="you@company.com"
            />
          </div>

          <div>
            <label
              htmlFor="password"
              className="mb-1.5 block text-xs font-medium text-[var(--rm-text-secondary)]"
            >
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-canvas)] px-3.5 py-2.5 text-sm text-[var(--rm-text-primary)] placeholder:text-[var(--rm-text-muted)] transition focus:border-[var(--rm-border-focus)] focus:outline-none focus:ring-4 focus:ring-[var(--rm-focus-ring)]"
              placeholder="••••••••"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[var(--rm-accent-primary)] px-4 py-2.5 font-heading text-sm font-semibold text-[var(--rm-text-on-accent)] transition hover:bg-[var(--rm-accent-primary-hover)] disabled:opacity-50"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            Sign in
          </button>
        </form>

        <div className="mt-5 flex items-center justify-between text-xs text-[var(--rm-text-muted)]">
          <Link
            href="/"
            className="transition hover:text-[var(--rm-text-primary)]"
          >
            Continue as guest
          </Link>
          <Link
            href="/register"
            className="font-heading font-semibold text-[var(--rm-text-link)] hover:underline"
          >
            Create account
          </Link>
        </div>
      </div>
    </main>
  );
}
