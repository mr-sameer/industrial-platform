import type { ApiResponse, DiscoverySuggestionsResponse } from "@platform/shared-types";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { IntelligentSearchComposer } from "@/components/public/IntelligentSearchComposer";

const pushMock = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

describe("IntelligentSearchComposer", () => {
  afterEach(() => {
    cleanup();
    pushMock.mockClear();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("fetches suggestions with debounce and AbortSignal, and supports keyboard selection", async () => {
    vi.useFakeTimers();

    const fetchSuggestions = vi.fn<
      (q: string, signal: AbortSignal) => Promise<ApiResponse<DiscoverySuggestionsResponse>>
    >(async (q) => ({
      success: true,
      data: {
        query: q,
        total: 2,
        suggestions: [
          { text: "Centrifugal Pump", type: "product", source: "internal" },
          { text: "Apex Pumps Pvt Ltd", type: "company", source: "internal" },
        ],
      },
      meta: { requestId: "r-1", timestamp: "now" },
    }));

    render(<IntelligentSearchComposer debounceMs={150} fetchSuggestions={fetchSuggestions} />);

    const input = screen.getByRole("combobox", { name: "Ask ForgeX" });
    fireEvent.change(input, { target: { value: "pump" } });

    expect(fetchSuggestions).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(160);
    });

    expect(fetchSuggestions).toHaveBeenCalledTimes(1);
    const [, passedSignal] = fetchSuggestions.mock.calls[0]!;
    expect(passedSignal).toBeInstanceOf(AbortSignal);
    expect(passedSignal.aborted).toBe(false);

    expect(screen.getByRole("listbox")).toBeTruthy();
    expect(screen.getByText("Centrifugal Pump")).toBeTruthy();
    expect(screen.getByText("Apex Pumps Pvt Ltd")).toBeTruthy();

    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(pushMock).toHaveBeenCalledWith("/discover?q=Apex%20Pumps%20Pvt%20Ltd");
  });

  it("aborts an in-flight suggestion request when the query changes or component unmounts", async () => {
    vi.useFakeTimers();

    const capturedSignals: AbortSignal[] = [];
    const fetchSuggestions = vi.fn<
      (q: string, signal: AbortSignal) => Promise<ApiResponse<DiscoverySuggestionsResponse>>
    >(
      (_q, signal) =>
        new Promise((resolve) => {
          capturedSignals.push(signal);
          signal.addEventListener("abort", () => {
            resolve({
              success: false,
              error: { code: "ABORTED", message: "The request was cancelled." },
              meta: { requestId: "n/a", timestamp: "now" },
            });
          });
        })
    );

    const { unmount } = render(
      <IntelligentSearchComposer debounceMs={100} fetchSuggestions={fetchSuggestions} />
    );

    const input = screen.getByRole("combobox", { name: "Ask ForgeX" });
    fireEvent.change(input, { target: { value: "valve" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(110);
    });

    expect(capturedSignals).toHaveLength(1);
    expect(capturedSignals[0]?.aborted).toBe(false);

    fireEvent.change(input, { target: { value: "valves steel" } });
    expect(capturedSignals[0]?.aborted).toBe(true);

    unmount();
  });

  it("displays honest inline error notice when suggestions fail instead of faking suggestions", async () => {
    vi.useFakeTimers();

    const fetchSuggestions = vi.fn<
      (q: string, signal: AbortSignal) => Promise<ApiResponse<DiscoverySuggestionsResponse>>
    >(async () => ({
      success: false,
      error: { code: "HTTP_503", message: "Suggestion service unavailable" },
      meta: { requestId: "n/a", timestamp: "now" },
    }));

    render(<IntelligentSearchComposer debounceMs={100} fetchSuggestions={fetchSuggestions} />);

    const input = screen.getByRole("combobox", { name: "Ask ForgeX" });
    fireEvent.change(input, { target: { value: "bearing" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(110);
    });

    expect(screen.getByRole("status").textContent).toContain("Suggestion service unavailable");
    expect(screen.queryAllByRole("option")).toHaveLength(0);
  });

  it("navigates to /discover?q=... on valid submit and updates Consult handoff link", () => {
    render(<IntelligentSearchComposer />);

    const input = screen.getByRole("combobox", { name: "Ask ForgeX" });
    fireEvent.change(input, { target: { value: "a" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(pushMock).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "316L stainless flange" } });
    const consultLink = screen.getByText("Requirement matching").closest("a");
    expect(consultLink?.getAttribute("href")).toBe("/consult?q=316L%20stainless%20flange");

    fireEvent.keyDown(input, { key: "Enter" });
    expect(pushMock).toHaveBeenCalledWith("/discover?q=316L%20stainless%20flange");
  });
});
