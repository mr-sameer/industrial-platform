import type { Metadata } from "next";

import { FeaturedCompanies } from "@/components/home/FeaturedCompanies";
import { Hero } from "@/components/home/Hero";
import { IndustrialGraphShowcase } from "@/components/home/IndustrialGraphShowcase";
import { IntelligencePathways } from "@/components/home/IntelligencePathways";
import { WhyForgeX } from "@/components/home/WhyForgeX";
import type { PublicFooterGroup } from "@/components/public/PublicFooter";
import type { PublicNavItem } from "@/components/public/PublicNavbar";
import { PublicShell } from "@/components/public/PublicShell";

export const metadata: Metadata = {
  title: "ForgeX — Ask anything about Industry.",
  description:
    "Industrial discovery and intelligence engine connecting manufacturers, engineered products, capabilities, and evidence-backed specifications.",
};

/**
 * Phase-safe live navigation items for `/` until dedicated Phases 3-6 routes
 * (`/intelligence`, `/explore`, `/research`, `/about`) are implemented.
 */
const HOME_NAV_ITEMS: readonly PublicNavItem[] = [
  { href: "/", label: "Home" },
  { href: "/discover", label: "Discover" },
  { href: "/consult", label: "Consult" },
];

const HOME_FOOTER_GROUPS: readonly PublicFooterGroup[] = [
  {
    title: "Engine",
    links: [
      { href: "/discover", label: "Discovery" },
      { href: "/consult", label: "Requirement matching" },
    ],
  },
  {
    title: "Architecture",
    links: [
      { href: "/#industrial-graph", label: "Industrial graph" },
      { href: "/#pathways", label: "Workflows" },
    ],
  },
  {
    title: "Account",
    links: [
      { href: "/login", label: "Sign in" },
      { href: "/register", label: "List your company" },
    ],
  },
];

export default function HomePage() {
  return (
    <PublicShell variant="studio" navItems={HOME_NAV_ITEMS} footerGroups={HOME_FOOTER_GROUPS}>
      <Hero />
      <IndustrialGraphShowcase />
      <IntelligencePathways />
      <FeaturedCompanies />
      <WhyForgeX />
    </PublicShell>
  );
}
