import { describe, expect, it } from "vitest";

const FILTER_KEYS = ["country", "state", "city", "category_id", "role"] as const;

function extractFiltersFromSearchParams(searchParams: URLSearchParams) {
  return FILTER_KEYS.reduce(
    (acc, key) => {
      acc[key] = searchParams.get(key) ?? "";
      return acc;
    },
    {} as Record<(typeof FILTER_KEYS)[number], string>
  );
}

function buildApiFilters(filters: Record<string, string>) {
  return FILTER_KEYS.reduce(
    (acc, key) => {
      if (filters[key]) acc[key] = filters[key];
      return acc;
    },
    {} as { country?: string; state?: string; city?: string; category_id?: string; role?: string }
  );
}

function buildUrlParams(
  query: string,
  requirementId: string,
  filters: Record<string, string>,
  page: number = 1
) {
  const params = new URLSearchParams();
  if (query) params.set("q", query);
  if (requirementId) params.set("req", requirementId);
  FILTER_KEYS.forEach((key) => {
    if (filters[key]) params.set(key, filters[key]);
  });
  params.set("page", String(page));
  return params;
}

describe("Discover page URL parameter handling", () => {
  describe("extractFiltersFromSearchParams", () => {
    it("extracts all filter keys with empty string default", () => {
      const searchParams = new URLSearchParams("q=pump");
      const filters = extractFiltersFromSearchParams(searchParams);

      expect(filters).toEqual({
        country: "",
        state: "",
        city: "",
        category_id: "",
        role: "",
      });
    });

    it("extracts filter values from URL", () => {
      const searchParams = new URLSearchParams("q=pump&country=India&state=Gujarat&city=Ahmedabad&category_id=cat-1&role=manufacturer");
      const filters = extractFiltersFromSearchParams(searchParams);

      expect(filters).toEqual({
        country: "India",
        state: "Gujarat",
        city: "Ahmedabad",
        category_id: "cat-1",
        role: "manufacturer",
      });
    });

    it("extracts partial filter values", () => {
      const searchParams = new URLSearchParams("q=pump&country=India&role=supplier");
      const filters = extractFiltersFromSearchParams(searchParams);

      expect(filters).toEqual({
        country: "India",
        state: "",
        city: "",
        category_id: "",
        role: "supplier",
      });
    });

    it("handles requirementId param", () => {
      const searchParams = new URLSearchParams("req=req-123&country=India");
      const filters = extractFiltersFromSearchParams(searchParams);

      expect(filters.country).toBe("India");
    });
  });

  describe("buildApiFilters", () => {
    it("includes only non-empty filter values", () => {
      const filters = {
        country: "India",
        state: "",
        city: "Ahmedabad",
        category_id: "",
        role: "manufacturer",
      };
      const apiFilters = buildApiFilters(filters);

      expect(apiFilters).toEqual({
        country: "India",
        city: "Ahmedabad",
        role: "manufacturer",
      });
    });

    it("returns empty object when all filters empty", () => {
      const filters = {
        country: "",
        state: "",
        city: "",
        category_id: "",
        role: "",
      };
      const apiFilters = buildApiFilters(filters);

      expect(apiFilters).toEqual({});
    });

    it("includes all filters when all have values", () => {
      const filters = {
        country: "India",
        state: "Gujarat",
        city: "Ahmedabad",
        category_id: "cat-1",
        role: "manufacturer",
      };
      const apiFilters = buildApiFilters(filters);

      expect(apiFilters).toEqual({
        country: "India",
        state: "Gujarat",
        city: "Ahmedabad",
        category_id: "cat-1",
        role: "manufacturer",
      });
    });
  });

  describe("buildUrlParams", () => {
    it("builds URL with query and filters", () => {
      const filters = {
        country: "India",
        state: "Gujarat",
        city: "",
        category_id: "cat-1",
        role: "",
      };
      const params = buildUrlParams("pump", "", filters, 1);

      expect(params.get("q")).toBe("pump");
      expect(params.get("country")).toBe("India");
      expect(params.get("state")).toBe("Gujarat");
      expect(params.get("category_id")).toBe("cat-1");
      expect(params.get("city")).toBeNull();
      expect(params.get("role")).toBeNull();
      expect(params.get("page")).toBe("1");
    });

    it("builds URL with requirementId", () => {
      const filters = { country: "India", state: "", city: "", category_id: "", role: "" };
      const params = buildUrlParams("", "req-123", filters, 1);

      expect(params.get("q")).toBeNull();
      expect(params.get("req")).toBe("req-123");
      expect(params.get("country")).toBe("India");
      expect(params.get("page")).toBe("1");
    });

    it("resets page to 1 when building params for filter change", () => {
      const filters = { country: "India", state: "", city: "", category_id: "", role: "" };
      const params = buildUrlParams("pump", "", filters, 1);

      expect(params.get("page")).toBe("1");
    });

    it("includes page number for pagination", () => {
      const filters = { country: "India", state: "", city: "", category_id: "", role: "" };
      const params = buildUrlParams("pump", "", filters, 3);

      expect(params.get("page")).toBe("3");
    });

    it("preserves query and requirementId together", () => {
      const filters = { country: "India", state: "", city: "", category_id: "", role: "" };
      const params = buildUrlParams("pump", "req-123", filters, 1);

      expect(params.get("q")).toBe("pump");
      expect(params.get("req")).toBe("req-123");
    });

    it("omits empty filter values from URL", () => {
      const filters = {
        country: "",
        state: "",
        city: "",
        category_id: "",
        role: "",
      };
      const params = buildUrlParams("pump", "", filters, 1);

      expect(params.get("country")).toBeNull();
      expect(params.get("state")).toBeNull();
      expect(params.get("city")).toBeNull();
      expect(params.get("category_id")).toBeNull();
      expect(params.get("role")).toBeNull();
    });
  });

  describe("hasActiveFilters", () => {
    it("returns false when no filters active", () => {
      const filters = { country: "", state: "", city: "", category_id: "", role: "" };
      const hasActiveFilters = FILTER_KEYS.some((key) => filters[key]);

      expect(hasActiveFilters).toBe(false);
    });

    it("returns true when any filter active", () => {
      const filters = { country: "India", state: "", city: "", category_id: "", role: "" };
      const hasActiveFilters = FILTER_KEYS.some((key) => filters[key]);

      expect(hasActiveFilters).toBe(true);
    });

    it("counts active filters correctly", () => {
      const filters = { country: "India", state: "Gujarat", city: "", category_id: "", role: "manufacturer" };
      const activeCount = FILTER_KEYS.filter((k) => filters[k]).length;

      expect(activeCount).toBe(3);
    });
  });
});