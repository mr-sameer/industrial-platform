"use client";

import { X } from "lucide-react";

import { cn } from "@/lib/cn";
import { Button } from "@/components/ui/Button";
import type { ProductCategory, Capability } from "@platform/shared-types";

interface AppliedFiltersProps {
  filters: {
    country: string;
    state: string;
    city: string;
    category_id: string;
    role: string;
    roles?: string[];
    capability_ids: string[];
  };
  onRemoveFilter: (name: string) => void;
  onClearAll: () => void;
  categories?: ProductCategory[];
  capabilities?: Capability[];
}

const FILTER_LABELS: Record<string, string> = {
  country: "Country",
  state: "State",
  city: "City",
  category_id: "Category",
  role: "Role",
  capability_ids: "Capability",
};

const ROLE_LABELS: Record<string, string> = {
  manufacturer: "Manufacturer",
  supplier: "Supplier",
  distributor: "Distributor",
  exporter: "Exporter",
  service_provider: "Service Provider",
};

export function AppliedFilters({
  filters,
  onRemoveFilter,
  onClearAll,
  categories = [],
  capabilities = [],
}: AppliedFiltersProps) {
  const activeFilters = Object.entries(filters)
    .filter(([, value]) => value && (Array.isArray(value) ? value.length > 0 : true))
    .map(([key, value]) => {
      let label = value;
      if (key === "category_id") {
        const cat = categories.find((c) => c.id === value);
        label = cat?.path || cat?.name || value;
      } else if (key === "roles") {
        const roles = value as string[];
        label = roles.map((r) => ROLE_LABELS[r] || r).join(", ");
      } else if (key === "role") {
        label = ROLE_LABELS[value as string] || value;
      } else if (key === "capability_ids") {
        const ids = value as string[];
        if (ids.length === 1) {
          const cap = capabilities.find((c) => c.id === ids[0]);
          label = cap?.name ?? ids[0] ?? "Unknown capability";
        } else {
          label = `${ids.length} capabilities`;
        }
      }
      return { key, value, label };
    });

  if (activeFilters.length === 0) return null;

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2" role="list" aria-label="Applied filters">
      <span className="text-xs font-medium text-ink-muted">Filters:</span>
      {activeFilters.map(({ key, value, label }) => (
        <span
          key={key}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full bg-accent-subtle px-2.5 py-0.5 text-xs font-medium text-accent",
            "transition-colors"
          )}
          role="listitem"
        >
          <span className="font-medium">{FILTER_LABELS[key]}:</span>
          <span>{label}</span>
          <button
            type="button"
            onClick={() => onRemoveFilter(key)}
            className="flex h-4 w-4 items-center justify-center rounded-full hover:bg-accent/20 text-accent"
            aria-label={`Remove ${FILTER_LABELS[key]} filter`}
          >
            <X size={10} />
          </button>
        </span>
      ))}
      <Button
        type="button"
        onClick={onClearAll}
        variant="ghost"
        size="sm"
        className="text-xs"
      >
        Clear all
      </Button>
    </div>
  );
}