import type {
  ApiResponse,
  ConversationCreateResponse,
  ConversationDetail,
  ConversationMessagePublic,
  ConversationStreamBlockEvent,
  ConversationStreamCitationsEvent,
  ConversationStreamDoneEvent,
  ConversationStreamErrorEvent,
  ConversationStreamStatusEvent,
  ConversationStreamTokenEvent,
  ConversationSummary,
} from "@platform/shared-types";

// Use direct API URL when explicitly set for SSE streaming (avoids proxy buffering on platforms
// that buffer Next.js rewrites). Never embed or call localhost:8000 in production builds.
const DEFAULT_DEV_API_BASE =
  process.env.NODE_ENV === "production" ? "" : "http://localhost:8000";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || DEFAULT_DEV_API_BASE;

export function isPreviewBackendDisconnected(): boolean {
  if (process.env.NEXT_PUBLIC_PREVIEW_BACKEND_UNCONNECTED === "true") {
    return true;
  }
  if (!API_BASE) {
    return true;
  }
  if (
    typeof window !== "undefined" &&
    window.location.hostname !== "localhost" &&
    window.location.hostname !== "127.0.0.1" &&
    (API_BASE.startsWith("http://localhost") ||
      API_BASE.startsWith("http://127.0.0.1"))
  ) {
    return true;
  }
  return false;
}

export interface ConversationAuthContext {
  accessToken?: string | null;
  guestToken?: string | null;
  onUnauthorizedRefresh?: () => Promise<string | null>;
}

function buildHeaders(
  auth: ConversationAuthContext,
  overrideAccessToken?: string | null
): Record<string, string> {
  const headers: Record<string, string> = {};
  const token =
    overrideAccessToken !== undefined ? overrideAccessToken : auth.accessToken;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  } else if (auth.guestToken) {
    headers["X-Razemind-Guest-Token"] = auth.guestToken;
  }
  return headers;
}

function isExpiredToken401(status: number, body: unknown): boolean {
  if (status !== 401) return false;
  if (!body || typeof body !== "object") return true;
  const record = body as {
    error?: { code?: string; message?: string };
    detail?: string | { code?: string; message?: string };
  };
  const msg =
    record.error?.message ||
    (typeof record.detail === "string"
      ? record.detail
      : record.detail?.message) ||
    "";
  const code =
    record.error?.code ||
    (typeof record.detail === "object" ? record.detail?.code : "") ||
    "";
  if (code === "REFRESH_TOKEN_REUSE_DETECTED" || code === "INVALID_REFRESH_TOKEN") {
    return false;
  }
  return (
    code === "HTTP_401" ||
    code === "TOKEN_EXPIRED" ||
    /signature has expired|invalid or expired token|not authenticated|expired/i.test(
      msg
    ) ||
    !msg
  );
}

async function apiJson<T>(
  path: string,
  init: RequestInit,
  auth?: ConversationAuthContext
): Promise<ApiResponse<T>> {
  const execute = async (overrideToken?: string | null) => {
    const authHeaders = auth ? buildHeaders(auth, overrideToken) : {};
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(init.headers as Record<string, string> | undefined),
        ...authHeaders,
      },
    });
    if (res.status === 204) {
      return {
        status: 204,
        body: {
          success: true,
          data: undefined as T,
          meta: { requestId: "n/a", timestamp: new Date().toISOString() },
        } as ApiResponse<T>,
      };
    }
    const json = (await res.json()) as ApiResponse<T>;
    return { status: res.status, body: json };
  };

  try {
    const first = await execute();
    if (
      auth?.accessToken &&
      auth.onUnauthorizedRefresh &&
      isExpiredToken401(first.status, first.body)
    ) {
      const refreshedToken = await auth.onUnauthorizedRefresh();
      if (refreshedToken) {
        const retried = await execute(refreshedToken);
        return retried.body;
      }
    }
    return first.body;
  } catch {
    return {
      success: false,
      error: {
        code: "NETWORK_ERROR",
        message: "Unable to connect to Razemind API. Please check your connection.",
      },
      meta: { requestId: "n/a", timestamp: new Date().toISOString() },
    };
  }
}

export async function createConversation(
  auth: ConversationAuthContext,
  title?: string
): Promise<ConversationCreateResponse> {
  const res = await apiJson<ConversationCreateResponse>(
    "/api/v1/conversations",
    {
      method: "POST",
      body: JSON.stringify(title ? { title } : {}),
    },
    auth
  );
  if (!res.success) {
    throw new Error(res.error.message || "Failed to create conversation");
  }
  return res.data;
}

export async function listConversations(
  accessToken: string,
  onUnauthorizedRefresh?: () => Promise<string | null>
): Promise<ConversationSummary[]> {
  const res = await apiJson<ConversationSummary[]>(
    "/api/v1/conversations",
    { method: "GET" },
    { accessToken, onUnauthorizedRefresh }
  );
  if (!res.success) {
    throw new Error(res.error.message || "Failed to list conversations");
  }
  return res.data;
}

export async function getConversation(
  conversationId: string,
  auth: ConversationAuthContext
): Promise<ConversationDetail> {
  const res = await apiJson<ConversationDetail>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
    { method: "GET" },
    auth
  );
  if (!res.success) {
    throw new Error(res.error.message || "Failed to load conversation");
  }
  return res.data;
}

export async function archiveConversation(
  conversationId: string,
  accessToken: string,
  onUnauthorizedRefresh?: () => Promise<string | null>
): Promise<void> {
  const res = await apiJson<void>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE" },
    { accessToken, onUnauthorizedRefresh }
  );
  if (!res.success) {
    throw new Error(res.error.message || "Failed to delete conversation");
  }
}

export async function getConversationMessage(
  conversationId: string,
  messageId: string,
  auth: ConversationAuthContext
): Promise<ConversationMessagePublic> {
  const res = await apiJson<ConversationMessagePublic>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}`,
    { method: "GET" },
    auth
  );
  if (!res.success) {
    throw new Error(res.error.message || "Failed to recover message");
  }
  return res.data;
}

export interface StreamTurnCallbacks {
  onStatus?: (evt: ConversationStreamStatusEvent) => void;
  onBlock?: (evt: ConversationStreamBlockEvent) => void;
  onToken?: (evt: ConversationStreamTokenEvent) => void;
  onCitations?: (evt: ConversationStreamCitationsEvent) => void;
  onDone?: (evt: ConversationStreamDoneEvent) => void;
  onError?: (evt: ConversationStreamErrorEvent) => void;
}

export function generateClientMessageId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export async function streamConversationMessage(
  conversationId: string,
  content: string,
  clientMessageId: string,
  auth: ConversationAuthContext,
  callbacks: StreamTurnCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const openStream = (overrideToken?: string | null) =>
    fetch(
      `${API_BASE}/api/v1/conversations/${encodeURIComponent(conversationId)}/messages/stream`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
          "Idempotency-Key": clientMessageId,
          ...buildHeaders(auth, overrideToken),
        },
        body: JSON.stringify({
          content,
          client_message_id: clientMessageId,
        }),
        signal,
      }
    );

  let response: Response;
  try {
    response = await openStream();
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      callbacks.onError?.({
        seq: 0,
        code: "STREAM_ABORTED",
        message: "Generation stopped.",
        recoverable: true,
      });
      return;
    }
    callbacks.onError?.({
      seq: 0,
      code: "NETWORK_ERROR",
      message:
        "Could not reach Razemind AI right now. Please check your connection and retry.",
      recoverable: true,
    });
    return;
  }

  if (!response.ok) {
    let parsedJson: unknown = null;
    try {
      parsedJson = await response.json();
    } catch {
      // ignore non-JSON body
    }

    // Only retry 401 before stream execution has started, and never more than once.
    if (
      auth.accessToken &&
      auth.onUnauthorizedRefresh &&
      isExpiredToken401(response.status, parsedJson)
    ) {
      const refreshedToken = await auth.onUnauthorizedRefresh();
      if (refreshedToken) {
        try {
          response = await openStream(refreshedToken);
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") {
            callbacks.onError?.({
              seq: 0,
              code: "STREAM_ABORTED",
              message: "Generation stopped.",
              recoverable: true,
            });
            return;
          }
          callbacks.onError?.({
            seq: 0,
            code: "NETWORK_ERROR",
            message:
              "Could not reach Razemind AI right now. Please check your connection and retry.",
            recoverable: true,
          });
          return;
        }
        if (response.ok) {
          parsedJson = null;
        } else {
          try {
            parsedJson = await response.json();
          } catch {
            parsedJson = null;
          }
        }
      }
    }

    if (!response.ok) {
      let message = `Request failed (HTTP ${response.status})`;
      let code = `HTTP_${response.status}`;
      const json = parsedJson as {
        error?: { message?: string; code?: string };
        detail?:
          | string
          | { message?: string; code?: string; retry_after_seconds?: number };
      } | null;
      if (json?.error?.message) message = json.error.message;
      if (json?.error?.code) code = json.error.code;
      if (typeof json?.detail === "string") message = json.detail;
      if (typeof json?.detail === "object" && json.detail?.message)
        message = json.detail.message;
      if (typeof json?.detail === "object" && json.detail?.code)
        code = json.detail.code;

      if (response.status === 429) {
        const retryHeader = response.headers.get("Retry-After");
        const retrySeconds =
          (typeof json?.detail === "object"
            ? json.detail?.retry_after_seconds
            : undefined) ??
          (retryHeader && /^\d+$/.test(retryHeader.trim())
            ? Number.parseInt(retryHeader.trim(), 10)
            : undefined);
        if (
          retrySeconds &&
          retrySeconds > 0 &&
          !/\d+\s*seconds?/i.test(message)
        ) {
          message = `Rate limit exceeded. Try again in ${retrySeconds} seconds.`;
        }
      }

      callbacks.onError?.({
        seq: 0,
        code,
        message,
        recoverable: response.status >= 500 || response.status === 429,
      });
      return;
    }
  }

  if (!response.body) {
    callbacks.onError?.({
      seq: 0,
      code: "STREAM_UNSUPPORTED",
      message: "Browser response stream is unavailable.",
      recoverable: true,
    });
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let receivedTerminal = false;

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice("event:".length).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice("data:".length).trim());
      }
    }
    if (dataLines.length === 0) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }

    if (eventName === "status") {
      callbacks.onStatus?.(parsed as unknown as ConversationStreamStatusEvent);
    } else if (eventName === "block") {
      callbacks.onBlock?.(parsed as unknown as ConversationStreamBlockEvent);
    } else if (eventName === "token") {
      callbacks.onToken?.(parsed as unknown as ConversationStreamTokenEvent);
    } else if (eventName === "citations") {
      callbacks.onCitations?.(parsed as unknown as ConversationStreamCitationsEvent);
    } else if (eventName === "done") {
      receivedTerminal = true;
      callbacks.onDone?.(parsed as unknown as ConversationStreamDoneEvent);
    } else if (eventName === "error") {
      receivedTerminal = true;
      callbacks.onError?.(parsed as unknown as ConversationStreamErrorEvent);
    }
  };

  try {
    let streamOpen = true;
    while (streamOpen) {
      const { value, done } = await reader.read();
      if (done) {
        streamOpen = false;
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        if (frame.trim()) dispatchFrame(frame);
      }
    }
    if (buffer.trim()) {
      dispatchFrame(buffer);
    }
    if (!receivedTerminal) {
      callbacks.onError?.({
        seq: 0,
        code: "STREAM_CLOSED_EARLY",
        message: "Connection closed before the response finished.",
        recoverable: true,
      });
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      callbacks.onError?.({
        seq: 0,
        code: "STREAM_ABORTED",
        message: "Generation stopped.",
        recoverable: true,
      });
      return;
    }
    callbacks.onError?.({
      seq: 0,
      code: "STREAM_READ_ERROR",
      message: "Connection interrupted while receiving the response.",
      recoverable: true,
    });
  } finally {
    reader.releaseLock();
  }
}
