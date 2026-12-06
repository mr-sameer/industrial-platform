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
  useState,
  type ReactNode,
} from "react";

export interface AuthContextValue {
  user: UserPublic | null;
  accessToken: string | null;
  status: "loading" | "authenticated" | "unauthenticated";
  login: (
    payload: LoginRequest
  ) => Promise<{ ok: true } | { ok: false; message: string }>;
  register: (
    payload: RegisterRequest
  ) => Promise<{ ok: true } | { ok: false; message: string }>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [status, setStatus] = useState<
    "loading" | "authenticated" | "unauthenticated"
  >("loading");

  const applySession = useCallback((session: ClientSession) => {
    setUser(session.user);
    setAccessToken(session.access_token);
    setStatus("authenticated");
  }, []);

  const clearSession = useCallback(() => {
    setUser(null);
    setAccessToken(null);
    setStatus("unauthenticated");
  }, []);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      try {
        const res = await fetch("/api/auth/refresh", {
          method: "POST",
          credentials: "same-origin",
        });
        if (!active) return;
        if (!res.ok) {
          clearSession();
          return;
        }
        const json = (await res.json()) as ApiResponse<ClientSession | null>;
        if (!active) return;
        if (json.success && json.data) {
          applySession(json.data);
        } else {
          clearSession();
        }
      } catch {
        if (active) clearSession();
      }
    }
    void bootstrap();
    return () => {
      active = false;
    };
  }, [applySession, clearSession]);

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
    [applySession]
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
    [applySession]
  );

  const logout = useCallback(async () => {
    try {
      const res = await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
      });
      await res.text().catch(() => null);
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const value = useMemo<AuthContextValue>(
    () => ({ user, accessToken, status, login, register, logout }),
    [user, accessToken, status, login, register, logout]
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
