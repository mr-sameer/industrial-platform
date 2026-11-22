import type { CompanyDetail } from "@platform/shared-types";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import CompanyDashboardPage from "@/app/(app)/companies/[id]/page";
import { Breadcrumbs } from "@/components/shell/Breadcrumbs";
import { NavLinks } from "@/components/shell/Sidebar";

const pushMock = vi.fn();
const pathnameState = vi.hoisted(() => ({ value: "/companies/company-1/offerings" }));

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1" }),
  usePathname: () => pathnameState.value,
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-owner" as string | null,
  user: { id: "u1", role: "admin" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const getCompanyMock = vi.hoisted(() => vi.fn());
const getBrandingMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/company-verification", () => ({
  getBranding: getBrandingMock,
}));

function makeCompany(): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: "Precision valves and castings.",
    industry: "Metallurgy",
    website: "https://apex.example.com",
    email: null,
    phone: null,
    year_established: 2005,
    company_size: "51-200",
    gst_number: null,
    country: "India",
    state: "Maharashtra",
    city: "Pune",
    status: "active",
    verification_status: "verified",
    member_count: 4,
    my_role: "owner",
    created_at: "2026-01-15T00:00:00Z",
    updated_at: "2026-01-15T00:00:00Z",
  };
}

describe("Company Profile & Shell Integration (Phase 5)", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    getBrandingMock.mockReset();
    pathnameState.value = "/companies/company-1/offerings";
  });

  it("renders CompanySubNav and coherent Industrial Profile Workspace links on CompanyDashboardPage", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBrandingMock.mockResolvedValue({
      success: true,
      data: { logo_url: null, logo_thumbnail_url: null, cover_image_url: null },
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<CompanyDashboardPage />);

    await waitFor(() => expect(screen.getByRole("navigation", { name: "Company workspace sections" })).toBeTruthy());

    expect(screen.getByRole("link", { name: "Offerings" }).getAttribute("href")).toBe("/companies/company-1/offerings");
    expect(screen.getByRole("link", { name: "Factories" }).getAttribute("href")).toBe("/companies/company-1/factories");
    expect(screen.getByRole("link", { name: "Capabilities" }).getAttribute("href")).toBe(
      "/companies/company-1/capabilities"
    );
    expect(screen.getByRole("link", { name: /browse canonical product catalog/i }).getAttribute("href")).toBe(
      "/products"
    );
  });

  it("includes Products navigation item in Sidebar and handles company vs product offerings breadcrumbs", () => {
    pathnameState.value = "/companies/550e8400-e29b-41d4-a716-446655440000/factories";
    render(<NavLinks />);
    expect(screen.getByRole("link", { name: "Products" }).getAttribute("href")).toBe("/products");

    render(<Breadcrumbs />);
    expect(screen.getByText("Factories")).toBeTruthy();

    pathnameState.value = "/products/550e8400-e29b-41d4-a716-446655440000/offerings/off-1";
    render(<Breadcrumbs />);
    const offeringsNodes = screen.getAllByText("Offerings");
    expect(offeringsNodes[0]!.closest("a")).toBeNull();
  });
});
