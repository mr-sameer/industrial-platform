"use client";

import { Search as SearchIcon, Sparkles, Trash2, Loader2, Filter, ChevronDown, ChevronUp, X, BookmarkCheck, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, useCallback } from "react";

import { useAuth } from "@/contexts/AuthContext";
import { listSavedSearches, deleteSavedSearch, type SavedSearchDetail } from "@/lib/discover";
import type { SavedSearchFilters } from "@platform/shared-types";
import { getCategoryTree } from "@/lib/products";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";

const FILTER_LABELS: Record<string, string> = {
  country: "Country",
  state: "State",
  city: "City",
  category_id: "Category",
  role: "Role",
};

const ROLE_LABELS: Record<string, string> = {
  manufacturer: "Manufacturer",
  supplier: "Supplier",
  distributor: "Distributor",
  exporter: "Exporter",
  service_provider: "Service Provider",
};

function formatDate(dateString: string): string {
  const date = new Date(dateString);
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function formatFilters(filters: SavedSearchFilters, categories: { id: string; name: string; path?: string }[]): string[] {
  const parts: string[] = [];
  if (filters.country) parts.push(`${FILTER_LABELS.country}: ${filters.country}`);
  if (filters.state) parts.push(`${FILTER_LABELS.state}: ${filters.state}`);
  if (filters.city) parts.push(`${FILTER_LABELS.city}: ${filters.city}`);
  if (filters.category_id) {
    const cat = categories.find(c => c.id === filters.category_id);
    // Show full path if available, otherwise just name
    const label = cat?.path || cat?.name || filters.category_id;
    parts.push(`${FILTER_LABELS.category_id}: ${label}`);
  }
  if (filters.role) {
    parts.push(`${FILTER_LABELS.role}: ${ROLE_LABELS[filters.role] || filters.role}`);
  }
  return parts;
}

export default function SavedSearchesPage() {
  return (
    <Suspense fallback={<main className="min-h-screen bg-canvas" />}>
      <SavedSearchesContent />
    </Suspense>
  );
}

function SavedSearchesContent() {
  const { user, accessToken, status, resolveAuth } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const page = Math.max(1, Number(searchParams.get("page") ?? "1") || 1);
  const PAGE_SIZE = 20;

  const [searches, setSearches] = useState<SavedSearchDetail[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [categories, setCategories] = useState<{ id: string; name: string }[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  // Load categories for filter display
  useEffect(() => {
    getCategoryTree().then((result) => {
      if (result.success && result.data) {
        setCategories(result.data);
      }
      setCategoriesLoading(false);
    });
  }, []);

  // Load saved searches when auth resolves
  useEffect(() => {
    const loadSearches = async () => {
      if (status === "loading") return;
      
      if (status === "unauthenticated") {
        // Redirect to login with redirect back to saved searches
        router.push(`/login?redirect=/saved-searches`);
        return;
      }

      if (!accessToken) {
        setError("Authentication required");
        setLoading(false);
        return;
      }

      setLoading(true);
      setError(null);

      const result = await listSavedSearches(accessToken, page, PAGE_SIZE);
      if (result.ok) {
        setSearches(result.data.items);
        setTotal(result.data.total);
        setTotalPages(result.data.total_pages);
      } else {
        setError(result.message);
        setSearches([]);
        setTotal(0);
        setTotalPages(1);
      }
      setLoading(false);
    };

    loadSearches();
  }, [status, accessToken, page, router]);

  const handleToggleExpand = (id: string) => {
    setExpandedId(prev => prev === id ? null : id);
  };

  const handleDelete = async (id: string) => {
    if (!accessToken) return;
    
    setConfirmingDeleteId(null);
    setDeletingId(id);
    setError(null);

    const result = await deleteSavedSearch(id, accessToken);
    setDeletingId(null);

    if (result.ok) {
      setSearches(prev => prev.filter(s => s.id !== id));
      setTotal(prev => prev - 1);
      if (searches.length === 1 && page > 1) {
        // If we deleted the last item on this page, go to previous page
        router.push(`/saved-searches?page=${page - 1}`);
      }
    } else {
      setError(result.message);
    }
  };

  const handleReopen = (saved: SavedSearchDetail) => {
    const params = new URLSearchParams();
    params.set("q", saved.query);
    if (saved.filters.country) params.set("country", saved.filters.country);
    if (saved.filters.state) params.set("state", saved.filters.state);
    if (saved.filters.city) params.set("city", saved.filters.city);
    if (saved.filters.category_id) params.set("category_id", saved.filters.category_id);
    if (saved.filters.role) params.set("role", saved.filters.role);
    router.push(`/discover?${params.toString()}`);
  };

  const handleConfirmDelete = (id: string) => {
    setConfirmingDeleteId(id);
  };

  const handleCancelDelete = () => {
    setConfirmingDeleteId(null);
  };

  if (status === "loading") {
    return (
      <div className="flex min-h-screen flex-col bg-canvas">
        <header className="sticky top-0 z-40 border-b border-border bg-canvas/90 px-4 py-4 backdrop-blur-sm sm:px-6">
          <div className="mx-auto flex max-w-3xl items-center gap-4">
            <Link href="/" className="shrink-0 font-display text-lg font-semibold tracking-tight text-ink">
              Forge<span className="text-accent">X</span>
            </Link>
          </div>
        </header>
        <main className="flex-1 px-4 py-8 sm:px-6">
          <div className="mx-auto max-w-3xl">
            <div className="flex flex-col gap-3">
              {Array.from({ length: 3 }).map((_, i) => (
                <div key={i} className="h-28 animate-pulse rounded-xl border border-border bg-surface" />
              ))}
            </div>
          </div>
        </main>
      </div>
    );
  }

  if (status === "unauthenticated") {
    return null; // Will redirect via effect
  }

  const filterParts = (filters: SavedSearchFilters) => {
    const parts = formatFilters(filters, categories);
    return parts.length > 0 ? parts.join(", ") : "No filters";
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="sticky top-0 z-40 border-b border-border bg-canvas/90 px-4 py-4 backdrop-blur-sm sm:px-6">
        <div className="mx-auto flex max-w-3xl items-center gap-4">
          <Link href="/" className="shrink-0 font-display text-lg font-semibold tracking-tight text-ink">
            Forge<span className="text-accent">X</span>
          </Link>
          <Link 
            href="/discover" 
            className="flex items-center gap-2 text-sm text-ink-muted hover:text-accent transition-colors hidden sm:flex"
          >
            <ExternalLink size={14} />
            <span>Back to Discovery</span>
          </Link>
          <Link 
            href="/discover" 
            className="flex items-center gap-2 text-sm text-ink-muted hover:text-accent transition-colors sm:hidden"
            aria-label="Back to Discovery"
          >
            <ExternalLink size={14} />
          </Link>
        </div>
      </header>

      <main className="flex-1 px-4 py-8 sm:px-6">
        <div className="mx-auto max-w-3xl">
          <div className="mb-6 flex items-center justify-between">
            <div>
              <h1 className="text-2xl font-semibold text-ink">Saved Searches</h1>
              <p className="text-sm text-ink-muted mt-1">
                {total === 0 
                  ? "No saved searches yet. Save a search from the Discovery page."
                  : `${total} saved search${total !== 1 ? "es" : ""}`}
              </p>
            </div>
          </div>

          {error && (
            <div className="mb-6 rounded-lg border border-destructive bg-destructive-subtle p-4">
              <p className="text-sm text-destructive">{error}</p>
            </div>
          )}

          {loading ? (
            <div className="flex flex-col gap-3">
              {Array.from({ length: 3 }).map((_, i) => (
                <div key={i} className="h-28 animate-pulse rounded-xl border border-border bg-surface" />
              ))}
            </div>
          ) : searches.length === 0 ? (
            <div className="flex flex-col items-center gap-4 py-16 text-center">
              <BookmarkCheck size={48} className="text-ink-faint" aria-hidden />
              <p className="text-ink-muted text-lg">No saved searches yet</p>
              <p className="text-sm text-ink-faint max-w-xs">
                Search for companies, products, or offerings on the Discovery page, 
                then click the bookmark icon to save your search with filters.
              </p>
              <Link href="/discover" className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover transition-colors">
                <Sparkles size={14} />
                <span>Go to Discovery</span>
              </Link>
            </div>
          ) : (
            <>
              <div className="space-y-3">
                {searches.map((saved) => {
                  const isExpanded = expandedId === saved.id;
                  const isDeleting = deletingId === saved.id;
                  const isConfirming = confirmingDeleteId === saved.id;
                  const filterSummary = filterParts(saved.filters);

                  return (
                    <div
                      key={saved.id}
                      className={cn(
                        "rounded-xl border border-border bg-canvas p-4 transition-colors hover:border-accent",
                        isExpanded && "ring-2 ring-accent/20"
                      )}
                    >
                      <div className="flex items-start justify-between gap-4">
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <BookmarkCheck size={16} className="text-accent" aria-hidden />
                            <h3 className="font-medium text-ink truncate">{saved.name}</h3>
                            <span className="rounded-full bg-surface px-2 py-0.5 text-[10px] font-medium text-ink-muted">
                              {saved.query.slice(0, 50)}{saved.query.length > 50 ? "…" : ""}
                            </span>
                          </div>
                          <p className="mt-1 text-sm text-ink-muted truncate">{filterSummary}</p>
                          <p className="mt-1 text-xs text-ink-faint">
                            Created {formatDate(saved.created_at)}
                            {saved.updated_at !== saved.created_at && (
                              <> · Updated {formatDate(saved.updated_at)}</>
                            )}
                          </p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleReopen(saved)}
                            className="gap-1.5"
                          >
                            <Sparkles size={12} />
                            <span>Reopen</span>
                          </Button>
                          {isConfirming ? (
                            <div className="flex items-center gap-2">
                              <Button
                                variant="danger"
                                size="sm"
                                onClick={() => handleDelete(saved.id)}
                                disabled={isDeleting}
                              >
                                {isDeleting ? <Loader2 size={12} className="animate-spin" /> : "Delete"}
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={handleCancelDelete}
                              >
                                <X size={12} />
                              </Button>
                            </div>
                          ) : (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => handleConfirmDelete(saved.id)}
                              className="text-destructive hover:bg-destructive-subtle"
                            >
                              <Trash2 size={12} />
                            </Button>
                          )}
                        </div>
                      </div>

                      {isExpanded && (
                        <div className="mt-4 pt-4 border-t border-border animate-slide-down">
                          <div className="flex flex-wrap items-center gap-2 text-sm">
                            <span className="font-medium text-ink-muted">Query:</span>
                            <code className="text-ink font-mono bg-surface px-2 py-0.5 rounded">{saved.query}</code>
                          </div>
                          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                            <span className="font-medium text-ink-muted">Filters:</span>
                            {filterSummary !== "No filters" ? (
                              <span className="text-ink">{filterSummary}</span>
                            ) : (
                              <span className="text-ink-faint">No filters</span>
                            )}
                          </div>
                          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                            <span className="font-medium text-ink-muted">Created:</span>
                            <span className="text-ink">{formatDate(saved.created_at)}</span>
                          </div>
                          {saved.updated_at !== saved.created_at && (
                            <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                              <span className="font-medium text-ink-muted">Updated:</span>
                              <span className="text-ink">{formatDate(saved.updated_at)}</span>
                            </div>
                          )}
                          <div className="mt-3 flex items-center gap-2">
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => handleReopen(saved)}
                              className="gap-1.5"
                            >
                              <Sparkles size={12} />
                              <span>Reopen this search</span>
                            </Button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {totalPages > 1 && (
                <div className="mt-8 flex items-center justify-center gap-3">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => router.push(`/saved-searches?page=${page - 1}`)}
                    disabled={page <= 1}
                  >
                    Previous
                  </Button>
                  <span className="text-sm text-ink-muted">
                    Page {page} of {totalPages}
                  </span>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => router.push(`/saved-searches?page=${page + 1}`)}
                    disabled={page >= totalPages}
                  >
                    Next
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}