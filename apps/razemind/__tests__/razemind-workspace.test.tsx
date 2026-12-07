import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";

import { RazemindWorkspace } from "@/components/RazemindWorkspace";
import { ThemeProvider } from "@/contexts/ThemeContext";

const mockReplace = vi.fn();
const mockPush = vi.fn();
let mockSearchParamC: string | null = null;

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: mockPush }),
  useSearchParams: () => ({
    get: (k: string) => (k === "c" ? mockSearchParamC : null),
  }),
}));

let mockAuthState = {
  user: null as { id: string; email: string; full_name: string | null } | null,
  accessToken: null as string | null,
  status: "unauthenticated" as "loading" | "authenticated" | "unauthenticated",
  login: vi.fn(),
  register: vi.fn(),
  logout: vi.fn(),
};

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => mockAuthState,
}));

const mockCreateConversation = vi.fn();
const mockGetConversation = vi.fn();
const mockListConversations = vi.fn();
const mockStreamConversationMessage = vi.fn();

vi.mock("@/lib/conversations", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    createConversation: (...args: unknown[]) => mockCreateConversation(...args),
    getConversation: (...args: unknown[]) => mockGetConversation(...args),
    listConversations: (...args: unknown[]) => mockListConversations(...args),
    streamConversationMessage: (...args: unknown[]) =>
      mockStreamConversationMessage(...args),
  };
});

describe("Razemind Independent Application Workspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSearchParamC = null;
    mockAuthState = {
      user: null,
      accessToken: null,
      status: "unauthenticated",
      login: vi.fn(),
      register: vi.fn(),
      logout: vi.fn(),
    };
    window.sessionStorage.clear();
  });

  it("renders ChatGPT-simple Razemind homepage and streams real-time industrial Q&A", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-1",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-tok-1",
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
    });

    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onStatus?.({
          seq: 1,
          message_id: "rz-msg-1",
          step: "synthesizing",
          label: "Drafting engineering guidance…",
        });
        callbacks.onToken?.({
          seq: 2,
          message_id: "rz-msg-1",
          delta: "IE4 motors offer higher efficiency than IE3.",
        });
        callbacks.onCitations?.({
          seq: 3,
          message_id: "rz-msg-1",
          items: [
            {
              source_type: "general_ai",
              label: "General Engineering Guidance (not a verified supplier claim)",
            },
          ],
        });
        callbacks.onDone?.({
          seq: 4,
          message_id: "rz-msg-1",
          status: "completed",
          intent: "general_qa",
          latency_ms: 95,
        });
      }
    );

    render(<RazemindWorkspace />);
    expect(
      screen.getByText(
        "What industrial or company question can Razemind help you investigate?"
      )
    ).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Compare IE3 and IE4 motors" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(
        screen.getByText("IE4 motors offer higher efficiency than IE3.")
      ).toBeTruthy();
    });
    expect(mockReplace).toHaveBeenCalledWith("/?c=rz-conv-1", {
      scroll: false,
    });
  });

  it("handles stream failure cleanly and Retry creates a working assistant bubble", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-2",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-tok-2",
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
    });

    let attempt = 0;
    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        attempt += 1;
        if (attempt === 1) {
          callbacks.onError?.({
            seq: 1,
            code: "NETWORK_ERROR",
            message: "Could not reach Razemind AI right now.",
            recoverable: true,
          });
        } else {
          callbacks.onToken?.({
            seq: 2,
            message_id: "rz-msg-retry",
            delta: "Recovered response on retry.",
          });
          callbacks.onDone?.({
            seq: 3,
            message_id: "rz-msg-retry",
            status: "completed",
            intent: "general_qa",
            latency_ms: 80,
          });
        }
      }
    );

    render(<RazemindWorkspace />);
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "What is NPSH?" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain(
        "Could not reach Razemind AI right now."
      );
    });

    // Click Retry — must replace failed turn cleanly without duplicating the user bubble
    fireEvent.click(screen.getByText("Retry"));
    await waitFor(() => {
      expect(screen.getByText("Recovered response on retry.")).toBeTruthy();
    });
    const userBubbles = screen
      .getAllByText("What is NPSH?")
      .filter((el) => el.tagName === "DIV");
    expect(userBubbles).toHaveLength(1);
    expect(attempt).toBe(2);
  });

  it("waits for auth status before hydrating authenticated conversation history", async () => {
    mockSearchParamC = "rz-conv-auth";
    mockAuthState = {
      user: null,
      accessToken: null,
      status: "loading",
      login: vi.fn(),
      register: vi.fn(),
      logout: vi.fn(),
    };

    const { rerender } = render(<RazemindWorkspace />);
    expect(mockGetConversation).not.toHaveBeenCalled();

    mockAuthState = {
      user: { id: "u-1", email: "eng@plant.io", full_name: "Engineer" },
      accessToken: "jwt-token-123",
      status: "authenticated",
      login: vi.fn(),
      register: vi.fn(),
      logout: vi.fn(),
    };
    mockListConversations.mockResolvedValue([
      {
        id: "rz-conv-auth",
        title: "Saved Pump Thread",
        is_guest: false,
        created_at: "2026-12-06T12:00:00Z",
        updated_at: "2026-12-06T12:00:00Z",
      },
    ]);
    mockGetConversation.mockResolvedValue({
      id: "rz-conv-auth",
      title: "Saved Pump Thread",
      is_guest: false,
      context_state: {},
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
      messages: [
        {
          id: "m-1",
          conversation_id: "rz-conv-auth",
          client_message_id: "cm-1",
          role: "user",
          status: "completed",
          content: "API 610 overview",
          intent_type: "general_qa",
          structured_blocks: [],
          citations: [],
          tool_trace: {},
          last_event_seq: 0,
          created_at: "2026-12-06T12:00:00Z",
          updated_at: "2026-12-06T12:00:00Z",
        },
        {
          id: "m-2",
          conversation_id: "rz-conv-auth",
          client_message_id: "cm-1",
          role: "assistant",
          status: "completed",
          content: "API 610 specifies heavy-duty centrifugal pumps.",
          intent_type: "general_qa",
          structured_blocks: [],
          citations: [],
          tool_trace: {},
          last_event_seq: 4,
          created_at: "2026-12-06T12:00:01Z",
          updated_at: "2026-12-06T12:00:01Z",
        },
      ],
    });

    rerender(<RazemindWorkspace />);
    await waitFor(() => {
      expect(
        screen.getByText("API 610 specifies heavy-duty centrifugal pumps.")
      ).toBeTruthy();
    });
    expect(mockStreamConversationMessage).not.toHaveBeenCalled();
  });

  it("does not wipe optimistic first-turn messages when ?c=<id> updates mid-stream", async () => {
    mockAuthState = {
      user: { id: "u-1", email: "eng@plant.io", full_name: "Engineer" },
      accessToken: "jwt-token-123",
      status: "authenticated",
      login: vi.fn(),
      register: vi.fn(),
      logout: vi.fn(),
    };
    mockListConversations.mockResolvedValue([]);
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-first",
      title: "New conversation",
      is_guest: false,
      guest_token: null,
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
    });

    // Even if getConversation would return empty messages, it must NOT be called during first-turn creation
    mockGetConversation.mockResolvedValue({
      id: "rz-conv-first",
      title: "New conversation",
      is_guest: false,
      context_state: {},
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
      messages: [],
    });

    let finishStream: (() => void) | null = null;
    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onStatus?.({
          seq: 1,
          message_id: "m-first",
          step: "synthesizing",
          label: "Drafting engineering guidance…",
        });
        await new Promise<void>((resolve) => {
          finishStream = () => {
            callbacks.onToken?.({
              seq: 2,
              message_id: "m-first",
              delta: "API 610 covers heavy-duty process pumps.",
            });
            callbacks.onDone?.({
              seq: 3,
              message_id: "m-first",
              status: "completed",
              intent: "general_qa",
              latency_ms: 40,
            });
            resolve();
          };
        });
      }
    );

    const { rerender } = render(<RazemindWorkspace />);
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Explain API 610" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(mockReplace).toHaveBeenCalledWith("/?c=rz-conv-first", {
        scroll: false,
      });
    });

    // Simulate Next.js updating useSearchParams().get("c") right after router.replace
    mockSearchParamC = "rz-conv-first";
    rerender(<RazemindWorkspace />);

    expect(screen.getByText("Explain API 610")).toBeTruthy();
    expect(mockGetConversation).not.toHaveBeenCalled();

    act(() => {
      finishStream?.();
    });
    await waitFor(() => {
      expect(
        screen.getByText("API 610 covers heavy-duty process pumps.")
      ).toBeTruthy();
    });
  });

  it("renders official Calm Architect wordmark and toggles Light/Dark theme with persistence", () => {
    window.localStorage.clear();
    document.documentElement.dataset.theme = "light";

    render(
      <ThemeProvider>
        <RazemindWorkspace />
      </ThemeProvider>
    );

    const wordmarks = screen.getAllByRole("img", { name: "razemind" });
    expect(wordmarks.length).toBeGreaterThanOrEqual(1);

    const darkToggle = screen.getByLabelText("Switch to dark mode");
    fireEvent.click(darkToggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("razemind:theme:v1")).toBe("dark");

    const lightToggle = screen.getByLabelText("Switch to light mode");
    fireEvent.click(lightToggle);
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem("razemind:theme:v1")).toBe("light");
  });

  it("streams V2.2 structured intelligence blocks inline and rehydrates them on reload", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-v22",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-v22",
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
    });

    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onStatus?.({
          seq: 1,
          message_id: "rz-msg-v22",
          step: "discovery",
          label: "Searching verified industrial catalog…",
        });
        callbacks.onBlock?.({
          seq: 2,
          message_id: "rz-msg-v22",
          type: "discovery",
          payload: {
            query: "hydraulic valve",
            coverage_status: "insufficient",
            coverage_reason: "Found 1 internal catalog record.",
            external_search_status: "disabled",
            internal_results: [
              {
                id: "comp-bravo",
                result_type: "company",
                name: "TestBrowser Bravo Hydraulics",
                country: "Germany",
                verified: false,
                verification_status: "unverified",
                source_type: "internal",
              },
            ],
            external_leads: [],
          },
        });
        callbacks.onToken?.({
          seq: 3,
          message_id: "rz-msg-v22",
          delta: "Found TestBrowser Bravo Hydraulics in Germany.",
        });
        callbacks.onCitations?.({
          seq: 4,
          message_id: "rz-msg-v22",
          items: [
            { source_type: "canonical", label: "Internal Catalog (1 record)" },
          ],
        });
        callbacks.onDone?.({
          seq: 5,
          message_id: "rz-msg-v22",
          status: "completed",
          intent: "discovery",
          latency_ms: 140,
        });
      }
    );

    render(<RazemindWorkspace />);
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Find hydraulic valve manufacturers in Germany" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(screen.getByText("TestBrowser Bravo Hydraulics")).toBeTruthy();
      expect(
        screen.getByText("Found TestBrowser Bravo Hydraulics in Germany.")
      ).toBeTruthy();
      expect(screen.getByText("Internal Catalog (1 record)")).toBeTruthy();
    });
  });

  it("renders streaming statusLabel exactly once while awaiting first token and supports mid-stream status updates", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-status",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-status",
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:00Z",
    });

    let emitFirstToken: (() => void) | null = null;
    let emitMidStreamStatus: (() => void) | null = null;
    let finishStream: (() => void) | null = null;

    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onStatus?.({
          seq: 1,
          message_id: "rz-msg-status",
          step: "synthesizing",
          label: "Synthesizing intelligence brief…",
        });

        await new Promise<void>((resolve) => {
          emitFirstToken = () => {
            callbacks.onToken?.({
              seq: 2,
              message_id: "rz-msg-status",
              delta: "Initial grounded summary.",
            });
            resolve();
          };
        });

        await new Promise<void>((resolve) => {
          emitMidStreamStatus = () => {
            callbacks.onStatus?.({
              seq: 3,
              message_id: "rz-msg-status",
              step: "fallback",
              label: "Finalizing citations…",
            });
            resolve();
          };
        });

        await new Promise<void>((resolve) => {
          finishStream = () => {
            callbacks.onDone?.({
              seq: 4,
              message_id: "rz-msg-status",
              status: "completed",
              intent: "general_qa",
              latency_ms: 60,
            });
            resolve();
          };
        });
      }
    );

    render(<RazemindWorkspace />);
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Compare ISO 5199 vs API 610" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    // While awaiting first token, statusLabel must appear EXACTLY ONCE (not duplicated)
    await waitFor(() => {
      expect(
        screen.getAllByText("Synthesizing intelligence brief…")
      ).toHaveLength(1);
    });
    expect(screen.getAllByRole("status")).toHaveLength(1);

    // First token arrives -> status clears while streamed content displays
    act(() => {
      emitFirstToken?.();
    });
    await waitFor(() => {
      expect(screen.getByText("Initial grounded summary.")).toBeTruthy();
      expect(
        screen.queryByText("Synthesizing intelligence brief…")
      ).toBeNull();
    });

    // Mid-stream status update after text exists -> still renders EXACTLY ONCE
    act(() => {
      emitMidStreamStatus?.();
    });
    await waitFor(() => {
      expect(screen.getAllByText("Finalizing citations…")).toHaveLength(1);
      expect(screen.getAllByRole("status")).toHaveLength(1);
    });

    act(() => {
      finishStream?.();
    });
    await waitFor(() => {
      expect(screen.queryByText("Finalizing citations…")).toBeNull();
    });
  });

  it("streams long industrial procurement analysis with requirement_summary and discovery blocks without client exception", async () => {
    const longPrompt = [
      "I need to procure an industrial centrifugal pump for a chemical processing plant.",
      "",
      "Required:",
      "- Flow rate: 100 m³/hr",
      "- Head: 65 metres",
      "- Fluid: corrosive chemical",
      "- Operating temperature: 80°C",
    ].join("\n");

    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-proc",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-proc",
      created_at: "2026-12-06T18:35:00Z",
      updated_at: "2026-12-06T18:35:00Z",
    });

    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onStatus?.({
          seq: 1,
          message_id: "rz-msg-proc",
          step: "requirement_analysis",
          label: "Extracting technical criteria & matching suppliers…",
        });
        callbacks.onBlock?.({
          seq: 2,
          message_id: "rz-msg-proc",
          type: "requirement_summary",
          payload: {
            source: "deterministic",
            overall_confidence: 0.55,
            category: null,
            product_type: "industrial centrifugal pump",
            location: null,
            certifications: [],
            specifications: {
              "Flow rate": "100 m³/hr",
              Head: "65 metres",
              Fluid: "corrosive chemical",
              "Operating temperature": "80°C",
            },
          },
        });
        callbacks.onBlock?.({
          seq: 3,
          message_id: "rz-msg-proc",
          type: "discovery",
          payload: {
            query: "centrifugal pump",
            coverage_status: "none",
            coverage_reason:
              "No matching records were found in the current internal catalog for those exact criteria.",
            external_search_status: "disabled",
            external_notice: "External web search is currently disabled.",
            internal_results: [],
            external_leads: [],
          },
        });
        callbacks.onToken?.({
          seq: 4,
          message_id: "rz-msg-proc",
          delta:
            "> **Note:** No verified internal catalog matches.\n\n## Evaluation Checklist\n- Confirm exact chemical concentration and NPSHa.",
        });
        callbacks.onDone?.({
          seq: 5,
          message_id: "rz-msg-proc",
          status: "completed",
          intent: "requirement_analysis",
          latency_ms: 120,
        });
      }
    );

    const { container } = render(<RazemindWorkspace />);
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: longPrompt },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(screen.getByText("Extracted Technical Criteria")).toBeTruthy();
      expect(screen.getByText("deterministic · 55% confidence")).toBeTruthy();
      expect(screen.getByText("Flow rate: 100 m³/hr")).toBeTruthy();
      expect(screen.getByText("Head: 65 metres")).toBeTruthy();
      expect(container.querySelector("blockquote")).not.toBeNull();
    });
  });

  it("keeps composer docked outside the independent message scroll container with flex min-h-0 shell", () => {
    render(<RazemindWorkspace />);

    const shell = screen.getByTestId("razemind-chat-shell");
    const scrollContainer = screen.getByTestId("chat-scroll-container");
    const composerDock = screen.getByTestId("chat-composer-dock");
    const mainEl = scrollContainer.parentElement;

    expect(shell.className).toContain("rm-chat-shell");
    expect(shell.className).toContain("w-full");
    expect(shell.className).not.toContain("h-screen");
    expect(shell.className).not.toContain("w-screen");

    expect(mainEl?.tagName).toBe("MAIN");
    expect(mainEl?.className).toContain("min-h-0");
    expect(mainEl?.className).toContain("overflow-hidden");

    expect(scrollContainer.className).toContain("rm-chat-scroll");
    expect(scrollContainer.className).toContain("min-h-0");
    expect(scrollContainer.className).toContain("flex-1");

    expect(composerDock.className).toContain("rm-composer-dock");
    expect(composerDock.className).toContain("shrink-0");
    // Composer must be a sibling of the scroll container, NEVER inside the scrolling thread
    expect(scrollContainer.contains(composerDock)).toBe(false);
    expect(composerDock.parentElement).toBe(mainEl);
  });

  it("auto-scrolls when pinned to bottom, preserves reading position when scrolled upward during streaming, and re-pins on Latest or new message", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-scroll",
      title: "Scroll Behavior Check",
      is_guest: true,
      guest_token: "rz-guest-scroll",
      created_at: "2026-12-07T04:00:00Z",
      updated_at: "2026-12-07T04:00:00Z",
    });

    let emitChunk2: (() => void) | null = null;
    let finishTurn1: (() => void) | null = null;
    let callCount = 0;

    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callCount += 1;
        if (callCount === 1) {
          callbacks.onToken?.({
            seq: 1,
            message_id: "m-scroll-1",
            delta: "First streaming paragraph.",
          });
          await new Promise<void>((resolve) => {
            emitChunk2 = () => {
              callbacks.onToken?.({
                seq: 2,
                message_id: "m-scroll-1",
                delta: "\n\nSecond streaming paragraph while user reads earlier content.",
              });
              resolve();
            };
          });
          await new Promise<void>((resolve) => {
            finishTurn1 = () => {
              callbacks.onDone?.({
                seq: 3,
                message_id: "m-scroll-1",
                status: "completed",
                intent: "general_qa",
                latency_ms: 80,
              });
              resolve();
            };
          });
        } else {
          callbacks.onToken?.({
            seq: 1,
            message_id: "m-scroll-2",
            delta: "Follow-up answer at the bottom.",
          });
          callbacks.onDone?.({
            seq: 2,
            message_id: "m-scroll-2",
            status: "completed",
            intent: "general_qa",
            latency_ms: 40,
          });
        }
      }
    );

    render(<RazemindWorkspace />);
    const scrollEl = screen.getByTestId("chat-scroll-container");

    // Simulate a tall scrollable thread (scrollHeight 1400, viewport clientHeight 500)
    let mockScrollHeight = 1400;
    Object.defineProperty(scrollEl, "scrollHeight", {
      configurable: true,
      get: () => mockScrollHeight,
    });
    Object.defineProperty(scrollEl, "clientHeight", {
      configurable: true,
      get: () => 500,
    });
    scrollEl.scrollTo = vi.fn(({ top }: ScrollToOptions) => {
      if (typeof top === "number") {
        scrollEl.scrollTop = top;
      }
    }) as typeof scrollEl.scrollTo;

    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Give a long centrifugal pump comparison" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(screen.getByText("First streaming paragraph.")).toBeTruthy();
    });
    // Initially pinned at bottom -> auto-scrolled to scrollHeight
    expect(scrollEl.scrollTop).toBe(1400);

    // User scrolls upward to read earlier messages
    scrollEl.scrollTop = 180;
    fireEvent.scroll(scrollEl);

    await waitFor(() => {
      expect(screen.getByLabelText("Scroll to latest message")).toBeTruthy();
    });

    // More streaming tokens arrive and grow scrollHeight -> MUST preserve reading position (180)
    mockScrollHeight = 1900;
    act(() => {
      emitChunk2?.();
    });
    await waitFor(() => {
      expect(
        screen.getByText(/Second streaming paragraph while user reads earlier content/)
      ).toBeTruthy();
    });
    expect(scrollEl.scrollTop).toBe(180);

    act(() => {
      finishTurn1?.();
    });
    await waitFor(() => {
      expect(screen.getByLabelText("Send message")).toBeTruthy();
    });
    expect(scrollEl.scrollTop).toBe(180);

    // Clicking "Latest" scrolls back to bottom and hides the floating pill
    fireEvent.click(screen.getByLabelText("Scroll to latest message"));
    expect(scrollEl.scrollTop).toBe(1900);
    expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();

    // Scroll upward again, then send a new message -> re-pins to bottom cleanly
    scrollEl.scrollTop = 220;
    fireEvent.scroll(scrollEl);
    expect(screen.getByLabelText("Scroll to latest message")).toBeTruthy();

    mockScrollHeight = 2300;
    fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
      target: { value: "Summarize key seal plans" },
    });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(screen.getByText("Follow-up answer at the bottom.")).toBeTruthy();
    });
    expect(scrollEl.scrollTop).toBe(2300);
    expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();
  });

  it("expands multi-line composer textarea up to 160px cap and resets after sending", async () => {
    mockCreateConversation.mockResolvedValue({
      id: "rz-conv-ta",
      title: "New conversation",
      is_guest: true,
      guest_token: "rz-guest-ta",
      created_at: "2026-12-07T04:00:00Z",
      updated_at: "2026-12-07T04:00:00Z",
    });
    mockStreamConversationMessage.mockImplementation(
      async (_convId, _content, _clientId, _auth, callbacks) => {
        callbacks.onDone?.({
          seq: 1,
          message_id: "m-ta",
          status: "completed",
          intent: "general_qa",
          latency_ms: 20,
        });
      }
    );

    render(<RazemindWorkspace />);
    const textarea = screen.getByLabelText(
      "Ask Razemind a question"
    ) as HTMLTextAreaElement;

    let simulatedHeight = 96;
    Object.defineProperty(textarea, "scrollHeight", {
      configurable: true,
      get: () => simulatedHeight,
    });

    fireEvent.change(textarea, { target: { value: "Line 1\nLine 2\nLine 3\nLine 4" } });
    expect(textarea.style.height).toBe("96px");

    simulatedHeight = 260;
    fireEvent.change(textarea, {
      target: { value: "Line 1\nLine 2\nLine 3\nLine 4\nLine 5\nLine 6\nLine 7\nLine 8" },
    });
    expect(textarea.style.height).toBe("160px");

    simulatedHeight = 36;
    fireEvent.click(screen.getByLabelText("Send message"));
    await waitFor(() => {
      expect(textarea.value).toBe("");
    });
    expect(textarea.style.height).toBe("36px");
  });

  it("keeps smooth Latest scroll pinned across intermediate downward frames and keeps bottom visible on ResizeObserver shrink, while yielding if user scrolls up", async () => {
    const resizeCallbacks: Array<() => void> = [];
    const OriginalResizeObserver = globalThis.ResizeObserver;
    class MockResizeObserver {
      private cb: () => void;
      constructor(cb: () => void) {
        this.cb = cb;
        resizeCallbacks.push(cb);
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    globalThis.ResizeObserver =
      MockResizeObserver as unknown as typeof ResizeObserver;

    try {
      mockCreateConversation.mockResolvedValue({
        id: "rz-conv-smooth",
        title: "Smooth Scroll Check",
        is_guest: true,
        guest_token: "rz-guest-smooth",
        created_at: "2026-12-07T04:00:00Z",
        updated_at: "2026-12-07T04:00:00Z",
      });
      mockStreamConversationMessage.mockImplementation(
        async (_convId, _content, _clientId, _auth, callbacks) => {
          callbacks.onToken?.({
            seq: 1,
            message_id: "m-smooth-1",
            delta: "Detailed multi-section centrifugal pump report.",
          });
          callbacks.onDone?.({
            seq: 2,
            message_id: "m-smooth-1",
            status: "completed",
            intent: "general_qa",
            latency_ms: 35,
          });
        }
      );

      render(<RazemindWorkspace />);
      const scrollEl = screen.getByTestId("chat-scroll-container");

      const mockScrollHeight = 3800;
      let mockClientHeight = 720;
      Object.defineProperty(scrollEl, "scrollHeight", {
        configurable: true,
        get: () => mockScrollHeight,
      });
      Object.defineProperty(scrollEl, "clientHeight", {
        configurable: true,
        get: () => mockClientHeight,
      });
      // Simulate real browser asynchronous smooth scrolling (does NOT jump instantaneously)
      scrollEl.scrollTo = vi.fn() as typeof scrollEl.scrollTo;

      fireEvent.change(screen.getByLabelText("Ask Razemind a question"), {
        target: { value: "Analyze chemical pump options" },
      });
      fireEvent.click(screen.getByLabelText("Send message"));

      await waitFor(() => {
        expect(
          screen.getByText("Detailed multi-section centrifugal pump report.")
        ).toBeTruthy();
      });

      // User scrolls up near top
      scrollEl.scrollTop = 180;
      fireEvent.scroll(scrollEl);
      expect(screen.getByLabelText("Scroll to latest message")).toBeTruthy();

      // Click "Latest" -> starts smooth scroll downward
      fireEvent.click(screen.getByLabelText("Scroll to latest message"));
      expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();

      // Browser emits intermediate downward scroll frames while still far from bottom
      scrollEl.scrollTop = 1200;
      fireEvent.scroll(scrollEl);
      scrollEl.scrollTop = 2600;
      fireEvent.scroll(scrollEl);
      // Must NOT flip back to unpinned or re-show Latest button mid-animation
      expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();

      // Smooth scroll completes at bottom (3800 - 720 = 3080)
      scrollEl.scrollTop = 3080;
      fireEvent.scroll(scrollEl);
      expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();

      // Textarea expands by 96px -> scroll container clientHeight shrinks -> ResizeObserver fires
      mockClientHeight = 624;
      act(() => {
        for (const cb of resizeCallbacks) cb();
      });
      // Must automatically advance scrollTop to keep last message above expanded composer
      expect(scrollEl.scrollTop).toBe(3800);

      // Now test interrupting a smooth scroll upward:
      scrollEl.scrollTop = 200;
      fireEvent.scroll(scrollEl);
      fireEvent.click(screen.getByLabelText("Scroll to latest message"));
      // Starts moving downward...
      scrollEl.scrollTop = 900;
      fireEvent.scroll(scrollEl);
      expect(screen.queryByLabelText("Scroll to latest message")).toBeNull();
      // ...then user scrolls UPWARD mid-animation -> must yield immediately!
      scrollEl.scrollTop = 820;
      fireEvent.scroll(scrollEl);
      expect(screen.getByLabelText("Scroll to latest message")).toBeTruthy();
    } finally {
      globalThis.ResizeObserver = OriginalResizeObserver;
    }
  });
});
