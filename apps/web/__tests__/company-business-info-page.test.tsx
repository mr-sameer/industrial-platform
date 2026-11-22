import type { Capability, CompanyDetail, ProductCategory } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import BusinessInfoPage from "@/app/(app)/companies/[id]/business-info/page";
import type { BusinessInfoPatchRequest } from "@/lib/company-verification";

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
const getBusinessInfoMock = vi.hoisted(() => vi.fn());
const updateBusinessInfoMock = vi.hoisted(() => vi.fn());
const listCategoriesMock = vi.hoisted(() => vi.fn());
const getCapabilitiesMock = vi.hoisted(() => vi.fn());
const listProcessesMock = vi.hoisted(() => vi.fn());
const listIndustriesMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/company-verification", () => ({
  getBusinessInfo: getBusinessInfoMock,
  updateBusinessInfo: updateBusinessInfoMock,
}));

vi.mock("@/lib/products", () => ({
  listCategories: listCategoriesMock,
}));

vi.mock("@/lib/discover", () => ({
  getCapabilities: getCapabilitiesMock,
}));

vi.mock("@/lib/taxonomy", () => ({
  listProcesses: listProcessesMock,
  listIndustries: listIndustriesMock,
}));

function makeCompany(role: CompanyDetail["my_role"] = "owner"): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: null,
    industry: "Industrial Valves",
    website: null,
    email: null,
    phone: null,
    year_established: null,
    company_size: null,
    gst_number: null,
    country: "India",
    state: "Tamil Nadu",
    city: "Coimbatore",
    status: "active",
    verification_status: "unverified",
    member_count: 1,
    my_role: role,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeBusinessInfo(
  overrides: Partial<BusinessInfoPatchRequest & { export_capable: boolean }> = {}
): BusinessInfoPatchRequest & { export_capable: boolean } {
  return {
    legal_entity_type: "private_limited",
    business_type: "manufacturer",
    export_capable: true,
    gst_number: "33AAACA1234A1Z5",
    pan: "AAACA1234A",
    cin: "U29100TZ1998PTC008123",
    msme_number: null,
    iec_number: null,
    tax_registration: "TIN-99812",
    business_registration_date: "1998-06-15",
    short_description: "Precision valves manufacturer.",
    description: "Longer technical narrative about capabilities and facilities.",
    mission: "Deliver zero-defect fluid control systems.",
    vision: "Global benchmark for industrial valves.",
    core_values: ["Quality", "Traceability"],
    capabilities: ["CNC Machining"],
    manufacturing_expertise: ["Sand Casting"],
    secondary_industries: ["Oil & Gas"],
    product_categories: ["Ball Valves"],
    manufacturing_categories: ["Industrial Valves"],
    export_categories: ["Ball Valves"],
    naics_sic_code: "332911",
    ...overrides,
  };
}

const SAMPLE_CATEGORIES: ProductCategory[] = [
  { id: "c1", name: "Centrifugal Pumps", slug: "centrifugal-pumps", parent_id: null },
  { id: "c2", name: "Industrial Valves", slug: "industrial-valves", parent_id: null },
];

const SAMPLE_CAPABILITIES: Capability[] = [
  { id: "cap-1", name: "Hydrostatic Testing", created_at: "2026-01-01T00:00:00Z" },
  { id: "cap-2", name: "CNC Machining", created_at: "2026-01-01T00:00:00Z" },
];

describe("BusinessInfoPage", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    getBusinessInfoMock.mockReset();
    updateBusinessInfoMock.mockReset();
    listCategoriesMock.mockReset();
    getCapabilitiesMock.mockReset();
    listProcessesMock.mockReset();
    listIndustriesMock.mockReset();
  });

  it("loads all 22 fields and clearly distinguishes self-reported capabilities", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("owner"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: makeBusinessInfo(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    listCategoriesMock.mockResolvedValue({
      success: true,
      data: SAMPLE_CATEGORIES,
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCapabilitiesMock.mockResolvedValue(SAMPLE_CAPABILITIES);
    listProcessesMock.mockResolvedValue({
      success: true,
      data: {
        items: [{ id: "proc-1", name: "CNC Turning", description: null, created_at: "now", updated_at: "now" }],
        total: 1,
        page: 1,
        page_size: 100,
        total_pages: 1,
      },
      meta: { requestId: "r5", timestamp: "now" },
    });
    listIndustriesMock.mockResolvedValue({
      success: true,
      data: {
        items: [{ id: "ind-1", name: "Water Treatment", description: null, created_at: "now", updated_at: "now" }],
        total: 1,
        page: 1,
        page_size: 100,
        total_pages: 1,
      },
      meta: { requestId: "r6", timestamp: "now" },
    });

    render(<BusinessInfoPage />);

    await waitFor(() => expect(screen.getByLabelText("Tax registration")).toBeTruthy());
    expect((screen.getByLabelText("Tax registration") as HTMLInputElement).value).toBe("TIN-99812");
    expect((screen.getByLabelText("NAICS / SIC code") as HTMLInputElement).value).toBe("332911");
    expect((screen.getByLabelText("Detailed company description") as HTMLTextAreaElement).value).toBe(
      "Longer technical narrative about capabilities and facilities."
    );
    expect(screen.getByLabelText("Remove Sand Casting")).toBeTruthy();
    expect(screen.getByLabelText("Remove Oil & Gas")).toBeTruthy();
    expect(screen.getByLabelText("Remove Industrial Valves")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Manufacturing expertise options" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "CNC Turning" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Water Treatment" })).toBeTruthy();
    expect(screen.getAllByText(/Self-reported claim/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/automatically marked as verified/i)).toBeTruthy();
  });

  it("supports controlled taxonomy selection, custom tag additions, and diff-only saving", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("admin"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: makeBusinessInfo(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    listCategoriesMock.mockResolvedValue({
      success: true,
      data: SAMPLE_CATEGORIES,
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCapabilitiesMock.mockResolvedValue(SAMPLE_CAPABILITIES);
    updateBusinessInfoMock.mockResolvedValue({
      success: true,
      data: { updated_fields: ["manufacturing_categories", "capabilities", "tax_registration"] },
      meta: { requestId: "r4", timestamp: "now" },
    });

    render(<BusinessInfoPage />);

    await waitFor(() => expect(screen.getByLabelText("Tax registration")).toBeTruthy());

    // Select a controlled category option for Manufacturing categories
    const mfgGroup = screen.getByRole("group", { name: "Manufacturing categories options" });
    const pumpButton = Array.from(mfgGroup.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Centrifugal Pumps"
    );
    expect(pumpButton).toBeTruthy();
    fireEvent.click(pumpButton!);

    // Select a controlled capability option
    const capGroup = screen.getByRole("group", { name: "Capabilities options" });
    const hydroButton = Array.from(capGroup.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Hydrostatic Testing"
    );
    expect(hydroButton).toBeTruthy();
    fireEvent.click(hydroButton!);

    // Clear an optional scalar field (sends null, not empty string)
    fireEvent.change(screen.getByLabelText("Tax registration"), { target: { value: "" } });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateBusinessInfoMock).toHaveBeenCalledWith(
        "company-1",
        {
          tax_registration: null,
          capabilities: ["CNC Machining", "Hydrostatic Testing"],
          manufacturing_categories: ["Industrial Valves", "Centrifugal Pumps"],
        },
        "token-owner"
      )
    );
    expect(screen.getByText("Saved.")).toBeTruthy();
  });

  it("supports adding custom industrial tags and displays API save errors", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("owner"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: makeBusinessInfo(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    listCategoriesMock.mockResolvedValue({
      success: true,
      data: [],
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCapabilitiesMock.mockResolvedValue([]);
    updateBusinessInfoMock.mockResolvedValue({
      success: false,
      error: { code: "SERVER_ERROR", message: "Unable to save business profile." },
      meta: { requestId: "r4", timestamp: "now" },
    });

    render(<BusinessInfoPage />);

    await waitFor(() => expect(screen.getByLabelText("Manufacturing expertise")).toBeTruthy());

    const expertiseInput = screen.getByLabelText("Manufacturing expertise");
    fireEvent.change(expertiseInput, { target: { value: "Investment Casting" } });
    fireEvent.click(screen.getByRole("button", { name: /add “investment casting”/i }));

    expect(screen.getByLabelText("Remove Investment Casting")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateBusinessInfoMock).toHaveBeenCalledWith(
        "company-1",
        { manufacturing_expertise: ["Sand Casting", "Investment Casting"] },
        "token-owner"
      )
    );
    await waitFor(() => expect(screen.getByText("Unable to save business profile.")).toBeTruthy());
  });

  it("hides remove and add controls for viewer role", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("viewer"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: makeBusinessInfo(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    listCategoriesMock.mockResolvedValue({
      success: true,
      data: [],
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCapabilitiesMock.mockResolvedValue([]);

    render(<BusinessInfoPage />);

    await waitFor(() => expect(screen.getByText("You have view-only access.")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.queryByLabelText("Remove Sand Casting")).toBeNull();
  });
});
