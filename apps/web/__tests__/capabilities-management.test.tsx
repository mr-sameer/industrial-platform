import type { Capability, CompanyDetail } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import CompanyCapabilitiesPage from "@/app/(app)/companies/[id]/capabilities/page";
import type { CompanyGraphView, GraphRelationshipPublic } from "@/lib/graph";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1" }),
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
const getBusinessInfoMock = vi.hoisted(() => vi.fn());
const getCapabilitiesMock = vi.hoisted(() => vi.fn());
const listGraphCapabilitiesMock = vi.hoisted(() => vi.fn());
const createGraphCapabilityMock = vi.hoisted(() => vi.fn());
const updateGraphCapabilityMock = vi.hoisted(() => vi.fn());
const deleteGraphCapabilityMock = vi.hoisted(() => vi.fn());
const getCompanyGraphViewMock = vi.hoisted(() => vi.fn());
const createGraphRelationshipMock = vi.hoisted(() => vi.fn());
const verifyGraphRelationshipMock = vi.hoisted(() => vi.fn());
const rejectGraphRelationshipMock = vi.hoisted(() => vi.fn());
const syncCompanyCapabilitiesMock = vi.hoisted(() => vi.fn());
const listProcessesMock = vi.hoisted(() => vi.fn());
const listMaterialsMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
}));

vi.mock("@/lib/company-verification", () => ({
  getBusinessInfo: getBusinessInfoMock,
}));

vi.mock("@/lib/discover", () => ({
  getCapabilities: getCapabilitiesMock,
}));

vi.mock("@/lib/graph", () => ({
  listGraphCapabilities: listGraphCapabilitiesMock,
  createGraphCapability: createGraphCapabilityMock,
  updateGraphCapability: updateGraphCapabilityMock,
  deleteGraphCapability: deleteGraphCapabilityMock,
  getCompanyGraphView: getCompanyGraphViewMock,
  createGraphRelationship: createGraphRelationshipMock,
  verifyGraphRelationship: verifyGraphRelationshipMock,
  rejectGraphRelationship: rejectGraphRelationshipMock,
  syncCompanyCapabilities: syncCompanyCapabilitiesMock,
}));

vi.mock("@/lib/taxonomy", () => ({
  listProcesses: listProcessesMock,
  listMaterials: listMaterialsMock,
}));

function makeCompany(): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: null,
    industry: "Machining",
    website: null,
    email: null,
    phone: null,
    year_established: 2001,
    company_size: "51-200",
    gst_number: null,
    country: "India",
    state: "Tamil Nadu",
    city: "Coimbatore",
    status: "active",
    verification_status: "verified",
    member_count: 3,
    my_role: "owner",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

const CAPS: Capability[] = [
  { id: "cap-1", name: "CNC Machining", created_at: "2026-01-01T00:00:00Z" },
  { id: "cap-2", name: "Hydrostatic Testing", created_at: "2026-01-01T00:00:00Z" },
];

function makeCapEdge(overrides: Partial<GraphRelationshipPublic> = {}): GraphRelationshipPublic {
  return {
    id: "rel-cap-1",
    subject_type: "company",
    company_subject_id: "company-1",
    factory_subject_id: null,
    relationship_type: "has_capability",
    object_type: "capability",
    factory_object_id: null,
    capability_object_id: "cap-2",
    status: "observed",
    confidence: 0.85,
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

function makeView(edges: GraphRelationshipPublic[]): CompanyGraphView {
  return {
    company_id: "company-1",
    offering_edges: [],
    relationship_edges: edges,
  };
}

describe("Capability Management (Phase 4)", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    getBusinessInfoMock.mockReset();
    getCapabilitiesMock.mockReset();
    listGraphCapabilitiesMock.mockReset();
    createGraphCapabilityMock.mockReset();
    updateGraphCapabilityMock.mockReset();
    deleteGraphCapabilityMock.mockReset();
    getCompanyGraphViewMock.mockReset();
    createGraphRelationshipMock.mockReset();
    verifyGraphRelationshipMock.mockReset();
    rejectGraphRelationshipMock.mockReset();
    syncCompanyCapabilitiesMock.mockReset();
    listProcessesMock.mockReset();
    listMaterialsMock.mockReset();
    authState.user = { id: "u-admin", role: "admin" };
  });

  it("allows admins to associate, verify, reject, and sync verified capabilities to company profile", async () => {
    listProcessesMock.mockResolvedValue({
      success: true,
      data: { items: [{ id: "p-1", name: "Die Casting", description: null, created_at: "now", updated_at: "now" }], total: 1, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    listMaterialsMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0b", timestamp: "now" },
    });
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: { export_capable: false, capabilities: ["CNC Machining"] },
      meta: { requestId: "r2", timestamp: "now" },
    });
    listGraphCapabilitiesMock.mockResolvedValue({
      success: true,
      data: CAPS,
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCompanyGraphViewMock
      .mockResolvedValueOnce({
        success: true,
        data: makeView([]),
        meta: { requestId: "r4", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: makeView([makeCapEdge()]),
        meta: { requestId: "r6", timestamp: "now" },
      });
    createGraphRelationshipMock.mockResolvedValue({
      success: true,
      data: makeCapEdge(),
      meta: { requestId: "r5", timestamp: "now" },
    });
    verifyGraphRelationshipMock.mockResolvedValue({
      success: true,
      data: makeCapEdge({ status: "verified" }),
      meta: { requestId: "r7", timestamp: "now" },
    });
    syncCompanyCapabilitiesMock.mockResolvedValue({
      success: true,
      data: {
        company_id: "company-1",
        capabilities: ["CNC Machining", "Hydrostatic Testing"],
        added: ["Hydrostatic Testing"],
      },
      meta: { requestId: "r8", timestamp: "now" },
    });

    render(<CompanyCapabilitiesPage />);

    await waitFor(() => expect(screen.getByText(/Apex Alloys — Capabilities/i)).toBeTruthy());

    // Associate Hydrostatic Testing
    fireEvent.change(screen.getByLabelText("Capability *"), { target: { value: "cap-2" } });
    fireEvent.click(screen.getByRole("button", { name: "Associate capability" }));

    await waitFor(() =>
      expect(createGraphRelationshipMock).toHaveBeenCalledWith(
        expect.objectContaining({
          subject_type: "company",
          company_subject_id: "company-1",
          relationship_type: "has_capability",
          object_type: "capability",
          capability_object_id: "cap-2",
        }),
        "token-admin"
      )
    );

    // Verify with confirmation
    await waitFor(() => expect(screen.getByRole("button", { name: "Verify" })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm verify" }));

    await waitFor(() => expect(verifyGraphRelationshipMock).toHaveBeenCalledWith("rel-cap-1", "token-admin"));
    await waitFor(() => expect(screen.getByText("Capability relationship verified.")).toBeTruthy());

    // Sync verified capabilities to company profile
    fireEvent.click(screen.getByRole("button", { name: /sync verified to profile/i }));

    await waitFor(() => expect(syncCompanyCapabilitiesMock).toHaveBeenCalledWith("company-1", "token-admin"));
    await waitFor(() =>
      expect(screen.getByText(/synced verified capabilities to company profile: hydrostatic testing/i)).toBeTruthy()
    );
  });

  it("shows non-admin members public capability vocabulary without calling admin graph endpoints", async () => {
    authState.user = { id: "u-viewer", role: "viewer" };
    listProcessesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    listMaterialsMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0b", timestamp: "now" },
    });
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: { export_capable: false, capabilities: ["CNC Machining"] },
      meta: { requestId: "r2", timestamp: "now" },
    });
    getCapabilitiesMock.mockResolvedValue(CAPS);

    render(<CompanyCapabilitiesPage />);

    await waitFor(() => expect(screen.getByText(/Public Verified Capability Vocabulary/i)).toBeTruthy());
    expect(listGraphCapabilitiesMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /associate capability/i })).toBeNull();
    expect(screen.getByText("Hydrostatic Testing")).toBeTruthy();
  });

  it("ignores factory-subject capability edges on the company page and supports capability edit/delete", async () => {
    listProcessesMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0", timestamp: "now" },
    });
    listMaterialsMock.mockResolvedValue({
      success: true,
      data: { items: [], total: 0, page: 1, page_size: 50, total_pages: 1 },
      meta: { requestId: "r0b", timestamp: "now" },
    });
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });
    getBusinessInfoMock.mockResolvedValue({
      success: true,
      data: { export_capable: false, capabilities: [] },
      meta: { requestId: "r2", timestamp: "now" },
    });
    listGraphCapabilitiesMock.mockResolvedValue({
      success: true,
      data: CAPS,
      meta: { requestId: "r3", timestamp: "now" },
    });
    getCompanyGraphViewMock.mockResolvedValue({
      success: true,
      data: makeView([
        makeCapEdge({
          id: "rel-fac-only",
          subject_type: "factory",
          company_subject_id: null,
          factory_subject_id: "fac-1",
          capability_object_id: "cap-2",
        }),
      ]),
      meta: { requestId: "r4", timestamp: "now" },
    });
    updateGraphCapabilityMock.mockResolvedValue({
      success: true,
      data: { id: "cap-1", name: "5-Axis CNC Machining", created_at: "2026-01-01T00:00:00Z" },
      meta: { requestId: "r5", timestamp: "now" },
    });
    deleteGraphCapabilityMock.mockResolvedValue({
      success: true,
      data: null,
      meta: { requestId: "r6", timestamp: "now" },
    });

    render(<CompanyCapabilitiesPage />);

    await waitFor(() => expect(screen.getByText(/no graph capabilities associated with this company yet/i)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Edit capability CNC Machining" }));
    fireEvent.change(screen.getByLabelText("Edit capability name CNC Machining"), {
      target: { value: "5-Axis CNC Machining" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(updateGraphCapabilityMock).toHaveBeenCalledWith("cap-1", { name: "5-Axis CNC Machining" }, "token-admin")
    );

    fireEvent.click(screen.getByRole("button", { name: "Delete capability Hydrostatic Testing" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    await waitFor(() => expect(deleteGraphCapabilityMock).toHaveBeenCalledWith("cap-2", "token-admin"));
  });
});
