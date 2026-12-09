"use client";

import type {
  ConversationCitation,
  ConversationMessagePublic,
  ConversationStructuredBlock,
  ConversationSummary,
} from "@platform/shared-types";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  Info,
  LogIn,
  LogOut,
  Menu,
  MessageSquare,
  MessageSquarePlus,
  Moon,
  Paperclip,
  RefreshCw,
  Square,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { IntelligenceBlocks } from "@/components/IntelligenceBlocks";
import {
  RazemindIcon,
  RazemindLockup,
  RazemindWordmark,
} from "@/components/RazemindLogo";
import { SafeMarkdown } from "@/components/SafeMarkdown";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import {
  archiveConversation,
  createConversation,
  generateClientMessageId,
  getConversation,
  getConversationMessage,
  isPreviewBackendDisconnected,
  listConversations,
  streamConversationMessage,
  type ConversationAuthContext,
} from "@/lib/conversations";

const GUEST_STORAGE_KEY = "razemind:guest-conversation:v1";
const AUTO_SCROLL_BOTTOM_THRESHOLD_PX = 56;
const COMPOSER_MAX_HEIGHT_PX = 160;

interface StoredGuestSession {
  conversationId: string;
  guestToken: string;
}

interface UiMessage {
  id: string;
  clientMessageId?: string | null;
  role: "user" | "assistant" | "system";
  status: "pending" | "streaming" | "completed" | "interrupted" | "failed";
  content: string;
  intentType?: string | null;
  structuredBlocks: ConversationStructuredBlock[];
  citations: ConversationCitation[];
}

const STARTER_PROMPTS = [
  {
    title: "Find Industrial Suppliers",
    text: "Find hydraulic valve and pump manufacturers in Germany and USA",
  },
  {
    title: "Company Intelligence",
    text: "Research TestBrowser Alpha Pumps — products, verification status, and offerings",
  },
  {
    title: "Compare Products & Specs",
    text: "Compare TestBrowser CP100 Centrifugal Pump vs TestBrowser CP200 Industrial Pump",
  },
  {
    title: "Engineering & Standards",
    text: "What is the difference between ISO 5199 and API 610 centrifugal pumps?",
  },
];

function loadGuestSession(): StoredGuestSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(GUEST_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredGuestSession;
    if (parsed?.conversationId && parsed?.guestToken) return parsed;
  } catch {
    // ignore storage errors
  }
  return null;
}

function saveGuestSession(session: StoredGuestSession | null): void {
  if (typeof window === "undefined") return;
  try {
    if (!session) {
      window.sessionStorage.removeItem(GUEST_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(GUEST_STORAGE_KEY, JSON.stringify(session));
    }
  } catch {
    // ignore storage errors
  }
}

function mapServerMessage(m: ConversationMessagePublic): UiMessage {
  return {
    id: m.id,
    clientMessageId: m.client_message_id,
    role: m.role,
    status: m.status,
    content: typeof m.content === "string" ? m.content : "",
    intentType: m.intent_type,
    structuredBlocks: Array.isArray(m.structured_blocks)
      ? m.structured_blocks
      : [],
    citations: Array.isArray(m.citations) ? m.citations : [],
  };
}

function userInitials(name?: string | null, email?: string | null): string {
  const source = (name || email || "U").trim();
  const parts = source.split(/\s+/);
  const first = parts[0]?.[0];
  const second = parts[1]?.[0];
  if (first && second) {
    return `${first}${second}`.toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

export function RazemindWorkspace() {
  const {
    user,
    accessToken,
    status: authStatus,
    sessionExpired,
    refreshAccessToken,
    logout,
  } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlConversationId = searchParams.get("c");

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [previewDisconnected, setPreviewDisconnected] = useState(
    process.env.NEXT_PUBLIC_PREVIEW_BACKEND_UNCONNECTED === "true"
  );

  useEffect(() => {
    setPreviewDisconnected(isPreviewBackendDisconnected());
  }, []);
  const [conversationId, setConversationId] = useState<string | null>(
    urlConversationId
  );
  const [conversationTitle, setConversationTitle] = useState<string>("Razemind");
  const [guestToken, setGuestToken] = useState<string | null>(null);
  const [history, setHistory] = useState<ConversationSummary[]>([]);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [statusLabel, setStatusLabel] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [lastFailedTurn, setLastFailedTurn] = useState<{
    prompt: string;
    clientMessageId: string;
  } | null>(null);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);
  const [keyboardViewportHeight, setKeyboardViewportHeight] = useState<
    number | null
  >(null);

  const abortRef = useRef<AbortController | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const isStreamingRef = useRef(false);
  const skipNextHydrateIdRef = useRef<string | null>(null);
  const isPinnedToBottomRef = useRef(true);
  const forceScrollToBottomRef = useRef(false);
  const isProgrammaticScrollRef = useRef(false);
  const programmaticScrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(
    null
  );
  const lastScrollTopRef = useRef(0);
  const messagesRef = useRef<UiMessage[]>(messages);
  messagesRef.current = messages;

  const getAuthContext = useCallback(
    (overrideGuestToken?: string | null): ConversationAuthContext => ({
      accessToken: accessToken ?? null,
      guestToken:
        overrideGuestToken !== undefined ? overrideGuestToken : guestToken,
      onUnauthorizedRefresh: refreshAccessToken,
    }),
    [accessToken, guestToken, refreshAccessToken]
  );

  // Abort any active SSE request when the workspace truly unmounts
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, []);

  // Show controlled session-expired notice if background refresh fails
  useEffect(() => {
    if (sessionExpired) {
      setErrorBanner("Your session has expired. Please sign in again to continue.");
    }
  }, [sessionExpired]);

  // Load persisted conversation list for authenticated users
  const refreshHistory = useCallback(async () => {
    if (!accessToken) {
      setHistory([]);
      return;
    }
    try {
      const items = await listConversations(accessToken, refreshAccessToken);
      setHistory(items);
    } catch {
      // non-blocking sidebar fetch
    }
  }, [accessToken, refreshAccessToken]);

  useEffect(() => {
    if (authStatus !== "loading") {
      void refreshHistory();
    }
  }, [authStatus, refreshHistory]);

  const accessTokenRef = useRef<string | null>(accessToken);
  accessTokenRef.current = accessToken;
  const hasAccessToken = Boolean(accessToken);

  // Wait until authStatus resolves before hydrating conversation (eliminates transient 404s
  // and never overwrites an active first-turn stream when ?c=<id> updates via router.replace
  // or when background token refresh rotates accessToken).
  useEffect(() => {
    if (authStatus === "loading") return;
    if (isStreamingRef.current) return;
    if (urlConversationId && skipNextHydrateIdRef.current === urlConversationId) {
      skipNextHydrateIdRef.current = null;
      return;
    }
    let cancelled = false;

    async function hydrate() {
      const currentToken = accessTokenRef.current;
      const storedGuest = loadGuestSession();
      const targetId =
        urlConversationId ||
        (!currentToken ? storedGuest?.conversationId ?? null : null);
      const effectiveGuestToken =
        !currentToken && storedGuest && storedGuest.conversationId === targetId
          ? storedGuest.guestToken
          : null;

      if (effectiveGuestToken) {
        setGuestToken(effectiveGuestToken);
      }

      if (!targetId) {
        setConversationId(null);
        setConversationTitle("Razemind");
        setMessages([]);
        return;
      }

      try {
        const detail = await getConversation(targetId, {
          accessToken: currentToken ?? null,
          guestToken: effectiveGuestToken,
          onUnauthorizedRefresh: refreshAccessToken,
        });
        if (cancelled) return;
        forceScrollToBottomRef.current = true;
        isPinnedToBottomRef.current = true;
        setConversationId(detail.id);
        setConversationTitle(detail.title || "Razemind");
        setMessages(detail.messages.map(mapServerMessage));
        setErrorBanner(null);
      } catch {
        if (cancelled) return;
        if (!currentToken) saveGuestSession(null);
        setConversationId(null);
        setConversationTitle("Razemind");
        setMessages([]);
      }
    }

    void hydrate();
    return () => {
      cancelled = true;
    };
  }, [authStatus, urlConversationId, hasAccessToken, refreshAccessToken]);

  const clearProgrammaticScroll = useCallback(() => {
    isProgrammaticScrollRef.current = false;
    if (programmaticScrollTimerRef.current !== null) {
      clearTimeout(programmaticScrollTimerRef.current);
      programmaticScrollTimerRef.current = null;
    }
  }, []);

  const armProgrammaticScrollWatchdog = useCallback(
    (delayMs: number) => {
      if (programmaticScrollTimerRef.current !== null) {
        clearTimeout(programmaticScrollTimerRef.current);
      }
      programmaticScrollTimerRef.current = setTimeout(() => {
        programmaticScrollTimerRef.current = null;
        if (!isProgrammaticScrollRef.current) return;
        isProgrammaticScrollRef.current = false;
        const container = scrollContainerRef.current;
        if (!container) return;
        const distanceFromBottom =
          container.scrollHeight - container.scrollTop - container.clientHeight;
        const nearBottom = distanceFromBottom <= AUTO_SCROLL_BOTTOM_THRESHOLD_PX;
        isPinnedToBottomRef.current = nearBottom;
        setShowScrollToBottom(!nearBottom && messagesRef.current.length > 0);
      }, delayMs);
    },
    []
  );

  useEffect(() => clearProgrammaticScroll, [clearProgrammaticScroll]);

  const scrollToBottom = useCallback(
    (behavior: ScrollBehavior = "auto") => {
      const container = scrollContainerRef.current;
      if (!container) return;
      isPinnedToBottomRef.current = true;
      forceScrollToBottomRef.current = false;
      setShowScrollToBottom(false);
      lastScrollTopRef.current = container.scrollTop;
      if (behavior === "smooth" && typeof container.scrollTo === "function") {
        isProgrammaticScrollRef.current = true;
        armProgrammaticScrollWatchdog(1200);
        container.scrollTo({ top: container.scrollHeight, behavior: "smooth" });
        // Handle synchronous scrollTo implementations (e.g., jsdom or reduced-motion instant jump)
        const remaining =
          container.scrollHeight - container.scrollTop - container.clientHeight;
        if (remaining <= AUTO_SCROLL_BOTTOM_THRESHOLD_PX) {
          clearProgrammaticScroll();
          lastScrollTopRef.current = container.scrollTop;
        }
      } else {
        clearProgrammaticScroll();
        container.scrollTop = container.scrollHeight;
        lastScrollTopRef.current = container.scrollTop;
      }
    },
    [armProgrammaticScrollWatchdog, clearProgrammaticScroll]
  );

  const handleThreadScroll = useCallback(() => {
    const container = scrollContainerRef.current;
    if (!container) return;
    const currentTop = container.scrollTop;
    const scrolledUp = currentTop < lastScrollTopRef.current - 2;
    lastScrollTopRef.current = currentTop;

    const distanceFromBottom =
      container.scrollHeight - currentTop - container.clientHeight;
    const nearBottom = distanceFromBottom <= AUTO_SCROLL_BOTTOM_THRESHOLD_PX;

    if (isProgrammaticScrollRef.current) {
      if (nearBottom) {
        clearProgrammaticScroll();
        isPinnedToBottomRef.current = true;
        setShowScrollToBottom(false);
        return;
      }
      if (scrolledUp) {
        clearProgrammaticScroll();
        isPinnedToBottomRef.current = false;
        setShowScrollToBottom(messagesRef.current.length > 0);
        return;
      }
      // Still smoothly animating downward toward bottom — keep pinned and extend watchdog
      armProgrammaticScrollWatchdog(450);
      return;
    }

    isPinnedToBottomRef.current = nearBottom;
    setShowScrollToBottom(!nearBottom && messagesRef.current.length > 0);
  }, [armProgrammaticScrollWatchdog, clearProgrammaticScroll]);

  // Follow new messages/streaming tokens ONLY when pinned to the bottom (or explicitly forced
  // on new turn / conversation restore); preserve reading position when the user scrolls upward.
  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container) return;
    if (messages.length === 0) {
      clearProgrammaticScroll();
      container.scrollTop = 0;
      lastScrollTopRef.current = 0;
      isPinnedToBottomRef.current = true;
      forceScrollToBottomRef.current = false;
      setShowScrollToBottom(false);
      return;
    }
    if (forceScrollToBottomRef.current || isPinnedToBottomRef.current) {
      clearProgrammaticScroll();
      forceScrollToBottomRef.current = false;
      isPinnedToBottomRef.current = true;
      container.scrollTop = container.scrollHeight;
      lastScrollTopRef.current = container.scrollTop;
      setShowScrollToBottom(false);
    }
  }, [messages, statusLabel, clearProgrammaticScroll]);

  // Keep the latest message fully visible above the composer when the message viewport
  // shrinks (e.g., expanding multi-line textarea or opening the mobile virtual keyboard),
  // strictly while pinned to the bottom.
  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (isPinnedToBottomRef.current && messagesRef.current.length > 0) {
        container.scrollTop = container.scrollHeight;
        lastScrollTopRef.current = container.scrollTop;
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  // iOS Safari virtual keyboard support: visualViewport shrinks when the software keyboard
  // opens even when 100dvh stays full-height; keep the chat shell anchored to the visible area.
  useEffect(() => {
    if (typeof window === "undefined" || !window.visualViewport) return;
    const vv = window.visualViewport;
    const syncVisualViewport = () => {
      const keyboardOpen = vv.height < window.innerHeight - 80;
      setKeyboardViewportHeight(keyboardOpen ? Math.round(vv.height) : null);
      if (keyboardOpen && window.scrollY !== 0) {
        window.scrollTo(0, 0);
      }
      if (
        keyboardOpen &&
        isPinnedToBottomRef.current &&
        scrollContainerRef.current &&
        messagesRef.current.length > 0
      ) {
        scrollContainerRef.current.scrollTop =
          scrollContainerRef.current.scrollHeight;
        lastScrollTopRef.current = scrollContainerRef.current.scrollTop;
      }
    };
    vv.addEventListener("resize", syncVisualViewport);
    return () => {
      vv.removeEventListener("resize", syncVisualViewport);
    };
  }, []);

  // Auto-resize composer textarea cleanly across multiple lines without clipping
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    if (el.scrollHeight > 0) {
      el.style.height = `${Math.min(el.scrollHeight, COMPOSER_MAX_HEIGHT_PX)}px`;
    }
  }, [input]);

  const handleNewChat = () => {
    abortRef.current?.abort();
    isStreamingRef.current = false;
    skipNextHydrateIdRef.current = null;
    setIsStreaming(false);
    setStatusLabel(null);
    setErrorBanner(null);
    setLastFailedTurn(null);
    setConversationId(null);
    setConversationTitle("Razemind");
    setMessages([]);
    clearProgrammaticScroll();
    isPinnedToBottomRef.current = true;
    forceScrollToBottomRef.current = false;
    setShowScrollToBottom(false);
    setSidebarOpen(false);
    if (!accessToken) {
      setGuestToken(null);
      saveGuestSession(null);
    }
    router.replace("/");
  };

  const handleLogout = async () => {
    abortRef.current?.abort();
    isStreamingRef.current = false;
    skipNextHydrateIdRef.current = null;
    setIsStreaming(false);
    setStatusLabel(null);
    setErrorBanner(null);
    setLastFailedTurn(null);
    setConversationId(null);
    setConversationTitle("Razemind");
    setMessages([]);
    setHistory([]);
    clearProgrammaticScroll();
    isPinnedToBottomRef.current = true;
    forceScrollToBottomRef.current = false;
    setShowScrollToBottom(false);
    setGuestToken(null);
    saveGuestSession(null);
    setSidebarOpen(false);
    await logout();
    router.replace("/");
  };

  const handleSelectConversation = (id: string) => {
    if (isStreaming) return;
    skipNextHydrateIdRef.current = null;
    setErrorBanner(null);
    setLastFailedTurn(null);
    setSidebarOpen(false);
    router.push(`/?c=${encodeURIComponent(id)}`);
  };

  const handleDeleteConversation = async (
    e: React.MouseEvent,
    id: string
  ) => {
    e.stopPropagation();
    if (!accessToken) return;
    try {
      await archiveConversation(id, accessToken, refreshAccessToken);
      setHistory((prev) => prev.filter((item) => item.id !== id));
      if (id === conversationId) {
        handleNewChat();
      }
    } catch {
      setErrorBanner("Could not delete conversation. Please try again.");
    }
  };

  const handleStopStreaming = () => {
    abortRef.current?.abort();
  };

  const sendMessage = async (
    rawText: string,
    replaceClientMessageId?: string
  ) => {
    const trimmed = rawText.trim();
    if (!trimmed || isStreamingRef.current) return;

    if (isPreviewBackendDisconnected()) {
      setErrorBanner(
        "Frontend preview mode: NVIDIA Nemotron AI responses are unavailable until the shared HTTPS FastAPI backend is connected."
      );
      return;
    }

    isStreamingRef.current = true;
    setErrorBanner(null);
    setLastFailedTurn(null);
    setIsStreaming(true);
    setStatusLabel("Connecting to Razemind…");

    const clientMessageId = generateClientMessageId();
    const tempAssistantId = `temp-assistant-${clientMessageId}`;

    // Immediately transition UI from Welcome state -> Thread state before any async network call
    forceScrollToBottomRef.current = true;
    isPinnedToBottomRef.current = true;
    setShowScrollToBottom(false);
    setInput("");
    setMessages((prev) => {
      const cleaned = replaceClientMessageId
        ? prev.filter((m) => m.clientMessageId !== replaceClientMessageId)
        : prev;
      return [
        ...cleaned,
        {
          id: `temp-user-${clientMessageId}`,
          clientMessageId,
          role: "user",
          status: "completed",
          content: trimmed,
          structuredBlocks: [],
          citations: [],
        },
        {
          id: tempAssistantId,
          clientMessageId,
          role: "assistant",
          status: "streaming",
          content: "",
          structuredBlocks: [],
          citations: [],
        },
      ];
    });

    let activeConvId = conversationId;
    let activeGuestToken = guestToken;

    try {
      if (!activeConvId) {
        const created = await createConversation(getAuthContext());
        activeConvId = created.id;
        skipNextHydrateIdRef.current = created.id;
        setConversationId(created.id);
        setConversationTitle(created.title || "Razemind");
        if (created.guest_token) {
          activeGuestToken = created.guest_token;
          setGuestToken(created.guest_token);
          saveGuestSession({
            conversationId: created.id,
            guestToken: created.guest_token,
          });
        }
        router.replace(`/?c=${encodeURIComponent(created.id)}`, {
          scroll: false,
        });
      }
    } catch (err) {
      isStreamingRef.current = false;
      setIsStreaming(false);
      setStatusLabel(null);
      setLastFailedTurn({ prompt: trimmed, clientMessageId });
      setMessages((prev) =>
        prev.map((m) =>
          m.id === tempAssistantId ? { ...m, status: "failed" } : m
        )
      );
      setErrorBanner(
        err instanceof Error
          ? err.message
          : "Could not start conversation. Please try again."
      );
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;
    let serverAssistantId: string | undefined;

    await streamConversationMessage(
      activeConvId,
      trimmed,
      clientMessageId,
      {
        accessToken: accessToken ?? null,
        guestToken: activeGuestToken,
        onUnauthorizedRefresh: refreshAccessToken,
      },
      {
        onStatus: (evt) => {
          serverAssistantId = evt.message_id || serverAssistantId;
          setStatusLabel(evt.label);
        },
        onBlock: (evt) => {
          serverAssistantId = evt.message_id || serverAssistantId;
          const incomingBlock: ConversationStructuredBlock = {
            type: evt.type,
            payload:
              evt.payload &&
              typeof evt.payload === "object" &&
              !Array.isArray(evt.payload)
                ? evt.payload
                : {},
          };
          setMessages((prev) =>
            prev.map((m) =>
              m.id === evt.message_id ||
              m.id === tempAssistantId ||
              (m.clientMessageId === clientMessageId && m.role === "assistant")
                ? {
                    ...m,
                    id: evt.message_id || m.id,
                    structuredBlocks: [...m.structuredBlocks, incomingBlock],
                  }
                : m
            )
          );
        },
        onToken: (evt) => {
          serverAssistantId = evt.message_id || serverAssistantId;
          setStatusLabel(null);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId ||
              (m.clientMessageId === clientMessageId && m.role === "assistant")
                ? {
                    ...m,
                    id: evt.message_id || m.id,
                    status: "streaming",
                    content: m.content + evt.delta,
                  }
                : m
            )
          );
        },
        onCitations: (evt) => {
          const safeItems = Array.isArray(evt.items) ? evt.items : [];
          setMessages((prev) =>
            prev.map((m) =>
              m.id === evt.message_id ||
              m.id === tempAssistantId ||
              (m.clientMessageId === clientMessageId && m.role === "assistant")
                ? { ...m, citations: safeItems }
                : m
            )
          );
        },
        onDone: (evt) => {
          isStreamingRef.current = false;
          setIsStreaming(false);
          setStatusLabel(null);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === evt.message_id ||
              m.id === tempAssistantId ||
              (m.clientMessageId === clientMessageId && m.role === "assistant")
                ? { ...m, id: evt.message_id, status: "completed" }
                : m
            )
          );
          if (
            conversationTitle === "Razemind" ||
            conversationTitle === "New conversation"
          ) {
            setConversationTitle(
              trimmed.length <= 60 ? trimmed : `${trimmed.slice(0, 57)}...`
            );
          }
          void refreshHistory();
        },
        onError: async (evt) => {
          isStreamingRef.current = false;
          setIsStreaming(false);
          setStatusLabel(null);
          if (
            (evt.code === "STREAM_CLOSED_EARLY" ||
              evt.code === "STREAM_READ_ERROR") &&
            activeConvId &&
            serverAssistantId
          ) {
            try {
              const recovered = await getConversationMessage(
                activeConvId,
                serverAssistantId,
                {
                  accessToken: accessToken ?? null,
                  guestToken: activeGuestToken,
                  onUnauthorizedRefresh: refreshAccessToken,
                }
              );
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAssistantId || m.id === serverAssistantId
                    ? mapServerMessage(recovered)
                    : m
                )
              );
              if (recovered.status === "completed") return;
            } catch {
              // fall through to error banner
            }
          }
          setErrorBanner(evt.message);
          if (evt.code !== "STREAM_ABORTED") {
            setLastFailedTurn({ prompt: trimmed, clientMessageId });
          }
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId ||
              (m.clientMessageId === clientMessageId && m.role === "assistant")
                ? { ...m, status: evt.status || "failed" }
                : m
            )
          );
        },
      },
      controller.signal
    );
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void sendMessage(input);
  };

  const hasEmptyStreamingAssistant = messages.some(
    (m) => m.role === "assistant" && m.status === "streaming" && !m.content
  );

  const themeToggleButton = (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={
        theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
      }
      title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] text-[var(--rm-text-secondary)] transition hover:bg-[var(--rm-bg-card-hover)] hover:text-[var(--rm-text-primary)]"
    >
      {theme === "dark" ? (
        <Sun className="h-4 w-4" />
      ) : (
        <Moon className="h-4 w-4" />
      )}
    </button>
  );

  const sidebarContent = (
    <div className="flex h-full flex-col bg-[var(--rm-bg-sidebar)] transition-colors duration-150">
      <div className="flex items-center justify-between px-3.5 py-3.5">
        <button
          type="button"
          onClick={handleNewChat}
          aria-label="Razemind home"
          className="flex items-center rounded-xl px-1.5 py-1 text-left transition hover:bg-[var(--rm-bg-subtle)]"
        >
          <RazemindLockup iconSize={28} wordmarkHeight={21} iconVariant="powder" />
        </button>
        <button
          type="button"
          onClick={() => setSidebarOpen(false)}
          aria-label="Close sidebar"
          className="rounded-lg p-1.5 text-[var(--rm-text-muted)] transition hover:bg-[var(--rm-bg-subtle)] hover:text-[var(--rm-text-primary)] md:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="px-3 pb-3">
        <button
          type="button"
          onClick={handleNewChat}
          className="flex w-full items-center gap-2 rounded-xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] px-3 py-2 font-heading text-sm font-medium text-[var(--rm-text-primary)] shadow-[var(--rm-shadow-card)] transition hover:bg-[var(--rm-bg-card-hover)]"
        >
          <MessageSquarePlus className="h-4 w-4 text-[var(--rm-accent-primary)]" />
          New chat
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3">
        <div className="px-2 pb-1.5 font-heading text-[11px] font-bold uppercase tracking-wider text-[var(--rm-text-muted)]">
          {user ? "History" : "Guest Session"}
        </div>

        {user ? (
          history.length === 0 ? (
            <p className="px-2 py-2 text-xs leading-relaxed text-[var(--rm-text-muted)]">
              Your industrial research threads will appear here.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {history.map((item) => (
                <li key={item.id} className="group relative flex items-center">
                  <button
                    type="button"
                    onClick={() => handleSelectConversation(item.id)}
                    className={`flex w-full items-center gap-2 truncate rounded-xl px-2.5 py-2 pr-8 text-left text-[13.5px] transition ${
                      item.id === conversationId
                        ? "bg-[var(--rm-bg-subtle)] font-semibold text-[var(--rm-text-primary)]"
                        : "text-[var(--rm-text-secondary)] hover:bg-[var(--rm-bg-subtle)]/70 hover:text-[var(--rm-text-primary)]"
                    }`}
                  >
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                    <span className="truncate">{item.title}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete ${item.title}`}
                    onClick={(e) => void handleDeleteConversation(e, item.id)}
                    className="absolute right-1.5 rounded-lg p-1 text-[var(--rm-text-muted)] opacity-0 transition hover:bg-[var(--rm-bg-card)] hover:text-[var(--rm-text-primary)] group-hover:opacity-100 focus:opacity-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )
        ) : (
          <div className="rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)] p-3.5 text-xs leading-relaxed text-[var(--rm-text-secondary)] shadow-[var(--rm-shadow-card)]">
            <p>
              Sign in to save conversation history across sessions and access
              protected intelligence features.
            </p>
            <div className="mt-3 flex gap-2">
              <Link
                href="/login"
                className="flex-1 rounded-lg bg-[var(--rm-bg-user-bubble)] px-2.5 py-1.5 text-center font-heading font-semibold text-[var(--rm-text-on-dark)] transition hover:opacity-90"
              >
                Sign in
              </Link>
              <Link
                href="/register"
                className="flex-1 rounded-lg border border-[var(--rm-border-default)] bg-[var(--rm-bg-sidebar)] px-2.5 py-1.5 text-center font-heading font-semibold text-[var(--rm-text-primary)] transition hover:bg-[var(--rm-bg-subtle)]"
              >
                Sign up
              </Link>
            </div>
          </div>
        )}
      </div>

      {/* Account & Theme Footer */}
      <div className="rm-sidebar-footer shrink-0 border-t border-[var(--rm-border-subtle)] px-3 pt-3">
        {user ? (
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--rm-avatar-bg)] font-heading text-xs font-bold text-[#F5F4EE]">
                {userInitials(user.full_name, user.email)}
              </div>
              <div className="min-w-0">
                <div className="truncate text-xs font-semibold text-[var(--rm-text-primary)]">
                  {user.full_name || "Account"}
                </div>
                <div className="truncate text-[11px] text-[var(--rm-text-muted)]">
                  {user.email}
                </div>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {themeToggleButton}
              <button
                type="button"
                onClick={() => void handleLogout()}
                aria-label="Sign out"
                title="Sign out"
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--rm-text-muted)] transition hover:bg-[var(--rm-bg-subtle)] hover:text-[var(--rm-text-primary)]"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <Link
              href="/login"
              className="flex flex-1 items-center justify-center gap-2 rounded-lg px-2.5 py-2 font-heading text-xs font-semibold text-[var(--rm-text-secondary)] transition hover:bg-[var(--rm-bg-subtle)] hover:text-[var(--rm-text-primary)]"
            >
              <LogIn className="h-3.5 w-3.5" />
              Sign in to Razemind
            </Link>
            {themeToggleButton}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div
      data-testid="razemind-chat-shell"
      style={
        keyboardViewportHeight !== null
          ? { height: `${keyboardViewportHeight}px` }
          : undefined
      }
      className="rm-chat-shell flex w-full bg-[var(--rm-bg-canvas)] text-[var(--rm-text-primary)] transition-colors duration-150"
    >
      {/* Desktop Sidebar */}
      <aside className="hidden h-full w-64 shrink-0 border-r border-[var(--rm-border-subtle)] md:block">
        {sidebarContent}
      </aside>

      {/* Mobile Sidebar Drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 flex h-full md:hidden">
          <div className="h-full w-72 max-w-[85vw] border-r border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] shadow-xl">
            {sidebarContent}
          </div>
          <button
            type="button"
            aria-label="Close navigation backdrop"
            onClick={() => setSidebarOpen(false)}
            className="flex-1 bg-[#111A20]/45 backdrop-blur-[1px]"
          />
        </div>
      )}

      {/* Main Conversational Column */}
      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--rm-bg-canvas)]">
        {/* Minimal Top Bar */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--rm-border-subtle)] px-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open sidebar"
              className="rounded-lg p-1.5 text-[var(--rm-text-secondary)] transition hover:bg-[var(--rm-bg-subtle)] md:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            {messages.length > 0 ? (
              <span className="truncate font-heading text-sm font-semibold tracking-tight text-[var(--rm-text-primary)]">
                {conversationTitle}
              </span>
            ) : (
              <span className="flex items-center md:hidden">
                <RazemindWordmark height={18} />
              </span>
            )}
            {messages.length === 0 && (
              <span className="hidden truncate font-heading text-sm font-semibold tracking-tight text-[var(--rm-text-secondary)] md:inline">
                Razemind
              </span>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <span className="whitespace-nowrap rounded-full bg-[var(--rm-badge-brand-bg)] px-2.5 py-1 font-heading text-[11px] font-semibold text-[var(--rm-badge-brand-text)]">
              Industrial &amp; Company Intelligence
            </span>
          </div>
        </header>

        {/* Preview Mode Notice (only shown on remote deployments without an HTTPS backend connected) */}
        {previewDisconnected && (
          <div
            role="status"
            className="shrink-0 border-b border-[var(--rm-status-warning-border)] bg-[var(--rm-status-warning-bg)] px-4 py-2 text-center text-xs text-[var(--rm-status-warning-text)]"
          >
            <span className="font-heading font-semibold">
              Frontend Preview Mode:
            </span>{" "}
            Authentication and live NVIDIA Nemotron conversations are unavailable
            until the shared HTTPS FastAPI backend is connected.
          </div>
        )}

        {/* Scrollable Message Thread (sole vertical scroll owner) */}
        <div
          ref={scrollContainerRef}
          onScroll={handleThreadScroll}
          data-testid="chat-scroll-container"
          className="rm-chat-scroll min-h-0 flex-1 px-4 pb-8 pt-6"
        >
          {messages.length === 0 ? (
            <div className="mx-auto flex min-h-full max-w-2xl flex-col items-center justify-center py-4 text-center">
              <RazemindIcon size={54} variant="auto" />
              <h1 className="mt-5 font-heading text-2xl font-bold tracking-tight text-[var(--rm-text-primary)] sm:text-3xl">
                What industrial or company question can Razemind help you
                investigate?
              </h1>
              <p className="mt-2.5 max-w-lg text-sm leading-relaxed text-[var(--rm-text-muted)]">
                Research manufacturing companies, find industrial suppliers,
                compare product specifications, or ask general engineering
                questions in ordinary language.
              </p>

              <div className="mt-8 grid w-full gap-2.5 text-left sm:grid-cols-2">
                {STARTER_PROMPTS.map((item) => (
                  <button
                    key={item.title}
                    type="button"
                    onClick={() => void sendMessage(item.text)}
                    className="rounded-xl border border-[var(--rm-border-subtle)] bg-[var(--rm-bg-sidebar)] p-3.5 shadow-[var(--rm-shadow-card)] transition hover:border-[var(--rm-border-focus)] hover:bg-[var(--rm-bg-card)]"
                  >
                    <div className="font-heading text-xs font-semibold text-[var(--rm-text-primary)]">
                      {item.title}
                    </div>
                    <div className="mt-1 text-xs leading-relaxed text-[var(--rm-text-muted)]">
                      {item.text}
                    </div>
                  </button>
                ))}
              </div>

              {errorBanner && (
                <div
                  role="alert"
                  className="mt-5 flex w-full items-start gap-2 rounded-xl border border-[var(--rm-status-warning-border)] bg-[var(--rm-status-warning-bg)] px-4 py-3 text-left text-xs text-[var(--rm-status-warning-text)]"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{errorBanner}</span>
                </div>
              )}
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-6 pb-4">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex gap-3.5 ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  {msg.role === "assistant" && (
                    <div className="mt-0.5 shrink-0">
                      <RazemindIcon size={30} variant="auto" />
                    </div>
                  )}

                  <div
                    className={
                      msg.role === "user"
                        ? "max-w-[82%] rounded-2xl rounded-br-sm bg-[var(--rm-bg-user-bubble)] px-4 py-2.5 text-[15px] leading-relaxed text-[var(--rm-text-on-dark)]"
                        : "min-w-0 flex-1 pt-0.5"
                    }
                  >
                    {msg.role === "user" ? (
                      <div className="whitespace-pre-wrap break-words">
                        {msg.content}
                      </div>
                    ) : (
                      <>
                        {msg.structuredBlocks.length > 0 && (
                          <IntelligenceBlocks
                            blocks={msg.structuredBlocks}
                            onFollowUp={(prompt) => void sendMessage(prompt)}
                            disabled={isStreaming}
                          />
                        )}

                        {msg.content ? (
                          <SafeMarkdown content={msg.content} />
                        ) : msg.status === "streaming" ? (
                          <span
                            role="status"
                            className="inline-flex items-center gap-2.5 text-sm text-[var(--rm-text-muted)]"
                          >
                            <span
                              aria-hidden="true"
                              className="rm-pulse-dot inline-block h-2.5 w-2.5 rounded-full bg-[var(--rm-powder-blue)]"
                            />
                            {statusLabel || "Thinking…"}
                          </span>
                        ) : null}

                        {msg.citations.length > 0 && (
                          <div className="mt-3 flex flex-wrap gap-1.5">
                            {msg.citations.map((c, idx) => {
                              const isVerified =
                                c.source_type === "canonical" ||
                                c.source_type === "provenance";
                              const isExternal = c.source_type === "external";
                              return (
                                <span
                                  key={`${msg.id}-cite-${idx}`}
                                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                                    isVerified
                                      ? "bg-[var(--rm-badge-verified-bg)] text-[var(--rm-badge-verified-text)]"
                                      : isExternal
                                        ? "bg-[var(--rm-badge-brand-bg)] text-[var(--rm-badge-brand-text)]"
                                        : "border border-[var(--rm-border-subtle)] bg-[var(--rm-badge-guidance-bg)] text-[var(--rm-badge-guidance-text)]"
                                  }`}
                                >
                                  {isVerified ? (
                                    <span
                                      aria-hidden="true"
                                      className="h-1.5 w-1.5 rounded-full bg-[var(--rm-verified-sage)]"
                                    />
                                  ) : isExternal ? (
                                    <span
                                      aria-hidden="true"
                                      className="h-1.5 w-1.5 rounded-full bg-[var(--rm-powder-blue)]"
                                    />
                                  ) : (
                                    <Info className="h-3 w-3 text-[var(--rm-accent-primary)]" />
                                  )}
                                  {c.label}
                                </span>
                              );
                            })}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              ))}

              {isStreaming && statusLabel && !hasEmptyStreamingAssistant && (
                <div
                  role="status"
                  className="flex items-center gap-2.5 pl-11 text-xs text-[var(--rm-text-muted)]"
                >
                  <span
                    aria-hidden="true"
                    className="rm-pulse-dot inline-block h-2 w-2 rounded-full bg-[var(--rm-powder-blue)]"
                  />
                  <span>{statusLabel}</span>
                </div>
              )}

              {errorBanner && (
                <div
                  role="alert"
                  className="ml-11 flex items-start justify-between gap-3 rounded-xl border border-[var(--rm-status-warning-border)] bg-[var(--rm-status-warning-bg)] px-4 py-3 text-xs text-[var(--rm-status-warning-text)]"
                >
                  <div className="flex items-start gap-2">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{errorBanner}</span>
                  </div>
                  {lastFailedTurn && (
                    <button
                      type="button"
                      onClick={() =>
                        void sendMessage(
                          lastFailedTurn.prompt,
                          lastFailedTurn.clientMessageId
                        )
                      }
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[var(--rm-status-warning-border)] bg-[var(--rm-bg-card)] px-2.5 py-1 font-heading font-semibold text-[var(--rm-status-warning-text)] transition hover:opacity-90"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Retry
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Unified Bottom Composer (non-scrolling sibling anchored at bottom of viewport) */}
        <div
          data-testid="chat-composer-dock"
          className="rm-composer-dock relative z-10 shrink-0 border-t border-[var(--rm-border-subtle)]/70 bg-[var(--rm-bg-canvas)] px-4 pt-2.5"
        >
          {showScrollToBottom && (
            <button
              type="button"
              onClick={() => scrollToBottom("smooth")}
              aria-label="Scroll to latest message"
              className="absolute -top-11 left-1/2 z-20 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] px-3 py-1.5 font-heading text-xs font-medium text-[var(--rm-text-secondary)] shadow-[var(--rm-shadow-card)] transition hover:bg-[var(--rm-bg-card-hover)] hover:text-[var(--rm-text-primary)]"
            >
              <ArrowDown className="h-3.5 w-3.5" />
              Latest
            </button>
          )}
          <form
            onSubmit={handleSubmit}
            className="rm-composer-shell mx-auto max-w-3xl rounded-2xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] transition"
          >
            <div className="flex items-end gap-2 p-2.5">
              <button
                type="button"
                disabled
                title="Document and image uploads arrive in the next milestone"
                aria-label="Attach file (coming soon)"
                className="inline-flex h-9 w-9 shrink-0 cursor-not-allowed items-center justify-center rounded-xl text-[var(--rm-text-muted)] opacity-55"
              >
                <Paperclip className="h-4 w-4" />
              </button>

              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void sendMessage(input);
                  }
                }}
                rows={1}
                placeholder="Ask Razemind anything…"
                disabled={isStreaming}
                aria-label="Ask Razemind a question"
                className="max-h-40 min-h-[36px] flex-1 resize-none overflow-y-auto bg-transparent py-1.5 text-[15px] leading-6 text-[var(--rm-text-primary)] placeholder:text-[var(--rm-text-muted)] focus:outline-none disabled:opacity-60"
              />

              {isStreaming ? (
                <button
                  type="button"
                  onClick={handleStopStreaming}
                  aria-label="Stop generating"
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--rm-accent-primary)] text-[var(--rm-text-on-accent)] transition hover:bg-[var(--rm-accent-primary-hover)]"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!input.trim()}
                  aria-label="Send message"
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--rm-accent-primary)] text-[var(--rm-text-on-accent)] transition hover:bg-[var(--rm-accent-primary-hover)] disabled:cursor-not-allowed disabled:opacity-35"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              )}
            </div>
          </form>
          <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-[var(--rm-text-muted)]">
            Razemind distinguishes verified industrial evidence from general AI
            guidance. Always verify critical engineering specifications.
          </p>
        </div>
      </main>
    </div>
  );
}
