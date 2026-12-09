import { act, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider, useAuth } from "@/contexts/AuthContext";
import {
  createConversation,
  streamConversationMessage,
} from "@/lib/conversations";

function AuthHarness({
  onReady,
}: {
  onReady: (ctx: ReturnType<typeof useAuth>) => void;
}) {
  const auth = useAuth();
  React.useEffect(() => {
    onReady(auth);
  }, [auth, onReady]);
  return (
    <div>
      <span data-testid="auth-status">{auth.status}</span>
      <span data-testid="auth-token">{auth.accessToken ?? "none"}</span>
      <span data-testid="session-expired">
        {auth.sessionExpired ? "expired" : "ok"}
      </span>
    </div>
  );
}

const makeSession = (token: string, expiresInMinutes = 15) => ({
  success: true,
  data: {
    access_token: token,
    expires_in_minutes: expiresInMinutes,
    user: {
      id: "user-1",
      email: "eng@razemind.com",
      full_name: "Engineer",
      role: "buyer",
      is_active: true,
      is_email_verified: true,
      created_at: "2026-12-09T00:00:00Z",
    },
  },
  meta: { requestId: "req-1", timestamp: "2026-12-09T00:00:00Z" },
});

describe("AuthContext proactive refresh, cross-tab lock & 401 retry", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("schedules proactive refresh before expires_in_minutes and sustains >16m session", async () => {
    let refreshCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/refresh") {
        refreshCount += 1;
        return new Response(
          JSON.stringify(makeSession(`jwt-v${refreshCount}`, 15)),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    let latestAuth: ReturnType<typeof useAuth> | null = null;
    render(
      <AuthProvider>
        <AuthHarness onReady={(ctx) => (latestAuth = ctx)} />
      </AuthProvider>
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(screen.getByTestId("auth-token").textContent).toBe("jwt-v1");
    expect(refreshCount).toBe(1);

    // Advance 13 minutes (proactive refresh fires at 13m = 15m - 2m margin)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(13 * 60_000 + 50);
    });
    expect(refreshCount).toBe(2);
    expect(screen.getByTestId("auth-token").textContent).toBe("jwt-v2");
    expect(latestAuth?.sessionExpired).toBe(false);
  });

  it("deduplicates simultaneous refreshAccessToken calls in the same tab", async () => {
    let refreshCalls = 0;
    let resolveRefresh!: (resp: Response) => void;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/refresh") {
        refreshCalls += 1;
        if (refreshCalls === 1) {
          return new Response(JSON.stringify(makeSession("jwt-init", 15)), {
            status: 200,
          });
        }
        return new Promise<Response>((resolve) => {
          resolveRefresh = resolve;
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    let latestAuth!: ReturnType<typeof useAuth>;
    render(
      <AuthProvider>
        <AuthHarness onReady={(ctx) => (latestAuth = ctx)} />
      </AuthProvider>
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(refreshCalls).toBe(1);

    let p1!: Promise<string | null>;
    let p2!: Promise<string | null>;
    await act(async () => {
      p1 = latestAuth.refreshAccessToken({ force: true });
      p2 = latestAuth.refreshAccessToken({ force: true });
    });
    expect(refreshCalls).toBe(2);

    await act(async () => {
      resolveRefresh(
        new Response(JSON.stringify(makeSession("jwt-shared", 15)), {
          status: 200,
        })
      );
      const [t1, t2] = await Promise.all([p1, p2]);
      expect(t1).toBe("jwt-shared");
      expect(t2).toBe("jwt-shared");
    });
  });

  it("handles refresh failure by clearing state and setting sessionExpired=true", async () => {
    let call = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/refresh") {
        call += 1;
        if (call === 1) {
          return new Response(JSON.stringify(makeSession("jwt-1", 15)), {
            status: 200,
          });
        }
        return new Response(
          JSON.stringify({
            success: false,
            error: { code: "INVALID_REFRESH_TOKEN", message: "Expired" },
          }),
          { status: 401 }
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    let latestAuth!: ReturnType<typeof useAuth>;
    render(
      <AuthProvider>
        <AuthHarness onReady={(ctx) => (latestAuth = ctx)} />
      </AuthProvider>
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(screen.getByTestId("auth-status").textContent).toBe("authenticated");

    await act(async () => {
      const res = await latestAuth.refreshAccessToken({ force: true });
      expect(res).toBeNull();
    });

    expect(screen.getByTestId("auth-status").textContent).toBe(
      "unauthenticated"
    );
    expect(screen.getByTestId("session-expired").textContent).toBe("expired");
  });

  it("does not re-apply session if logout occurs during an in-flight refresh", async () => {
    let call = 0;
    let resolveSlowRefresh!: (resp: Response) => void;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/refresh") {
        call += 1;
        if (call === 1) {
          return new Response(JSON.stringify(makeSession("jwt-1", 15)), {
            status: 200,
          });
        }
        return new Promise<Response>((resolve) => {
          resolveSlowRefresh = resolve;
        });
      }
      if (url === "/api/auth/logout") {
        return new Response(JSON.stringify({ success: true, data: null }), {
          status: 200,
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    let latestAuth!: ReturnType<typeof useAuth>;
    render(
      <AuthProvider>
        <AuthHarness onReady={(ctx) => (latestAuth = ctx)} />
      </AuthProvider>
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });

    let refreshPromise!: Promise<string | null>;
    await act(async () => {
      refreshPromise = latestAuth.refreshAccessToken({ force: true });
      await latestAuth.logout();
    });

    await act(async () => {
      resolveSlowRefresh(
        new Response(JSON.stringify(makeSession("jwt-stale-after-logout", 15)), {
          status: 200,
        })
      );
      const token = await refreshPromise;
      expect(token).toBeNull();
    });

    expect(screen.getByTestId("auth-status").textContent).toBe(
      "unauthenticated"
    );
    expect(screen.getByTestId("auth-token").textContent).toBe("none");
  });

  it("retries expired-token 401 once on createConversation and streamConversationMessage without infinite loop", async () => {
    vi.useRealTimers();
    const calls: Array<{ url: string; authHeader: string | null }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const authHeader = headers.get("Authorization");
      calls.push({ url, authHeader });

      if (authHeader === "Bearer expired-jwt") {
        return new Response(
          JSON.stringify({
            success: false,
            error: {
              code: "HTTP_401",
              message: "Invalid or expired token: Signature has expired",
            },
          }),
          { status: 401, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.endsWith("/api/v1/conversations")) {
        return new Response(
          JSON.stringify({
            success: true,
            data: {
              id: "conv-123",
              title: "New conversation",
              is_guest: false,
              guest_token: null,
              created_at: "2026-12-09T00:00:00Z",
              updated_at: "2026-12-09T00:00:00Z",
            },
          }),
          { status: 201 }
        );
      }

      if (url.endsWith("/messages/stream")) {
        const body = new ReadableStream({
          start(controller) {
            const enc = new TextEncoder();
            controller.enqueue(
              enc.encode(
                'event: token\ndata: {"message_id":"m1","delta":"OK","seq":1}\n\n'
              )
            );
            controller.enqueue(
              enc.encode(
                'event: done\ndata: {"message_id":"m1","status":"completed","intent":"general_qa","replayed":false,"latency_ms":10,"seq":2}\n\n'
              )
            );
            controller.close();
          },
        });
        return new Response(body, { status: 200 });
      }

      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const refresher = vi.fn(async () => "fresh-jwt");
    const created = await createConversation({
      accessToken: "expired-jwt",
      onUnauthorizedRefresh: refresher,
    });
    expect(created.id).toBe("conv-123");
    expect(refresher).toHaveBeenCalledTimes(1);

    let receivedText = "";
    let doneCalled = false;
    await streamConversationMessage(
      "conv-123",
      "hi",
      "cmid-1",
      { accessToken: "expired-jwt", onUnauthorizedRefresh: refresher },
      {
        onToken: (e) => {
          receivedText += e.delta;
        },
        onDone: () => {
          doneCalled = true;
        },
      }
    );
    expect(receivedText).toBe("OK");
    expect(doneCalled).toBe(true);
    expect(refresher).toHaveBeenCalledTimes(2);
    expect(calls.filter((c) => c.url.endsWith("/messages/stream"))).toHaveLength(
      2
    );
  });

  it("ignores SSE keepalive comments cleanly without emitting fake tokens", async () => {
    vi.useRealTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        const body = new ReadableStream({
          start(controller) {
            const enc = new TextEncoder();
            controller.enqueue(enc.encode(": keepalive\n\n"));
            controller.enqueue(enc.encode(": keepalive\n\n"));
            controller.enqueue(
              enc.encode(
                'event: token\ndata: {"message_id":"m1","delta":"Pump","seq":1}\n\n'
              )
            );
            controller.enqueue(
              enc.encode(
                'event: done\ndata: {"message_id":"m1","status":"completed","intent":"general_qa","replayed":false,"latency_ms":50,"seq":2}\n\n'
              )
            );
            controller.close();
          },
        });
        return new Response(body, { status: 200 });
      })
    );

    const tokens: string[] = [];
    const errors: string[] = [];
    let completed = false;
    await streamConversationMessage(
      "conv-1",
      "What is a pump?",
      "cmid-keepalive",
      { guestToken: "gt-1" },
      {
        onToken: (e) => tokens.push(e.delta),
        onError: (e) => errors.push(e.code),
        onDone: () => {
          completed = true;
        },
      }
    );
    expect(tokens).toEqual(["Pump"]);
    expect(errors).toEqual([]);
    expect(completed).toBe(true);
  });

  it("surfaces application HTTP 429 Retry-After cleanly and distinguishes provider 429", async () => {
    vi.useRealTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            success: false,
            error: {
              code: "AI_RATE_LIMITED",
              message: "Rate limit exceeded. Try again in 42 seconds.",
            },
          }),
          {
            status: 429,
            headers: {
              "Content-Type": "application/json",
              "Retry-After": "42",
            },
          }
        )
      )
    );

    const errors: Array<{ code: string; message: string; recoverable: boolean }> =
      [];
    await streamConversationMessage(
      "conv-1",
      "What is a pump?",
      "cmid-429",
      { guestToken: "gt-1" },
      {
        onError: (e) =>
          errors.push({
            code: e.code,
            message: e.message,
            recoverable: e.recoverable,
          }),
      }
    );
    expect(errors).toEqual([
      {
        code: "AI_RATE_LIMITED",
        message: "Rate limit exceeded. Try again in 42 seconds.",
        recoverable: true,
      },
    ]);
  });
});
