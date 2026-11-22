"use client";

import type {
  CompanyDetail,
  Offering,
  OfferingRole,
  OfferingStatus,
  ProductSearchResult,
  ProductStatus,
} from "@platform/shared-types";
import { Edit3, Package, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { CompanySubNav } from "@/components/company/CompanySubNav";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import {
  createOffering,
  listOfferingsForCompany,
  OFFERING_ROLE_LABELS,
  OFFERING_ROLES,
  updateOffering,
  deleteOffering,
  type CompanyOfferingsListResult,
} from "@/lib/offerings";
import { getProduct, searchProducts } from "@/lib/products";

/**
 * Company Offering Management — Phase 2 (Milestone 2).
 * Critical domain rule: manufacturer/supplier/distributor roles belong strictly
 * to the Offering relationship between this Company and a specific Product.
 */
export default function CompanyOfferingsPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/offerings`);

  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [offeringsData, setOfferingsData] = useState<CompanyOfferingsListResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [searchTerm, setSearchTerm] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [page, setPage] = useState(1);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [productQuery, setProductQuery] = useState("");
  const [productStatusQuery, setProductStatusQuery] = useState<"" | ProductStatus>("");
  const [productChoices, setProductChoices] = useState<ProductSearchResult[]>([]);
  const [searchingProducts, setSearchingProducts] = useState(false);
  const [selectedProductId, setSelectedProductId] = useState("");
  const [customProductId, setCustomProductId] = useState("");
  const [createRole, setCreateRole] = useState<OfferingRole>("manufacturer");
  const [createMoq, setCreateMoq] = useState("");
  const [createLeadTime, setCreateLeadTime] = useState("");
  const [createCapacity, setCreateCapacity] = useState("");
  const [createCountry, setCreateCountry] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editRole, setEditRole] = useState<OfferingRole>("manufacturer");
  const [editMoq, setEditMoq] = useState("");
  const [editLeadTime, setEditLeadTime] = useState("");
  const [editCapacity, setEditCapacity] = useState("");
  const [editCountry, setEditCountry] = useState("");
  const [editStatus, setEditStatus] = useState<OfferingStatus>("active");
  const [savingEdit, setSavingEdit] = useState(false);

  const [confirmDeactivateId, setConfirmDeactivateId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const isPlatformAdmin = auth.user?.role === "admin";

  const loadData = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);

    const [companyRes, offeringsRes, initialProductsRes] = await Promise.all([
      getCompany(params.id, auth.accessToken),
      listOfferingsForCompany(params.id, {
        accessToken: auth.accessToken,
        isPlatformAdmin,
        params: { page: 1, page_size: 20 },
      }),
      searchProducts({ page: 1, page_size: 20 }),
    ]);

    if (!companyRes.success) {
      setError(companyRes.error.message);
      setLoading(false);
      return;
    }

    setCompany(companyRes.data);

    if (offeringsRes.success) {
      setOfferingsData(offeringsRes.data);
      setPage(offeringsRes.data.page ?? 1);
    } else {
      setError(offeringsRes.error.message);
    }

    if (initialProductsRes.success) {
      setProductChoices(initialProductsRes.data.items);
      if (initialProductsRes.data.items.length > 0) {
        setSelectedProductId((prev) => prev || initialProductsRes.data.items[0]!.id);
      }
    }

    setLoading(false);
  }, [auth.accessToken, isPlatformAdmin, params.id]);

  async function refreshOfferingsPage(nextPage: number, nextRole = roleFilter, nextStatus = statusFilter) {
    if (!auth.accessToken) return;
    setError(null);
    const res = await listOfferingsForCompany(params.id, {
      accessToken: auth.accessToken,
      isPlatformAdmin,
      params: {
        page: nextPage,
        page_size: 20,
        ...(nextRole !== "all" ? { role: nextRole as OfferingRole } : {}),
        ...(nextStatus !== "all" ? { status: nextStatus as OfferingStatus } : {}),
      },
    });
    if (res.success) {
      setOfferingsData(res.data);
      setPage(res.data.page ?? nextPage);
    } else {
      setError(res.error.message);
    }
  }

  useEffect(() => {
    if (auth.status === "authenticated") {
      loadData();
    }
  }, [auth.status, loadData]);

  const filteredOfferings = useMemo(() => {
    const items = offeringsData?.items ?? [];
    const q = searchTerm.trim().toLowerCase();
    return items.filter((item) => {
      if (roleFilter !== "all" && item.role !== roleFilter) return false;
      if (statusFilter !== "all" && item.status !== statusFilter) return false;
      if (!q) return true;
      return (
        item.product.name.toLowerCase().includes(q) ||
        (item.country ?? "").toLowerCase().includes(q) ||
        (item.moq ?? "").toLowerCase().includes(q)
      );
    });
  }, [offeringsData, roleFilter, searchTerm, statusFilter]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  if (!company) {
    return (
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        <p role="alert" className="text-sm text-danger">
          {error ?? "Company not found."}
        </p>
        <Link href="/companies" className="mt-2 inline-block text-sm text-accent hover:text-accent-hover">
          &larr; Back to companies
        </Link>
      </main>
    );
  }

  const canEdit = company.my_role === "owner" || company.my_role === "admin" || company.my_role === "editor";

  async function handleSearchCatalogProducts() {
    setSearchingProducts(true);
    const res = await searchProducts({
      name: productQuery.trim() || undefined,
      ...(productStatusQuery ? { status: productStatusQuery } : {}),
      page: 1,
      page_size: 20,
    });
    setSearchingProducts(false);
    if (res.success) {
      setProductChoices(res.data.items);
      if (res.data.items.length > 0) {
        setSelectedProductId(res.data.items[0]!.id);
      }
    }
  }

  async function handleCreateOffering(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !canEdit) return;

    const targetProductId = customProductId.trim() || selectedProductId;
    if (!targetProductId) {
      setCreateError("Select a canonical product or enter a Product UUID.");
      return;
    }

    setCreating(true);
    setCreateError(null);
    setFeedback(null);

    if (customProductId.trim()) {
      const checkRes = await getProduct(targetProductId);
      if (!checkRes.success) {
        setCreating(false);
        setCreateError(checkRes.error.message);
        return;
      }
    }

    const res = await createOffering(
      params.id,
      {
        product_id: targetProductId,
        role: createRole,
        moq: createMoq.trim() || null,
        lead_time: createLeadTime.trim() || null,
        capacity: createCapacity.trim() || null,
        country: createCountry.trim() || null,
      },
      auth.accessToken
    );

    setCreating(false);

    if (!res.success) {
      setCreateError(res.error.message);
      return;
    }

    setOfferingsData((prev) => {
      const nextItems = [res.data, ...(prev?.items ?? []).filter((o) => o.id !== res.data.id)];
      return {
        items: nextItems,
        total: (prev?.total ?? 0) + 1,
        page: prev?.page ?? 1,
        page_size: prev?.page_size ?? 20,
        total_pages: prev?.total_pages ?? 1,
        source: prev?.source ?? "company_api",
        truncated: prev?.truncated ?? false,
      };
    });
    setCustomProductId("");
    setCreateMoq("");
    setCreateLeadTime("");
    setCreateCapacity("");
    setCreateCountry("");
    setShowCreateForm(false);
    setFeedback(`Added ${OFFERING_ROLE_LABELS[res.data.role]} offering for ${res.data.product.name}.`);
  }

  function startEdit(offering: Offering) {
    setEditingId(offering.id);
    setEditRole(offering.role);
    setEditMoq(offering.moq ?? "");
    setEditLeadTime(offering.lead_time ?? "");
    setEditCapacity(offering.capacity ?? "");
    setEditCountry(offering.country ?? "");
    setEditStatus(offering.status);
    setConfirmDeactivateId(null);
    setConfirmDeleteId(null);
  }

  async function handleSaveEdit(offeringId: string) {
    if (!auth.accessToken || !canEdit) return;
    setSavingEdit(true);
    setError(null);
    setFeedback(null);

    const res = await updateOffering(
      params.id,
      offeringId,
      {
        role: editRole,
        moq: editMoq.trim(),
        lead_time: editLeadTime.trim(),
        capacity: editCapacity.trim(),
        country: editCountry.trim(),
        status: editStatus,
      },
      auth.accessToken
    );

    setSavingEdit(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setOfferingsData((prev) =>
      prev
        ? { ...prev, items: prev.items.map((o) => (o.id === offeringId ? res.data : o)) }
        : prev
    );
    setEditingId(null);
    setFeedback(`Updated offering for ${res.data.product.name}.`);
  }

  async function handleStatusToggle(offering: Offering, nextStatus: OfferingStatus) {
    if (!auth.accessToken || !canEdit) return;
    setBusyId(offering.id);
    setError(null);
    setFeedback(null);

    const res = await updateOffering(
      params.id,
      offering.id,
      { status: nextStatus },
      auth.accessToken
    );

    setBusyId(null);
    setConfirmDeactivateId(null);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setOfferingsData((prev) =>
      prev
        ? { ...prev, items: prev.items.map((o) => (o.id === offering.id ? res.data : o)) }
        : prev
    );
    setFeedback(
      nextStatus === "inactive"
        ? `Deactivated offering for ${offering.product.name}.`
        : `Reactivated offering for ${offering.product.name}.`
    );
  }

  async function handleDelete(offering: Offering) {
    if (!auth.accessToken || !canEdit) return;
    setBusyId(offering.id);
    setError(null);
    setFeedback(null);

    const res = await deleteOffering(params.id, offering.id, auth.accessToken);
    setBusyId(null);
    setConfirmDeleteId(null);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setOfferingsData((prev) =>
      prev ? { ...prev, items: prev.items.filter((o) => o.id !== offering.id) } : prev
    );
    setFeedback(`Removed offering for ${offering.product.name}.`);
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <CompanySubNav companyId={params.id} activeSection="offerings" />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">
            {company.name} — Offerings
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Associate this company with canonical products. Roles such as Manufacturer, Supplier, or Distributor
            belong strictly to each <strong className="text-ink">Offering</strong> relationship rather than globally to
            the company.
          </p>
        </div>

        {canEdit && (
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setCreateError(null);
              setShowCreateForm((prev) => !prev);
            }}
          >
            <Plus size={15} aria-hidden />
            {showCreateForm ? "Close form" : "Add offering"}
          </Button>
        )}
      </div>

      {!canEdit && (
        <p className="mt-4 rounded-md border border-border bg-surface px-4 py-3 text-sm text-ink-muted">
          You have view-only access to this company&apos;s offerings (Editor, Admin, or Owner role required to modify).
        </p>
      )}

      {feedback && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {feedback}
        </p>
      )}

      {error && (
        <div role="alert" className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3">
          <p className="text-sm text-danger">{error}</p>
          <Button type="button" variant="secondary" size="sm" onClick={loadData}>
            Retry
          </Button>
        </div>
      )}

      {showCreateForm && canEdit && (
        <form
          onSubmit={handleCreateOffering}
          className="mt-6 space-y-4 rounded-lg border border-border-strong bg-canvas p-5"
        >
          <h2 className="text-sm font-semibold text-ink">Create Company Offering</h2>

          <div className="flex flex-wrap items-end gap-2">
            <Input
              id="offering_product_search"
              label="Search catalog products"
              className="w-64"
              placeholder="Filter catalog products…"
              value={productQuery}
              onChange={(e) => setProductQuery(e.target.value)}
            />
            <Select
              id="offering_product_status"
              label="Catalog status"
              value={productStatusQuery}
              onChange={(e) => setProductStatusQuery(e.target.value as "" | ProductStatus)}
            >
              <option value="">Published</option>
              <option value="draft">Draft</option>
              <option value="archived">Archived</option>
            </Select>
            <Button
              type="button"
              variant="secondary"
              disabled={searchingProducts}
              onClick={handleSearchCatalogProducts}
            >
              <Search size={14} aria-hidden />
              {searchingProducts ? "Searching…" : "Find products"}
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Select
              id="create_offering_product_id"
              label="Select canonical product"
              value={selectedProductId}
              onChange={(e) => setSelectedProductId(e.target.value)}
            >
              <option value="">Select a product…</option>
              {productChoices.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.industry ? ` (${p.industry})` : ""}
                </option>
              ))}
            </Select>

            <Input
              id="create_offering_custom_product_id"
              label="Or enter Product UUID (for draft products)"
              className="font-mono"
              placeholder="Optional UUID overrides selection above"
              value={customProductId}
              onChange={(e) => setCustomProductId(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-5">
            <Select
              id="create_offering_role"
              label="Role *"
              value={createRole}
              onChange={(e) => setCreateRole(e.target.value as OfferingRole)}
            >
              {OFFERING_ROLES.map((r) => (
                <option key={r} value={r}>
                  {OFFERING_ROLE_LABELS[r]}
                </option>
              ))}
            </Select>
            <Input
              id="create_offering_moq"
              label="MOQ"
              maxLength={120}
              placeholder="e.g. 10 units"
              value={createMoq}
              onChange={(e) => setCreateMoq(e.target.value)}
            />
            <Input
              id="create_offering_lead_time"
              label="Lead time"
              maxLength={120}
              placeholder="e.g. 3 weeks"
              value={createLeadTime}
              onChange={(e) => setCreateLeadTime(e.target.value)}
            />
            <Input
              id="create_offering_capacity"
              label="Capacity"
              maxLength={120}
              placeholder="e.g. 500/mo"
              value={createCapacity}
              onChange={(e) => setCreateCapacity(e.target.value)}
            />
            <Input
              id="create_offering_country"
              label="Country coverage"
              maxLength={120}
              placeholder="e.g. India"
              value={createCountry}
              onChange={(e) => setCreateCountry(e.target.value)}
            />
          </div>

          {createError && (
            <p role="alert" className="text-sm text-danger">
              {createError}
            </p>
          )}

          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={creating}>
              {creating ? "Creating offering…" : "Create offering"}
            </Button>
            <Button type="button" variant="secondary" size="sm" onClick={() => setShowCreateForm(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      <section className="mt-6 grid grid-cols-1 gap-4 rounded-lg border border-border bg-canvas p-4 sm:grid-cols-3">
        <Input
          id="filter_offerings_search"
          label="Search offerings"
          placeholder="Product, country, or MOQ…"
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
        />
        <Select
          id="filter_offerings_role"
          label="Role"
          value={roleFilter}
          onChange={(e) => setRoleFilter(e.target.value)}
        >
          <option value="all">All roles</option>
          {OFFERING_ROLES.map((r) => (
            <option key={r} value={r}>
              {OFFERING_ROLE_LABELS[r]}
            </option>
          ))}
        </Select>
        <Select
          id="filter_offerings_status"
          label="Status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="all">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </Select>
      </section>

      {offeringsData && filteredOfferings.length === 0 && (
        <div className="mt-6 rounded-lg border border-border bg-canvas p-10 text-center">
          <p className="text-sm text-ink-muted">No offerings match the current filters.</p>
        </div>
      )}

      {filteredOfferings.length > 0 && (
        <div className="mt-6 space-y-3">
          {filteredOfferings.map((offering) => {
            const isEditing = editingId === offering.id;
            const isConfirmingDeactivate = confirmDeactivateId === offering.id;
            const isConfirmingDelete = confirmDeleteId === offering.id;
            const isBusy = busyId === offering.id;

            return (
              <article key={offering.id} className="rounded-lg border border-border bg-canvas p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-accent-subtle text-accent">
                      <Package size={18} aria-hidden />
                    </div>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={`/products/${offering.product.id}`}
                          className="text-sm font-semibold text-ink hover:text-accent"
                        >
                          {offering.product.name}
                        </Link>
                        <Badge variant="accent">{OFFERING_ROLE_LABELS[offering.role] ?? offering.role}</Badge>
                        <Badge variant={offering.status === "active" ? "success" : "neutral"}>
                          {offering.status.toUpperCase()}
                        </Badge>
                        <Badge variant={offering.verification_status === "verified" ? "success" : "neutral"}>
                          {offering.verification_status === "verified" ? "Verified" : "Unverified"}
                        </Badge>
                      </div>
                      <p className="mt-1 text-xs text-ink-muted">
                        {[
                          offering.moq && `MOQ: ${offering.moq}`,
                          offering.lead_time && `Lead time: ${offering.lead_time}`,
                          offering.capacity && `Capacity: ${offering.capacity}`,
                          offering.country && `Country: ${offering.country}`,
                        ]
                          .filter(Boolean)
                          .join(" · ") || "No commercial terms specified"}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <Button asChild variant="ghost" size="sm">
                      <Link href={`/products/${offering.product.id}/offerings/${offering.id}`}>Details</Link>
                    </Button>
                    {canEdit && !isEditing && (
                      <>
                        <Button type="button" variant="secondary" size="sm" onClick={() => startEdit(offering)}>
                          <Edit3 size={14} aria-hidden />
                          Edit
                        </Button>
                        {offering.status === "active" ? (
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => setConfirmDeactivateId(offering.id)}
                          >
                            Deactivate
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="primary"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleStatusToggle(offering, "active")}
                          >
                            Reactivate
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="danger"
                          size="sm"
                          disabled={isBusy}
                          onClick={() => setConfirmDeleteId(offering.id)}
                        >
                          Delete
                        </Button>
                      </>
                    )}
                  </div>
                </div>

                {isConfirmingDeactivate && (
                  <div className="mt-3 rounded-md border border-border-strong bg-surface p-3">
                    <p className="text-xs text-ink">
                      Deactivate <strong>{offering.product.name}</strong> offering?
                    </p>
                    <div className="mt-2 flex gap-2">
                      <Button
                        type="button"
                        variant="danger"
                        size="sm"
                        disabled={isBusy}
                        onClick={() => handleStatusToggle(offering, "inactive")}
                      >
                        Confirm deactivate
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => setConfirmDeactivateId(null)}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}

                {isConfirmingDelete && (
                  <div className="mt-3 rounded-md border border-danger bg-surface p-3">
                    <p className="text-xs text-ink">
                      Permanently remove this offering for <strong>{offering.product.name}</strong>?
                    </p>
                    <div className="mt-2 flex gap-2">
                      <Button
                        type="button"
                        variant="danger"
                        size="sm"
                        disabled={isBusy}
                        onClick={() => handleDelete(offering)}
                      >
                        Confirm delete
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => setConfirmDeleteId(null)}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}

                {isEditing && canEdit && (
                  <div className="mt-4 border-t border-border pt-4">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <Select
                        id={`inline-role-${offering.id}`}
                        label="Role"
                        value={editRole}
                        onChange={(e) => setEditRole(e.target.value as OfferingRole)}
                      >
                        {OFFERING_ROLES.map((r) => (
                          <option key={r} value={r}>
                            {OFFERING_ROLE_LABELS[r]}
                          </option>
                        ))}
                      </Select>
                      <Select
                        id={`inline-status-${offering.id}`}
                        label="Status"
                        value={editStatus}
                        onChange={(e) => setEditStatus(e.target.value as OfferingStatus)}
                      >
                        <option value="active">Active</option>
                        <option value="inactive">Inactive</option>
                      </Select>
                      <Input
                        id={`inline-moq-${offering.id}`}
                        label="MOQ"
                        value={editMoq}
                        onChange={(e) => setEditMoq(e.target.value)}
                      />
                      <Input
                        id={`inline-lead-${offering.id}`}
                        label="Lead time"
                        value={editLeadTime}
                        onChange={(e) => setEditLeadTime(e.target.value)}
                      />
                      <Input
                        id={`inline-capacity-${offering.id}`}
                        label="Capacity"
                        value={editCapacity}
                        onChange={(e) => setEditCapacity(e.target.value)}
                      />
                      <Input
                        id={`inline-country-${offering.id}`}
                        label="Country"
                        value={editCountry}
                        onChange={(e) => setEditCountry(e.target.value)}
                      />
                    </div>
                    <div className="mt-3 flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        disabled={savingEdit}
                        onClick={() => handleSaveEdit(offering.id)}
                      >
                        {savingEdit ? "Saving…" : "Save changes"}
                      </Button>
                      <Button type="button" variant="secondary" size="sm" onClick={() => setEditingId(null)}>
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {offeringsData && offeringsData.total_pages > 1 && (
        <div className="mt-6 flex items-center gap-3">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={page <= 1}
            onClick={() => refreshOfferingsPage(page - 1)}
          >
            Previous
          </Button>
          <span className="text-sm text-ink-muted">
            Page {page} of {offeringsData.total_pages} ({offeringsData.total} total)
          </span>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={page >= offeringsData.total_pages}
            onClick={() => refreshOfferingsPage(page + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </main>
  );
}
