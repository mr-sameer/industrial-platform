import { afterEach, describe, expect, it, vi } from "vitest";

import { discover } from "@/lib/discover";
import { apiFetch } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ apiFetch: vi.fn() }));
vi.mock("@/lib/company-verification", () => ({ getPublicVerification: vi.fn() }));

const meta = { requestId: "x", timestamp: "now" };

const baseResult = {
  score_breakdown: { name_match: 0.5, type_priority: 0.3, trust: 0.2 },
  trust_score: 75,
  trust_level: 3,
  explanation: {
    term_field_contributions: [
      { term: "room", field: "name", match_type: "fuzzy", points: 10 },
      { term: "heater", field: "product", match_type: "exact", points: 20 },
    ],
    trust: { score: 75, level: "verified", role_in_ranking: "tiebreaker", note: "Company verified" },
    ranking_factors: { relevance_score: 1, type_priority: 2, trust_level: 3, external_position: null },
    source_matches: null,
  },
  source_type: "internal" as const,
  source_provider: null,
  source_url: null,
  retrieved_at: "2024-01-15T10:00:00Z",
  match_preview: null,
};

function mockDiscoveryResponse(overrides: Record<string, unknown> = {}) {
  return {
    success: true,
    data: {
      query: "room heater",
      total: 3,
      page: 1,
      page_size: 10,
      total_pages: 1,
      more_results_may_exist: false,
      results: [
        {
          result_type: "company" as const,
          id: "co-1",
          display_name: "SN PHINICS PRIVATE LIMITED",
          matched_fields: ["product"] as const,
          relevance_score: 1,
          ...baseResult,
          company: { id: "co-1", name: "SN PHINICS PRIVATE LIMITED", slug: "sn-phinics", industry: null, city: null, country: "India", verification_status: "unverified" },
          product: null,
          offering: null,
        },
        {
          result_type: "product" as const,
          id: "prod-1",
          display_name: "Room Heater",
          matched_fields: ["name"] as const,
          relevance_score: 1,
          ...baseResult,
          company: null,
          product: { id: "prod-1", name: "Room Heater", slug: "room-heater", industry: null, product_family: null, offering_count: 1 },
          offering: null,
        },
        {
          result_type: "offering" as const,
          id: "off-1",
          display_name: "SN PHINICS PRIVATE LIMITED — Room Heater",
          matched_fields: ["product"] as const,
          relevance_score: 1,
          ...baseResult,
          company: { id: "co-1", name: "SN PHINICS PRIVATE LIMITED", slug: "sn-phinics", industry: null, city: null, country: "India", verification_status: "unverified" },
          product: { id: "prod-1", name: "Room Heater", slug: "room-heater", industry: null, product_family: null, offering_count: 1 },
          offering: { id: "off-1", role: "manufacturer", country: "India", verification_status: "unverified", company: { id: "co-1", name: "SN PHINICS PRIVATE LIMITED", slug: "sn-phinics", industry: null, city: null, country: "India", verification_status: "unverified" }, product: { id: "prod-1", name: "Room Heater", slug: "room-heater", industry: null, product_family: null, offering_count: 1 } },
        },
      ],
      external_leads: [],
      internal_coverage_status: "sufficient",
      internal_coverage_reason: "Found 3 internal matches",
      external_search_status: "skipped",
      external_search_error: null,
      external_search_provider: null,
      applied_filters: { country: null, state: null, city: null, category_id: null, role: null },
      ...overrides,
    },
    meta,
  };
}

describe("unified Discovery client", () => {
  afterEach(() => vi.restoreAllMocks());

  it("uses one backend Discovery request and preserves product-to-company expansion", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover(" room heater ", 1, 10);

    expect(apiFetch).toHaveBeenCalledTimes(1);
    expect(apiFetch).toHaveBeenCalledWith("/api/v1/discovery?q=room+heater&page=1&page_size=10");
    expect(result.total).toBe(3);
    expect(result.results[0]?.result.matched_fields).toEqual(["product"]);
    
    // Assert new additive response fields are preserved
    const firstResult = result.results[0]?.result;
    expect(firstResult?.explanation).toBeDefined();
    expect(firstResult?.explanation?.term_field_contributions).toHaveLength(2);
    expect(firstResult?.score_breakdown).toEqual({ name_match: 0.5, type_priority: 0.3, trust: 0.2 });
    expect(firstResult?.trust_score).toBe(75);
    expect(firstResult?.trust_level).toBe(3);
    expect(firstResult?.source_type).toBe("internal");
    expect(firstResult?.match_preview).toBeNull();
    
    // Assert internal coverage metadata
    expect(result.internalCoverageStatus).toBe("sufficient");
    expect(result.internalCoverageReason).toBe("Found 3 internal matches");
    
    // Assert external search metadata
    expect(result.externalSearchStatus).toBe("skipped");
    expect(result.externalSearchError).toBeNull();
    expect(result.externalSearchProvider).toBeNull();
    
    // Assert applied filters
    expect(result.appliedFilters).toEqual({ country: null, state: null, city: null, category_id: null, role: null });
  });

  it("returns an honest empty result for a failed or too-short query without fan-out", async () => {
    const emptyResult = {
      results: [],
      total: 0,
      totalPages: 1,
      externalLeads: [],
      appliedFilters: null,
      internalCoverageStatus: undefined,
      internalCoverageReason: undefined,
      externalSearchStatus: undefined,
      externalSearchError: undefined,
      externalSearchProvider: undefined,
    };
    const short = await discover("x", 1, 10);
    expect(short).toEqual(emptyResult);
    expect(apiFetch).not.toHaveBeenCalled();

    vi.mocked(apiFetch).mockResolvedValue({ success: false, error: { code: "NETWORK_ERROR", message: "no" }, meta });
    const failed = await discover("unknown", 1, 10);
    expect(failed).toEqual(emptyResult);
  });

  // ===== Filter parameter tests =====

  it("passes country filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: "India", state: null, city: null, category_id: null, role: null },
    }));

    const result = await discover("pump", 1, 10, { country: "India" });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India"
    );
    expect(result.appliedFilters?.country).toBe("India");
  });

  it("passes state filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: "Gujarat", city: null, category_id: null, role: null },
    }));

    const result = await discover("pump", 1, 10, { state: "Gujarat" });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&state=Gujarat"
    );
    expect(result.appliedFilters?.state).toBe("Gujarat");
  });

  it("passes city filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: "Ahmedabad", category_id: null, role: null },
    }));

    const result = await discover("pump", 1, 10, { city: "Ahmedabad" });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&city=Ahmedabad"
    );
    expect(result.appliedFilters?.city).toBe("Ahmedabad");
  });

  it("passes category_id filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: "cat-123", role: null },
    }));

    const result = await discover("pump", 1, 10, { category_id: "cat-123" });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&category_id=cat-123"
    );
    expect(result.appliedFilters?.category_id).toBe("cat-123");
  });

  it("passes role filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: "manufacturer" },
    }));

    const result = await discover("pump", 1, 10, { role: "manufacturer" });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&role=manufacturer"
    );
    expect(result.appliedFilters?.role).toBe("manufacturer");
  });

  it("passes multiple filters together to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-123", role: "manufacturer" },
    }));

    const result = await discover("pump", 1, 10, {
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      role: "manufacturer",
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India&state=Gujarat&city=Ahmedabad&category_id=cat-123&role=manufacturer"
    );
    expect(result.appliedFilters).toEqual({
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      role: "manufacturer",
    });
  });

  it("omits empty filter values from API call", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "India",
      state: "",
      city: undefined,
      category_id: "cat-123",
      role: null,
    });

    // Should only include country and category_id
    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India&category_id=cat-123"
    );
  });

  it("does not make duplicate API calls for same parameters", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    await discover("pump", 1, 10, { country: "India" });
    await discover("pump", 1, 10, { country: "India" });

    expect(apiFetch).toHaveBeenCalledTimes(2);
  });

  // ===== Capability filter tests =====

  it("passes capability_ids filter to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: null, capability_ids: ["cap-1"] },
    }));

    const result = await discover("pump", 1, 10, { capability_ids: ["cap-1"] });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&capability_ids=cap-1"
    );
    expect(result.appliedFilters?.capability_ids).toEqual(["cap-1"]);
  });

  it("passes multiple capability_ids to API (repeated parameter)", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: null, capability_ids: ["cap-1", "cap-2", "cap-3"] },
    }));

    const result = await discover("pump", 1, 10, { capability_ids: ["cap-1", "cap-2", "cap-3"] });

    // Multiple capability_ids should be appended as repeated query parameters
    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&capability_ids=cap-1&capability_ids=cap-2&capability_ids=cap-3"
    );
    expect(result.appliedFilters?.capability_ids).toEqual(["cap-1", "cap-2", "cap-3"]);
  });

  it("combines capability_ids with category and location filters", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-123", role: null, capability_ids: ["cap-1", "cap-2"] },
    }));

    const result = await discover("pump", 1, 10, {
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      capability_ids: ["cap-1", "cap-2"],
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India&state=Gujarat&city=Ahmedabad&category_id=cat-123&capability_ids=cap-1&capability_ids=cap-2"
    );
    expect(result.appliedFilters).toEqual({
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      role: null,
      capability_ids: ["cap-1", "cap-2"],
    });
  });

  it("omits empty capability_ids from API call", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "India",
      capability_ids: [],
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India"
    );
  });

  it("omits undefined capability_ids from API call", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "India",
      capability_ids: undefined,
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India"
    );
  });

  it("handles capability_ids with other empty filters", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "",
      state: "",
      city: undefined,
      category_id: "cat-123",
      role: null,
      capability_ids: ["cap-1"],
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&category_id=cat-123&capability_ids=cap-1"
    );
  });

  // ===== Multiple role filter tests =====

  it("passes roles filter to API (multiple roles)", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: null, roles: ["manufacturer", "supplier"] },
    }));

    const result = await discover("pump", 1, 10, { roles: ["manufacturer", "supplier"] });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&roles=manufacturer&roles=supplier"
    );
    expect(result.appliedFilters?.roles).toEqual(["manufacturer", "supplier"]);
  });

  it("passes single role in roles array to API", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: null, roles: ["manufacturer"] },
    }));

    const result = await discover("pump", 1, 10, { roles: ["manufacturer"] });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&roles=manufacturer"
    );
    expect(result.appliedFilters?.roles).toEqual(["manufacturer"]);
  });

  it("passes both role (singular) and roles (plural) to API, both are sent", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: null, state: null, city: null, category_id: null, role: "manufacturer", roles: ["manufacturer", "supplier"] },
    }));

    const result = await discover("pump", 1, 10, { role: "manufacturer", roles: ["manufacturer", "supplier"] });

    // Both role and roles parameters are sent
    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&role=manufacturer&roles=manufacturer&roles=supplier"
    );
    expect(result.appliedFilters?.role).toBe("manufacturer");
    expect(result.appliedFilters?.roles).toEqual(["manufacturer", "supplier"]);
  });

  it("omits empty roles array from API call", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "India",
      roles: [],
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India"
    );
  });

  it("omits undefined roles from API call", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse());

    const result = await discover("pump", 1, 10, {
      country: "India",
      roles: undefined,
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India"
    );
  });

  it("combines roles with other filters", async () => {
    vi.mocked(apiFetch).mockResolvedValue(mockDiscoveryResponse({
      applied_filters: { country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-123", role: null, roles: ["manufacturer", "distributor"] },
    }));

    const result = await discover("pump", 1, 10, {
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      roles: ["manufacturer", "distributor"],
    });

    expect(apiFetch).toHaveBeenCalledWith(
      "/api/v1/discovery?q=pump&page=1&page_size=10&country=India&state=Gujarat&city=Ahmedabad&category_id=cat-123&roles=manufacturer&roles=distributor"
    );
    expect(result.appliedFilters).toEqual({
      country: "India",
      state: "Gujarat",
      city: "Ahmedabad",
      category_id: "cat-123",
      role: null,
      roles: ["manufacturer", "distributor"],
    });
  });
});