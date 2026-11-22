"use client";

import type { ProductCategory } from "@platform/shared-types";
import { BookmarkCheck, Filter, Search as SearchIcon, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { AppliedFilters } from "@/components/discover/AppliedFilters";
import { DiscoverySearchBar } from "@/components/discover/DiscoverySearchBar";
import { FilterDrawer } from "@/components/discover/FilterDrawer";
import { FilterSidebar } from "@/components/discover/FilterSidebar";
import { ResultCard } from "@/components/discover/ResultCard";
import {
  discover,
  discoverFromRequirementMatchPreview,
  enrichWithVerification,
  FIELD_LABELS,
  getCapabilities,
  type Capability,
  type DiscoveryExternalLead,
  type DiscoveryMatch,
} from "@/lib/discover";
import { getCategoryTree } from "@/lib/products";

const PAGE_SIZE = 10;

const FILTER_KEYS = ["country", "state", "city", "category_id", "role", "roles", "capability_ids"] as const;

interface DiscoverFilters {
  country: string;
  state: string;
  city: string;
  category_id: string;
  role: string;
  roles: string[];
  capability_ids: string[];
}

interface DiscoverFilterInput {
  country: string;
  state: string;
  city: string;
  category_id: string;
  role: string;
  roles?: string[];
  capability_ids: string[];
}

interface DiscoverApiFilters {
  country?: string;
  state?: string;
  city?: string;
  category_id?: string;
  role?: string;
  roles?: string[];
  capability_ids?: string[];
}

type DiscoverFilterKey = keyof DiscoverFilters;

function isDiscoverFilterKey(key: string): key is DiscoverFilterKey {
  return (FILTER_KEYS as readonly string[]).includes(key);
}

const EMPTY_FILTERS: DiscoverFilters = {
  country: "",
  state: "",
  city: "",
  category_id: "",
  role: "",
  roles: [],
  capability_ids: [],
};

function appendFiltersToSearchParams(params: URLSearchParams, input: DiscoverFilterInput): void {
  if (input.country) params.set("country", input.country);
  if (input.state) params.set("state", input.state);
  if (input.city) params.set("city", input.city);
  if (input.category_id) params.set("category_id", input.category_id);
  if (input.role) params.set("role", input.role);
  input.roles?.forEach((r) => params.append("roles", r));
  input.capability_ids.forEach((id) => params.append("capability_ids", id));
}

export default function DiscoverPage() {
  return (
    <Suspense fallback={<main className="min-h-screen bg-canvas" />}>
      <DiscoverContent />
    </Suspense>
  );
}

function DiscoverContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const query = searchParams.get("q") ?? "";
  const requirementId = searchParams.get("req") ?? "";
  const page = Math.max(1, Number(searchParams.get("page") ?? "1") || 1);

  const [matches, setMatches] = useState<DiscoveryMatch[] | null>(null);
  const [externalLeads, setExternalLeads] = useState<DiscoveryExternalLead[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [capabilitiesLoading, setCapabilitiesLoading] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Load categories for applied filters display
  useEffect(() => {
    getCategoryTree()
      .then((result) => {
        if (result.success && result.data) {
          setCategories(result.data);
        }
      })
      .finally(() => {
        setCategoriesLoading(false);
      });
  }, []);

  // Load capabilities for applied filters display
  useEffect(() => {
    getCapabilities()
      .then((data) => {
        setCapabilities(data);
      })
      .finally(() => {
        setCapabilitiesLoading(false);
      });
  }, []);

  // Extract typed filters from URL
  const filters = useMemo<DiscoverFilters>(
    () => ({
      country: searchParams.get("country") ?? "",
      state: searchParams.get("state") ?? "",
      city: searchParams.get("city") ?? "",
      category_id: searchParams.get("category_id") ?? "",
      role: searchParams.get("role") ?? "",
      roles: searchParams.getAll("roles"),
      capability_ids: searchParams.getAll("capability_ids"),
    }),
    [searchParams]
  );

  const activeFilterCount = useMemo(() => {
    let count = 0;
    if (filters.country) count += 1;
    if (filters.state) count += 1;
    if (filters.city) count += 1;
    if (filters.category_id) count += 1;
    if (filters.role) count += 1;
    if (filters.roles.length > 0) count += 1;
    if (filters.capability_ids.length > 0) count += 1;
    return count;
  }, [filters]);

  const hasActiveFilters = activeFilterCount > 0;

  // Build filter object for API call
  const apiFilters = useMemo<DiscoverApiFilters>(() => {
    const next: DiscoverApiFilters = {};
    if (filters.country) next.country = filters.country;
    if (filters.state) next.state = filters.state;
    if (filters.city) next.city = filters.city;
    if (filters.category_id) next.category_id = filters.category_id;
    if (filters.role) next.role = filters.role;
    if (filters.roles.length > 0) next.roles = filters.roles;
    if (filters.capability_ids.length > 0) next.capability_ids = filters.capability_ids;
    return next;
  }, [filters]);

  const handleFilterChange = useCallback(
    (newFilters: DiscoverFilterInput) => {
      const params = new URLSearchParams();
      if (query) params.set("q", query);
      if (requirementId) params.set("req", requirementId);

      appendFiltersToSearchParams(params, newFilters);

      // Reset to page 1 when filters change
      params.set("page", "1");
      router.push(`/discover?${params.toString()}`);
    },
    [query, requirementId, router]
  );

  const handleClearFilter = useCallback(
    (key: string) => {
      if (!isDiscoverFilterKey(key)) return;
      const newFilters: DiscoverFilters = {
        ...filters,
        roles: [...filters.roles],
        capability_ids: [...filters.capability_ids],
      };
      if (key === "roles" || key === "capability_ids") {
        newFilters[key] = [];
      } else {
        newFilters[key] = "";
      }
      handleFilterChange(newFilters);
    },
    [filters, handleFilterChange]
  );

  const handleClearAll = useCallback(() => {
    handleFilterChange({
      ...EMPTY_FILTERS,
      roles: [],
      capability_ids: [],
    });
  }, [handleFilterChange]);

  const goToPage = useCallback(
    (nextPage: number) => {
      const params = new URLSearchParams();
      if (query) params.set("q", query);
      if (requirementId) params.set("req", requirementId);
      appendFiltersToSearchParams(params, filters);
      params.set("page", String(nextPage));
      router.push(`/discover?${params.toString()}`);
    },
    [query, requirementId, filters, router]
  );

  useEffect(() => {
    if (query.trim().length < 2 && !requirementId) {
      setMatches([]);
      setExternalLeads([]);
      setTotal(0);
      setTotalPages(1);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setMatches(null);
    setExternalLeads([]);

    const fetchResults = requirementId
      ? discoverFromRequirementMatchPreview(requirementId, page, PAGE_SIZE)
      : discover(query, page, PAGE_SIZE, apiFilters);

    fetchResults.then(async ({ results, externalLeads, total: resultTotal, totalPages: resultTotalPages }) => {
      if (cancelled) return;
      // Filter out external candidates from main results — they're rendered in the external leads section
      const internalResults = results.filter((match) => match.result.source_type === "internal");
      setMatches(internalResults);
      setExternalLeads(externalLeads);
      setTotal(resultTotal);
      setTotalPages(resultTotalPages);
      setLoading(false);

      // Trust signals fill in progressively — never block the page on them.
      const enriched = await enrichWithVerification(internalResults);
      if (!cancelled) setMatches(enriched);
    });

    return () => {
      cancelled = true;
    };
  }, [query, requirementId, page, apiFilters]);

  const isMatchPreviewMode = !!requirementId;

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="sticky top-0 z-40 border-b border-border bg-canvas/90 px-4 py-4 backdrop-blur-sm sm:px-6">
        <div className="mx-auto flex max-w-3xl items-center gap-4">
          <Link href="/" className="shrink-0 font-display text-lg font-semibold tracking-tight text-ink">
            Forge<span className="text-accent">X</span>
          </Link>
          <DiscoverySearchBar initialQuery={query} />
          <Link
            href="/saved-searches"
            className="ml-auto lg:hidden flex items-center gap-1.5 rounded-md border border-border-strong bg-canvas px-3 py-1.5 text-sm text-ink hover:bg-surface transition-colors"
            aria-label="Saved searches"
          >
            <BookmarkCheck size={14} />
            <span>Saved</span>
          </Link>
        </div>
        <nav className="hidden lg:flex lg:ml-auto lg:items-center lg:gap-2 lg:px-6 lg:py-2">
          <Link
            href="/saved-searches"
            className="flex items-center gap-1.5 rounded-md border border-border-strong bg-canvas px-3 py-1.5 text-sm text-ink hover:bg-surface transition-colors"
            aria-label="Saved searches"
          >
            <BookmarkCheck size={14} />
            <span>Saved Searches</span>
          </Link>
        </nav>
      </header>

      <main className="flex-1 px-4 py-8 sm:px-6">
        <div className="mx-auto max-w-3xl">
          {query.trim().length < 2 && !requirementId && (
            <div className="flex flex-col items-center gap-3 py-24 text-center">
              <SearchIcon size={28} className="text-ink-faint" aria-hidden />
              <p className="text-ink-muted">Ask ForgeX something to get started.</p>
            </div>
          )}

          {(query.trim().length >= 2 || requirementId) && (
            <>
              <div className="mb-4 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Sparkles size={16} className="text-accent" aria-hidden />
                  <h1 className="text-sm text-ink-muted">
                    {isMatchPreviewMode
                      ? "Suppliers matching your requirement"
                      : (
                          <>
                            Results for{" "}
                            <span className="font-medium text-ink">&ldquo;{query}&rdquo;</span>
                          </>
                        )}
                    {!loading && <span className="text-ink-faint"> · {total} found</span>}
                  </h1>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setDrawerOpen(true)}
                    className="lg:hidden flex items-center gap-1.5 rounded-md border border-border-strong bg-canvas px-3 py-1.5 text-sm text-ink hover:bg-surface transition-colors"
                    aria-label="Open filters"
                  >
                    <Filter size={14} />
                    <span>Filters</span>
                    {hasActiveFilters && (
                      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-[10px] font-medium text-white">
                        {activeFilterCount}
                      </span>
                    )}
                  </button>
                </div>
              </div>

              <AppliedFilters
                filters={filters}
                onRemoveFilter={handleClearFilter}
                onClearAll={handleClearAll}
                categories={categories}
                capabilities={capabilities}
              />

              <div className="flex gap-6 lg:block">
                <FilterSidebar
                  filters={filters}
                  onFilterChange={handleFilterChange}
                  onClearAll={handleClearAll}
                  hasActiveFilters={hasActiveFilters}
                  loading={loading}
                  parentCategoriesLoading={categoriesLoading}
                  parentCapabilitiesLoading={capabilitiesLoading}
                />

                <div className="flex-1 min-w-0">
                  {loading && (
                    <div className="flex flex-col gap-3">
                      {Array.from({ length: 4 }).map((_, i) => (
                        <div key={i} className="h-28 animate-pulse rounded-xl border border-border bg-surface" />
                      ))}
                    </div>
                  )}

                  {!loading && matches !== null && matches.length === 0 && (
                    <div className="flex flex-col items-center gap-2 py-16 text-center">
                      <p className="text-ink-muted">
                        {isMatchPreviewMode
                          ? "No suppliers match your requirement yet."
                          : 'No ForgeX results match "{query}" yet.'}
                      </p>
                      <p className="text-sm text-ink-faint">
                        {isMatchPreviewMode
                          ? "Try adjusting your requirement or check back later."
                          : "ForgeX is growing daily — try a different term."}
                      </p>
                    </div>
                  )}

                  {!loading && matches !== null && matches.length > 0 && (
                    <div className="flex flex-col gap-3">
                      {matches.map((match) => (
                        <ResultCard key={`${match.result.result_type}-${match.result.id}`} match={match} query={query} />
                      ))}
                    </div>
                  )}

                  {externalLeads.length > 0 && (
                    <div className="mt-6 flex flex-col gap-3">
                      <div className="flex items-center gap-2">
                        <span className="flex items-center gap-1 rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                          <span className="material-icons" style={{fontSize: '10px'}}>public</span> 
                          {isMatchPreviewMode ? "External leads (not evaluated)" : "External leads (unverified)"}
                        </span>
                      </div>
                      <div className="flex flex-col gap-3">
                        {externalLeads.map((lead) => (
                          <div key={lead.id} className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                            <div className="flex items-start gap-3">
                              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-amber-subtle text-amber">
                                <span className="material-icons" style={{fontSize: '18px'}}>public</span>
                              </div>
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <h3 className="font-medium text-ink">{lead.display_name}</h3>
                                  <span className="rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                                    {lead.source_provider ?? "external"}
                                  </span>
                                </div>
                                <p className="mt-1 text-sm text-ink-muted">
                                  {lead.matched_fields.map((f) => FIELD_LABELS[f]).join(", ").toLowerCase() || "External web result"}
                                </p>
                                <p className="mt-1 text-xs text-ink-faint">
                                  <span className="font-medium">Source: </span>
                                  <a href={lead.source_url} target="_blank" rel="noopener noreferrer" className="underline hover:text-accent break-all">
                                    {lead.source_url}
                                  </a>
                                </p>
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {!loading && totalPages > 1 && (
                    <div className="mt-8 flex items-center justify-center gap-3">
                      <button
                        type="button"
                        disabled={page <= 1}
                        onClick={() => goToPage(page - 1)}
                        className="rounded-md border border-border-strong px-3 py-1.5 text-sm text-ink disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        Previous
                      </button>
                      <span className="text-sm text-ink-muted">
                        Page {page} of {totalPages}
                      </span>
                      <button
                        type="button"
                        disabled={page >= totalPages}
                        onClick={() => goToPage(page + 1)}
                        className="rounded-md border border-border-strong px-3 py-1.5 text-sm text-ink disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        Next
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </main>

      <FilterDrawer
        isOpen={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        filters={filters}
        onFilterChange={handleFilterChange}
        onClearAll={handleClearAll}
        hasActiveFilters={hasActiveFilters}
        loading={loading}
      />
    </div>
  );
}