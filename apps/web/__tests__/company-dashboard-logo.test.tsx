import type { CompanyBrandingPublic, CompanyDetail } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import CompanyDashboardPage from "@/app/(app)/companies/[id]/page";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1" }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-owner" as string | null,
  user: { id: "u1", role: "viewer" } as null | Record<string, unknown>,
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
    description: "Industrial alloys supplier.",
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

function makeBranding(overrides: Partial<CompanyBrandingPublic> = {}): CompanyBrandingPublic {
  return {
    logo_url: "https://cdn.example.com/logo-full.png",
    logo_thumbnail_url: "https://cdn.example.com/logo-thumb.png",
    cover_image_url: null,
    ...overrides,
  };
}

describe("CompanyDashboardPage logo display", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    getBrandingMock.mockReset();
  });

  it("renders uploaded logo_thumbnail_url when available", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBrandingMock.mockResolvedValue({
      success: true,
      data: makeBranding(),
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<CompanyDashboardPage />);

    await waitFor(() => expect(screen.getByAltText("Apex Alloys logo")).toBeTruthy());
    const img = screen.getByAltText("Apex Alloys logo") as HTMLImageElement;
    expect(img.getAttribute("src")).toBe("https://cdn.example.com/logo-thumb.png");
  });

  it("falls back to monogram initial if branding image fails to load", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBrandingMock.mockResolvedValue({
      success: true,
      data: makeBranding(),
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<CompanyDashboardPage />);

    await waitFor(() => expect(screen.getByAltText("Apex Alloys logo")).toBeTruthy());
    fireEvent.error(screen.getByAltText("Apex Alloys logo"));

    expect(screen.queryByAltText("Apex Alloys logo")).toBeNull();
    expect(screen.getByText("A")).toBeTruthy();
  });

  it("falls back cleanly to monogram initial when getBranding fails", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBrandingMock.mockResolvedValue({
      success: false,
      error: { code: "NOT_FOUND", message: "No branding" },
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<CompanyDashboardPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "Apex Alloys" })).toBeTruthy());
    expect(screen.queryByAltText("Apex Alloys logo")).toBeNull();
    expect(screen.getByText("A")).toBeTruthy();
  });
});
