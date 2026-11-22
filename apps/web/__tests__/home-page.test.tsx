import type { CompanySearchPage, DiscoverySuggestionsResponse } from "@platform/shared-types";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import HomePage from "@/app/page";
import { IndustrialGraphShowcase } from "@/components/home/IndustrialGraphShowcase";
import { IndustrialNetworkCanvas } from "@/components/home/IndustrialNetworkCanvas";

const pushMock = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: pushMock }),
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    status: "unauthenticated",
    user: null,
    accessToken: null,
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    resolveAuth: vi.fn(),
  }),
}));

const SAMPLE_COMPANIES: CompanySearchPage = {
  items: [
    {
      id: "co-1",
      slug: "bharat-valves",
      name: "Bharat Valves Ltd",
      industry: "Fluid Control",
      city: "Pune",
      country: "India",
      verification_status: "verified",
    },
    {
      id: "co-2",
      slug: "krono-machining",
      name: "Krono CNC Works",
      industry: "Precision Machining",
      city: "Stuttgart",
      country: "Germany",
      verification_status: "unverified",
    },
  ],
  total: 2,
  page: 1,
  page_size: 6,
  total_pages: 1,
};

const SAMPLE_SUGGESTIONS: DiscoverySuggestionsResponse = {
  query: "valve",
  total: 2,
  suggestions: [
    { text: "Stainless Steel Ball Valve", type: "product", source: "internal" },
    { text: "Bharat Valves Ltd", type: "company", source: "internal" },
  ],
};

function stubHomepageFetch(options?: { failCompanies?: boolean }) {
  const fetchMock = vi.fn(async (input: string | URL | Request) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/api/v1/companies/search")) {
      if (options?.failCompanies) {
        return {
          status: 503,
          json: async () => ({
            success: false,
            error: { code: "HTTP_503", message: "Service unavailable" },
            meta: { requestId: "req-1", timestamp: "2026-11-21T00:00:00Z" },
          }),
        };
      }
      return {
        status: 200,
        json: async () => ({
          success: true,
          data: SAMPLE_COMPANIES,
          meta: { requestId: "req-1", timestamp: "2026-11-21T00:00:00Z" },
        }),
      };
    }

    if (url.includes("/api/v1/discovery/suggestions")) {
      return {
        status: 200,
        json: async () => ({
          success: true,
          data: SAMPLE_SUGGESTIONS,
          meta: { requestId: "req-2", timestamp: "2026-11-21T00:00:00Z" },
        }),
      };
    }

    return {
      status: 404,
      json: async () => ({
        success: false,
        error: { code: "NOT_FOUND", message: "Not found" },
        meta: { requestId: "req-404", timestamp: "2026-11-21T00:00:00Z" },
      }),
    };
  });

  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("HomePage", () => {
  afterEach(() => {
    cleanup();
    pushMock.mockClear();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("renders the studio headline, primary search composer, and real live links with zero broken Phase 3-6 routes", async () => {
    stubHomepageFetch();

    const { container } = render(<HomePage />);

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Ask anything about Industry."
    );
    expect(screen.getByRole("combobox", { name: "Ask ForgeX" })).toBeTruthy();

    await waitFor(() => {
      expect(screen.getByText("Bharat Valves Ltd")).toBeTruthy();
    });

    const exactAllowed = new Set([
      "/",
      "#main-content",
      "/#industrial-graph",
      "/#pathways",
      "/login",
      "/register",
      "/saved-searches",
      "/dashboard",
    ]);
    const allowedPrefixes = [
      "/discover",
      "/consult",
      "/company/",
      "/login?",
      "/register?",
    ];
    const unbuiltRoutes = ["/intelligence", "/explore", "/research", "/about"];

    const anchors = Array.from(container.querySelectorAll("a"));
    expect(anchors.length).toBeGreaterThan(5);
    for (const anchor of anchors) {
      const href = anchor.getAttribute("href") ?? "";
      expect(unbuiltRoutes.some((bad) => href === bad || href.startsWith(`${bad}/`))).toBe(false);
      const isAllowed =
        exactAllowed.has(href) || allowedPrefixes.some((prefix) => href.startsWith(prefix));
      expect(isAllowed).toBe(true);
    }
  });

  it("integrates search suggestions with /api/v1/discovery/suggestions and supports keyboard selection into /discover", async () => {
    const fetchMock = stubHomepageFetch();
    render(<HomePage />);

    await waitFor(() => {
      expect(screen.getByText("Bharat Valves Ltd")).toBeTruthy();
    });

    vi.useFakeTimers();
    const input = screen.getByRole("combobox", { name: "Ask ForgeX" });
    fireEvent.change(input, { target: { value: "valve" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(260);
    });

    const suggestionCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes("/api/v1/discovery/suggestions?q=valve")
    );
    expect(suggestionCalls).toHaveLength(1);

    expect(screen.getByRole("listbox")).toBeTruthy();
    expect(screen.getByText("Stainless Steel Ball Valve")).toBeTruthy();

    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(pushMock).toHaveBeenCalledWith("/discover?q=Stainless%20Steel%20Ball%20Valve");
  });

  it("renders featured companies with clickable profile links and honest verification status, plus retry on error", async () => {
    const failFetch = stubHomepageFetch({ failCompanies: true });
    render(<HomePage />);

    await waitFor(() => {
      expect(screen.getByText(/Live company records are temporarily unavailable/)).toBeTruthy();
    });

    failFetch.mockRestore();
    stubHomepageFetch({ failCompanies: false });

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(screen.getByText("Bharat Valves Ltd")).toBeTruthy();
    });

    const verifiedCard = screen.getByText("Bharat Valves Ltd").closest("a");
    expect(verifiedCard?.getAttribute("href")).toBe("/company/bharat-valves");
    expect(verifiedCard?.textContent).toContain("Verified");

    const unverifiedCard = screen.getByText("Krono CNC Works").closest("a");
    expect(unverifiedCard?.getAttribute("href")).toBe("/company/krono-machining");
    expect(unverifiedCard?.textContent).toContain("Listed profile");
  });
});

describe("IndustrialGraphShowcase", () => {
  afterEach(() => {
    cleanup();
  });

  it("switches active graph layers on click and keyboard ArrowRight while keeping honest provenance badges", () => {
    render(<IndustrialGraphShowcase />);

    const companiesTab = screen.getByRole("tab", { name: /Manufacturers & Suppliers/ });
    const productsTab = screen.getByRole("tab", { name: /Products & Specifications/ });
    expect(companiesTab.getAttribute("aria-selected")).toBe("true");
    expect(productsTab.getAttribute("aria-selected")).toBe("false");

    fireEvent.keyDown(companiesTab, { key: "ArrowRight" });
    expect(productsTab.getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel").textContent).toContain("Hierarchical category path");

    const evidenceTab = screen.getByRole("tab", { name: /Evidence & Provenance/ });
    fireEvent.click(evidenceTab);
    expect(evidenceTab.getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel").textContent).toContain("Observed");
    expect(screen.getByRole("tabpanel").textContent).toContain("Extracted");
    expect(screen.getByRole("tabpanel").textContent).toContain("Self-reported");
  });
});

describe("IndustrialNetworkCanvas", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("respects prefers-reduced-motion and renders one static frame without starting an animation loop", () => {
    const noop = () => undefined;
    const mockCtx = {
      setTransform: vi.fn(),
      clearRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      arc: vi.fn(),
      fill: vi.fn(),
      createRadialGradient: vi.fn(() => ({ addColorStop: noop })),
      lineWidth: 1,
      strokeStyle: "",
      fillStyle: "",
    };

    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
      mockCtx as unknown as CanvasRenderingContext2D
    );

    vi.stubGlobal(
      "matchMedia",
      vi.fn((query: string) => ({
        matches: query === "(prefers-reduced-motion: reduce)",
        media: query,
        addEventListener: noop,
        removeEventListener: noop,
      }))
    );

    const rafSpy = vi.spyOn(window, "requestAnimationFrame");
    const errorSpy = vi.spyOn(console, "error");

    render(<IndustrialNetworkCanvas />);

    expect(mockCtx.clearRect).toHaveBeenCalledTimes(1);
    expect(rafSpy).not.toHaveBeenCalled();
    expect(errorSpy).not.toHaveBeenCalled();
  });

  it("falls back cleanly to static architectural SVG when 2D canvas context is unavailable", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    const errorSpy = vi.spyOn(console, "error");

    const { container } = render(<IndustrialNetworkCanvas />);

    expect(container.querySelector("svg")).toBeTruthy();
    expect(container.querySelector("canvas")).toBeNull();
    expect(errorSpy).not.toHaveBeenCalled();
  });
});
