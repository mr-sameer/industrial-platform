import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SpecTable, type SpecTableRow } from "@/components/public/SpecTable";
import {
  AuthGateCard,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  PartialResultBanner,
} from "@/components/public/StateBlock";

describe("StateBlock primitives", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders accessible LoadingSkeleton variants", () => {
    const { rerender } = render(<LoadingSkeleton variant="cards" count={3} label="Loading suppliers" />);
    expect(screen.getByRole("status").textContent).toContain("Loading suppliers");

    rerender(<LoadingSkeleton variant="table" count={2} label="Loading specifications" />);
    expect(screen.getByRole("status").textContent).toContain("Loading specifications");

    rerender(<LoadingSkeleton variant="list" count={2} label="Loading list" />);
    expect(screen.getByRole("status").textContent).toContain("Loading list");
  });

  it("renders EmptyState title, description, and action", () => {
    render(
      <EmptyState
        title="No matching suppliers"
        description="Broaden your filters to explore more categories."
        action={<button type="button">Reset filters</button>}
      />
    );
    expect(screen.getByText("No matching suppliers")).toBeTruthy();
    expect(screen.getByText("Broaden your filters to explore more categories.")).toBeTruthy();
    expect(screen.getByText("Reset filters")).toBeTruthy();
  });

  it("renders ErrorState alert and invokes retry handler", () => {
    const onRetry = vi.fn();
    render(
      <ErrorState
        title="Discovery unavailable"
        message="Upstream search timed out."
        onRetry={onRetry}
      />
    );

    expect(screen.getByRole("alert").textContent).toContain("Upstream search timed out.");
    fireEvent.click(screen.getByText("Try again"));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders PartialResultBanner with status role", () => {
    render(
      <PartialResultBanner
        tone="info"
        title="Showing partial internal coverage"
        description="External leads were skipped because internal matches met threshold."
      />
    );
    expect(screen.getByRole("status").textContent).toContain("Showing partial internal coverage");
  });

  it("renders AuthGateCard with safe relative nextPath and rejects protocol-relative paths", () => {
    const { rerender } = render(
      <AuthGateCard
        title="Sign in to save searches"
        description="Saved searches sync across sessions."
        nextPath="/discover?q=valves"
      />
    );

    expect(screen.getByText("Sign in").closest("a")?.getAttribute("href")).toBe(
      "/login?next=%2Fdiscover%3Fq%3Dvalves"
    );
    expect(screen.getByText("Create account").closest("a")?.getAttribute("href")).toBe(
      "/register?next=%2Fdiscover%3Fq%3Dvalves"
    );

    rerender(
      <AuthGateCard
        title="Sign in to continue"
        description="Account required."
        nextPath="//evil.example/phish"
      />
    );
    expect(screen.getByText("Sign in").closest("a")?.getAttribute("href")).toBe("/login");
    expect(screen.getByText("Create account").closest("a")?.getAttribute("href")).toBe("/register");
  });
});

describe("SpecTable", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders specifications with units, honest Unknown values, provenance, and citations", () => {
    const rows: SpecTableRow[] = [
      {
        id: "spec-1",
        name: "Max Pressure",
        value: "250",
        unit: "bar",
        provenanceStatus: "observed",
        sourceUrl: "https://example.com/datasheet.pdf",
      },
      {
        id: "spec-2",
        name: "Wall Thickness",
        value: null,
        unit: "mm",
        provenanceStatus: "extracted",
      },
    ];

    render(<SpecTable rows={rows} caption="Valve specifications" />);

    expect(screen.getByText("Max Pressure")).toBeTruthy();
    expect(screen.getByText("250")).toBeTruthy();
    expect(screen.getByText("bar")).toBeTruthy();
    expect(screen.getByText("Observed")).toBeTruthy();
    expect(screen.getByText("example.com").closest("a")?.getAttribute("href")).toBe(
      "https://example.com/datasheet.pdf"
    );

    expect(screen.getByText("Wall Thickness")).toBeTruthy();
    expect(screen.getByText("Unknown")).toBeTruthy();
    expect(screen.getByText("Extracted")).toBeTruthy();
  });

  it("renders EmptyState when rows array is empty", () => {
    render(<SpecTable rows={[]} emptyTitle="No recorded specs" />);
    expect(screen.getByText("No recorded specs")).toBeTruthy();
  });
});
