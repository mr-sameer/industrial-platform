import type { ApiResponse } from "@platform/shared-types";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/lib/api-client";

describe("apiFetch resilience", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("handles 204 No Content without calling res.json()", async () => {
    const jsonSpy = vi.fn().mockRejectedValue(new Error("should not parse body"));
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 204,
        json: jsonSpy,
      })
    );

    const res = await apiFetch<null>("/api/v1/companies/123", { method: "DELETE" });
    expect(res.success).toBe(true);
    expect(jsonSpy).not.toHaveBeenCalled();
  });

  it("preserves backend ApiError envelope codes, messages, and meta requestId", async () => {
    const errorPayload: ApiResponse<never> = {
      success: false,
      error: {
        code: "UNAUTHORIZED",
        message: "Token expired",
      },
      meta: { requestId: "req-401", timestamp: "2026-11-21T00:00:00Z" },
    };

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 401,
        json: async () => errorPayload,
      })
    );

    const res = await apiFetch("/api/v1/companies");
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("UNAUTHORIZED");
      expect(res.error.message).toBe("Token expired");
      expect(res.meta.requestId).toBe("req-401");
    }
  });

  it("returns structured HTTP_502 error when upstream returns non-JSON 502 body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 502,
        json: async () => {
          throw new SyntaxError("Unexpected token '<'");
        },
      })
    );

    const res = await apiFetch("/api/v1/discovery?q=valve");
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("HTTP_502");
      expect(res.error.message).toContain("unavailable");
    }
  });

  it("returns structured HTTP_404 with detail message when error JSON lacks ApiResponse envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 404,
        json: async () => ({ detail: "Company not found" }),
      })
    );

    const res = await apiFetch("/api/v1/companies/slug/unknown");
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("HTTP_404");
      expect(res.error.message).toBe("Company not found");
    }
  });

  it("returns INVALID_RESPONSE when 200 payload misses canonical ApiResponse shape", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 200,
        json: async () => ({ unexpected: true }),
      })
    );

    const res = await apiFetch("/api/v1/extraction/jobs");
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("INVALID_RESPONSE");
    }
  });

  it("returns TIMEOUT when timeoutMs elapses and does not forward timeoutMs to fetch", async () => {
    vi.useFakeTimers();

    const fetchMock = vi.fn().mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        })
    );
    vi.stubGlobal("fetch", fetchMock);

    const promise = apiFetch("/api/v1/discovery?q=pump", { timeoutMs: 250 });
    await vi.advanceTimersByTimeAsync(260);
    const res = await promise;

    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("TIMEOUT");
    }
    const passedInit = fetchMock.mock.calls[0]?.[1] as Record<string, unknown> | undefined;
    expect(passedInit).toBeTruthy();
    expect("timeoutMs" in (passedInit ?? {})).toBe(false);
  });

  it("returns ABORTED when caller AbortController cancels the request", async () => {
    const controller = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(
        (_url: string, init?: RequestInit) =>
          new Promise((_resolve, reject) => {
            if (init?.signal?.aborted) {
              reject(new DOMException("Aborted", "AbortError"));
              return;
            }
            init?.signal?.addEventListener("abort", () => {
              reject(new DOMException("Aborted", "AbortError"));
            });
          })
      )
    );

    const promise = apiFetch("/api/v1/discovery/suggestions?q=steel", {
      signal: controller.signal,
    });
    controller.abort();
    const res = await promise;

    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("ABORTED");
    }
  });

  it("returns NETWORK_ERROR when fetch rejects with a transport failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    const res = await apiFetch("/api/v1/health");
    expect(res.success).toBe(false);
    if (!res.success) {
      expect(res.error.code).toBe("NETWORK_ERROR");
    }
  });

  it("preserves Authorization headers and explicit baseUrl override", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      status: 200,
      json: async () => ({
        success: true,
        data: { ok: true },
        meta: { requestId: "r1", timestamp: "now" },
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch(
      "/api/v1/companies/me",
      { headers: { Authorization: "Bearer secret-token" } },
      "http://api:8000"
    );

    expect(fetchMock.mock.calls[0]?.[0]).toBe("http://api:8000/api/v1/companies/me");
    const passedHeaders = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(passedHeaders.Authorization).toBe("Bearer secret-token");
    expect(passedHeaders["Content-Type"]).toBe("application/json");
  });
});
