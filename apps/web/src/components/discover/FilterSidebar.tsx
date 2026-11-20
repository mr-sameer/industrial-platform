"use client";

import { X, ChevronDown, ChevronUp } from "lucide-react";
import { useState, useEffect, type ChangeEvent } from "react";

import { cn } from "@/lib/cn";
import { getCategoryTree } from "@/lib/products";
import type { ProductCategory } from "@platform/shared-types";
import { Button } from "@/components/ui/Button";
import { CategoryTree } from "@/components/discover/CategoryTree";
import { CapabilitySelector } from "@/components/discover/CapabilitySelector";

const ROLES = [
  { value: "manufacturer", label: "Manufacturer" },
  { value: "supplier", label: "Supplier" },
  { value: "distributor", label: "Distributor" },
  { value: "exporter", label: "Exporter" },
  { value: "service_provider", label: "Service Provider" },
];

interface FilterSidebarProps {
  filters: {
    country: string;
    state: string;
    city: string;
    category_id: string;
    role: string;
    roles?: string[];
    capability_ids: string[];
  };
  onFilterChange: (filters: {
    country: string;
    state: string;
    city: string;
    category_id: string;
    role: string;
    roles?: string[];
    capability_ids: string[];
  }) => void;
  onClearAll: () => void;
  hasActiveFilters: boolean;
  loading?: boolean;
  parentCategoriesLoading?: boolean;
  parentCapabilitiesLoading?: boolean;
}

export function FilterSidebar({
  filters,
  onFilterChange,
  onClearAll,
  hasActiveFilters,
  loading,
  parentCategoriesLoading,
  parentCapabilitiesLoading,
}: FilterSidebarProps) {
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [categoriesError, setCategoriesError] = useState<string | null>(null);
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    location: true,
    category: true,
    role: true,
    capability: true,
  });

  useEffect(() => {
    let cancelled = false;
    getCategoryTree()
      .then((result) => {
        if (cancelled) return;
        if (result.success && result.data) {
          setCategories(result.data);
          setCategoriesError(null);
        } else {
          setCategoriesError("Failed to load categories");
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setCategoriesError("Failed to load categories");
      })
      .finally(() => {
        if (!cancelled) {
          setCategoriesLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const toggleSection = (section: string) => {
    setExpandedSections((prev) => ({ ...prev, [section]: !prev[section] }));
  };

  const handleChange = (
    e: ChangeEvent<HTMLSelectElement | HTMLInputElement>
  ) => {
    const { name, value } = e.target;
    onFilterChange({ ...filters, [name]: value });
  };

  const handleClear = (name: string) => {
    onFilterChange({ ...filters, [name]: "" });
  };

  const handleCategorySelect = (categoryId: string | null) => {
    onFilterChange({ ...filters, category_id: categoryId ?? "" });
  };

  const handleCapabilityChange = (capabilityIds: string[]) => {
    onFilterChange({ ...filters, capability_ids: capabilityIds });
  };

  const handleClearCapabilities = () => {
    onFilterChange({ ...filters, capability_ids: [] });
  };

  const hasLocationFilters =
    filters.country || filters.state || filters.city;

  return (
    <aside
      className={cn(
        "w-64 flex-shrink-0",
        "border-r border-border bg-canvas p-4",
        "hidden lg:block"
      )}
      aria-label="Search filters"
    >
      <div className="flex flex-col gap-4 max-h-[calc(100vh-200px)] overflow-y-auto">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-medium text-ink">Filters</h2>
          {hasActiveFilters && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onClearAll}
              className="text-xs"
            >
              Clear all
            </Button>
          )}
        </div>

        <section className="space-y-3">
          <button
            type="button"
            onClick={() => toggleSection("location")}
            className="flex w-full items-center justify-between text-sm font-medium text-ink hover:text-accent"
            aria-expanded={expandedSections.location}
          >
            <span>Location</span>
            {expandedSections.location ? (
              <ChevronUp size={14} className="text-ink-muted" />
            ) : (
              <ChevronDown size={14} className="text-ink-muted" />
            )}
          </button>

          {expandedSections.location && (
            <div className="space-y-3 pl-2 border-l border-border">
              <div>
                <label
                  htmlFor="filter-country"
                  className="block text-xs font-medium text-ink-muted mb-1"
                >
                  Country
                </label>
                <select
                  id="filter-country"
                  name="country"
                  value={filters.country}
                  onChange={handleChange}
                  disabled={loading || parentCategoriesLoading}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
                >
                  <option value="">All countries</option>
                  <option value="India">India</option>
                  <option value="China">China</option>
                  <option value="Germany">Germany</option>
                  <option value="USA">USA</option>
                  <option value="Japan">Japan</option>
                  <option value="South Korea">South Korea</option>
                  <option value="Italy">Italy</option>
                  <option value="France">France</option>
                  <option value="United Kingdom">United Kingdom</option>
                </select>
                {filters.country && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={() => handleClear("country")}
                    className="mt-1 text-xs"
                  >
                    Clear
                  </Button>
                )}
              </div>

              <div>
                <label
                  htmlFor="filter-state"
                  className="block text-xs font-medium text-ink-muted mb-1"
                >
                  State
                </label>
                <input
                  id="filter-state"
                  name="state"
                  type="text"
                  value={filters.state}
                  onChange={handleChange}
                  disabled={loading || parentCategoriesLoading}
                  placeholder="e.g., Gujarat, Maharashtra"
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
                />
                {filters.state && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={() => handleClear("state")}
                    className="mt-1 text-xs"
                  >
                    Clear
                  </Button>
                )}
              </div>

              <div>
                <label
                  htmlFor="filter-city"
                  className="block text-xs font-medium text-ink-muted mb-1"
                >
                  City
                </label>
                <input
                  id="filter-city"
                  name="city"
                  type="text"
                  value={filters.city}
                  onChange={handleChange}
                  disabled={loading || parentCategoriesLoading}
                  placeholder="e.g., Mumbai, Pune"
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
                />
                {filters.city && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={() => handleClear("city")}
                    className="mt-1 text-xs"
                  >
                    Clear
                  </Button>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="space-y-3">
          <button
            type="button"
            onClick={() => toggleSection("category")}
            className="flex w-full items-center justify-between text-sm font-medium text-ink hover:text-accent"
            aria-expanded={expandedSections.category}
          >
            <span>Category</span>
            {expandedSections.category ? (
              <ChevronUp size={14} className="text-ink-muted" />
            ) : (
              <ChevronDown size={14} className="text-ink-muted" />
            )}
          </button>

          {expandedSections.category && (
            <div className="space-y-3 pl-2 border-l border-border">
              <div>
                <label
                  htmlFor="filter-category"
                  className="block text-xs font-medium text-ink-muted mb-1"
                >
                  Product Category
                </label>
                {categoriesLoading ? (
                  <div className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink-muted animate-pulse">
                    Loading categories…
                  </div>
                ) : categoriesError ? (
                  <div className="w-full rounded-md border border-destructive bg-destructive-subtle px-3 py-1.5 text-sm text-destructive">
                    {categoriesError}
                  </div>
                ) : categories.length === 0 ? (
                  <div className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink-muted">
                    No categories available
                  </div>
                ) : (
                  <CategoryTree
                    categories={categories}
                    selectedCategoryId={filters.category_id || null}
                    onSelect={handleCategorySelect}
                    showPath
                  />
                )}
                {filters.category_id && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={() => handleClear("category_id")}
                    className="mt-1 text-xs"
                  >
                    Clear
                  </Button>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="space-y-3">
          <button
            type="button"
            onClick={() => toggleSection("capability")}
            className="flex w-full items-center justify-between text-sm font-medium text-ink hover:text-accent"
            aria-expanded={expandedSections.capability}
          >
            <span>Capability</span>
            {expandedSections.capability ? (
              <ChevronUp size={14} className="text-ink-muted" />
            ) : (
              <ChevronDown size={14} className="text-ink-muted" />
            )}
          </button>

          {expandedSections.capability && (
            <div className="space-y-3 pl-2 border-l border-border">
              <div>
                <label
                  htmlFor="filter-capability"
                  className="block text-xs font-medium text-ink-muted mb-1"
                >
                  Company Capability
                </label>
                <CapabilitySelector
                  selectedIds={filters.capability_ids}
                  onChange={handleCapabilityChange}
                  placeholder="Search capabilities…"
                  loading={loading || parentCapabilitiesLoading}
                />
                {(filters.capability_ids?.length ?? 0) > 0 && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={handleClearCapabilities}
                    className="mt-1 text-xs"
                  >
                    Clear
                  </Button>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="space-y-3">
          <button
            type="button"
            onClick={() => toggleSection("role")}
            className="flex w-full items-center justify-between text-sm font-medium text-ink hover:text-accent"
            aria-expanded={expandedSections.role}
          >
            <span>Role</span>
            {expandedSections.role ? (
              <ChevronUp size={14} className="text-ink-muted" />
            ) : (
              <ChevronDown size={14} className="text-ink-muted" />
            )}
          </button>

          {expandedSections.role && (
            <div className="space-y-3 pl-2 border-l border-border">
              <fieldset>
                <legend className="block text-xs font-medium text-ink-muted mb-2">
                  Company Role
                </legend>
                <div className="space-y-2">
                  {ROLES.map((r) => (
                    <label key={r.value} className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        name="roles"
                        value={r.value}
                        checked={(filters.roles || []).includes(r.value)}
                        onChange={(e) => {
                          const currentRoles = filters.roles || [];
                          if (e.target.checked) {
                            onFilterChange({ ...filters, roles: [...currentRoles, r.value], role: "" });
                          } else {
                            onFilterChange({ ...filters, roles: currentRoles.filter((role) => role !== r.value), role: "" });
                          }
                        }}
                        disabled={loading || parentCapabilitiesLoading}
                        className="rounded border-border-strong text-accent focus:ring-accent focus:ring-2"
                      />
                      <span className="text-sm text-ink">{r.label}</span>
                    </label>
                  ))}
                </div>
                {(filters.roles?.length ?? 0) > 0 && (
                  <Button
                    variant="ghost"
                    size="sm"
                    type="button"
                    onClick={() => onFilterChange({ ...filters, roles: [], role: "" })}
                    className="mt-1 text-xs"
                  >
                    Clear all roles
                  </Button>
                )}
              </fieldset>
            </div>
          )}
        </section>
      </div>
    </aside>
  );
}