import type { CompanyDetail } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import FactoryDetailPage from "@/app/(app)/companies/[id]/factories/[factoryId]/page";
import CompanyFactoriesPage from "@/app/(app)/companies/[id]/factories/page";
import type { CompanyGraphView, FactoryPublic, GraphRelationshipPublic } from "@/lib/graph";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1", factoryId: "fac-1" }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-admin" as string | null,
  user: { id: "u-admin", role: "admin" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const getCompanyMock = vi.hoisted(() => vi.fn());
const listCompanyFactoriesMock = vi.hoisted(() => vi.fn());
const createFactoryMock = vi.hoisted(() => vi.fn());
const getFactoryMock = vi.hoisted(() => vi.fn());
const updateFactoryMock = vi.hoisted(() => vi.fn());
const deleteFactoryMock = vi.hoisted(() => vi.fn());
const listFactoryCapabilitiesMock = vi.hoisted(() => vi.fn());
const listFactoryCertificationsMock = vi.hoisted(() => vi.fn());
const listFactoryRelationshipsMock = vi.hoisted(() => vi.fn());
const listGraphCapabilitiesMock = vi.hoisted(() => vi.fn());
const createGraphCapabilityMock = vi.hoisted(() => vi.fn());
const getCompanyGraphViewMock = vi.hoisted(() => vi.fn());
const createGraphRelationshipMock = vi.hoisted(() => vi.fn());
const verifyGraphRelationshipMock = vi.hoisted(() => vi.fn());
const rejectGraphRelationshipMock = vi.hoisted(() => vi.fn());
const listProcessesMock = vi.hoisted(() => vi.fn());
const listMaterialsMock = vi.hoisted(() => vi.fn());
const listCertificationsMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/graph", () => ({
  listCompanyFactories: listCompanyFactoriesMock,
  createFactory: createFactoryMock,
  getFactory: getFactoryMock,
  updateFactory: updateFactoryMock,
  deleteFactory: deleteFactoryMock,
  listFactoryCapabilities: listFactoryCapabilitiesMock,
  listFactoryCertifications: listFactoryCertificationsMock,
  listFactoryRelationships: listFactoryRelationshipsMock,
  listGraphCapabilities: listGraphCapabilitiesMock,
  createGraphCapability: createGraphCapabilityMock,
  getCompanyGraphView: getCompanyGraphViewMock,
  createGraphRelationship: createGraphRelationshipMock,
  verifyGraphRelationship: verifyGraphRelationshipMock,
  rejectGraphRelationship: rejectGraphRelationshipMock,
}));

vi.mock("@/lib/taxonomy", () => ({
  listProcesses: listProcessesMock,
  listMaterials: listMaterialsMock,
  listCertifications: listCertificationsMock,
}));

function makeCompany(): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: null,
    industry: "Metallurgy",
    website: null,
    email: null,
    phone: null,
    year_established: 2000,
    company_size: "201-1000",
    gst_number: null,
    country: "India",
    state: "Maharashtra",
    city: "Mumbai",
    status: "active",
    verification_status: "verified",
    member_count: 5,
    my_role: "owner",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeFactory(overrides: Partial<FactoryPublic> = {}): FactoryPublic {
  return {
    id: "fac-1",
    company_id: "company-1",
    name: "Chakan Machining Plant",
    country: "India",
    state: "Maharashtra",
    city: "Pune",
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    ...overrides,
  };
}

function makeEdge(overrides: Partial<GraphRelationshipPublic> = {}): GraphRelationshipPublic {
  return {
    id: "rel-1",
    subject_type: "company",
    company_subject_id: "company-1",
    factory_subject_id: null,
    relationship_type: "operates",
    object_type: "factory",
    factory_object_id: "fac-1",
    capability_object_id: null,
    status: "observed",
    confidence: 0.8,
    raw_observation_id: null,
    verified_by: null,
    verified_at: null,
    review_note: null,
    conflict_id: null,
    created_at: "2026-02-01T00:00:00Z",
    updated_at: "2026-02-01T00:00:00Z",
    ...overrides,
  };
}

function makeGraphView(edges: GraphRelationshipPublic[] = [makeEdge()]): CompanyGraphView {
  return {
    company_id: "company-1",
    offering_edges: [],
    relationship_edges: edges,
  };
}

describe("Factory Management (Phase 3)", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    listCompanyFactoriesMock.mockReset();
    createFactoryMock.mockReset();
    getFactoryMock.mockReset();
    updateFactoryMock.mockReset();
    deleteFactoryMock.mockReset();
    listFactoryCapabilitiesMock.mockReset();
    listFactoryCertificationsMock.mockReset();
    listFactoryRelationshipsMock.mockReset();
    listGraphCapabilitiesMock.mockReset();
    createGraphCapabilityMock.mockReset();
    getCompanyGraphViewMock.mockReset();
    createGraphRelationshipMock.mockReset();
    verifyGraphRelationshipMock.mockReset();
    rejectGraphRelationshipMock.mockReset();
    listProcessesMock.mockReset();
    listMaterialsMock.mockReset();
    listCertificationsMock.mockReset();
    authState.status = "authenticated";
    authState.accessToken = "token-admin";
    authState.user = { id: "u-admin", role: "admin" };
  });

  it("blocks non-admin users from calling graph factory endpoints and explains backend gate", async () => {
    authState.user = { id: "u-viewer", role: "viewer" };
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<CompanyFactoriesPage />);

    await waitFor(() =>
      expect(screen.getByText(/platform admin access required for factory management/i)).toBeTruthy()
    );
    expect(listCompanyFactoriesMock).not.toHaveBeenCalled();
    expect(screen.getByText(/Mumbai, Maharashtra, India/i)).toBeTruthy();
  });

  it("lists factories with separate physical locations and creates factory + owns/operates edge", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    listCompanyFactoriesMock
      .mockResolvedValueOnce({
        success: true,
        data: [],
        meta: { requestId: "r2", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: [makeFactory()],
        meta: { requestId: "r6", timestamp: "now" },
      });
    getCompanyGraphViewMock
      .mockResolvedValueOnce({
        success: true,
        data: makeGraphView([]),
        meta: { requestId: "r3", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: makeGraphView([makeEdge()]),
        meta: { requestId: "r7", timestamp: "now" },
      });
    createFactoryMock.mockResolvedValue({
      success: true,
      data: makeFactory(),
      meta: { requestId: "r4", timestamp: "now" },
    });
    createGraphRelationshipMock.mockResolvedValue({
      success: true,
      data: makeEdge(),
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<CompanyFactoriesPage />);

    await waitFor(() => expect(screen.getByText(/no factories registered for this company yet/i)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: /add factory/i }));
    fireEvent.change(screen.getByLabelText(/factory name/i), { target: { value: "Chakan Machining Plant" } });
    fireEvent.change(screen.getByLabelText("Country"), { target: { value: "India" } });
    fireEvent.change(screen.getByLabelText(/state/i), { target: { value: "Maharashtra" } });
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "Pune" } });
    fireEvent.click(screen.getByRole("button", { name: "Create factory" }));

    await waitFor(() =>
      expect(createFactoryMock).toHaveBeenCalledWith(
        {
          company_id: "company-1",
          name: "Chakan Machining Plant",
          country: "India",
          state: "Maharashtra",
          city: "Pune",
        },
        "token-admin"
      )
    );
    await waitFor(() =>
      expect(createGraphRelationshipMock).toHaveBeenCalledWith(
        expect.objectContaining({
          subject_type: "company",
          company_subject_id: "company-1",
          relationship_type: "operates",
          object_type: "factory",
          factory_object_id: "fac-1",
        }),
        "token-admin"
      )
    );
    await waitFor(() => expect(screen.getByText("Chakan Machining Plant")).toBeTruthy());
  });

  it("verifies factory relationships, supports edit/delete, and manages Factory-level capabilities independently", async () => {
    const verifiedEdge = makeEdge({ status: "verified" });
    const factoryCapEdge = makeEdge({
      id: "rel-fac-cap-1",
      subject_type: "factory",
      company_subject_id: null,
      factory_subject_id: "fac-1",
      relationship_type: "has_capability",
      object_type: "capability",
      factory_object_id: null,
      capability_object_id: "cap-cnc",
      status: "observed",
    });

    getFactoryMock.mockResolvedValue({
      success: true,
      data: makeFactory(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getCompanyGraphViewMock.mockResolvedValue({
      success: true,
      data: makeGraphView([makeEdge()]),
      meta: { requestId: "r2", timestamp: "now" },
    });
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r3", timestamp: "now" },
    });
    listFactoryRelationshipsMock
      .mockResolvedValueOnce({ success: true, data: [], meta: { requestId: "r4a", timestamp: "now" } })
      .mockResolvedValueOnce({ success: true, data: [factoryCapEdge], meta: { requestId: "r4b", timestamp: "now" } });
    listFactoryCapabilitiesMock.mockResolvedValue({
      success: true,
      data: [],
      meta: { requestId: "r5", timestamp: "now" },
    });
    listFactoryCertificationsMock.mockResolvedValue({
      success: true,
      data: [{ id: "fc-1", name: "ISO 9001:2015 Site Scope" }],
      meta: { requestId: "r6", timestamp: "now" },
    });
    listGraphCapabilitiesMock.mockResolvedValue({
      success: true,
      data: [{ id: "cap-cnc", name: "5-Axis CNC Machining", created_at: "2026-01-01T00:00:00Z" }],
      meta: { requestId: "r7", timestamp: "now" },
    });
    listProcessesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r8", timestamp: "now" },
    });
    listMaterialsMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 100, total_pages: 1 },
      meta: { requestId: "r9", timestamp: "now" },
    });
    listCertificationsMock.mockResolvedValue({
      success: true,
      data: {
        items: [{ id: "cert-1", name: "ISO 9001", short_name: "ISO 9001", description: null, created_at: "now", updated_at: "now" }],
        total: 1,
        page: 1,
        page_size: 100,
        total_pages: 1,
      },
      meta: { requestId: "r10", timestamp: "now" },
    });
    verifyGraphRelationshipMock.mockResolvedValue({
      success: true,
      data: verifiedEdge,
      meta: { requestId: "r11", timestamp: "now" },
    });
    createGraphRelationshipMock.mockResolvedValue({
      success: true,
      data: factoryCapEdge,
      meta: { requestId: "r12", timestamp: "now" },
    });
    updateFactoryMock.mockResolvedValue({
      success: true,
      data: makeFactory({ name: "Chakan Plant North" }),
      meta: { requestId: "r13", timestamp: "now" },
    });
    deleteFactoryMock.mockResolvedValue({
      success: true,
      data: null,
      meta: { requestId: "r14", timestamp: "now" },
    });

    render(<FactoryDetailPage />);

    await waitFor(() => expect(screen.getByRole("heading", { name: "Chakan Machining Plant" })).toBeTruthy());
    expect(screen.getByText("ISO 9001:2015 Site Scope")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(verifyGraphRelationshipMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Confirm verify" }));
    await waitFor(() => expect(verifyGraphRelationshipMock).toHaveBeenCalledWith("rel-1", "token-admin"));
    await waitFor(() => expect(screen.getByText("Factory relationship verified.")).toBeTruthy());

    // Associate Factory-level capability (subject_type: "factory")
    fireEvent.click(screen.getByRole("button", { name: /associate factory capability/i }));
    await waitFor(() =>
      expect(createGraphRelationshipMock).toHaveBeenCalledWith(
        expect.objectContaining({
          subject_type: "factory",
          factory_subject_id: "fac-1",
          relationship_type: "has_capability",
          object_type: "capability",
          capability_object_id: "cap-cnc",
        }),
        "token-admin"
      )
    );
    await waitFor(() =>
      expect(screen.getAllByText(/subject: factory/i).length).toBeGreaterThan(1)
    );

    // Edit factory details
    fireEvent.click(screen.getByRole("button", { name: /edit factory/i }));
    fireEvent.change(screen.getByLabelText(/factory name/i), { target: { value: "Chakan Plant North" } });
    fireEvent.click(screen.getByRole("button", { name: "Save factory" }));
    await waitFor(() =>
      expect(updateFactoryMock).toHaveBeenCalledWith(
        "fac-1",
        expect.objectContaining({ company_id: "company-1", name: "Chakan Plant North" }),
        "token-admin"
      )
    );

    // Delete factory with confirmation
    fireEvent.click(screen.getByRole("button", { name: /delete factory/i }));
    fireEvent.click(screen.getByRole("button", { name: /confirm delete factory/i }));
    await waitFor(() => expect(deleteFactoryMock).toHaveBeenCalledWith("fac-1", "token-admin"));
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/companies/company-1/factories"));
  });
});
