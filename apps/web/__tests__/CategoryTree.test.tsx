import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CategoryTree } from "@/components/discover/CategoryTree";

const mockCategories = [
  {
    id: "cat-1",
    name: "Pumps",
    slug: "pumps",
    parent_id: null,
    path: "Pumps",
    children: [
      {
        id: "cat-1-1",
        name: "Centrifugal Pumps",
        slug: "centrifugal-pumps",
        parent_id: "cat-1",
        path: "Pumps > Centrifugal Pumps",
        children: [
          {
            id: "cat-1-1-1",
            name: "Single Stage",
            slug: "single-stage",
            parent_id: "cat-1-1",
            path: "Pumps > Centrifugal Pumps > Single Stage",
            children: [],
          },
          {
            id: "cat-1-1-2",
            name: "Multi Stage",
            slug: "multi-stage",
            parent_id: "cat-1-1",
            path: "Pumps > Centrifugal Pumps > Multi Stage",
            children: [],
          },
        ],
      },
      {
        id: "cat-1-2",
        name: "Positive Displacement",
        slug: "positive-displacement",
        parent_id: "cat-1",
        path: "Pumps > Positive Displacement",
        children: [],
      },
    ],
  },
  {
    id: "cat-2",
    name: "Valves",
    slug: "valves",
    parent_id: null,
    path: "Valves",
    children: [
      {
        id: "cat-2-1",
        name: "Ball Valves",
        slug: "ball-valves",
        parent_id: "cat-2",
        path: "Valves > Ball Valves",
        children: [],
      },
      {
        id: "cat-2-2",
        name: "Gate Valves",
        slug: "gate-valves",
        parent_id: "cat-2",
        path: "Valves > Gate Valves",
        children: [],
      },
    ],
  },
  {
    id: "cat-3",
    name: "Motors",
    slug: "motors",
    parent_id: null,
    path: "Motors",
    children: [],
  },
];

describe("CategoryTree", () => {
  it("renders top-level categories", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    expect(screen.getByText("Pumps")).toBeTruthy();
    expect(screen.getByText("Valves")).toBeTruthy();
    expect(screen.getByText("Motors")).toBeTruthy();
  });

  it("renders nested children when parent is expanded", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    expect(screen.queryByText("Centrifugal Pumps")).toBeNull();

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    expect(screen.getByText("Centrifugal Pumps")).toBeTruthy();
    expect(screen.getByText("Positive Displacement")).toBeTruthy();
  });

  it("collapses when expand button clicked again", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    expect(screen.getByText("Centrifugal Pumps")).toBeTruthy();

    const collapseButton = pumpsNode?.querySelector("button[aria-label^='Collapse']");
    fireEvent.click(collapseButton!);

    expect(screen.queryByText("Centrifugal Pumps")).toBeNull();
  });

  it("calls onSelect when category is clicked (single select mode)", () => {
    const onSelect = vi.fn();
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={onSelect}
      />
    );

    fireEvent.click(screen.getByText("Pumps"));

    expect(onSelect).toHaveBeenCalledWith("cat-1");

    // Second click sends same ID (parent controls selection state via selectedCategoryId prop)
    fireEvent.click(screen.getByText("Pumps"));

    expect(onSelect).toHaveBeenCalledWith("cat-1");
    expect(onSelect).toHaveBeenCalledTimes(2);
  });

  it("calls onSelect with child category id", () => {
    const onSelect = vi.fn();
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={onSelect}
      />
    );

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    fireEvent.click(screen.getByText("Centrifugal Pumps"));

    expect(onSelect).toHaveBeenCalledWith("cat-1-1");
  });

  it("shows path when showPath is true", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
        showPath={true}
      />
    );

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    expect(screen.getByText("Pumps > Centrifugal Pumps")).toBeTruthy();
  });

  it("supports multi-select mode", () => {
    const onMultiSelect = vi.fn();
    render(
      <CategoryTree
        categories={mockCategories}
        multiSelect={true}
        selectedCategoryIds={["cat-1"]}
        onMultiSelect={onMultiSelect}
      />
    );

    const checkbox = screen.getByRole("checkbox", { name: "Pumps" });
    expect(checkbox).toHaveProperty("checked", true);

    fireEvent.click(checkbox);

    expect(onMultiSelect).toHaveBeenCalledWith([]);
  });

  it("supports multi-select with multiple selected", () => {
    const onMultiSelect = vi.fn();
    render(
      <CategoryTree
        categories={mockCategories}
        multiSelect={true}
        selectedCategoryIds={["cat-1", "cat-2"]}
        onMultiSelect={onMultiSelect}
      />
    );

    expect(screen.getByRole("checkbox", { name: "Pumps" })).toHaveProperty("checked", true);
    expect(screen.getByRole("checkbox", { name: "Valves" })).toHaveProperty("checked", true);
    expect(screen.getByRole("checkbox", { name: "Motors" })).toHaveProperty("checked", false);
  });

  it("renders empty tree when no categories", () => {
    render(
      <CategoryTree
        categories={[]}
        onSelect={vi.fn()}
      />
    );

    expect(screen.queryByText("Pumps")).toBeNull();
  });

  it("has correct ARIA role", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    expect(screen.getByRole("tree", { name: "Category tree" })).toBeTruthy();
  });

  it("deeply nested children render correctly", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    const centrifugalNode = screen.getByText("Centrifugal Pumps").closest("div");
    const centrifugalExpand = centrifugalNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(centrifugalExpand!);

    expect(screen.getByText("Single Stage")).toBeTruthy();
    expect(screen.getByText("Multi Stage")).toBeTruthy();
  });

  it("indent increases with depth", () => {
    render(
      <CategoryTree
        categories={mockCategories}
        onSelect={vi.fn()}
      />
    );

    const pumpsNode = screen.getByText("Pumps").closest("div");
    const expandButton = pumpsNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(expandButton!);

    const centrifugalNode = screen.getByText("Centrifugal Pumps").closest("div");
    const centrifugalExpand = centrifugalNode?.querySelector("button[aria-label^='Expand']");
    fireEvent.click(centrifugalExpand!);

    const singleStageNode = screen.getByText("Single Stage").closest("div") as HTMLElement;
    expect(singleStageNode.style.paddingLeft).toBe("44px");
  });
});