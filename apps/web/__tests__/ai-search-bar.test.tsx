import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AISearchBar } from "@/components/home/AISearchBar";
import { searchCompanies } from "@/lib/companies";

/**
 * Covers the homepage search unification (D5 Slice 2): the homepage's
 * "Ask ForgeX" bar now routes every submission to Discovery
 * (/discover?q=...), not Consult. The live as-you-type company-name
 * dropdown (a separate, honest, still-working feature) must keep
 * working unchanged. Consult remains accessible via the "Requirement
 * Intelligence" link in the header.
 */

const pushMock = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

vi.mock("@/lib/companies", () => ({
  searchCompanies: vi.fn(),
}));

// The search bar coalesces its own state update to the next animation
// frame (see AISearchBar.tsx's handleQueryChange) so a burst of scripted
// keystrokes can't trip React's "Maximum update depth exceeded" — a real
// browser paints between `fireEvent.change` and that frame, but jsdom
// doesn't, so a test that depends on the resulting state (here: the
// loading spinner settling back to the Search button) must explicitly
// flush one frame itself.
async function flushAnimationFrame() {
  await act(async () => {
    await new Promise((resolve) => requestAnimationFrame(resolve));
  });
}

const emptyCompanyPage = {
  success: true as const,
  data: { items: [], total: 0, page: 1, page_size: 6, total_pages: 1 },
  meta: { requestId: "x", timestamp: "now" },
};

describe("AISearchBar", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    pushMock.mockClear();
  });

  it("routes a submitted query into Discovery on Enter, not the old company-name-only search", () => {
    vi.mocked(searchCompanies).mockResolvedValue(emptyCompanyPage);
    render(<AISearchBar />);

    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "Need 500 room heaters" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(pushMock).toHaveBeenCalledWith("/discover?q=Need%20500%20room%20heaters");
    expect(pushMock).not.toHaveBeenCalledWith(expect.stringContaining("/consult"));
  });

  it("routes a submitted query into Discovery when the Search button is clicked", async () => {
    vi.mocked(searchCompanies).mockResolvedValue(emptyCompanyPage);
    render(<AISearchBar />);

    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "Find a CNC manufacturer in Germany" } });
    await flushAnimationFrame();
    // The debounced live-search effect briefly swaps the Search button
    // for a loading spinner (same element the button occupies) — wait
    // for it to settle back to the real button before clicking it.
    await waitFor(() => expect(screen.getByLabelText("Search")).toBeTruthy());
    fireEvent.click(screen.getByLabelText("Search"));

    expect(pushMock).toHaveBeenCalledWith("/discover?q=Find%20a%20CNC%20manufacturer%20in%20Germany");
  });

  it("encodes query parameters correctly for spaces and special characters", () => {
    vi.mocked(searchCompanies).mockResolvedValue(emptyCompanyPage);
    render(<AISearchBar />);

    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "CNC & machining in Germany" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(pushMock).toHaveBeenCalledWith("/discover?q=CNC%20%26%20machining%20in%20Germany");
  });

  it("does not submit on Enter for a query shorter than 2 characters", () => {
    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "a" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(pushMock).not.toHaveBeenCalled();
  });

  it("does not submit on Enter for whitespace-only query", () => {
    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(pushMock).not.toHaveBeenCalled();
  });

  /**
   * ForgeX Product Audit P1 #1: the composer is now a growing textarea,
   * not a single-line input — Shift+Enter must insert a real newline for
   * a long, natural multi-line procurement requirement instead of
   * submitting early.
   */
  it("does not submit on Shift+Enter — that inserts a newline instead", () => {
    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.change(input, { target: { value: "Need 5,000 hydraulic cylinders" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(pushMock).not.toHaveBeenCalled();
  });

  it("still shows live company-name matches while typing — unaffected by the Discovery routing change", async () => {
    vi.mocked(searchCompanies).mockResolvedValue({
      success: true,
      data: {
        items: [
          {
            id: "co-1",
            slug: "aquabath",
            name: "AQUABATH",
            industry: "Bathware",
            city: "Mumbai",
            country: "India",
            verification_status: "verified",
          },
        ],
        total: 1,
        page: 1,
        page_size: 6,
        total_pages: 1,
      },
      meta: { requestId: "x", timestamp: "now" },
    });

    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "Aquabath" } });

    await waitFor(() => expect(screen.getByText("AQUABATH")).toBeTruthy());
    expect(vi.mocked(searchCompanies)).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Aquabath" })
    );
  });

  it("clicking a live company-name match still navigates to that company's profile, not Discovery", async () => {
    vi.mocked(searchCompanies).mockResolvedValue({
      success: true,
      data: {
        items: [
          {
            id: "co-1",
            slug: "aquabath",
            name: "AQUABATH",
            industry: "Bathware",
            city: "Mumbai",
            country: "India",
            verification_status: "verified",
          },
        ],
        total: 1,
        page: 1,
        page_size: 6,
        total_pages: 1,
      },
      meta: { requestId: "x", timestamp: "now" },
    });

    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "Aquabath" } });

    await waitFor(() => expect(screen.getByText("AQUABATH")).toBeTruthy());
    fireEvent.click(screen.getByText("AQUABATH"));
    expect(pushMock).toHaveBeenCalledWith("/company/aquabath");
  });

  it("every rotating placeholder is a sourcing-style query, not a company-comparison request", async () => {
    const { AISearchBar: Bar } = await import("@/components/home/AISearchBar");
    render(<Bar />);
    const input = screen.getByLabelText("Ask ForgeX AI") as HTMLInputElement;
    expect(input.placeholder.toLowerCase()).not.toContain("compare");
  });

  it("autocomplete dropdown shows company results and clicking navigates to profile", async () => {
    vi.mocked(searchCompanies).mockResolvedValue({
      success: true,
      data: {
        items: [
          { id: "co-1", slug: "aquabath", name: "AQUABATH", industry: "Bathware", city: "Mumbai", country: "India", verification_status: "verified" },
          { id: "co-2", slug: "bajaj", name: "BAJAJ ELECTRICALS", industry: "Electrical", city: "Pune", country: "India", verification_status: "unverified" },
        ],
        total: 2,
        page: 1,
        page_size: 6,
        total_pages: 1,
      },
      meta: { requestId: "x", timestamp: "now" },
    });

    render(<AISearchBar />);
    const input = screen.getByLabelText("Ask ForgeX AI");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "Aqua" } });

    await waitFor(() => expect(screen.getByText("AQUABATH")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("BAJAJ ELECTRICALS")).toBeTruthy());

    // Clicking a result navigates to company profile
    fireEvent.click(screen.getByText("AQUABATH"));
    expect(pushMock).toHaveBeenCalledWith("/company/aquabath");
  });

  });
