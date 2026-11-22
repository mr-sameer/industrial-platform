import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import ConsultPage from "@/app/consult/page";
import { apiFetch, parseRetryAfterMs } from "@/lib/api-client";
import type * as ProductsLib from "@/lib/products";
import { listCategories, listCategorySpecifications } from "@/lib/products";
import type * as RequirementsApiLib from "@/lib/requirements-api";
import { createRequirement, discoverFromRequirement, extractRequirement, getRequirementMatches } from "@/lib/requirements-api";

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    status: "authenticated",
    accessToken: "token-user",
    async resolveAuth() {
      return { status: "authenticated" as const, accessToken: "token-user" };
    },
  }),
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/lib/products", async () => {
  const actual = await vi.importActual<typeof ProductsLib>("@/lib/products");
  return {
    ...actual,
    listCategories: vi.fn(),
    listCategorySpecifications: vi.fn(),
  };
});

vi.mock("@/lib/requirements-api", async () => {
  const actual = await vi.importActual<typeof RequirementsApiLib>("@/lib/requirements-api");
  return {
    ...actual,
    createRequirement: vi.fn(),
    getRequirementMatches: vi.fn(),
    discoverFromRequirement: vi.fn(),
  };
});

describe("HTTP 429 & Nemotron Rate-Limit Handling", () => {
  beforeAll(() => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
  });

  beforeEach(() => {
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("parses Retry-After integer seconds and clamps to maxDelayMs", () => {
    expect(parseRetryAfterMs("2", 10_000)).toBe(2000);
    expect(parseRetryAfterMs("60", 15_000)).toBe(15_000);
    expect(parseRetryAfterMs("invalid")).toBeNull();
    expect(parseRetryAfterMs(null)).toBeNull();
  });

  it("retries AI endpoints on HTTP 429 respecting Retry-After and succeeds without stripping options", async () => {
    vi.useFakeTimers();

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        status: 429,
        headers: new Headers({ "Retry-After": "1" }),
        json: async () => ({
          success: false,
          error: { code: "RATE_LIMITED", message: "Too many requests" },
        }),
      })
      .mockResolvedValueOnce({
        status: 200,
        headers: new Headers(),
        json: async () => ({
          success: true,
          data: { source: "nemotron", overallConfidence: 0.9 },
          meta: { requestId: "r-ok", timestamp: "now" },
        }),
      });
    vi.stubGlobal("fetch", fetchMock);

    const pending = apiFetch("/api/v1/requirements/extract", {
      method: "POST",
      body: JSON.stringify({ text: "5HP centrifugal pump" }),
      retryOnRateLimit: { maxRetries: 2, baseDelayMs: 100, maxDelayMs: 5000 },
    });

    await vi.advanceTimersByTimeAsync(1100);
    const res = await pending;

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(res.success).toBe(true);
    const passedInit = fetchMock.mock.calls[0]?.[1] as Record<string, unknown>;
    expect("retryOnRateLimit" in passedInit).toBe(false);
  });

  it("returns explicit RATE_LIMITED error after bounded retries exhaust (never silent success)", async () => {
    vi.useFakeTimers();

    const fetchMock = vi.fn().mockResolvedValue({
      status: 429,
      headers: new Headers({ "Retry-After": "2" }),
      json: async () => ({ detail: "Nemotron rate limit exceeded" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const pending = apiFetch("/api/v1/intelligence/extract", {
      method: "POST",
      retryOnRateLimit: { maxRetries: 2, baseDelayMs: 50, maxDelayMs: 3000 },
    });

    await vi.advanceTimersByTimeAsync(5000);
    const res = await pending;

    // 1 initial attempt + 2 retries = 3 calls total
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("RATE_LIMITED");
      expect(res.error.message).toContain("Nemotron rate limit exceeded");
    }
  });

  it("does not automatically retry non-AI endpoints on 429 by default", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      status: 429,
      headers: new Headers({ "Retry-After": "5" }),
      json: async () => ({ detail: "Too many requests" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await apiFetch("/api/v1/products/search");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("RATE_LIMITED");
    }
  });

  it("deduplicates simultaneous identical extractRequirement calls", async () => {
    let resolveFetch!: (val: unknown) => void;
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFetch = resolve;
        })
    );
    vi.stubGlobal("fetch", fetchMock);

    const p1 = extractRequirement({ text: "Need 10kW pump" }, "token-1");
    const p2 = extractRequirement({ text: "Need 10kW pump" }, "token-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);

    resolveFetch({
      status: 200,
      headers: new Headers(),
      json: async () => ({
        success: true,
        data: { extraction: { technicalCriteria: [] }, ambiguities: [], unrecognized: [], source: "hybrid", overallConfidence: 0.9 },
        meta: { requestId: "r1", timestamp: "now" },
      }),
    });

    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1.success).toBe(true);
    expect(r2.success).toBe(true);
  });

  it("shows a clear rate-limit notice and preserves deterministic fallback in ConsultPage on 429", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 429,
        headers: new Headers({ "Retry-After": "1" }),
        json: async () => ({
          success: false,
          error: { code: "RATE_LIMITED", message: "Rate limit exceeded" },
          meta: { requestId: "r-429", timestamp: "now" },
        }),
      })
    );

    vi.mocked(listCategories).mockResolvedValue({
      success: true,
      data: [{ id: "cat-1", name: "custom parts", slug: "custom-parts", parent_id: null }],
      meta: { requestId: "r1", timestamp: "now" },
    });
    vi.mocked(listCategorySpecifications).mockResolvedValue({
      success: true,
      data: [],
      meta: { requestId: "r2", timestamp: "now" },
    });
    vi.mocked(createRequirement).mockResolvedValue({
      success: true,
      data: { id: "req-1" } as never,
      meta: { requestId: "r3", timestamp: "now" },
    });
    vi.mocked(getRequirementMatches).mockResolvedValue({
      success: true,
      data: {
        requirement_id: "req-1",
        status: "computed",
        total_candidates_considered: 0,
        more_candidates_may_exist: false,
        excluded_for_hard_criteria: 0,
        returned_count: 0,
        matches: [],
      },
      meta: { requestId: "r4", timestamp: "now" },
    });
    vi.mocked(discoverFromRequirement).mockResolvedValue({
      success: true,
      data: { results: [], external_leads: [] } as never,
      meta: { requestId: "r5", timestamp: "now" },
    });

    render(<ConsultPage />);

    const input = screen.getByLabelText("Your message");
    fireEvent.change(input, { target: { value: "I need custom parts" } });
    fireEvent.submit(input.closest("form")!);
    fireEvent.click(screen.getByText("Manufacturer"));
    fireEvent.click(screen.getByText("India"));
    fireEvent.click(screen.getByText("None"));

    fireEvent.click(screen.getByRole("button", { name: "Search now" }));

    await waitFor(
      () => expect(screen.getByText(/temporarily rate-limited.*deterministic requirement matching/i)).toBeTruthy(),
      { timeout: 6000 }
    );
    await waitFor(() => expect(createRequirement).toHaveBeenCalledTimes(1));
  });
});
