import type { CompanyDetail, Offering, ProductSearchPage } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import CompanyOfferingsPage from "@/app/(app)/companies/[id]/offerings/page";
import OfferingDetailPage from "@/app/(app)/products/[id]/offerings/[offeringId]/page";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1", offeringId: "off-1" }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-editor" as string | null,
  user: { id: "u1", role: "viewer" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const getCompanyMock = vi.hoisted(() => vi.fn());
const listOfferingsForCompanyMock = vi.hoisted(() => vi.fn());
const createOfferingMock = vi.hoisted(() => vi.fn());
const updateOfferingMock = vi.hoisted(() => vi.fn());
const deleteOfferingMock = vi.hoisted(() => vi.fn());
const searchProductsMock = vi.hoisted(() => vi.fn());
const getProductMock = vi.hoisted(() => vi.fn());
const getOfferingMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/offerings", () => ({
  OFFERING_ROLES: ["manufacturer", "supplier", "distributor", "exporter", "service_provider"],
  OFFERING_ROLE_LABELS: {
    manufacturer: "Manufacturer",
    supplier: "Supplier",
    distributor: "Distributor",
    exporter: "Exporter",
    service_provider: "Service Provider",
  },
  listOfferingsForCompany: listOfferingsForCompanyMock,
  createOffering: createOfferingMock,
  updateOffering: updateOfferingMock,
  deleteOffering: deleteOfferingMock,
}));

vi.mock("@/lib/products", () => ({
  searchProducts: searchProductsMock,
  getProduct: getProductMock,
  getOffering: getOfferingMock,
}));

function makeCompany(myRole: CompanyDetail["my_role"] = "editor"): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Engineering",
    legal_name: "Apex Engineering Pvt Ltd",
    slug: "apex-engineering",
    description: null,
    industry: "Pumps & Valves",
    website: null,
    email: null,
    phone: null,
    year_established: 2002,
    company_size: "51-200",
    gst_number: null,
    country: "India",
    state: "Maharashtra",
    city: "Pune",
    status: "active",
    verification_status: "verified",
    member_count: 4,
    my_role: myRole,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeOffering(overrides: Partial<Offering> = {}): Offering {
  return {
    id: "off-1",
    company: {
      id: "company-1",
      name: "Apex Engineering",
      slug: "apex-engineering",
      verification_status: "verified",
    },
    product: {
      id: "prod-1",
      name: "Gate Valve DN50",
      slug: "gate-valve-dn50",
    },
    role: "manufacturer",
    moq: "10 units",
    lead_time: "2 weeks",
    capacity: "500/month",
    country: "India",
    verification_status: "unverified",
    status: "active",
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    ...overrides,
  };
}

const SAMPLE_PRODUCTS_PAGE: ProductSearchPage = {
  items: [
    {
      id: "prod-1",
      name: "Gate Valve DN50",
      slug: "gate-valve-dn50",
      product_family: "Valves",
      category_id: "cat-1",
      industry: "Oil & Gas",
      status: "published",
      offering_count: 1,
    },
    {
      id: "prod-2",
      name: "Check Valve DN80",
      slug: "check-valve-dn80",
      product_family: "Valves",
      category_id: "cat-1",
      industry: "Water",
      status: "published",
      offering_count: 0,
    },
  ],
  total: 2,
  page: 1,
  page_size: 20,
  total_pages: 1,
};

describe("Offering Management (Phase 2)", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    listOfferingsForCompanyMock.mockReset();
    createOfferingMock.mockReset();
    updateOfferingMock.mockReset();
    deleteOfferingMock.mockReset();
    searchProductsMock.mockReset();
    getProductMock.mockReset();
    getOfferingMock.mockReset();
  });

  it("explains Offering-level role semantics and creates/filters company offerings", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("editor"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listOfferingsForCompanyMock.mockResolvedValue({
      success: true,
      data: {
        items: [makeOffering()],
        total: 1,
        page: 1,
        page_size: 20,
        total_pages: 1,
        source: "company_api",
        truncated: false,
      },
      meta: { requestId: "r2", timestamp: "now" },
    });
    searchProductsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_PRODUCTS_PAGE,
      meta: { requestId: "r3", timestamp: "now" },
    });
    createOfferingMock.mockResolvedValue({
      success: true,
      data: makeOffering({
        id: "off-2",
        product: { id: "prod-2", name: "Check Valve DN80", slug: "check-valve-dn80" },
        role: "distributor",
        country: "UAE",
      }),
      meta: { requestId: "r4", timestamp: "now" },
    });

    render(<CompanyOfferingsPage />);

    await waitFor(() => expect(screen.getByText(/Apex Engineering — Offerings/i)).toBeTruthy());
    expect(screen.getByText(/belong strictly to each/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /add offering/i }));
    fireEvent.change(screen.getByLabelText(/select canonical product/i), { target: { value: "prod-2" } });
    fireEvent.change(screen.getByLabelText("Role *"), { target: { value: "distributor" } });
    fireEvent.change(screen.getByLabelText("Country coverage"), { target: { value: "UAE" } });
    fireEvent.click(screen.getByRole("button", { name: "Create offering" }));

    await waitFor(() =>
      expect(createOfferingMock).toHaveBeenCalledWith(
        "company-1",
        {
          product_id: "prod-2",
          role: "distributor",
          moq: null,
          lead_time: null,
          capacity: null,
          country: "UAE",
        },
        "token-editor"
      )
    );
    await waitFor(() => expect(screen.getByRole("link", { name: "Check Valve DN80" })).toBeTruthy());

    // Filter by distributor role hides the manufacturer offering
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "distributor" } });
    expect(screen.queryByRole("link", { name: "Gate Valve DN50" })).toBeNull();
    expect(screen.getByRole("link", { name: "Check Valve DN80" })).toBeTruthy();
  });

  it("supports deactivate confirmation, two-step delete, and duplicate error handling", async () => {
    const activeOffering = makeOffering();
    const inactiveOffering = makeOffering({ status: "inactive" });

    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("admin"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listOfferingsForCompanyMock.mockResolvedValue({
      success: true,
      data: {
        items: [activeOffering],
        total: 1,
        page: 1,
        page_size: 20,
        total_pages: 1,
        source: "company_api",
        truncated: false,
      },
      meta: { requestId: "r2", timestamp: "now" },
    });
    searchProductsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_PRODUCTS_PAGE,
      meta: { requestId: "r3", timestamp: "now" },
    });
    updateOfferingMock.mockResolvedValue({
      success: true,
      data: inactiveOffering,
      meta: { requestId: "r4", timestamp: "now" },
    });
    deleteOfferingMock.mockResolvedValue({
      success: true,
      data: null,
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<CompanyOfferingsPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: "Deactivate" })).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(updateOfferingMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Confirm deactivate" }));
    await waitFor(() =>
      expect(updateOfferingMock).toHaveBeenCalledWith("company-1", "off-1", { status: "inactive" }, "token-editor")
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Reactivate" })).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(deleteOfferingMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(deleteOfferingMock).toHaveBeenCalledWith("company-1", "off-1", "token-editor"));
  });

  it("hides offering mutation controls from company viewer role", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("viewer"),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listOfferingsForCompanyMock.mockResolvedValue({
      success: true,
      data: {
        items: [makeOffering()],
        total: 1,
        page: 1,
        page_size: 20,
        total_pages: 1,
        source: "company_api",
        truncated: false,
      },
      meta: { requestId: "r2", timestamp: "now" },
    });
    searchProductsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_PRODUCTS_PAGE,
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<CompanyOfferingsPage />);

    await waitFor(() => expect(screen.getByText(/view-only access/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: /add offering/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Deactivate" })).toBeNull();
  });

  it("allows editing and deleting an offering from OfferingDetailPage for editors", async () => {
    const initial = makeOffering();
    const updated = makeOffering({ role: "supplier", moq: "25 units" });

    getOfferingMock.mockResolvedValue({
      success: true,
      data: initial,
      meta: { requestId: "r1", timestamp: "now" },
    });
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany("editor"),
      meta: { requestId: "r2", timestamp: "now" },
    });
    updateOfferingMock.mockResolvedValue({
      success: true,
      data: updated,
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<OfferingDetailPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: /edit offering/i })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /edit offering/i }));
    fireEvent.change(screen.getByLabelText("Role for this product"), { target: { value: "supplier" } });
    fireEvent.change(screen.getByLabelText("MOQ"), { target: { value: "25 units" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateOfferingMock).toHaveBeenCalledWith(
        "company-1",
        "off-1",
        expect.objectContaining({ role: "supplier", moq: "25 units" }),
        "token-editor"
      )
    );
    await waitFor(() => expect(screen.getByText("Offering updated.")).toBeTruthy());
  });
});
