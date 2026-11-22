import type { ApiMeta, ApiResponse } from "@platform/shared-types";

import { env } from "@/config/env";
import { logger } from "@/lib/logger";

export interface RateLimitRetryConfig {
  /** Maximum retry attempts on HTTP 429 (clamped to 3). Default: 2 for AI endpoints, 0 otherwise. */
  maxRetries?: number;
  /** Base delay in ms for exponential backoff when Retry-After is absent. Default: 1000. */
  baseDelayMs?: number;
  /** Maximum delay in ms to wait on any single retry. Default: 15000. */
  maxDelayMs?: number;
}

export interface ApiFetchInit extends RequestInit {
  /** Optional request timeout in milliseconds. Never forwarded to fetch(). */
  timeoutMs?: number;
  /** Configure or disable HTTP 429 retry behavior. Never forwarded to fetch(). */
  retryOnRateLimit?: boolean | RateLimitRetryConfig;
}

/**
 * Endpoints backed by external LLM / extraction workers that may respond with
 * HTTP 429 + Retry-After under burst load and benefit from bounded retries.
 */
export const AI_RATE_LIMITED_PATHS = [
  "/api/v1/requirements/extract",
  "/api/v1/intelligence/",
  "/api/v1/acquisition/jobs",
  "/api/v1/extraction/",
] as const;

const DEFAULT_AI_RETRY_CONFIG = {
  maxRetries: 2,
  baseDelayMs: 1000,
  maxDelayMs: 15_000,
};

const HARD_MAX_RATE_LIMIT_RETRIES = 3;

export function parseRetryAfterMs(headerValue: string | null, maxDelayMs = 15_000): number | null {
  if (!headerValue) return null;
  const trimmed = headerValue.trim();
  if (!trimmed) return null;

  if (/^\d+(?:\.\d+)?$/.test(trimmed)) {
    const seconds = Number(trimmed);
    if (!Number.isFinite(seconds) || seconds < 0) return null;
    return Math.min(Math.round(seconds * 1000), maxDelayMs);
  }

  const parsedDateMs = Date.parse(trimmed);
  if (Number.isNaN(parsedDateMs)) return null;
  return Math.min(Math.max(0, parsedDateMs - Date.now()), maxDelayMs);
}

function resolveRateLimitConfig(
  path: string,
  setting?: boolean | RateLimitRetryConfig
): { maxRetries: number; baseDelayMs: number; maxDelayMs: number } {
  if (setting === false) {
    return { maxRetries: 0, baseDelayMs: 0, maxDelayMs: 0 };
  }
  if (setting === true) {
    return { ...DEFAULT_AI_RETRY_CONFIG };
  }
  if (typeof setting === "object" && setting !== null) {
    const maxRetries = Math.min(
      Math.max(0, Math.floor(setting.maxRetries ?? DEFAULT_AI_RETRY_CONFIG.maxRetries)),
      HARD_MAX_RATE_LIMIT_RETRIES
    );
    const baseDelayMs = Math.max(0, setting.baseDelayMs ?? DEFAULT_AI_RETRY_CONFIG.baseDelayMs);
    const maxDelayMs = Math.max(0, setting.maxDelayMs ?? DEFAULT_AI_RETRY_CONFIG.maxDelayMs);
    return { maxRetries, baseDelayMs, maxDelayMs };
  }
  if (AI_RATE_LIMITED_PATHS.some((prefix) => path.startsWith(prefix))) {
    return { ...DEFAULT_AI_RETRY_CONFIG };
  }
  return { maxRetries: 0, baseDelayMs: 0, maxDelayMs: 0 };
}

function waitWithSignal(delayMs: number, signal?: AbortSignal | null): Promise<boolean> {
  if (signal?.aborted) {
    return Promise.resolve(false);
  }
  if (delayMs <= 0) {
    return Promise.resolve(true);
  }

  return new Promise((resolve) => {
    let settled = false;
    const onAbort = () => {
      if (settled) return;
      settled = true;
      clearTimeout(sleepId);
      resolve(false);
    };
    const sleepId = setTimeout(() => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener("abort", onAbort);
      resolve(true);
    }, delayMs);

    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function createFallbackMeta(): ApiMeta {
  return { requestId: "n/a", timestamp: new Date().toISOString() };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isApiResponseEnvelope<T>(value: unknown): value is ApiResponse<T> {
  if (!isRecord(value) || typeof value.success !== "boolean") {
    return false;
  }
  if (value.success === true) {
    return "data" in value;
  }
  return (
    isRecord(value.error) &&
    typeof value.error.code === "string" &&
    typeof value.error.message === "string"
  );
}

function extractSafeErrorMessage(value: unknown): string | null {
  if (!isRecord(value)) return null;
  if (typeof value.detail === "string" && value.detail.trim().length > 0) {
    return value.detail.trim();
  }
  if (typeof value.message === "string" && value.message.trim().length > 0) {
    return value.message.trim();
  }
  return null;
}

function httpStatusMessage(status: number): string {
  switch (status) {
    case 401:
      return "Authentication is required for this action.";
    case 403:
      return "You do not have permission to access this resource.";
    case 404:
      return "The requested resource was not found.";
    case 429:
      return "Too many requests. Please wait a moment and try again.";
    case 502:
    case 503:
    case 504:
      return "The API service is temporarily unavailable.";
    default:
      return `The API request failed with status ${status}.`;
  }
}

function isAbortError(err: unknown): boolean {
  if (err instanceof DOMException && err.name === "AbortError") {
    return true;
  }
  return err instanceof Error && err.name === "AbortError";
}

function mergeHeaders(initHeaders?: HeadersInit): Record<string, string> {
  const merged: Record<string, string> = {};
  if (typeof Headers !== "undefined" && initHeaders instanceof Headers) {
    initHeaders.forEach((value, key) => {
      merged[key] = value;
    });
  } else if (Array.isArray(initHeaders)) {
    for (const entry of initHeaders) {
      if (entry.length >= 2) {
        merged[entry[0]] = entry[1];
      }
    }
  } else if (isRecord(initHeaders)) {
    for (const [key, value] of Object.entries(initHeaders)) {
      if (typeof value === "string") {
        merged[key] = value;
      }
    }
  }

  const hasContentType = Object.keys(merged).some(
    (key) => key.toLowerCase() === "content-type"
  );
  if (!hasContentType) {
    return {
      "Content-Type": "application/json",
      ...merged,
    };
  }
  return merged;
}

/**
 * Thin fetch wrapper for calling the FastAPI backend. Centralizing auth headers,
 * timeout/abort control, response envelope checks, and structured logging in one place.
 */
export async function apiFetch<T>(
  path: string,
  init?: ApiFetchInit,
  baseUrl: string = env.apiBaseUrl
): Promise<ApiResponse<T>> {
  const url = `${baseUrl}${path}`;
  const {
    timeoutMs,
    retryOnRateLimit,
    signal: callerSignal,
    headers: initHeaders,
    ...restInit
  } = init ?? {};

  const rateLimitConfig = resolveRateLimitConfig(path, retryOnRateLimit);
  const useTimeout = typeof timeoutMs === "number" && Number.isFinite(timeoutMs) && timeoutMs > 0;
  const controller = useTimeout ? new AbortController() : null;
  let timedOut = false;
  let timerId: ReturnType<typeof setTimeout> | undefined;

  const onCallerAbort = () => {
    controller?.abort(callerSignal?.reason);
  };

  if (controller) {
    if (callerSignal?.aborted) {
      controller.abort(callerSignal.reason);
    } else if (callerSignal) {
      callerSignal.addEventListener("abort", onCallerAbort, { once: true });
    }
    timerId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }

  const effectiveSignal = controller ? controller.signal : callerSignal;
  const fetchInit: RequestInit = {
    ...restInit,
    headers: mergeHeaders(initHeaders),
    cache: "no-store",
    ...(effectiveSignal !== undefined ? { signal: effectiveSignal } : {}),
  };

  try {
    for (let attempt = 0; attempt <= rateLimitConfig.maxRetries; attempt += 1) {
      const res = await fetch(url, fetchInit);

      if (res.status === 429) {
        const retryAfterHeader = res.headers?.get?.("Retry-After") ?? null;
        if (attempt < rateLimitConfig.maxRetries) {
          const retryAfterMs = parseRetryAfterMs(retryAfterHeader, rateLimitConfig.maxDelayMs);
          const jitter =
            rateLimitConfig.baseDelayMs === 0 ? 0 : Math.floor(Math.random() * 251);
          const delayMs =
            retryAfterMs ??
            Math.min(
              rateLimitConfig.baseDelayMs * Math.pow(2, attempt) + jitter,
              rateLimitConfig.maxDelayMs
            );
          logger.warn(
            { url, attempt: attempt + 1, maxRetries: rateLimitConfig.maxRetries, delayMs },
            "api_fetch_rate_limited_retry"
          );
          const completedWait = await waitWithSignal(delayMs, effectiveSignal);
          if (!completedWait) {
            throw (
              effectiveSignal?.reason ?? new DOMException("The operation was aborted.", "AbortError")
            );
          }
          continue;
        }

        let parsedRateLimitBody: unknown = null;
        try {
          parsedRateLimitBody = await res.json();
        } catch {
          parsedRateLimitBody = null;
        }
        if (isApiResponseEnvelope<T>(parsedRateLimitBody)) {
          return parsedRateLimitBody;
        }
        const retryAfterMs = parseRetryAfterMs(retryAfterHeader, 3_600_000);
        const retryHint =
          retryAfterMs !== null
            ? ` Retry after ${Math.max(1, Math.ceil(retryAfterMs / 1000))} seconds.`
            : "";
        return {
          success: false,
          error: {
            code: "RATE_LIMITED",
            message:
              extractSafeErrorMessage(parsedRateLimitBody) ??
              `${httpStatusMessage(429)}${retryHint}`,
          },
          meta: createFallbackMeta(),
        };
      }

      // 204 No Content (e.g. DELETE endpoints) has no body to parse — res.json()
      // throws on an empty string. Treat it as a bodyless success instead.
      if (res.status === 204) {
        return {
          success: true,
          data: null as T,
          meta: createFallbackMeta(),
        };
      }

      let parsed: unknown;
      try {
        parsed = await res.json();
      } catch (parseErr) {
        logger.error({ err: parseErr, url, status: res.status }, "api_fetch_invalid_json");
        if (typeof res.status === "number" && res.status >= 400) {
          return {
            success: false,
            error: {
              code: `HTTP_${res.status}`,
              message: httpStatusMessage(res.status),
            },
            meta: createFallbackMeta(),
          };
        }
        return {
          success: false,
          error: {
            code: "INVALID_RESPONSE",
            message: "The API returned an unreadable response.",
          },
          meta: createFallbackMeta(),
        };
      }

      if (isApiResponseEnvelope<T>(parsed)) {
        return parsed;
      }

      logger.error({ url, status: res.status }, "api_fetch_invalid_envelope");
      if (typeof res.status === "number" && res.status >= 400) {
        return {
          success: false,
          error: {
            code: `HTTP_${res.status}`,
            message: extractSafeErrorMessage(parsed) ?? httpStatusMessage(res.status),
          },
          meta: createFallbackMeta(),
        };
      }

      return {
        success: false,
        error: {
          code: "INVALID_RESPONSE",
          message: "The API returned an unexpected response format.",
        },
        meta: createFallbackMeta(),
      };
    }

    return {
      success: false,
      error: {
        code: "RATE_LIMITED",
        message: httpStatusMessage(429),
      },
      meta: createFallbackMeta(),
    };
  } catch (err) {
    if (timedOut) {
      logger.error({ err, url, timeoutMs }, "api_fetch_timeout");
      return {
        success: false,
        error: {
          code: "TIMEOUT",
          message: "The request timed out. Please try again.",
        },
        meta: createFallbackMeta(),
      };
    }

    if (callerSignal?.aborted || isAbortError(err)) {
      logger.warn({ err, url }, "api_fetch_aborted");
      return {
        success: false,
        error: {
          code: "ABORTED",
          message: "The request was cancelled.",
        },
        meta: createFallbackMeta(),
      };
    }

    logger.error({ err, url }, "api_fetch_failed");
    return {
      success: false,
      error: {
        code: "NETWORK_ERROR",
        message: "Unable to reach the API service.",
      },
      meta: createFallbackMeta(),
    };
  } finally {
    if (timerId !== undefined) {
      clearTimeout(timerId);
    }
    if (controller && callerSignal) {
      callerSignal.removeEventListener("abort", onCallerAbort);
    }
  }
}
