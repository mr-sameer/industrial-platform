"use client";

import { X, ChevronDown, ChevronUp, Filter } from "lucide-react";
import { useState, useEffect, type ChangeEvent } from "react";

import { cn } from "@/lib/cn";
import { getCategoryTree } from "@/lib/products";
import type { ProductCategory } from "@platform/shared-types";
import { Button } from "@/components/ui/Button";
import { CategoryTree } from "@/components/discover/CategoryTree";
import { CapabilitySelector } from "@/components/discover/CapabilitySelector";

interface FilterDrawerProps {
  isOpen: boolean;
  onClose: () => void;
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
}

const FILTER_KEYS = ["country", "state", "city", "category_id", "role", "capability_ids"] as const;

const ROLES = [
  { value: "manufacturer", label: "Manufacturer" },
  { value: "supplier", label: "Supplier" },
  { value: "distributor", label: "Distributor" },
  { value: "exporter", label: "Exporter" },
  { value: "service_provider", label: "Service Provider" },
];

export function FilterDrawer({
  isOpen,
  onClose,
  filters,
  onFilterChange,
  onClearAll,
  hasActiveFilters,
  loading,
}: FilterDrawerProps) {
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    location: true,
    category: true,
    role: true,
    capability: true,
  });

  useEffect(() => {
    if (isOpen) {
      getCategoryTree().then((result) => {
        if (result.success && result.data) {
          setCategories(result.data);
        }
        setCategoriesLoading(false);
      });
    }
  }, [isOpen]);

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

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-labelledby="filter-drawer-title">
      <div
        className="fixed inset-0 bg-black/50"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="fixed inset-y-0 right-0 w-full max-w-sm bg-canvas shadow-xl flex flex-col animate-slide-in-right">
        <div className="flex items-center justify-between border-b border-border p-4">
          <h2 id="filter-drawer-title" className="text-lg font-medium text-ink">
            Filters
          </h2>
          <div className="flex items-center gap-3">
            {hasActiveFilters && (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={onClearAll}
                  disabled={loading}
                  className="text-xs"
                >
                  Clear all
                </Button>
                <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-[10px] font-medium text-white" aria-label={`${FILTER_KEYS.filter((k) => filters[k] && (Array.isArray(filters[k]) ? filters[k].length > 0 : filters[k])).length} active filters`}>
                  {FILTER_KEYS.filter((k) => filters[k] && (Array.isArray(filters[k]) ? filters[k].length > 0 : filters[k])).length}
                </span>
              </>
            )}
            <button
              type="button"
              onClick={onClose}
              className="flex h-8 w-8 items-center justify-center rounded-full text-ink-faint hover:text-ink hover:bg-surface transition-colors"
              aria-label="Close filters"
            >
              <X size={20} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-6">
          <section className="space-y-4">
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
              <div className="space-y-4 pl-2 border-l border-border pt-2">
                <div>
                  <label
                    htmlFor="filter-country-mobile"
                    className="block text-xs font-medium text-ink-muted mb-1"
                  >
                    Country
                  </label>
                  <select
                    id="filter-country-mobile"
                    name="country"
                    value={filters.country}
                    onChange={handleChange}
                    disabled={loading}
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
                    htmlFor="filter-state-mobile"
                    className="block text-xs font-medium text-ink-muted mb-1"
                  >
                    State
                  </label>
                  <input
                    id="filter-state-mobile"
                    name="state"
                    type="text"
                    value={filters.state}
                    onChange={handleChange}
                    disabled={loading}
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
                    htmlFor="filter-city-mobile"
                    className="block text-xs font-medium text-ink-muted mb-1"
                  >
                    City
                  </label>
                  <input
                    id="filter-city-mobile"
                    name="city"
                    type="text"
                    value={filters.city}
                    onChange={handleChange}
                    disabled={loading}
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

          <section className="space-y-4">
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
              <div className="space-y-4 pl-2 border-l border-border pt-2">
                <div>
                  <label
                    htmlFor="filter-category-mobile"
                    className="block text-xs font-medium text-ink-muted mb-1"
                  >
                    Product Category
                  </label>
                  {categoriesLoading ? (
                    <div className="w-full rounded-md border border-border-strong bg-surface px-3 py-1.5 text-sm text-ink-muted animate-pulse">
                      Loading categories…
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

          <section className="space-y-4">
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
              <div className="space-y-4 pl-2 border-l border-border pt-2">
                <div>
                  <label
                    htmlFor="filter-capability-mobile"
                    className="block text-xs font-medium text-ink-muted mb-1"
                  >
                    Company Capability
                  </label>
                  <CapabilitySelector
                    selectedIds={filters.capability_ids}
                    onChange={handleCapabilityChange}
                    loading={loading}
                    disabled={loading}
                    placeholder="Search capabilities…"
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

          <section className="space-y-4">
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
              <div className="space-y-4 pl-2 border-l border-border pt-2">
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
                          disabled={loading}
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

        <div className="border-t border-border p-4">
          <button
            type="button"
            onClick={onClose}
            className="w-full rounded-md bg-accent px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
          >
            {hasActiveFilters ? "Apply Filters" : "Close Filters"}
          </button>
        </div>
      </div>
    </div>
  );
}