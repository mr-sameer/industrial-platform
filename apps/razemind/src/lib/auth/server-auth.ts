import "server-only";

import type { ApiResponse, AuthTokenPair, LoginRequest, RegisterRequest } from "@platform/shared-types";
import { cookies } from "next/headers";

const REFRESH_COOKIE_NAME =
  process.env.RAZEMIND_REFRESH_COOKIE_NAME || "razemind_refresh_token";
const REFRESH_MAX_AGE_SECONDS = 60 * 60 * 24 * 7;

export function getApiInternalBaseUrl(): string {
  const configured =
    process.env.API_INTERNAL_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL;
  if (configured && configured.trim()) {
    return configured.trim().replace(/\/$/, "");
  }
  if (process.env.NODE_ENV === "production") {
    return "";
  }
  return "http://localhost:8000";
}

export function getClientIp(request: Request): string | null {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded) return forwarded.split(",")[0]?.trim() ?? null;
  return request.headers.get("x-real-ip");
}

export function isSameOriginRequest(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  const host = request.headers.get("host");
  if (!host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

export function setRefreshTokenCookie(refreshToken: string): void {
  cookies().set(REFRESH_COOKIE_NAME, refreshToken, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: REFRESH_MAX_AGE_SECONDS,
  });
}

export function getRefreshTokenCookie(): string | undefined {
  return cookies().get(REFRESH_COOKIE_NAME)?.value;
}

export function clearRefreshTokenCookie(): void {
  cookies().delete(REFRESH_COOKIE_NAME);
}

async function postUpstream<T>(
  path: string,
  body: unknown,
  clientIp?: string | null
): Promise<{ status: number | null; body: ApiResponse<T> }> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (clientIp) headers["X-Forwarded-For"] = clientIp;

  const baseUrl = getApiInternalBaseUrl();
  if (!baseUrl) {
    return {
      status: 503,
      body: {
        success: false,
        error: {
          code: "UPSTREAM_UNAVAILABLE",
          message: "Authentication backend is not configured.",
        },
        meta: { requestId: "n/a", timestamp: new Date().toISOString() },
      },
    };
  }

  try {
    const res = await fetch(`${baseUrl}${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      cache: "no-store",
    });
    const json = (await res.json()) as ApiResponse<T>;
    return { status: res.status, body: json };
  } catch {
    return {
      status: null,
      body: {
        success: false,
        error: {
          code: "UPSTREAM_UNAVAILABLE",
          message: "Authentication service is temporarily unavailable.",
        },
        meta: { requestId: "n/a", timestamp: new Date().toISOString() },
      },
    };
  }
}

export async function loginUpstream(payload: LoginRequest, clientIp?: string | null) {
  return postUpstream<AuthTokenPair>("/api/v1/auth/login", payload, clientIp);
}

export async function registerUpstream(payload: RegisterRequest, clientIp?: string | null) {
  return postUpstream<AuthTokenPair>("/api/v1/auth/register", payload, clientIp);
}

export async function refreshUpstream(refreshToken: string, clientIp?: string | null) {
  return postUpstream<AuthTokenPair>(
    "/api/v1/auth/refresh",
    { refresh_token: refreshToken },
    clientIp
  );
}

export async function logoutUpstream(refreshToken: string): Promise<void> {
  await postUpstream<null>("/api/v1/auth/logout", { refresh_token: refreshToken });
}
