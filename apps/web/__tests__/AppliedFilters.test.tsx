import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AppliedFilters } from "@/components/discover/AppliedFilters";

const mockCategories = [
  { id: "cat-1", name: "Pumps" },
  { id: "cat-2", name: "Valves" },
  { id: "cat-3", name: "Motors" },
];

describe("AppliedFilters", () => {
  it("renders null when no filters are active", () => {
    const { container } = render(
      <AppliedFilters
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );
    expect(container.firstChild).toBeNull();
  });

  it("renders active filter chips with correct labels", () => {
    render(
      <AppliedFilters
        filters={{ country: "India", state: "Gujarat", city: "", category_id: "", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Filters:")).toBeTruthy();
    expect(screen.getByText("Country:")).toBeTruthy();
    expect(screen.getByText("India")).toBeTruthy();
    expect(screen.getByText("State:")).toBeTruthy();
    expect(screen.getByText("Gujarat")).toBeTruthy();
  });

  it("shows category name instead of ID for category filter", () => {
    render(
      <AppliedFilters
        filters={{ country: "", state: "", city: "", category_id: "cat-1", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Category:")).toBeTruthy();
    expect(screen.getByText("Pumps")).toBeTruthy();
    expect(screen.queryByText("cat-1")).toBeNull();
  });

  it("shows role label instead of value for role filter", () => {
    render(
      <AppliedFilters
        filters={{ country: "", state: "", city: "", category_id: "", role: "manufacturer" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Role:")).toBeTruthy();
    expect(screen.getByText("Manufacturer")).toBeTruthy();
    expect(screen.queryByText("manufacturer")).toBeNull();
  });

  it("calls onRemoveFilter when chip X button is clicked", () => {
    const onRemoveFilter = vi.fn();
    render(
      <AppliedFilters
        filters={{ country: "India", state: "", city: "", category_id: "", role: "" }}
        onRemoveFilter={onRemoveFilter}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    const removeButton = screen.getByLabelText("Remove Country filter");
    fireEvent.click(removeButton);

    expect(onRemoveFilter).toHaveBeenCalledWith("country");
  });

  it("calls onClearAll when Clear all button is clicked", () => {
    const onClearAll = vi.fn();
    render(
      <AppliedFilters
        filters={{ country: "India", state: "Gujarat", city: "", category_id: "", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={onClearAll}
        categories={mockCategories}
      />
    );

    const clearAllButton = screen.getByText("Clear all");
    fireEvent.click(clearAllButton);

    expect(onClearAll).toHaveBeenCalledTimes(1);
  });

  it("renders multiple filter chips correctly", () => {
    render(
      <AppliedFilters
        filters={{ country: "India", state: "Gujarat", city: "Ahmedabad", category_id: "cat-1", role: "manufacturer" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Country:")).toBeTruthy();
    expect(screen.getByText("India")).toBeTruthy();
    expect(screen.getByText("State:")).toBeTruthy();
    expect(screen.getByText("Gujarat")).toBeTruthy();
    expect(screen.getByText("City:")).toBeTruthy();
    expect(screen.getByText("Ahmedabad")).toBeTruthy();
    expect(screen.getByText("Category:")).toBeTruthy();
    expect(screen.getByText("Pumps")).toBeTruthy();
    expect(screen.getByText("Role:")).toBeTruthy();
    expect(screen.getByText("Manufacturer")).toBeTruthy();
  });

  it("falls back to value when category not found", () => {
    render(
      <AppliedFilters
        filters={{ country: "", state: "", city: "", category_id: "unknown-cat", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Category:")).toBeTruthy();
    expect(screen.getByText("unknown-cat")).toBeTruthy();
  });

  it("falls back to value when role not found", () => {
    render(
      <AppliedFilters
        filters={{ country: "", state: "", city: "", category_id: "", role: "unknown_role" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    expect(screen.getByText("Role:")).toBeTruthy();
    expect(screen.getByText("unknown_role")).toBeTruthy();
  });

  it("has correct ARIA attributes", () => {
    render(
      <AppliedFilters
        filters={{ country: "India", state: "", city: "", category_id: "", role: "" }}
        onRemoveFilter={vi.fn()}
        onClearAll={vi.fn()}
        categories={mockCategories}
      />
    );

    const list = screen.getByRole("list", { name: "Applied filters" });
    expect(list).toBeTruthy();
    
    const listItem = screen.getByRole("listitem");
    expect(listItem).toBeTruthy();
  });
});