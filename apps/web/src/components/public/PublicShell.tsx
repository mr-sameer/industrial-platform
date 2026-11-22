import type { ReactNode } from "react";

import { PublicFooter, type PublicFooterGroup } from "@/components/public/PublicFooter";
import { PublicNavbar, type PublicNavItem } from "@/components/public/PublicNavbar";
import { cn } from "@/lib/cn";

export interface PublicShellProps {
  children: ReactNode;
  variant?: "editorial" | "studio";
  navItems?: readonly PublicNavItem[];
  footerGroups?: readonly PublicFooterGroup[];
  mainClassName?: string;
}

export function PublicShell({
  children,
  variant = "editorial",
  navItems,
  footerGroups,
  mainClassName,
}: PublicShellProps) {
  const isStudio = variant === "studio";

  return (
    <div
      className={cn(
        "flex min-h-screen flex-col",
        isStudio ? "bg-studio text-ink-inverse" : "bg-canvas text-ink"
      )}
    >
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-accent focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-white"
      >
        Skip to main content
      </a>
      <PublicNavbar variant={variant} navItems={navItems} />
      <main id="main-content" className={cn("flex-1", mainClassName)}>
        {children}
      </main>
      <PublicFooter variant={variant} groups={footerGroups} />
    </div>
  );
}
