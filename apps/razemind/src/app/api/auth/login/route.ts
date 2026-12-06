import type { ClientSession, LoginRequest } from "@platform/shared-types";
import { NextResponse } from "next/server";

import {
  getClientIp,
  loginUpstream,
  setRefreshTokenCookie,
} from "@/lib/auth/server-auth";

export const maxDuration = 60;

export async function POST(request: Request) {
  const payload = (await request.json()) as LoginRequest;
  const { status: upstreamStatus, body: result } = await loginUpstream(
    payload,
    getClientIp(request)
  );

  if (!result.success) {
    const status = upstreamStatus ?? 502;
    return NextResponse.json(result, { status });
  }

  setRefreshTokenCookie(result.data.refresh_token);
  const session: ClientSession = {
    access_token: result.data.access_token,
    expires_in_minutes: result.data.expires_in_minutes,
    user: result.data.user,
  };
  return NextResponse.json({ success: true, data: session, meta: result.meta });
}
