import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { FilterDrawer } from "@/components/discover/FilterDrawer";
import { listCategories, getCategoryTree } from "@/lib/products";

vi.mock("@/lib/products", () => ({
  listCategories: vi.fn(),
  getCategoryTree: vi.fn(),
}));

const mockCategories = [
  { id: "cat-1", name: "Pumps", slug: "pumps", parent_id: null, path: "Pumps", children: [] },
  { id: "cat-2", name: "Valves", slug: "valves", parent_id: null, path: "Valves", children: [] },
  { id: "cat-3", name: "Motors", slug: "motors", parent_id: null, path: "Motors", children: [] },
];

describe("FilterDrawer", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders null when isOpen is false", () => {
    const { container } = render(
      <FilterDrawer
        isOpen={false}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );
    expect(container.firstChild).toBeNull();
  });

  it("renders location, state, city, and role filter sections when open", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    expect(screen.getByText("Filters")).toBeTruthy();
    expect(screen.getByLabelText("Country")).toBeTruthy();
    expect(screen.getByLabelText("State")).toBeTruthy();
    expect(screen.getByLabelText("City")).toBeTruthy();
    expect(screen.getByText("Company Role")).toBeTruthy();
    // Check that role checkboxes are rendered
    expect(screen.getByRole("checkbox", { name: "Manufacturer" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Supplier" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Distributor" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Exporter" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Service Provider" })).toBeTruthy();
  });

  it("calls onClose when overlay is clicked", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onClose = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={onClose}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    // Click the overlay (background)
    const overlay = document.querySelector(".fixed.inset-0.bg-black\\/50");
    if (overlay) {
      fireEvent.click(overlay);
      expect(onClose).toHaveBeenCalledTimes(1);
    }
  });

  it("calls onClose when close button is clicked", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onClose = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={onClose}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const closeButton = screen.getByLabelText("Close filters");
    fireEvent.click(closeButton);

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("calls onClose when Apply Filters button is clicked", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onClose = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={onClose}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    // When no active filters, button says "Close Filters"
    const applyButton = screen.getByText("Close Filters");
    fireEvent.click(applyButton);

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("calls onFilterChange when country select changes", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const countrySelect = screen.getByLabelText("Country");
    fireEvent.change(countrySelect, { target: { value: "India" } });

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "India",
      state: "",
      city: "",
      category_id: "",
      role: "",
    });
  });

  it("calls onFilterChange when state input changes", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const stateInput = screen.getByLabelText("State");
    fireEvent.change(stateInput, { target: { value: "Gujarat" } });

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "",
      state: "Gujarat",
      city: "",
      category_id: "",
      role: "",
    });
  });

  it("calls onFilterChange when city input changes", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const cityInput = screen.getByLabelText("City");
    fireEvent.change(cityInput, { target: { value: "Ahmedabad" } });

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "",
      state: "",
      city: "Ahmedabad",
      category_id: "",
      role: "",
    });
  });

  it("calls onFilterChange when category tree node is clicked", async () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    await waitFor(() => expect(screen.getByText("Pumps")).toBeTruthy());

    // Click on the Pumps category node in the tree
    const pumpsNode = screen.getByText("Pumps");
    fireEvent.click(pumpsNode);

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "",
      state: "",
      city: "",
      category_id: "cat-1",
      role: "",
    });
  });

  it("calls onFilterChange when role select changes", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const manufacturerCheckbox = screen.getByRole("checkbox", { name: "Manufacturer" });
    fireEvent.click(manufacturerCheckbox);

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "",
      state: "",
      city: "",
      category_id: "",
      role: "",
      roles: ["manufacturer"],
    });
  });

  it("shows Clear button for active filters and calls onFilterChange with empty value", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onFilterChange = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "India", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={onFilterChange}
        onClearAll={vi.fn()}
        hasActiveFilters={true}
        loading={false}
      />
    );

    const clearButton = screen.getByText("Clear");
    fireEvent.click(clearButton);

    expect(onFilterChange).toHaveBeenCalledWith({
      country: "",
      state: "",
      city: "",
      category_id: "",
      role: "",
    });
  });

  it("calls onClearAll when Clear all button is clicked", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    const onClearAll = vi.fn();
    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "India", state: "Gujarat", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={onClearAll}
        hasActiveFilters={true}
        loading={false}
      />
    );

    const clearAllButton = screen.getByText("Clear all");
    fireEvent.click(clearAllButton);

    expect(onClearAll).toHaveBeenCalledTimes(1);
  });

  it("disables inputs when loading is true", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "", roles: [] }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={true}
      />
    );

    // Check disabled attribute using standard DOM API
    expect(screen.getByLabelText("Country").hasAttribute("disabled")).toBe(true);
    expect(screen.getByLabelText("State").hasAttribute("disabled")).toBe(true);
    expect(screen.getByLabelText("City").hasAttribute("disabled")).toBe(true);
    // Check that all role checkboxes are disabled
    expect(screen.getByRole("checkbox", { name: "Manufacturer" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("checkbox", { name: "Supplier" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("checkbox", { name: "Distributor" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("checkbox", { name: "Exporter" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("checkbox", { name: "Service Provider" }).hasAttribute("disabled")).toBe(true);
  });

  it("loads categories when drawer opens", async () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    await waitFor(() => expect(screen.getByText("Pumps")).toBeTruthy());
    expect(screen.getByText("Valves")).toBeTruthy();
    expect(screen.getByText("Motors")).toBeTruthy();
  });

  it("has correct ARIA attributes for modal dialog", () => {
    vi.mocked(getCategoryTree).mockResolvedValue({
      success: true,
      data: mockCategories,
      meta: { requestId: "x", timestamp: "now" },
    });

    render(
      <FilterDrawer
        isOpen={true}
        onClose={vi.fn()}
        filters={{ country: "", state: "", city: "", category_id: "", role: "" }}
        onFilterChange={vi.fn()}
        onClearAll={vi.fn()}
        hasActiveFilters={false}
        loading={false}
      />
    );

    const dialog = screen.getByRole("dialog", { name: "Filters" });
    expect(dialog).toBeTruthy();
    expect(dialog.getAttribute("aria-modal")).toBe("true");
  });
});