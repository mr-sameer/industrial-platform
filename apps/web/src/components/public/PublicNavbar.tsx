"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { BookmarkCheck, Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Avatar } from "@/components/ui/Avatar";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/cn";

export interface PublicNavItem {
  href: string;
  label: string;
}

export const PUBLIC_NAV_ITEMS: readonly PublicNavItem[] = [
  { href: "/", label: "Home" },
  { href: "/intelligence", label: "Intelligence" },
  { href: "/explore", label: "Explore" },
  { href: "/research", label: "Research" },
  { href: "/about", label: "About" },
] as const;

export interface PublicNavbarProps {
  variant?: "editorial" | "studio";
  navItems?: readonly PublicNavItem[];
  className?: string;
}

function isNavItemActive(pathname: string | null, href: string): boolean {
  if (!pathname) return false;
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function PublicNavbar({
  variant = "editorial",
  navItems = PUBLIC_NAV_ITEMS,
  className,
}: PublicNavbarProps) {
  const pathname = usePathname();
  const { user, status } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const isStudio = variant === "studio";
  const isAuthenticated = status === "authenticated" && user !== null;
  const signInHref =
    pathname && pathname !== "/" ? `/login?next=${encodeURIComponent(pathname)}` : "/login";

  return (
    <header
      className={cn(
        "sticky top-0 z-40 border-b transition-colors",
        isStudio
          ? "border-studio-border bg-studio text-ink-inverse"
          : "border-border bg-canvas text-ink",
        className
      )}
    >
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
        <div className="flex items-center gap-8">
          <Link
            href="/"
            className={cn(
              "font-display text-lg font-semibold tracking-tight transition-opacity hover:opacity-90",
              isStudio ? "text-ink-inverse" : "text-ink"
            )}
          >
            Forge<span className="text-accent">X</span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden items-center gap-1 md:flex">
            {navItems.map((item) => {
              const active = isNavItemActive(pathname, item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                    isStudio
                      ? active
                        ? "bg-studio-surface text-ink-inverse"
                        : "text-ink-inverse-muted hover:bg-studio-surface hover:text-ink-inverse"
                      : active
                        ? "bg-accent-subtle text-accent-hover"
                        : "text-ink-muted hover:bg-surface hover:text-ink"
                  )}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="hidden items-center gap-2.5 md:flex">
          {isAuthenticated && user ? (
            <>
              <Link
                href="/saved-searches"
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium transition-colors",
                  isStudio
                    ? "border-studio-border text-ink-inverse-muted hover:bg-studio-surface hover:text-ink-inverse"
                    : "border-border-strong text-ink-muted hover:bg-surface hover:text-ink"
                )}
              >
                <BookmarkCheck size={14} aria-hidden />
                <span>Saved</span>
              </Link>
              <Link
                href="/dashboard"
                className="inline-flex items-center rounded-md bg-accent px-3.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
              >
                Workspace
              </Link>
              <div
                className={cn(
                  "flex items-center gap-2 rounded-md border px-2 py-1",
                  isStudio ? "border-studio-border bg-studio-surface" : "border-border bg-surface"
                )}
              >
                <Avatar name={user.full_name} size="sm" />
                <span className="max-w-[9rem] truncate text-xs font-medium">{user.full_name}</span>
              </div>
            </>
          ) : (
            <>
              <Link
                href={signInHref}
                className={cn(
                  "rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                  isStudio
                    ? "text-ink-inverse-muted hover:bg-studio-surface hover:text-ink-inverse"
                    : "text-ink-muted hover:bg-surface hover:text-ink"
                )}
              >
                Sign in
              </Link>
              <Link
                href="/register"
                className="inline-flex items-center rounded-md bg-accent px-3.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
              >
                List company
              </Link>
            </>
          )}
        </div>

        <Dialog.Root open={mobileOpen} onOpenChange={setMobileOpen}>
          <Dialog.Trigger asChild>
            <button
              type="button"
              aria-label="Open navigation menu"
              className={cn(
                "flex h-9 w-9 items-center justify-center rounded-md border transition-colors md:hidden",
                isStudio
                  ? "border-studio-border text-ink-inverse hover:bg-studio-surface"
                  : "border-border-strong text-ink hover:bg-surface"
              )}
            >
              <Menu size={18} aria-hidden />
            </button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50 animate-fade-in md:hidden" />
            <Dialog.Content
              className={cn(
                "fixed inset-y-0 right-0 z-50 flex w-72 max-w-[85vw] flex-col border-l p-5 shadow-dialog animate-slide-in-right md:hidden",
                isStudio
                  ? "border-studio-border bg-studio text-ink-inverse"
                  : "border-border bg-canvas text-ink"
              )}
            >
              <Dialog.Title className="sr-only">Public navigation menu</Dialog.Title>
              <Dialog.Description className="sr-only">
                Navigate ForgeX public discovery pages and account actions.
              </Dialog.Description>
              <div className="flex items-center justify-between border-b pb-4 border-inherit">
                <Link
                  href="/"
                  onClick={() => setMobileOpen(false)}
                  className="font-display text-lg font-semibold tracking-tight"
                >
                  Forge<span className="text-accent">X</span>
                </Link>
                <Dialog.Close asChild>
                  <button
                    type="button"
                    aria-label="Close navigation menu"
                    className={cn(
                      "flex h-8 w-8 items-center justify-center rounded-md transition-colors",
                      isStudio
                        ? "text-ink-inverse-muted hover:bg-studio-surface hover:text-ink-inverse"
                        : "text-ink-muted hover:bg-surface hover:text-ink"
                    )}
                  >
                    <X size={18} aria-hidden />
                  </button>
                </Dialog.Close>
              </div>

              <nav aria-label="Mobile navigation" className="mt-4 flex flex-1 flex-col gap-1">
                {navItems.map((item) => {
                  const active = isNavItemActive(pathname, item.href);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setMobileOpen(false)}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "rounded-md px-3 py-2 text-sm font-medium transition-colors",
                        isStudio
                          ? active
                            ? "bg-studio-surface text-ink-inverse"
                            : "text-ink-inverse-muted hover:bg-studio-surface hover:text-ink-inverse"
                          : active
                            ? "bg-accent-subtle text-accent-hover"
                            : "text-ink-muted hover:bg-surface hover:text-ink"
                      )}
                    >
                      {item.label}
                    </Link>
                  );
                })}
              </nav>

              <div className="mt-4 flex flex-col gap-2 border-t pt-4 border-inherit">
                {isAuthenticated && user ? (
                  <>
                    <div className="flex items-center gap-2 px-1 py-1">
                      <Avatar name={user.full_name} size="sm" />
                      <span className="truncate text-sm font-medium">{user.full_name}</span>
                    </div>
                    <Link
                      href="/saved-searches"
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center justify-center gap-1.5 rounded-md border px-3 py-2 text-sm font-medium transition-colors",
                        isStudio
                          ? "border-studio-border text-ink-inverse hover:bg-studio-surface"
                          : "border-border-strong text-ink hover:bg-surface"
                      )}
                    >
                      <BookmarkCheck size={14} aria-hidden />
                      <span>Saved searches</span>
                    </Link>
                    <Link
                      href="/dashboard"
                      onClick={() => setMobileOpen(false)}
                      className="flex items-center justify-center rounded-md bg-accent px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
                    >
                      Workspace
                    </Link>
                  </>
                ) : (
                  <>
                    <Link
                      href={signInHref}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center justify-center rounded-md border px-3 py-2 text-sm font-medium transition-colors",
                        isStudio
                          ? "border-studio-border text-ink-inverse hover:bg-studio-surface"
                          : "border-border-strong text-ink hover:bg-surface"
                      )}
                    >
                      Sign in
                    </Link>
                    <Link
                      href="/register"
                      onClick={() => setMobileOpen(false)}
                      className="flex items-center justify-center rounded-md bg-accent px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
                    >
                      List company
                    </Link>
                  </>
                )}
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </div>
    </header>
  );
}
