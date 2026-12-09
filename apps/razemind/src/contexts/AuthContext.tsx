"use client";

import type {
  ApiResponse,
  ClientSession,
  LoginRequest,
  RegisterRequest,
  UserPublic,
} from "@platform/shared-types";
import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

const AUTH_LOCK_NAME = "razemind_auth_refresh";
const AUTH_LOCK_STORAGE_KEY = "razemind_auth_refresh_lock_v1";
const AUTH_CHANNEL_NAME = "razemind_auth_channel_v1";
const DEFAULT_REFRESH_MARGIN_MS = 120_000; // 2 minutes before 15-min expiry
const LOCK_LEASE_MS = 10_000;
const LOCK_WAIT_TIMEOUT_MS = 12_000;

export interface RefreshAccessTokenOptions {
  force?: boolean;
  minValidityMs?: number;
}

export interface AuthContextValue {
  user: UserPublic | null;
  accessToken: string | null;
  status: "loading" | "authenticated" | "unauthenticated";
  sessionExpired: boolean;
  refreshAccessToken: (
    options?: RefreshAccessTokenOptions
  ) => Promise<string | null>;
  login: (
    payload: LoginRequest
  ) => Promise<{ ok: true } | { ok: false; message: string }>;
  register: (
    payload: RegisterRequest
  ) => Promise<{ ok: true } | { ok: false; message: string }>;
  logout: () => Promise<void>;
}

type AuthBroadcastMessage =
  | { type: "SESSION_REFRESHED"; session: ClientSession }
  | { type: "SESSION_EXPIRED" }
  | { type: "LOGOUT" };

const AuthContext = createContext<AuthContextValue | null>(null);

function computeRefreshDelayMs(expiresInMinutes: number): number {
  const totalMs = Math.max(1_000, expiresInMinutes * 60_000);
  const marginMs = Math.min(DEFAULT_REFRESH_MARGIN_MS, Math.floor(totalMs * 0.2));
  return Math.max(1_000, totalMs - marginMs);
}

async function withCrossTabLock<T>(fn: () => Promise<T>): Promise<T> {
  if (
    typeof navigator !== "undefined" &&
    navigator.locks &&
    typeof navigator.locks.request === "function"
  ) {
    return navigator.locks.request(AUTH_LOCK_NAME, fn);
  }

  // Fallback for environments without Web Locks API (e.g. older browsers / JSDOM):
  // localStorage lease lock with jittered backoff.
  if (typeof window === "undefined" || !window.localStorage) {
    return fn();
  }

  const ownerId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random()}`;
  const deadline = Date.now() + LOCK_WAIT_TIMEOUT_MS;

  while (Date.now() < deadline) {
    const now = Date.now();
    try {
      const raw = window.localStorage.getItem(AUTH_LOCK_STORAGE_KEY);
      const existing = raw
        ? (JSON.parse(raw) as { ownerId?: string; expiresAt?: number })
        : null;
      if (!existing || !existing.expiresAt || existing.expiresAt <= now) {
        window.localStorage.setItem(
          AUTH_LOCK_STORAGE_KEY,
          JSON.stringify({ ownerId, expiresAt: now + LOCK_LEASE_MS })
        );
        const verifyRaw = window.localStorage.getItem(AUTH_LOCK_STORAGE_KEY);
        const verified = verifyRaw
          ? (JSON.parse(verifyRaw) as { ownerId?: string })
          : null;
        if (verified?.ownerId === ownerId) {
          try {
            return await fn();
          } finally {
            try {
              const currentRaw = window.localStorage.getItem(
                AUTH_LOCK_STORAGE_KEY
              );
              const current = currentRaw
                ? (JSON.parse(currentRaw) as { ownerId?: string })
                : null;
              if (current?.ownerId === ownerId) {
                window.localStorage.removeItem(AUTH_LOCK_STORAGE_KEY);
              }
            } catch {
              // ignore storage cleanup errors
            }
          }
        }
      }
    } catch {
      // Storage unavailable (e.g. private mode quota); proceed without cross-tab lock
      return fn();
    }

    await new Promise((resolve) =>
      setTimeout(resolve, 40 + Math.floor(Math.random() * 40))
    );
  }

  return fn();
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [status, setStatus] = useState<
    "loading" | "authenticated" | "unauthenticated"
  >("loading");
  const [sessionExpired, setSessionExpired] = useState(false);

  const accessTokenRef = useRef<string | null>(null);
  const expiresAtRef = useRef<number>(0);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlightRefreshRef = useRef<Promise<string | null> | null>(null);
  const logoutEpochRef = useRef(0);
  const mountedRef = useRef(true);
  const channelRef = useRef<BroadcastChannel | null>(null);
  const wasAuthenticatedRef = useRef(false);

  const clearRefreshTimer = useCallback(() => {
    if (refreshTimerRef.current !== null) {
      clearTimeout(refreshTimerRef.current);
      refreshTimerRef.current = null;
    }
  }, []);

  const broadcast = useCallback((msg: AuthBroadcastMessage) => {
    try {
      channelRef.current?.postMessage(msg);
    } catch {
      // ignore closed/unavailable channel
    }
  }, []);

  const clearSession = useCallback(
    (opts?: { expired?: boolean }) => {
      clearRefreshTimer();
      accessTokenRef.current = null;
      expiresAtRef.current = 0;
      const shouldMarkExpired = Boolean(
        opts?.expired && wasAuthenticatedRef.current
      );
      wasAuthenticatedRef.current = false;
      if (!mountedRef.current) return;
      setUser(null);
      setAccessToken(null);
      setStatus("unauthenticated");
      setSessionExpired(shouldMarkExpired);
    },
    [clearRefreshTimer]
  );

  const applySessionRef = useRef<(session: ClientSession) => void>(() => {});

  const executeRefresh = useCallback(
    async (options?: RefreshAccessTokenOptions): Promise<string | null> => {
      const force = Boolean(options?.force);
      const minValidityMs = options?.minValidityMs ?? 60_000;

      if (
        !force &&
        accessTokenRef.current &&
        expiresAtRef.current - Date.now() > minValidityMs
      ) {
        return accessTokenRef.current;
      }

      if (inFlightRefreshRef.current) {
        return inFlightRefreshRef.current;
      }

      const startEpoch = logoutEpochRef.current;

      const promise = (async (): Promise<string | null> => {
        return withCrossTabLock(async () => {
          // Re-check after acquiring cross-tab lock: another tab may have just refreshed
          // and broadcast the new session to us.
          if (logoutEpochRef.current !== startEpoch) {
            return null;
          }
          if (
            !force &&
            accessTokenRef.current &&
            expiresAtRef.current - Date.now() > minValidityMs
          ) {
            return accessTokenRef.current;
          }

          try {
            const res = await fetch("/api/auth/refresh", {
              method: "POST",
              credentials: "same-origin",
            });
            if (logoutEpochRef.current !== startEpoch) {
              return null;
            }
            if (!res.ok) {
              clearSession({ expired: true });
              broadcast({ type: "SESSION_EXPIRED" });
              return null;
            }
            const json = (await res.json()) as ApiResponse<ClientSession | null>;
            if (logoutEpochRef.current !== startEpoch) {
              return null;
            }
            if (json.success && json.data) {
              applySessionRef.current(json.data);
              broadcast({ type: "SESSION_REFRESHED", session: json.data });
              return json.data.access_token;
            }
            clearSession({ expired: false });
            return null;
          } catch {
            // Transient network error during background refresh should not wipe
            // a still-valid session unless we were in initial loading state.
            if (mountedRef.current && !accessTokenRef.current) {
              clearSession({ expired: false });
            }
            return null;
          }
        });
      })().finally(() => {
        if (inFlightRefreshRef.current === promise) {
          inFlightRefreshRef.current = null;
        }
      });

      inFlightRefreshRef.current = promise;
      return promise;
    },
    [broadcast, clearSession]
  );

  const applySession = useCallback(
    (session: ClientSession) => {
      const expiresInMinutes =
        typeof session.expires_in_minutes === "number" &&
        session.expires_in_minutes > 0
          ? session.expires_in_minutes
          : 15;
      accessTokenRef.current = session.access_token;
      expiresAtRef.current = Date.now() + expiresInMinutes * 60_000;
      wasAuthenticatedRef.current = true;

      clearRefreshTimer();
      const delayMs = computeRefreshDelayMs(expiresInMinutes);
      refreshTimerRef.current = setTimeout(() => {
        void executeRefresh({ force: true });
      }, delayMs);

      if (!mountedRef.current) return;
      setUser(session.user);
      setAccessToken(session.access_token);
      setStatus("authenticated");
      setSessionExpired(false);
    },
    [clearRefreshTimer, executeRefresh]
  );

  applySessionRef.current = applySession;

  useEffect(() => {
    mountedRef.current = true;
    if (typeof BroadcastChannel !== "undefined") {
      try {
        const ch = new BroadcastChannel(AUTH_CHANNEL_NAME);
        ch.onmessage = (evt: MessageEvent<AuthBroadcastMessage>) => {
          const msg = evt.data;
          if (!msg || typeof msg !== "object") return;
          if (msg.type === "SESSION_REFRESHED" && msg.session) {
            applySession(msg.session);
          } else if (msg.type === "SESSION_EXPIRED") {
            clearSession({ expired: true });
          } else if (msg.type === "LOGOUT") {
            logoutEpochRef.current += 1;
            clearSession({ expired: false });
          }
        };
        channelRef.current = ch;
      } catch {
        channelRef.current = null;
      }
    }

    void executeRefresh({ force: true });

    return () => {
      mountedRef.current = false;
      clearRefreshTimer();
      try {
        channelRef.current?.close();
      } catch {
        // ignore
      }
      channelRef.current = null;
    };
  }, [applySession, clearRefreshTimer, clearSession, executeRefresh]);

  const login = useCallback(
    async (payload: LoginRequest) => {
      try {
        const res = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify(payload),
        });
        const json = (await res.json()) as ApiResponse<ClientSession>;
        if (res.ok && json.success) {
          applySession(json.data);
          broadcast({ type: "SESSION_REFRESHED", session: json.data });
          return { ok: true as const };
        }
        return {
          ok: false as const,
          message: !json.success
            ? json.error.message
            : "Invalid email or password.",
        };
      } catch {
        return {
          ok: false as const,
          message: "Could not reach authentication service. Please try again.",
        };
      }
    },
    [applySession, broadcast]
  );

  const register = useCallback(
    async (payload: RegisterRequest) => {
      try {
        const res = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify(payload),
        });
        const json = (await res.json()) as ApiResponse<ClientSession>;
        if (res.ok && json.success) {
          applySession(json.data);
          broadcast({ type: "SESSION_REFRESHED", session: json.data });
          return { ok: true as const };
        }
        return {
          ok: false as const,
          message: !json.success
            ? json.error.message
            : "Registration failed. Please check your details.",
        };
      } catch {
        return {
          ok: false as const,
          message: "Could not reach registration service. Please try again.",
        };
      }
    },
    [applySession, broadcast]
  );

  const logout = useCallback(async () => {
    logoutEpochRef.current += 1;
    clearSession({ expired: false });
    broadcast({ type: "LOGOUT" });
    try {
      const res = await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
      });
      await res.text().catch(() => null);
    } catch {
      // ignore network error on logout
    }
  }, [broadcast, clearSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      accessToken,
      status,
      sessionExpired,
      refreshAccessToken: executeRefresh,
      login,
      register,
      logout,
    }),
    [
      user,
      accessToken,
      status,
      sessionExpired,
      executeRefresh,
      login,
      register,
      logout,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
