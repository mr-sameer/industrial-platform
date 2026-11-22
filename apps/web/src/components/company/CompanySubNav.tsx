import Link from "next/link";

import { cn } from "@/lib/cn";

export type CompanySectionKey =
  | "overview"
  | "offerings"
  | "factories"
  | "capabilities"
  | "verification"
  | "documents"
  | "business-info"
  | "settings";

export interface CompanySubNavProps {
  companyId: string;
  activeSection?: CompanySectionKey;
}

/**
 * Shared company workspace navigation bar linking Overview, Offerings,
 * Factories, Capabilities, Verification, Documents, Business Info, and Settings.
 */
export function CompanySubNav({ companyId, activeSection }: CompanySubNavProps) {
  const base = `/companies/${companyId}`;

  const tabs: { key: CompanySectionKey; href: string; label: string }[] = [
    { key: "overview", href: base, label: "Overview" },
    { key: "offerings", href: `${base}/offerings`, label: "Offerings" },
    { key: "factories", href: `${base}/factories`, label: "Factories" },
    { key: "capabilities", href: `${base}/capabilities`, label: "Capabilities" },
    { key: "verification", href: `${base}/verification`, label: "Verification" },
    { key: "documents", href: `${base}/documents`, label: "Documents" },
    { key: "business-info", href: `${base}/business-info`, label: "Business Info" },
    { key: "settings", href: `${base}/settings`, label: "Settings" },
  ];

  return (
    <nav
      aria-label="Company workspace sections"
      className="mb-6 flex flex-wrap gap-1 border-b border-border pb-2"
    >
      {tabs.map((tab) => {
        const active = activeSection === tab.key;
        return (
          <Link
            key={tab.key}
            href={tab.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
              active
                ? "bg-accent-subtle text-accent-hover"
                : "text-ink-muted hover:bg-surface hover:text-ink"
            )}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
