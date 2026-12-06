import type { ClientSession } from "@platform/shared-types";
import { NextResponse } from "next/server";

import {
  clearRefreshTokenCookie,
  getClientIp,
  getRefreshTokenCookie,
  isSameOriginRequest,
  refreshUpstream,
  setRefreshTokenCookie,
} from "@/lib/auth/server-auth";

export const maxDuration = 60;

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: "FORBIDDEN_ORIGIN",
          message: "Cross-site requests are not allowed.",
        },
        meta: { requestId: "n/a", timestamp: new Date().toISOString() },
      },
      { status: 403 }
    );
  }

  const refreshToken = getRefreshTokenCookie();
  if (!refreshToken) {
    return NextResponse.json(
      {
        success: true,
        data: null,
        meta: { requestId: "n/a", timestamp: new Date().toISOString() },
      },
      { status: 200 }
    );
  }

  const { status, body: result } = await refreshUpstream(
    refreshToken,
    getClientIp(request)
  );
  if (!result.success) {
    if (status === 401 || status === 403) {
      clearRefreshTokenCookie();
    }
    return NextResponse.json(result, { status: status ?? 503 });
  }

  setRefreshTokenCookie(result.data.refresh_token);
  const session: ClientSession = {
    access_token: result.data.access_token,
    expires_in_minutes: result.data.expires_in_minutes,
    user: result.data.user,
  };
  return NextResponse.json({ success: true, data: session, meta: result.meta });
}
