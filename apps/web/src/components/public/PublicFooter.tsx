import Link from "next/link";

import { cn } from "@/lib/cn";

export interface PublicFooterLink {
  href: string;
  label: string;
}

export interface PublicFooterGroup {
  title: string;
  links: readonly PublicFooterLink[];
}

export interface PublicFooterProps {
  variant?: "editorial" | "studio";
  groups?: readonly PublicFooterGroup[];
  className?: string;
}

const FOOTER_GROUPS: readonly PublicFooterGroup[] = [
  {
    title: "Discovery",
    links: [
      { href: "/intelligence", label: "Intelligence" },
      { href: "/discover", label: "Discover" },
      { href: "/explore", label: "Explore" },
      { href: "/consult", label: "Requirement matching" },
    ],
  },
  {
    title: "Platform",
    links: [
      { href: "/research", label: "Research" },
      { href: "/about", label: "About" },
    ],
  },
  {
    title: "Workspace",
    links: [
      { href: "/login", label: "Sign in" },
      { href: "/register", label: "List your company" },
    ],
  },
];

export function PublicFooter({
  variant = "editorial",
  groups = FOOTER_GROUPS,
  className,
}: PublicFooterProps) {
  const isStudio = variant === "studio";

  return (
    <footer
      className={cn(
        "border-t transition-colors",
        isStudio
          ? "border-studio-border bg-studio text-ink-inverse"
          : "border-border bg-surface text-ink",
        className
      )}
    >
      <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
        <div className="grid gap-10 md:grid-cols-4">
          <div className="space-y-3">
            <Link href="/" className="font-display text-lg font-semibold tracking-tight">
              Forge<span className="text-accent">X</span>
            </Link>
            <p className={cn("text-sm leading-relaxed", isStudio ? "text-ink-inverse-muted" : "text-ink-muted")}>
              Industrial discovery and evidence-backed intelligence for manufacturers, suppliers, and engineered components.
            </p>
          </div>

          {groups.map((group) => (
            <div key={group.title} className="space-y-3">
              <h2
                className={cn(
                  "text-xs font-semibold uppercase tracking-wider",
                  isStudio ? "text-ink-inverse" : "text-ink"
                )}
              >
                {group.title}
              </h2>
              <ul className="space-y-2">
                {group.links.map((link) => (
                  <li key={link.href}>
                    <Link
                      href={link.href}
                      className={cn(
                        "text-sm transition-colors",
                        isStudio
                          ? "text-ink-inverse-muted hover:text-ink-inverse"
                          : "text-ink-muted hover:text-ink"
                      )}
                    >
                      {link.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <div
          className={cn(
            "mt-10 flex flex-col gap-2 border-t pt-6 text-xs sm:flex-row sm:items-center sm:justify-between",
            isStudio
              ? "border-studio-border text-ink-inverse-muted"
              : "border-border text-ink-faint"
          )}
        >
          <p>ForgeX Industrial Intelligence</p>
          <p>Evidence-attributed discovery and verification.</p>
        </div>
      </div>
    </footer>
  );
}
