"use client";

import type {
  CompanyPublic,
  Offering,
  OfferingRole,
  ProductAttributeInput,
  ProductDetail,
  ProductSpecification,
  ProductStatus,
} from "@platform/shared-types";
import { Building2, Edit3, Package, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ProductSpecificationEditor } from "@/components/product/ProductSpecificationEditor";
import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { listMyCompanies } from "@/lib/companies";
import { createOffering, OFFERING_ROLE_LABELS, OFFERING_ROLES } from "@/lib/offerings";
import {
  archiveProduct,
  deleteProduct,
  getProduct,
  getProductOfferings,
  getProductSpecifications,
  publishProduct,
  updateProduct,
} from "@/lib/products";
import { listIndustries } from "@/lib/taxonomy";
import { formatDisplayDateTime } from "@/lib/url-safety";

const STATUS_BADGE_VARIANT: Record<ProductStatus, BadgeVariant> = {
  published: "success",
  draft: "warning",
  archived: "neutral",
};

/**
 * Canonical Product Detail, Edit, Publish/Archive & Associated Offerings —
 * Phase 1 + Phase 2 (Milestone 2). One canonical Product with N independent
 * Company Offerings.
 */
export default function ProductDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const auth = useRequireAuth(`/products/${params.id}`);

  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [specs, setSpecs] = useState<ProductSpecification[]>([]);
  const [offerings, setOfferings] = useState<Offering[] | null>(null);
  const [myCompanies, setMyCompanies] = useState<CompanyPublic[]>([]);
  const [industrySuggestions, setIndustrySuggestions] = useState<string[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState("");
  const [editFamily, setEditFamily] = useState("");
  const [editIndustry, setEditIndustry] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [specValues, setSpecValues] = useState<Record<string, string>>({});
  const [specErrors, setSpecErrors] = useState<Record<string, string>>({});
  const [editError, setEditError] = useState<string | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);

  const [confirmStatusAction, setConfirmStatusAction] = useState<ProductStatus | null>(null);
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [confirmDeleteDraft, setConfirmDeleteDraft] = useState(false);
  const [deletingDraft, setDeletingDraft] = useState(false);
  const [statusFeedback, setStatusFeedback] = useState<string | null>(null);

  const [showAddOffering, setShowAddOffering] = useState(false);
  const [offeringCompanyId, setOfferingCompanyId] = useState("");
  const [offeringRole, setOfferingRole] = useState<OfferingRole>("manufacturer");
  const [offeringMoq, setOfferingMoq] = useState("");
  const [offeringLeadTime, setOfferingLeadTime] = useState("");
  const [offeringCapacity, setOfferingCapacity] = useState("");
  const [offeringCountry, setOfferingCountry] = useState("");
  const [offeringSaving, setOfferingSaving] = useState(false);
  const [offeringError, setOfferingError] = useState<string | null>(null);
  const [offeringSuccess, setOfferingSuccess] = useState<string | null>(null);

  const hydrateEditFields = useCallback((loaded: ProductDetail) => {
    setEditName(loaded.name);
    setEditFamily(loaded.product_family ?? "");
    setEditIndustry(loaded.industry ?? "");
    setEditDescription(loaded.description ?? "");
    const initialAttrMap: Record<string, string> = {};
    for (const attr of loaded.attributes) {
      initialAttrMap[attr.specification_id] = attr.value;
    }
    setSpecValues(initialAttrMap);
    setSpecErrors({});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);

    const [productSettled, offeringsSettled, specsSettled, companiesSettled] = await Promise.allSettled([
      getProduct(params.id),
      getProductOfferings(params.id, 1, 100),
      getProductSpecifications(params.id),
      auth.accessToken ? listMyCompanies(auth.accessToken) : Promise.resolve(null),
    ]);

    if (productSettled.status !== "fulfilled") {
      setError("Unable to load product details.");
      setLoading(false);
      return;
    }

    const prodRes = productSettled.value;
    if (!prodRes.success) {
      setError(prodRes.error.message);
      setLoading(false);
      return;
    }

    setProduct(prodRes.data);
    hydrateEditFields(prodRes.data);

    if (offeringsSettled.status === "fulfilled" && offeringsSettled.value.success) {
      setOfferings(offeringsSettled.value.data.items);
    } else {
      setOfferings([]);
    }

    if (specsSettled.status === "fulfilled" && specsSettled.value.success) {
      setSpecs(specsSettled.value.data);
    }

    if (companiesSettled.status === "fulfilled" && companiesSettled.value?.success) {
      const companies = companiesSettled.value.data;
      setMyCompanies(companies);
      if (companies.length > 0) {
        setOfferingCompanyId((prev) => prev || companies[0]!.id);
      }
    }

    setLoading(false);
  }, [auth.accessToken, hydrateEditFields, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      loadData();
      if (typeof listIndustries === "function") {
        Promise.resolve(listIndustries({ page_size: 100 }))
          .then((res) => {
            if (res?.success && Array.isArray(res.data?.items)) {
              setIndustrySuggestions(res.data.items.map((item) => item.name));
            }
          })
          .catch(() => {});
      }
    }
  }, [auth.status, loadData]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  if (error || !product) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p role="alert" className="text-sm text-danger">
          {error ?? "Product not found."}
        </p>
        <Link href="/products" className="mt-2 inline-block text-sm text-accent hover:text-accent-hover">
          &larr; Back to products
        </Link>
      </main>
    );
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !product) return;

    const trimmedName = editName.trim();
    if (!trimmedName) {
      setEditError("Product name is required.");
      return;
    }

    const nextSpecErrors: Record<string, string> = {};
    const attributes: ProductAttributeInput[] = [];
    let hasValidationError = false;

    for (const spec of specs) {
      const val = (specValues[spec.id] ?? "").trim();
      if (!val) {
        if (spec.required) {
          nextSpecErrors[spec.id] = `${spec.name} is required.`;
          hasValidationError = true;
        }
        continue;
      }
      if (spec.datatype === "number" && Number.isNaN(Number(val))) {
        nextSpecErrors[spec.id] = `${spec.name} must be numeric.`;
        hasValidationError = true;
        continue;
      }
      attributes.push({ specification_id: spec.id, value: val });
    }

    setSpecErrors(nextSpecErrors);
    if (hasValidationError) return;

    setSavingEdit(true);
    setEditError(null);
    setStatusFeedback(null);

    const res = await updateProduct(
      product.id,
      {
        name: trimmedName,
        product_family: editFamily.trim() || undefined,
        industry: editIndustry.trim() || undefined,
        description: editDescription.trim() || undefined,
        attributes: specs.length > 0 ? attributes : undefined,
      },
      auth.accessToken
    );

    setSavingEdit(false);

    if (!res.success) {
      setEditError(res.error.message);
      return;
    }

    setProduct(res.data);
    hydrateEditFields(res.data);
    setEditing(false);
    setStatusFeedback("Product details and specifications updated.");
  }

  async function handleConfirmStatusChange() {
    if (!auth.accessToken || !product || !confirmStatusAction) return;
    setUpdatingStatus(true);
    setEditError(null);
    setStatusFeedback(null);

    let res;
    if (
      product.status === "draft" &&
      confirmStatusAction === "published" &&
      typeof publishProduct === "function"
    ) {
      res = await publishProduct(product.id, auth.accessToken);
    } else if (
      product.status === "published" &&
      confirmStatusAction === "archived" &&
      typeof archiveProduct === "function"
    ) {
      res = await archiveProduct(product.id, auth.accessToken);
    } else {
      res = await updateProduct(product.id, { status: confirmStatusAction }, auth.accessToken);
    }
    setUpdatingStatus(false);

    if (!res.success) {
      setEditError(res.error.message);
      setConfirmStatusAction(null);
      return;
    }

    setProduct(res.data);
    hydrateEditFields(res.data);
    setConfirmStatusAction(null);
    setStatusFeedback(
      res.data.status === "published"
        ? "Product published to canonical catalog."
        : "Product archived."
    );
  }

  async function handleDeleteDraft() {
    if (!auth.accessToken || !product || product.status !== "draft" || typeof deleteProduct !== "function") {
      return;
    }
    setDeletingDraft(true);
    setEditError(null);
    const res = await deleteProduct(product.id, auth.accessToken);
    setDeletingDraft(false);

    if (!res.success) {
      setEditError(res.error.message);
      setConfirmDeleteDraft(false);
      return;
    }

    router.push("/products");
  }

  async function handleCreateOffering(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !product || !offeringCompanyId) {
      setOfferingError("Select a company to associate with this product.");
      return;
    }

    setOfferingSaving(true);
    setOfferingError(null);
    setOfferingSuccess(null);

    const res = await createOffering(
      offeringCompanyId,
      {
        product_id: product.id,
        role: offeringRole,
        moq: offeringMoq.trim() || null,
        lead_time: offeringLeadTime.trim() || null,
        capacity: offeringCapacity.trim() || null,
        country: offeringCountry.trim() || null,
      },
      auth.accessToken
    );

    setOfferingSaving(false);

    if (!res.success) {
      setOfferingError(res.error.message);
      return;
    }

    setOfferingMoq("");
    setOfferingLeadTime("");
    setOfferingCapacity("");
    setOfferingCountry("");
    setShowAddOffering(false);
    setOfferingSuccess(`Added ${OFFERING_ROLE_LABELS[res.data.role]} offering for ${res.data.company.name}.`);

    const refreshedOfferings = await getProductOfferings(product.id, 1, 100);
    if (refreshedOfferings.success) {
      setOfferings(refreshedOfferings.data.items);
    }
  }

  const createdLabel = formatDisplayDateTime(product.created_at);
  const updatedLabel = formatDisplayDateTime(product.updated_at);

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <Link href="/products" className="text-sm text-accent hover:text-accent-hover">
        &larr; All products
      </Link>

      <header className="mt-4 flex flex-wrap items-start justify-between gap-4 border-b border-border pb-5">
        <div className="flex items-start gap-4">
          <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-lg bg-accent-subtle text-accent">
            <Package size={26} aria-hidden />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-display text-2xl font-semibold text-ink">{product.name}</h1>
              <Badge variant={STATUS_BADGE_VARIANT[product.status]}>
                {product.status.toUpperCase()}
              </Badge>
            </div>
            <p className="mt-1 text-sm text-ink-muted">
              {product.category.name}
              {product.product_family ? ` · ${product.product_family}` : ""}
              {product.industry ? ` · ${product.industry}` : ""}
            </p>
            <p className="mt-1 font-mono text-xs text-ink-faint">
              Slug: {product.slug} · ID: {product.id}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              setEditing((prev) => !prev);
              setEditError(null);
            }}
          >
            <Edit3 size={14} aria-hidden />
            {editing ? "Cancel edit" : "Edit product"}
          </Button>
          {product.status !== "published" && (
            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={() => setConfirmStatusAction("published")}
            >
              Publish product
            </Button>
          )}
          {product.status === "published" && (
            <Button
              type="button"
              variant="danger"
              size="sm"
              onClick={() => setConfirmStatusAction("archived")}
            >
              Archive product
            </Button>
          )}
          {product.status === "draft" && (
            <Button
              type="button"
              variant="danger"
              size="sm"
              onClick={() => {
                setConfirmStatusAction(null);
                setConfirmDeleteDraft(true);
              }}
            >
              <Trash2 size={14} aria-hidden />
              Delete draft
            </Button>
          )}
        </div>
      </header>

      {statusFeedback && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {statusFeedback}
        </p>
      )}

      {editError && !editing && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {editError}
        </p>
      )}

      {confirmDeleteDraft && product.status === "draft" && (
        <div
          role="region"
          aria-label="Confirm delete draft product"
          className="mt-4 rounded-lg border border-danger bg-surface p-4"
        >
          <p className="text-sm font-semibold text-ink">Delete draft product?</p>
          <p className="mt-1 text-xs text-ink-muted">
            Only <code className="font-mono">draft</code> products can be permanently deleted (&ldquo;{product.name}
            &rdquo;). This action cannot be undone.
          </p>
          <div className="mt-3 flex gap-2">
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={deletingDraft}
              onClick={handleDeleteDraft}
            >
              {deletingDraft ? "Deleting…" : "Confirm delete draft"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={deletingDraft}
              onClick={() => setConfirmDeleteDraft(false)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {confirmStatusAction && (
        <div
          role="region"
          aria-label="Confirm product status change"
          className="mt-4 rounded-lg border border-border-strong bg-surface p-4"
        >
          <p className="text-sm font-semibold text-ink">
            {confirmStatusAction === "published" ? "Confirm product publish" : "Confirm product archive"}
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            {confirmStatusAction === "published"
              ? `Publishing makes "${product.name}" visible in /products search and Discovery.`
              : `Archiving removes "${product.name}" from published search results.`}
          </p>
          <div className="mt-3 flex gap-2">
            <Button
              type="button"
              variant={confirmStatusAction === "published" ? "primary" : "danger"}
              size="sm"
              disabled={updatingStatus}
              onClick={handleConfirmStatusChange}
            >
              {updatingStatus
                ? "Updating…"
                : confirmStatusAction === "published"
                  ? "Confirm publish"
                  : "Confirm archive"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={updatingStatus}
              onClick={() => setConfirmStatusAction(null)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {editing ? (
        <form onSubmit={handleSaveEdit} className="mt-6 space-y-6">
          <section className="space-y-4 rounded-lg border border-border bg-canvas p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-ink">Edit Product Identity</h2>
              <span className="text-xs text-ink-muted">Category: {product.category.name} (locked after creation)</span>
            </div>
            <Input
              id="edit_product_name"
              label="Product name *"
              required
              maxLength={255}
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
            />
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                id="edit_product_family"
                label="Product family"
                maxLength={255}
                value={editFamily}
                onChange={(e) => setEditFamily(e.target.value)}
              />
              <div>
                <Input
                  id="edit_product_industry"
                  label="Industry"
                  list={industrySuggestions.length > 0 ? "product-edit-industries" : undefined}
                  maxLength={120}
                  value={editIndustry}
                  onChange={(e) => setEditIndustry(e.target.value)}
                />
                {industrySuggestions.length > 0 && (
                  <datalist id="product-edit-industries">
                    {industrySuggestions.map((ind) => (
                      <option key={ind} value={ind} />
                    ))}
                  </datalist>
                )}
              </div>
            </div>
            <Textarea
              id="edit_product_description"
              label="Description"
              rows={3}
              value={editDescription}
              onChange={(e) => setEditDescription(e.target.value)}
            />
          </section>

          <ProductSpecificationEditor
            categoryId={product.category.id}
            specifications={specs}
            values={specValues}
            errors={specErrors}
            accessToken={auth.accessToken}
            onChange={(specId, val) => {
              setSpecValues((prev) => ({ ...prev, [specId]: val }));
              setSpecErrors((prev) => {
                if (!prev[specId]) return prev;
                const next = { ...prev };
                delete next[specId];
                return next;
              });
            }}
            onSpecificationCreated={(created) => {
              setSpecs((prev) => [...prev, created]);
            }}
            onSpecificationDeleted={(deletedId) => {
              setSpecs((prev) => prev.filter((s) => s.id !== deletedId));
              setSpecValues((prev) => {
                const next = { ...prev };
                delete next[deletedId];
                return next;
              });
              setSpecErrors((prev) => {
                const next = { ...prev };
                delete next[deletedId];
                return next;
              });
            }}
          />

          {editError && (
            <p role="alert" className="text-sm text-danger">
              {editError}
            </p>
          )}

          <div className="flex gap-2">
            <Button type="submit" disabled={savingEdit}>
              {savingEdit ? "Saving…" : "Save changes"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                hydrateEditFields(product);
                setEditing(false);
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <>
          <section className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded-lg border border-border bg-canvas p-4">
              <h2 className="text-xs font-medium uppercase tracking-wide text-ink-muted">Category</h2>
              <p className="mt-1 text-sm font-medium text-ink">{product.category.name}</p>
            </div>
            <div className="rounded-lg border border-border bg-canvas p-4">
              <h2 className="text-xs font-medium uppercase tracking-wide text-ink-muted">Created</h2>
              <p className="mt-1 text-sm text-ink">{createdLabel ?? product.created_at}</p>
            </div>
            <div className="rounded-lg border border-border bg-canvas p-4">
              <h2 className="text-xs font-medium uppercase tracking-wide text-ink-muted">Last updated</h2>
              <p className="mt-1 text-sm text-ink">{updatedLabel ?? product.updated_at}</p>
            </div>
          </section>

          {product.description && (
            <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
              <h2 className="text-sm font-semibold text-ink">Description</h2>
              <p className="mt-1.5 text-sm text-ink-muted">{product.description}</p>
            </section>
          )}

          <section className="mt-6">
            <h2 className="text-sm font-semibold text-ink">Specifications</h2>
            {product.attributes.length === 0 ? (
              <p className="mt-2 rounded-lg border border-border bg-canvas p-4 text-sm text-ink-muted">
                No specification attributes recorded yet. Click &ldquo;Edit product&rdquo; to set values.
              </p>
            ) : (
              <div className="mt-2 rounded-lg border border-border bg-canvas">
                {product.attributes.map((attr, i) => (
                  <div
                    key={attr.specification_id}
                    className={`flex items-center justify-between px-4 py-2.5 text-sm ${
                      i > 0 ? "border-t border-border" : ""
                    }`}
                  >
                    <span className="text-ink-muted">{attr.specification_name}</span>
                    <span className="font-medium text-ink">
                      {attr.value}
                      {attr.unit ? ` ${attr.unit}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <section className="mt-8 border-t border-border pt-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">
              Offered by {offerings?.length ?? "…"} compan{offerings?.length === 1 ? "y" : "ies"}
            </h2>
            <p className="mt-1 text-xs text-ink-muted">
              One Product, many Companies — manufacturer, supplier, and distributor roles belong to each Offering
              relationship, not globally to the company.
            </p>
          </div>
          {myCompanies.length > 0 && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                setOfferingError(null);
                setShowAddOffering((prev) => !prev);
              }}
            >
              <Plus size={14} aria-hidden />
              {showAddOffering ? "Close offering form" : "Add company offering"}
            </Button>
          )}
        </div>

        {offeringSuccess && (
          <p role="status" className="mt-3 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
            {offeringSuccess}
          </p>
        )}

        {showAddOffering && myCompanies.length > 0 && (
          <form
            onSubmit={handleCreateOffering}
            className="mt-4 space-y-4 rounded-lg border border-border-strong bg-surface p-4"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Associate Company with {product.name}
            </h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Select
                id="offering_company_id"
                label="Company *"
                value={offeringCompanyId}
                onChange={(e) => setOfferingCompanyId(e.target.value)}
              >
                {myCompanies.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
              <Select
                id="offering_role"
                label="Offering role *"
                value={offeringRole}
                onChange={(e) => setOfferingRole(e.target.value as OfferingRole)}
              >
                {OFFERING_ROLES.map((role) => (
                  <option key={role} value={role}>
                    {OFFERING_ROLE_LABELS[role]}
                  </option>
                ))}
              </Select>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
              <Input
                id="offering_moq"
                label="MOQ"
                maxLength={120}
                placeholder="e.g. 5 units"
                value={offeringMoq}
                onChange={(e) => setOfferingMoq(e.target.value)}
              />
              <Input
                id="offering_lead_time"
                label="Lead time"
                maxLength={120}
                placeholder="e.g. 2-3 weeks"
                value={offeringLeadTime}
                onChange={(e) => setOfferingLeadTime(e.target.value)}
              />
              <Input
                id="offering_capacity"
                label="Capacity"
                maxLength={120}
                placeholder="e.g. 200/month"
                value={offeringCapacity}
                onChange={(e) => setOfferingCapacity(e.target.value)}
              />
              <Input
                id="offering_country"
                label="Country coverage"
                maxLength={120}
                placeholder="e.g. India"
                value={offeringCountry}
                onChange={(e) => setOfferingCountry(e.target.value)}
              />
            </div>
            {offeringError && (
              <p role="alert" className="text-sm text-danger">
                {offeringError}
              </p>
            )}
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={offeringSaving}>
                {offeringSaving ? "Creating offering…" : "Create offering"}
              </Button>
              <Button type="button" variant="ghost" size="sm" onClick={() => setShowAddOffering(false)}>
                Cancel
              </Button>
            </div>
          </form>
        )}

        <div className="mt-3 flex flex-col gap-2">
          {offerings === null && <div className="h-14 animate-pulse rounded-lg border border-border bg-surface" />}
          {offerings?.map((offering) => (
            <div
              key={offering.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-canvas p-4"
            >
              <div className="flex min-w-0 items-center gap-3">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-accent-subtle text-accent">
                  <Building2 size={16} aria-hidden />
                </div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/products/${product.id}/offerings/${offering.id}`}
                      className="truncate text-sm font-medium text-ink hover:text-accent"
                    >
                      {offering.company.name}
                    </Link>
                    <Badge variant="accent">{OFFERING_ROLE_LABELS[offering.role] ?? offering.role}</Badge>
                    <Badge variant={offering.status === "active" ? "success" : "neutral"}>
                      {offering.status.toUpperCase()}
                    </Badge>
                  </div>
                  <p className="mt-0.5 truncate text-xs text-ink-muted">
                    {[
                      offering.moq && `MOQ: ${offering.moq}`,
                      offering.lead_time && `Lead time: ${offering.lead_time}`,
                      offering.capacity && `Capacity: ${offering.capacity}`,
                      offering.country && `Country: ${offering.country}`,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "Commercial terms not specified"}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Button asChild variant="secondary" size="sm">
                  <Link href={`/products/${product.id}/offerings/${offering.id}`}>Manage offering</Link>
                </Button>
                <Button asChild variant="ghost" size="sm">
                  <Link href={`/companies/${offering.company.id}/offerings`}>Company offerings</Link>
                </Button>
              </div>
            </div>
          ))}
          {offerings !== null && offerings.length === 0 && (
            <p className="rounded-lg border border-border bg-canvas p-4 text-sm text-ink-muted">
              No companies offer this product yet.
            </p>
          )}
        </div>
      </section>
    </main>
  );
}
