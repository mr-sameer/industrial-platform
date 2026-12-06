import { NextResponse } from "next/server";

import {
  clearRefreshTokenCookie,
  getRefreshTokenCookie,
  isSameOriginRequest,
  logoutUpstream,
} from "@/lib/auth/server-auth";

export const maxDuration = 60;

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return new NextResponse(null, { status: 403 });
  }

  const refreshToken = getRefreshTokenCookie();
  if (refreshToken) {
    await logoutUpstream(refreshToken);
  }
  clearRefreshTokenCookie();
  return NextResponse.json(
    {
      success: true,
      data: null,
      meta: { requestId: "n/a", timestamp: new Date().toISOString() },
    },
    { status: 200 }
  );
}
