"use client";

import type { ProductSearchPage, ProductStatus } from "@platform/shared-types";
import { ArrowRight, FolderPlus, Package, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ProductCategorySelector } from "@/components/product/ProductCategorySelector";
import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { createCategory, deleteCategory, searchProducts } from "@/lib/products";
import { listIndustries } from "@/lib/taxonomy";

const PAGE_SIZE = 20;

const STATUS_VARIANT: Record<string, BadgeVariant> = {
  published: "success",
  draft: "warning",
  archived: "neutral",
};

/**
 * Products Management — Phase 1 (Milestone 2). Canonical Product search,
 * category creation, filtering, pagination, and entry points into Product
 * creation (`/products/new`) and detail/editing (`/products/[id]`).
 */
export default function ProductsListPage() {
  const auth = useRequireAuth("/products");
  const router = useRouter();

  const [nameFilter, setNameFilter] = useState("");
  const [categoryIdFilter, setCategoryIdFilter] = useState<string | null>(null);
  const [industryFilter, setIndustryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"" | ProductStatus>("");
  const [appliedFilters, setAppliedFilters] = useState<{
    name: string;
    categoryId: string | null;
    industry: string;
    status: "" | ProductStatus;
  }>({ name: "", categoryId: null, industry: "", status: "" });

  const [industrySuggestions, setIndustrySuggestions] = useState<string[]>([]);

  const [page, setPage] = useState(1);
  const [result, setResult] = useState<ProductSearchPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [categoryRefreshKey, setCategoryRefreshKey] = useState(0);
  const [showCategoryForm, setShowCategoryForm] = useState(false);
  const [catName, setCatName] = useState("");
  const [catParentId, setCatParentId] = useState<string | null>(null);
  const [catDescription, setCatDescription] = useState("");
  const [catSaving, setCatSaving] = useState(false);
  const [catError, setCatError] = useState<string | null>(null);
  const [catSuccess, setCatSuccess] = useState<string | null>(null);
  const [confirmDeleteCat, setConfirmDeleteCat] = useState(false);
  const [deletingCat, setDeletingCat] = useState(false);

  const [directProductId, setDirectProductId] = useState("");

  useEffect(() => {
    if (auth.status !== "authenticated" || typeof listIndustries !== "function") return;
    let active = true;
    Promise.resolve(listIndustries({ page_size: 100 }))
      .then((res) => {
        if (active && res?.success && Array.isArray(res.data?.items)) {
          setIndustrySuggestions(res.data.items.map((item) => item.name));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [auth.status]);

  const fetchProducts = useCallback(async () => {
    setLoading(true);
    setError(null);
    const res = await searchProducts({
      name: appliedFilters.name.trim() || undefined,
      category_id: appliedFilters.categoryId || undefined,
      industry: appliedFilters.industry.trim() || undefined,
      ...(appliedFilters.status ? { status: appliedFilters.status } : {}),
      page,
      page_size: PAGE_SIZE,
    });
    setLoading(false);
    if (res.success) {
      setResult(res.data);
    } else {
      setError(res.error.message);
    }
  }, [appliedFilters, page]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      fetchProducts();
    }
  }, [auth.status, fetchProducts]);

  if (auth.status === "loading") return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    setPage(1);
    setAppliedFilters({
      name: nameFilter,
      categoryId: categoryIdFilter,
      industry: industryFilter,
      status: statusFilter,
    });
  }

  function handleResetFilters() {
    setNameFilter("");
    setCategoryIdFilter(null);
    setIndustryFilter("");
    setStatusFilter("");
    setPage(1);
    setAppliedFilters({ name: "", categoryId: null, industry: "", status: "" });
  }

  async function handleCreateCategory(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken) return;
    const trimmed = catName.trim();
    if (!trimmed) {
      setCatError("Category name is required.");
      return;
    }

    setCatSaving(true);
    setCatError(null);
    setCatSuccess(null);
    const res = await createCategory(
      {
        name: trimmed,
        parent_id: catParentId || null,
        description: catDescription.trim() || null,
      },
      auth.accessToken
    );
    setCatSaving(false);

    if (!res.success) {
      setCatError(res.error.message);
      return;
    }

    setCatName("");
    setCatParentId(null);
    setCatDescription("");
    setShowCategoryForm(false);
    setCategoryRefreshKey((k) => k + 1);
    setCatSuccess(`Created category "${res.data.name}".`);
  }

  async function handleDeleteSelectedCategory() {
    if (!auth.accessToken || !categoryIdFilter || typeof deleteCategory !== "function") return;
    setDeletingCat(true);
    setCatError(null);
    setCatSuccess(null);

    const res = await deleteCategory(categoryIdFilter, auth.accessToken);
    setDeletingCat(false);
    setConfirmDeleteCat(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    const removedId = categoryIdFilter;
    setCategoryIdFilter(null);
    if (appliedFilters.categoryId === removedId) {
      setAppliedFilters((prev) => ({ ...prev, categoryId: null }));
    }
    setCategoryRefreshKey((k) => k + 1);
    setCatSuccess("Deleted empty product category.");
  }

  function handleOpenDirectProduct(e: FormEvent) {
    e.preventDefault();
    const trimmed = directProductId.trim();
    if (!trimmed) return;
    router.push(`/products/${encodeURIComponent(trimmed)}`);
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">Products &amp; Categories</h1>
          <p className="mt-1 text-sm text-ink-muted">
            Canonical industrial product catalog shared across companies, offerings, and Discovery.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              setCatError(null);
              setShowCategoryForm((prev) => !prev);
            }}
          >
            <FolderPlus size={15} aria-hidden />
            {showCategoryForm ? "Close category form" : "New category"}
          </Button>
          <Button asChild size="sm">
            <Link href="/products/new">
              <Plus size={15} aria-hidden />
              Create product
            </Link>
          </Button>
        </div>
      </div>

      {catSuccess && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {catSuccess}
        </p>
      )}

      {showCategoryForm && (
        <form
          onSubmit={handleCreateCategory}
          className="mt-5 space-y-4 rounded-lg border border-border-strong bg-canvas p-5"
        >
          <h2 className="text-sm font-semibold text-ink">Create Product Category</h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              id="new_category_name"
              label="Category name *"
              maxLength={255}
              required
              placeholder="e.g. Centrifugal Pumps"
              value={catName}
              onChange={(e) => setCatName(e.target.value)}
            />
            <ProductCategorySelector
              label="Parent category (optional)"
              selectedCategoryId={catParentId}
              onSelect={setCatParentId}
              placeholder="None (root category)"
              refreshKey={categoryRefreshKey}
            />
          </div>
          <Textarea
            id="new_category_description"
            label="Description (optional)"
            rows={2}
            maxLength={5000}
            value={catDescription}
            onChange={(e) => setCatDescription(e.target.value)}
          />
          {catError && (
            <p role="alert" className="text-sm text-danger">
              {catError}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={catSaving}>
              {catSaving ? "Creating…" : "Save category"}
            </Button>
            <Button type="button" variant="secondary" size="sm" onClick={() => setShowCategoryForm(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
        <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 gap-4 md:grid-cols-5 md:items-end">
          <Input
            id="product_search_name"
            label="Product name"
            placeholder="Search by name…"
            value={nameFilter}
            onChange={(e) => setNameFilter(e.target.value)}
          />
          <ProductCategorySelector
            label="Category"
            selectedCategoryId={categoryIdFilter}
            onSelect={(id) => {
              setCategoryIdFilter(id);
              setConfirmDeleteCat(false);
            }}
            placeholder="All categories"
            refreshKey={categoryRefreshKey}
          />
          <div>
            <Input
              id="product_search_industry"
              label="Industry"
              list={industrySuggestions.length > 0 ? "product-filter-industries" : undefined}
              placeholder="e.g. Fluid Handling"
              value={industryFilter}
              onChange={(e) => setIndustryFilter(e.target.value)}
            />
            {industrySuggestions.length > 0 && (
              <datalist id="product-filter-industries">
                {industrySuggestions.map((ind) => (
                  <option key={ind} value={ind} />
                ))}
              </datalist>
            )}
          </div>
          <Select
            id="product_search_status"
            label="Status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as "" | ProductStatus)}
          >
            <option value="">Published (default)</option>
            <option value="published">Published</option>
            <option value="draft">Draft</option>
            <option value="archived">Archived</option>
          </Select>
          <div className="flex gap-2">
            <Button type="submit" className="flex-1">
              <Search size={15} aria-hidden />
              Filter
            </Button>
            <Button type="button" variant="secondary" onClick={handleResetFilters}>
              Reset
            </Button>
          </div>
        </form>

        {categoryIdFilter && auth.accessToken && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border pt-3">
            {!confirmDeleteCat ? (
              <Button
                type="button"
                variant="danger"
                size="sm"
                onClick={() => setConfirmDeleteCat(true)}
              >
                <Trash2 size={14} aria-hidden />
                Delete selected category
              </Button>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-ink">
                  Delete selected category? (Must have no subcategories or products.)
                </span>
                <Button
                  type="button"
                  variant="danger"
                  size="sm"
                  disabled={deletingCat}
                  onClick={handleDeleteSelectedCategory}
                >
                  {deletingCat ? "Deleting…" : "Confirm delete category"}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={deletingCat}
                  onClick={() => setConfirmDeleteCat(false)}
                >
                  Cancel
                </Button>
              </div>
            )}
          </div>
        )}

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
          <p className="text-xs text-ink-muted">
            Filter catalog products by status (<strong className="text-ink">Published</strong>,{" "}
            <strong className="text-ink">Draft</strong>, or <strong className="text-ink">Archived</strong>), or open
            a product directly by UUID.
          </p>
          <form onSubmit={handleOpenDirectProduct} className="flex items-center gap-2">
            <label htmlFor="open_product_uuid" className="sr-only">
              Open product by ID
            </label>
            <input
              id="open_product_uuid"
              type="text"
              placeholder="Open draft by Product UUID…"
              value={directProductId}
              onChange={(e) => setDirectProductId(e.target.value)}
              className="h-8 w-56 rounded-md border border-border-strong bg-canvas px-2.5 font-mono text-xs text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
            />
            <Button type="submit" variant="secondary" size="sm" disabled={!directProductId.trim()}>
              Open
            </Button>
          </form>
        </div>
      </section>

      {loading && <PageLoading />}

      {!loading && error && (
        <div role="alert" className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-canvas p-4">
          <p className="text-sm text-danger">{error}</p>
          <Button type="button" variant="secondary" size="sm" onClick={fetchProducts}>
            Retry
          </Button>
        </div>
      )}

      {!loading && !error && result && result.items.length === 0 && (
        <div className="mt-6 rounded-lg border border-border bg-canvas p-10 text-center">
          <p className="text-sm text-ink-muted">No products match the current filters.</p>
          <Button asChild variant="secondary" size="sm" className="mt-3">
            <Link href="/products/new">Create a canonical product</Link>
          </Button>
        </div>
      )}

      {!loading && !error && result && result.items.length > 0 && (
        <>
          <div className="mt-6 flex flex-col gap-2">
            {result.items.map((product) => (
              <Link
                key={product.id}
                href={`/products/${product.id}`}
                className="group flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-accent-subtle text-accent">
                    <Package size={18} aria-hidden />
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="truncate font-medium text-ink">{product.name}</p>
                      <Badge variant={STATUS_VARIANT[product.status] ?? "neutral"}>
                        {product.status.toUpperCase()}
                      </Badge>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-ink-muted">
                      {[product.product_family, product.industry].filter(Boolean).join(" · ") ||
                        "No family or industry specified"}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <Badge variant="neutral">
                    {product.offering_count} offering{product.offering_count === 1 ? "" : "s"}
                  </Badge>
                  <ArrowRight size={15} className="text-ink-faint group-hover:text-accent" aria-hidden />
                </div>
              </Link>
            ))}
          </div>

          <div className="mt-6 flex items-center gap-3">
            <Button
              type="button"
              variant="secondary"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Previous
            </Button>
            <span className="text-sm text-ink-muted">
              Page {result.page} of {result.total_pages} ({result.total} total)
            </span>
            <Button
              type="button"
              variant="secondary"
              disabled={page >= result.total_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </div>
        </>
      )}
    </main>
  );
}
