import type {
  CompanyPublic,
  OfferingPage,
  ProductCategory,
  ProductDetail,
  ProductSearchPage,
  ProductSpecification,
} from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ProductDetailPage from "@/app/(app)/products/[id]/page";
import CreateProductPage from "@/app/(app)/products/new/page";
import ProductsListPage from "@/app/(app)/products/page";

const pushMock = vi.fn();
const navParams = vi.hoisted(() => ({ id: "prod-1" }));

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: navParams.id }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-user" as string | null,
  user: { id: "u1", role: "editor" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const searchProductsMock = vi.hoisted(() => vi.fn());
const getCategoryTreeMock = vi.hoisted(() => vi.fn());
const createCategoryMock = vi.hoisted(() => vi.fn());
const deleteCategoryMock = vi.hoisted(() => vi.fn());
const listCategorySpecificationsMock = vi.hoisted(() => vi.fn());
const createCategorySpecificationMock = vi.hoisted(() => vi.fn());
const deleteCategorySpecificationMock = vi.hoisted(() => vi.fn());
const createProductMock = vi.hoisted(() => vi.fn());
const getProductMock = vi.hoisted(() => vi.fn());
const updateProductMock = vi.hoisted(() => vi.fn());
const publishProductMock = vi.hoisted(() => vi.fn());
const archiveProductMock = vi.hoisted(() => vi.fn());
const deleteProductMock = vi.hoisted(() => vi.fn());
const getProductOfferingsMock = vi.hoisted(() => vi.fn());
const getProductSpecificationsMock = vi.hoisted(() => vi.fn());
const listMyCompaniesMock = vi.hoisted(() => vi.fn());
const createOfferingMock = vi.hoisted(() => vi.fn());
const listIndustriesMock = vi.hoisted(() => vi.fn());
const listSpecificationAliasesMock = vi.hoisted(() => vi.fn());
const createSpecificationAliasMock = vi.hoisted(() => vi.fn());
const deleteSpecificationAliasMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/products", () => ({
  searchProducts: searchProductsMock,
  getCategoryTree: getCategoryTreeMock,
  createCategory: createCategoryMock,
  deleteCategory: deleteCategoryMock,
  listCategorySpecifications: listCategorySpecificationsMock,
  createCategorySpecification: createCategorySpecificationMock,
  deleteCategorySpecification: deleteCategorySpecificationMock,
  createProduct: createProductMock,
  getProduct: getProductMock,
  updateProduct: updateProductMock,
  publishProduct: publishProductMock,
  archiveProduct: archiveProductMock,
  deleteProduct: deleteProductMock,
  getProductOfferings: getProductOfferingsMock,
  getProductSpecifications: getProductSpecificationsMock,
}));

vi.mock("@/lib/taxonomy", () => ({
  listIndustries: listIndustriesMock,
  listSpecificationAliases: listSpecificationAliasesMock,
  createSpecificationAlias: createSpecificationAliasMock,
  deleteSpecificationAlias: deleteSpecificationAliasMock,
}));

vi.mock("@/lib/companies", () => ({
  listMyCompanies: listMyCompaniesMock,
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
  createOffering: createOfferingMock,
}));

const SAMPLE_CATEGORY: ProductCategory = {
  id: "cat-1",
  name: "Centrifugal Pumps",
  slug: "centrifugal-pumps",
  parent_id: null,
};

const SAMPLE_SPECS: ProductSpecification[] = [
  {
    id: "spec-1",
    category_id: "cat-1",
    name: "Max Flow Rate",
    unit: "m3/h",
    datatype: "number",
    enum_options: null,
    required: true,
  },
  {
    id: "spec-2",
    category_id: "cat-1",
    name: "Casing Material",
    unit: null,
    datatype: "enum",
    enum_options: ["SS316", "Cast Iron"],
    required: false,
  },
];

function makeProductDetail(overrides: Partial<ProductDetail> = {}): ProductDetail {
  return {
    id: "prod-1",
    name: "MSP-2E Multistage Pump",
    slug: "msp-2e-multistage-pump",
    description: "High-head multistage centrifugal pump.",
    product_family: "MSP Series",
    category: SAMPLE_CATEGORY,
    industry: "Water Handling",
    status: "draft",
    attributes: [
      {
        specification_id: "spec-1",
        specification_name: "Max Flow Rate",
        unit: "m3/h",
        value: "22",
      },
    ],
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    ...overrides,
  };
}

function makeSearchPage(): ProductSearchPage {
  return {
    items: [
      {
        id: "prod-1",
        name: "MSP-2E Multistage Pump",
        slug: "msp-2e-multistage-pump",
        product_family: "MSP Series",
        category_id: "cat-1",
        industry: "Water Handling",
        status: "published",
        offering_count: 2,
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
    total_pages: 1,
  };
}

function makeOfferingsPage(): OfferingPage {
  return {
    items: [],
    total: 0,
    page: 1,
    page_size: 100,
    total_pages: 1,
  };
}

function makeCompanies(): CompanyPublic[] {
  return [
    {
      id: "company-1",
      name: "Kaveri Pumps Pvt Ltd",
      slug: "kaveri-pumps",
      description: null,
      industry: "Pumps",
      website: null,
      country: "India",
      city: "Coimbatore",
      verification_status: "verified",
      member_count: 2,
      created_at: "2026-01-01T00:00:00Z",
    },
  ];
}

describe("Product Management (Phase 1)", () => {
  beforeEach(() => {
    listIndustriesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r-ind", timestamp: "now" },
    });
  });

  afterEach(() => {
    pushMock.mockClear();
    searchProductsMock.mockReset();
    getCategoryTreeMock.mockReset();
    createCategoryMock.mockReset();
    deleteCategoryMock.mockReset();
    listCategorySpecificationsMock.mockReset();
    createCategorySpecificationMock.mockReset();
    deleteCategorySpecificationMock.mockReset();
    createProductMock.mockReset();
    getProductMock.mockReset();
    updateProductMock.mockReset();
    publishProductMock.mockReset();
    archiveProductMock.mockReset();
    deleteProductMock.mockReset();
    getProductOfferingsMock.mockReset();
    getProductSpecificationsMock.mockReset();
    listMyCompaniesMock.mockReset();
    createOfferingMock.mockReset();
    listIndustriesMock.mockReset();
    listSpecificationAliasesMock.mockReset();
    createSpecificationAliasMock.mockReset();
    deleteSpecificationAliasMock.mockReset();
  });

  it("lists products, filters by name/industry/status, and creates a new category", async () => {
    listIndustriesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    getCategoryTreeMock.mockResolvedValue({
      success: true,
      data: [SAMPLE_CATEGORY],
      meta: { requestId: "r1", timestamp: "now" },
    });
    searchProductsMock.mockResolvedValue({
      success: true,
      data: makeSearchPage(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    createCategoryMock.mockResolvedValue({
      success: true,
      data: { id: "cat-2", name: "Submersible Pumps", slug: "submersible-pumps", parent_id: null },
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<ProductsListPage />);

    await waitFor(() => expect(screen.getByText("MSP-2E Multistage Pump")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Product name"), { target: { value: "MSP-2E" } });
    fireEvent.change(screen.getByLabelText("Industry"), { target: { value: "Water Handling" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));

    await waitFor(() =>
      expect(searchProductsMock).toHaveBeenLastCalledWith({
        name: "MSP-2E",
        category_id: undefined,
        industry: "Water Handling",
        page: 1,
        page_size: 20,
      })
    );

    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "draft" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));

    await waitFor(() =>
      expect(searchProductsMock).toHaveBeenLastCalledWith({
        name: "MSP-2E",
        category_id: undefined,
        industry: "Water Handling",
        status: "draft",
        page: 1,
        page_size: 20,
      })
    );

    fireEvent.click(screen.getByRole("button", { name: /new category/i }));
    fireEvent.change(screen.getByLabelText(/category name/i), { target: { value: "Submersible Pumps" } });
    fireEvent.click(screen.getByRole("button", { name: "Save category" }));

    await waitFor(() =>
      expect(createCategoryMock).toHaveBeenCalledWith(
        { name: "Submersible Pumps", parent_id: null, description: null },
        "token-user"
      )
    );
    await waitFor(() => expect(screen.getByText(/created category "submersible pumps"/i)).toBeTruthy());
  });

  it("validates required specs & numeric types on CreateProductPage and creates specifications", async () => {
    getCategoryTreeMock.mockResolvedValue({
      success: true,
      data: [SAMPLE_CATEGORY],
      meta: { requestId: "r1", timestamp: "now" },
    });
    listCategorySpecificationsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_SPECS,
      meta: { requestId: "r2", timestamp: "now" },
    });
    createCategorySpecificationMock.mockResolvedValue({
      success: true,
      data: {
        id: "spec-3",
        category_id: "cat-1",
        name: "Head Range",
        unit: "m",
        datatype: "range",
        enum_options: null,
        required: false,
      },
      meta: { requestId: "r3", timestamp: "now" },
    });
    createProductMock.mockResolvedValue({
      success: true,
      data: makeProductDetail(),
      meta: { requestId: "r4", timestamp: "now" },
    });

    render(<CreateProductPage />);

    await waitFor(() => expect(screen.getByLabelText(/product name/i)).toBeTruthy());

    // Open category tree dropdown & select Centrifugal Pumps
    fireEvent.click(screen.getByRole("button", { name: /category/i }));
    await waitFor(() => expect(screen.getByText("Centrifugal Pumps")).toBeTruthy());
    fireEvent.click(screen.getByText("Centrifugal Pumps"));

    await waitFor(() => expect(screen.getByLabelText(/max flow rate/i)).toBeTruthy());

    // Submitting without name or required spec triggers validation errors
    fireEvent.click(screen.getByRole("button", { name: "Create product" }));
    expect(screen.getByText("Product name is required.")).toBeTruthy();
    expect(screen.getByText("Max Flow Rate is required.")).toBeTruthy();
    expect(createProductMock).not.toHaveBeenCalled();

    // Add a new specification to the selected category
    fireEvent.click(screen.getByRole("button", { name: /add specification/i }));
    fireEvent.change(screen.getByLabelText(/specification name/i), { target: { value: "Head Range" } });
    fireEvent.change(screen.getByLabelText(/unit \(optional\)/i), { target: { value: "m" } });
    fireEvent.change(screen.getByLabelText("Datatype"), { target: { value: "range" } });
    fireEvent.click(screen.getByRole("button", { name: "Create specification" }));

    await waitFor(() =>
      expect(createCategorySpecificationMock).toHaveBeenCalledWith(
        "cat-1",
        { name: "Head Range", unit: "m", datatype: "range", enum_options: null, required: false },
        "token-user"
      )
    );
    await waitFor(() => expect(screen.getByLabelText(/head range/i)).toBeTruthy());

    // Fill valid product + specs and submit
    fireEvent.change(screen.getByLabelText(/product name/i), { target: { value: "MSP-2E Multistage Pump" } });
    fireEvent.change(screen.getByLabelText(/max flow rate/i), { target: { value: "22" } });
    fireEvent.change(screen.getByLabelText(/head range/i), { target: { value: "20-120" } });
    fireEvent.click(screen.getByRole("button", { name: "Create product" }));

    await waitFor(() =>
      expect(createProductMock).toHaveBeenCalledWith(
        {
          name: "MSP-2E Multistage Pump",
          category_id: "cat-1",
          product_family: undefined,
          industry: undefined,
          description: undefined,
          attributes: [
            { specification_id: "spec-1", value: "22" },
            { specification_id: "spec-3", value: "20-120" },
          ],
        },
        "token-user"
      )
    );
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/products/prod-1"));
  });

  it("edits product specs, publishes with confirmation, and associates a company offering on ProductDetailPage", async () => {
    const draftProduct = makeProductDetail({ status: "draft" });
    const publishedProduct = makeProductDetail({ status: "published", name: "MSP-2E Rev B" });

    getProductMock.mockResolvedValue({
      success: true,
      data: draftProduct,
      meta: { requestId: "r1", timestamp: "now" },
    });
    getProductOfferingsMock
      .mockResolvedValueOnce({
        success: true,
        data: makeOfferingsPage(),
        meta: { requestId: "r2", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: {
          items: [
            {
              id: "off-1",
              company: {
                id: "company-1",
                name: "Kaveri Pumps Pvt Ltd",
                slug: "kaveri-pumps",
                verification_status: "verified",
              },
              product: { id: "prod-1", name: "MSP-2E Rev B", slug: "msp-2e-multistage-pump" },
              role: "manufacturer",
              moq: "2 units",
              lead_time: "2 weeks",
              capacity: null,
              country: "India",
              verification_status: "unverified",
              status: "active",
              created_at: "2026-02-01T00:00:00Z",
              updated_at: "2026-02-01T00:00:00Z",
            },
          ],
          total: 1,
          page: 1,
          page_size: 100,
          total_pages: 1,
        },
        meta: { requestId: "r6", timestamp: "now" },
      });
    getProductSpecificationsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_SPECS,
      meta: { requestId: "r3", timestamp: "now" },
    });
    listMyCompaniesMock.mockResolvedValue({
      success: true,
      data: makeCompanies(),
      meta: { requestId: "r4", timestamp: "now" },
    });
    listIndustriesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    updateProductMock.mockResolvedValueOnce({
      success: true,
      data: makeProductDetail({ name: "MSP-2E Rev B", status: "draft" }),
      meta: { requestId: "r5", timestamp: "now" },
    });
    publishProductMock.mockResolvedValueOnce({
      success: true,
      data: publishedProduct,
      meta: { requestId: "r7", timestamp: "now" },
    });
    createOfferingMock.mockResolvedValue({
      success: true,
      data: {
        id: "off-1",
        company: {
          id: "company-1",
          name: "Kaveri Pumps Pvt Ltd",
          slug: "kaveri-pumps",
          verification_status: "verified",
        },
        product: { id: "prod-1", name: "MSP-2E Rev B", slug: "msp-2e-multistage-pump" },
        role: "manufacturer",
        moq: "2 units",
        lead_time: "2 weeks",
        capacity: null,
        country: "India",
        verification_status: "unverified",
        status: "active",
        created_at: "2026-02-01T00:00:00Z",
        updated_at: "2026-02-01T00:00:00Z",
      },
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<ProductDetailPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "MSP-2E Multistage Pump" })).toBeTruthy());

    // Edit name and spec value
    fireEvent.click(screen.getByRole("button", { name: /edit product/i }));
    fireEvent.change(screen.getByLabelText(/product name/i), { target: { value: "MSP-2E Rev B" } });
    fireEvent.change(screen.getByLabelText(/max flow rate/i), { target: { value: "28" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateProductMock).toHaveBeenCalledWith(
        "prod-1",
        expect.objectContaining({
          name: "MSP-2E Rev B",
          attributes: [{ specification_id: "spec-1", value: "28" }],
        }),
        "token-user"
      )
    );

    // Publish with confirmation step (dedicated POST /publish endpoint)
    fireEvent.click(screen.getByRole("button", { name: "Publish product" }));
    expect(screen.getByRole("region", { name: /confirm product status change/i })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm publish" }));

    await waitFor(() =>
      expect(publishProductMock).toHaveBeenCalledWith("prod-1", "token-user")
    );
    await waitFor(() => expect(screen.getByText(/published to canonical catalog/i)).toBeTruthy());

    // Add company offering
    fireEvent.click(screen.getByRole("button", { name: /add company offering/i }));
    fireEvent.change(screen.getByLabelText("MOQ"), { target: { value: "2 units" } });
    fireEvent.click(screen.getByRole("button", { name: "Create offering" }));

    await waitFor(() =>
      expect(createOfferingMock).toHaveBeenCalledWith(
        "company-1",
        expect.objectContaining({
          product_id: "prod-1",
          role: "manufacturer",
          moq: "2 units",
        }),
        "token-user"
      )
    );
    await waitFor(() => expect(screen.getByRole("link", { name: "Kaveri Pumps Pvt Ltd" })).toBeTruthy());
  });

  it("supports deleting an eligible draft product with confirmation on ProductDetailPage", async () => {
    listIndustriesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    getProductMock.mockResolvedValue({
      success: true,
      data: makeProductDetail({ status: "draft" }),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getProductOfferingsMock.mockResolvedValue({
      success: true,
      data: makeOfferingsPage(),
      meta: { requestId: "r2", timestamp: "now" },
    });
    getProductSpecificationsMock.mockResolvedValue({
      success: true,
      data: SAMPLE_SPECS,
      meta: { requestId: "r3", timestamp: "now" },
    });
    listMyCompaniesMock.mockResolvedValue({
      success: true,
      data: makeCompanies(),
      meta: { requestId: "r4", timestamp: "now" },
    });
    deleteProductMock.mockResolvedValue({
      success: true,
      data: null,
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<ProductDetailPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: /delete draft/i })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /delete draft/i }));
    expect(deleteProductMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /confirm delete draft/i }));
    await waitFor(() => expect(deleteProductMock).toHaveBeenCalledWith("prod-1", "token-user"));
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/products"));
  });
});
