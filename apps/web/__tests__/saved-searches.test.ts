import { afterEach, describe, expect, it, vi } from "vitest";

import { listSavedSearches, deleteSavedSearch } from "@/lib/discover";
import { apiFetch } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ apiFetch: vi.fn() }));

const okMeta = { requestId: "x", timestamp: "now" };

const mockCategories = [
  { id: "cat-1", name: "Pumps" },
  { id: "cat-2", name: "Valves" },
  { id: "cat-3", name: "Motors" },
];

const mockSavedSearch = {
  id: "saved-1",
  name: "Pump suppliers in Gujarat",
  query: "pump",
  filters: { country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-1", role: "manufacturer" },
  created_at: "2024-01-15T10:00:00Z",
  updated_at: "2024-01-15T10:00:00Z",
};

const mockSearchListResponse = {
  items: [mockSavedSearch],
  total: 1,
  page: 1,
  page_size: 20,
  total_pages: 1,
};

describe("Saved Search API client", () => {
  afterEach(() => vi.restoreAllMocks());

  describe("listSavedSearches", () => {
    it("fetches saved searches with default pagination", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: true,
        data: {
          items: [],
          total: 0,
          page: 1,
          page_size: 20,
          total_pages: 1,
        },
        meta: okMeta,
      });

      const result = await listSavedSearches("token-abc");

      expect(apiFetch).toHaveBeenCalledWith(
        "/api/v1/discovery/saved?page=1&page_size=20",
        expect.objectContaining({
          headers: expect.objectContaining({ Authorization: "Bearer token-abc" }),
        })
      );
      expect(result.ok).toBe(true);
    });

    it("fetches saved searches with custom pagination", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: true,
        data: mockSearchListResponse,
        meta: okMeta,
      });

      const result = await listSavedSearches("token-abc", 2, 10);

      expect(apiFetch).toHaveBeenCalledWith(
        "/api/v1/discovery/saved?page=2&page_size=10",
        expect.objectContaining({
          headers: expect.objectContaining({ Authorization: "Bearer token-abc" }),
        })
      );
      expect(result.ok).toBe(true);
      if (result.ok) {
        expect(result.data.items).toHaveLength(1);
        expect(result.data.items[0].name).toBe("Pump suppliers in Gujarat");
        expect(result.data.total).toBe(1);
      }
    });

    it("returns error when API fails", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: false,
        error: { code: "UNAUTHORIZED", message: "Invalid token" },
        meta: okMeta,
      });

      const result = await listSavedSearches("invalid-token");

      expect(result.ok).toBe(false);
      if (!result.ok) {
        expect(result.message).toBe("Invalid token");
      }
    });

    it("returns error when network fails", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: false,
        error: { code: "NETWORK_ERROR", message: "Network error" },
        meta: okMeta,
      });

      const result = await listSavedSearches("token-abc");

      expect(result.ok).toBe(false);
      if (!result.ok) {
        expect(result.message).toBe("Network error");
      }
    });
  });

  describe("deleteSavedSearch", () => {
    it("deletes saved search successfully", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: true,
        data: null,
        meta: okMeta,
      });

      const result = await deleteSavedSearch("saved-1", "token-abc");

      expect(apiFetch).toHaveBeenCalledWith(
        "/api/v1/discovery/saved/saved-1",
        expect.objectContaining({
          method: "DELETE",
          headers: expect.objectContaining({ Authorization: "Bearer token-abc" }),
        })
      );
      expect(result.ok).toBe(true);
    });

    it("returns error when deletion fails", async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        success: false,
        error: { code: "NOT_FOUND", message: "Saved search not found" },
        meta: okMeta,
      });

      const result = await deleteSavedSearch("saved-999", "token-abc");

      expect(result.ok).toBe(false);
      if (!result.ok) {
        expect(result.message).toBe("Saved search not found");
      }
    });
  });
});

// Utility function tests - extracted from the page component
function formatFilters(filters: Record<string, string>, categories: { id: string; name: string }[]): string {
  const parts: string[] = [];
  if (filters.country) parts.push(`Country: ${filters.country}`);
  if (filters.state) parts.push(`State: ${filters.state}`);
  if (filters.city) parts.push(`City: ${filters.city}`);
  if (filters.category_id) {
    const cat = categories.find(c => c.id === filters.category_id);
    parts.push(`Category: ${cat?.name || filters.category_id}`);
  }
  if (filters.role) {
    const roleLabels: Record<string, string> = {
      manufacturer: "Manufacturer",
      supplier: "Supplier",
      distributor: "Distributor",
      exporter: "Exporter",
      service_provider: "Service Provider",
    };
    parts.push(`Role: ${roleLabels[filters.role] || filters.role}`);
  }
  return parts.length > 0 ? parts.join(", ") : "No filters";
}

function formatDate(dateString: string): string {
  const date = new Date(dateString);
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

describe("Saved Search utility functions", () => {
  const categories = [
    { id: "cat-1", name: "Pumps" },
    { id: "cat-2", name: "Valves" },
    { id: "cat-3", name: "Motors" },
  ];

  describe("formatFilters", () => {
    it("returns 'No filters' for empty filters", () => {
      const filters = { country: "", state: "", city: "", category_id: "", role: "" };
      expect(formatFilters(filters, categories)).toBe("No filters");
    });

    it("formats country filter", () => {
      expect(formatFilters({ country: "India", state: "", city: "", category_id: "", role: "" }, categories))
        .toBe("Country: India");
    });

    it("formats state filter", () => {
      expect(formatFilters({ country: "", state: "Gujarat", city: "", category_id: "", role: "" }, categories))
        .toBe("State: Gujarat");
    });

    it("formats city filter", () => {
      expect(formatFilters({ country: "", state: "", city: "Ahmedabad", category_id: "", role: "" }, categories))
        .toBe("City: Ahmedabad");
    });

    it("formats category filter with name lookup", () => {
      expect(formatFilters({ country: "", state: "", city: "", category_id: "cat-1", role: "" }, categories))
        .toBe("Category: Pumps");
    });

    it("falls back to ID when category not found", () => {
      expect(formatFilters({ country: "", state: "", city: "", category_id: "unknown-cat", role: "" }, categories))
        .toBe("Category: unknown-cat");
    });

    it("formats role filter with label lookup", () => {
      expect(formatFilters({ country: "", state: "", city: "", category_id: "", role: "manufacturer" }, categories))
        .toBe("Role: Manufacturer");
    });

    it("falls back to value when role not found", () => {
      expect(formatFilters({ country: "", state: "", city: "", category_id: "", role: "unknown_role" }, categories))
        .toBe("Role: unknown_role");
    });

    it("combines multiple filters with comma separator", () => {
      const filters = { country: "India", state: "Gujarat", city: "", category_id: "cat-1", role: "manufacturer" };
      expect(formatFilters(filters, categories))
        .toBe("Country: India, State: Gujarat, Category: Pumps, Role: Manufacturer");
    });
  });

  describe("formatDate", () => {
    it("formats ISO date string to locale format", () => {
      expect(formatDate("2024-01-15T10:00:00Z")).toBe("Jan 15, 2024");
    });

    it("handles different date formats", () => {
      expect(formatDate("2024-12-25T00:00:00Z")).toBe("Dec 25, 2024");
    });
  });
});

// handleReopen URL building logic tests
function buildReopenUrl(saved: {
  query: string;
  filters: { country?: string; state?: string; city?: string; category_id?: string; role?: string };
}): string {
  const params = new URLSearchParams();
  params.set("q", saved.query);
  if (saved.filters.country) params.set("country", saved.filters.country);
  if (saved.filters.state) params.set("state", saved.filters.state);
  if (saved.filters.city) params.set("city", saved.filters.city);
  if (saved.filters.category_id) params.set("category_id", saved.filters.category_id);
  if (saved.filters.role) params.set("role", saved.filters.role);
  return `/discover?${params.toString()}`;
}

describe("handleReopen URL building", () => {
  it("builds URL with query and all filters", () => {
    const saved = {
      query: "pump",
      filters: { country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-1", role: "manufacturer" },
    };
    const url = buildReopenUrl(saved);
    expect(url).toBe("/discover?q=pump&country=India&state=Gujarat&city=Ahmedabad&category_id=cat-1&role=manufacturer");
  });

  it("builds URL with only query when no filters", () => {
    const saved = { query: "pump", filters: { country: "", state: "", city: "", category_id: "", role: "" } };
    const url = buildReopenUrl(saved);
    expect(url).toBe("/discover?q=pump");
  });

  it("builds URL with partial filters", () => {
    const saved = { query: "valve", filters: { country: "Germany", state: "", city: "", category_id: "cat-2", role: "" } };
    const url = buildReopenUrl(saved);
    expect(url).toBe("/discover?q=valve&country=Germany&category_id=cat-2");
  });

  it("handles special characters in query", () => {
    const saved = { query: "pump & valve", filters: { country: "", state: "", city: "", category_id: "", role: "" } };
    const url = buildReopenUrl(saved);
    // URLSearchParams uses + for spaces, which is valid
    expect(url).toBe("/discover?q=pump+%26+valve");
  });

  it("encodes filter values", () => {
    const saved = { query: "test", filters: { country: "South Korea", state: "", city: "", category_id: "", role: "" } };
    const url = buildReopenUrl(saved);
    // URLSearchParams uses + for spaces
    expect(url).toContain("country=South+Korea");
  });
});