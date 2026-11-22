"use client";

import type { CompanyRole, Offering, OfferingRole, OfferingStatus } from "@platform/shared-types";
import { Building2, CheckCircle2, Edit3, HelpCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import {
  deleteOffering,
  OFFERING_ROLE_LABELS,
  OFFERING_ROLES,
  updateOffering,
} from "@/lib/offerings";
import { getOffering } from "@/lib/products";

function Row({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="flex items-center justify-between border-b border-border py-2.5 last:border-b-0">
      <span className="text-sm text-ink-muted">{label}</span>
      <span className="text-sm font-medium text-ink">{value && value.length > 0 ? value : "Not specified"}</span>
    </div>
  );
}

/**
 * Offering Detail & Lifecycle Management — Phase 2 (Milestone 2).
 * Company roles (editor/admin/owner) can edit commercial terms, update role
 * for this product, deactivate/reactivate, or delete the offering.
 */
export default function OfferingDetailPage() {
  const params = useParams<{ id: string; offeringId: string }>();
  const auth = useRequireAuth(`/products/${params.id}/offerings/${params.offeringId}`);
  const router = useRouter();

  const [offering, setOffering] = useState<Offering | null>(null);
  const [companyRole, setCompanyRole] = useState<CompanyRole | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [editing, setEditing] = useState(false);
  const [role, setRole] = useState<OfferingRole>("manufacturer");
  const [moq, setMoq] = useState("");
  const [leadTime, setLeadTime] = useState("");
  const [capacity, setCapacity] = useState("");
  const [country, setCountry] = useState("");
  const [status, setStatus] = useState<OfferingStatus>("active");
  const [saving, setSaving] = useState(false);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [confirmDeactivate, setConfirmDeactivate] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const hydrateForm = useCallback((item: Offering) => {
    setRole(item.role);
    setMoq(item.moq ?? "");
    setLeadTime(item.lead_time ?? "");
    setCapacity(item.capacity ?? "");
    setCountry(item.country ?? "");
    setStatus(item.status);
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    const res = await getOffering(params.id, params.offeringId);
    if (!res.success) {
      setError(res.error.message);
      setLoading(false);
      return;
    }

    setOffering(res.data);
    hydrateForm(res.data);

    if (auth.accessToken) {
      const companyRes = await getCompany(res.data.company.id, auth.accessToken);
      if (companyRes.success) {
        setCompanyRole(companyRes.data.my_role);
      } else {
        setCompanyRole(null);
      }
    }

    setLoading(false);
  }, [auth.accessToken, hydrateForm, params.id, params.offeringId]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      loadData();
    }
  }, [auth.status, loadData]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  if (error || !offering) {
    return (
      <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6">
        <p role="alert" className="text-sm text-danger">
          {error ?? "Offering not found."}
        </p>
        <Link href={`/products/${params.id}`} className="mt-2 inline-block text-sm text-accent hover:text-accent-hover">
          &larr; Back to product
        </Link>
      </main>
    );
  }

  const canEdit = companyRole === "owner" || companyRole === "admin" || companyRole === "editor";

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !offering || !canEdit) return;
    setSaving(true);
    setMutationError(null);
    setFeedback(null);

    const res = await updateOffering(
      offering.company.id,
      offering.id,
      {
        role,
        moq: moq.trim(),
        lead_time: leadTime.trim(),
        capacity: capacity.trim(),
        country: country.trim(),
        status,
      },
      auth.accessToken
    );

    setSaving(false);

    if (!res.success) {
      setMutationError(res.error.message);
      return;
    }

    setOffering(res.data);
    hydrateForm(res.data);
    setEditing(false);
    setFeedback("Offering updated.");
  }

  async function handleToggleStatus(targetStatus: OfferingStatus) {
    if (!auth.accessToken || !offering || !canEdit) return;
    setSaving(true);
    setMutationError(null);
    setFeedback(null);

    const res = await updateOffering(
      offering.company.id,
      offering.id,
      { status: targetStatus },
      auth.accessToken
    );

    setSaving(false);
    setConfirmDeactivate(false);

    if (!res.success) {
      setMutationError(res.error.message);
      return;
    }

    setOffering(res.data);
    hydrateForm(res.data);
    setFeedback(targetStatus === "inactive" ? "Offering deactivated." : "Offering reactivated.");
  }

  async function handleDelete() {
    if (!auth.accessToken || !offering || !canEdit) return;
    setDeleting(true);
    setMutationError(null);

    const res = await deleteOffering(offering.company.id, offering.id, auth.accessToken);
    setDeleting(false);

    if (!res.success) {
      setMutationError(res.error.message);
      return;
    }

    router.push(`/products/${params.id}`);
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href={`/products/${params.id}`} className="text-sm text-accent hover:text-accent-hover">
          &larr; {offering.product.name}
        </Link>
        <Link
          href={`/companies/${offering.company.id}/offerings`}
          className="text-sm text-accent hover:text-accent-hover"
        >
          View all {offering.company.name} offerings &rarr;
        </Link>
      </div>

      <div className="mt-4 flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-4">
          <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-lg bg-accent-subtle text-accent">
            <Building2 size={26} aria-hidden />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-display text-xl font-semibold text-ink">{offering.company.name}</h1>
              <Badge variant={offering.status === "active" ? "success" : "neutral"}>
                {offering.status.toUpperCase()}
              </Badge>
            </div>
            <p className="mt-1 text-sm text-ink-muted">
              {OFFERING_ROLE_LABELS[offering.role] ?? offering.role} of {offering.product.name}
            </p>
          </div>
        </div>

        {canEdit && (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                setMutationError(null);
                setEditing((prev) => !prev);
              }}
            >
              <Edit3 size={14} aria-hidden />
              {editing ? "Cancel edit" : "Edit offering"}
            </Button>
            {offering.status === "active" ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setConfirmDeactivate(true)}
              >
                Deactivate
              </Button>
            ) : (
              <Button
                type="button"
                variant="primary"
                size="sm"
                disabled={saving}
                onClick={() => handleToggleStatus("active")}
              >
                Reactivate
              </Button>
            )}
          </div>
        )}
      </div>

      <div className="mt-4 flex items-center gap-2 text-sm">
        {offering.verification_status === "verified" ? (
          <CheckCircle2 size={14} className="text-success" aria-hidden />
        ) : (
          <HelpCircle size={14} className="text-ink-faint" aria-hidden />
        )}
        <span className={offering.verification_status === "verified" ? "text-success" : "text-ink-muted"}>
          {offering.verification_status === "verified" ? "Offering verified" : "Offering not yet verified"}
        </span>
      </div>

      {feedback && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {feedback}
        </p>
      )}
      {mutationError && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {mutationError}
        </p>
      )}

      {confirmDeactivate && (
        <div
          role="region"
          aria-label="Confirm deactivate offering"
          className="mt-4 rounded-lg border border-border-strong bg-surface p-4"
        >
          <p className="text-sm font-semibold text-ink">Confirm offering deactivation</p>
          <p className="mt-1 text-xs text-ink-muted">
            Deactivating marks {offering.company.name}&apos;s offering as <code className="font-mono">inactive</code>{" "}
            so buyers stop matching it. You can reactivate it at any time.
          </p>
          <div className="mt-3 flex gap-2">
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={saving}
              onClick={() => handleToggleStatus("inactive")}
            >
              {saving ? "Deactivating…" : "Confirm deactivate"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={saving}
              onClick={() => setConfirmDeactivate(false)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {editing && canEdit ? (
        <form onSubmit={handleSave} className="mt-6 space-y-4 rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Edit Offering Terms</h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Select
              id="edit_offering_role"
              label="Role for this product"
              value={role}
              onChange={(e) => setRole(e.target.value as OfferingRole)}
            >
              {OFFERING_ROLES.map((r) => (
                <option key={r} value={r}>
                  {OFFERING_ROLE_LABELS[r]}
                </option>
              ))}
            </Select>
            <Select
              id="edit_offering_status"
              label="Status"
              value={status}
              onChange={(e) => setStatus(e.target.value as OfferingStatus)}
            >
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </Select>
            <Input id="edit_offering_moq" label="MOQ" maxLength={120} value={moq} onChange={(e) => setMoq(e.target.value)} />
            <Input
              id="edit_offering_lead_time"
              label="Lead time"
              maxLength={120}
              value={leadTime}
              onChange={(e) => setLeadTime(e.target.value)}
            />
            <Input
              id="edit_offering_capacity"
              label="Capacity"
              maxLength={120}
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
            />
            <Input
              id="edit_offering_country"
              label="Country"
              maxLength={120}
              value={country}
              onChange={(e) => setCountry(e.target.value)}
            />
          </div>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={saving}>
              {saving ? "Saving…" : "Save changes"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                hydrateForm(offering);
                setEditing(false);
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <div className="mt-6 rounded-lg border border-border bg-canvas px-4">
          <Row label="Role" value={OFFERING_ROLE_LABELS[offering.role] ?? offering.role} />
          <Row label="MOQ" value={offering.moq} />
          <Row label="Lead time" value={offering.lead_time} />
          <Row label="Capacity" value={offering.capacity} />
          <Row label="Country" value={offering.country} />
          <Row label="Status" value={offering.status} />
        </div>
      )}

      {canEdit && (
        <div className="mt-6 border-t border-border pt-4">
          {!confirmDelete ? (
            <Button type="button" variant="danger" size="sm" onClick={() => setConfirmDelete(true)}>
              Delete offering
            </Button>
          ) : (
            <div className="rounded-lg border border-danger bg-canvas p-4">
              <p className="text-sm text-ink">
                Permanently remove <strong>{offering.company.name}</strong>&apos;s offering for{" "}
                <strong>{offering.product.name}</strong>?
              </p>
              <div className="mt-3 flex gap-2">
                <Button type="button" variant="danger" size="sm" disabled={deleting} onClick={handleDelete}>
                  {deleting ? "Deleting…" : "Confirm delete"}
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {!canEdit && (
        <p className="mt-4 text-xs text-ink-muted">
          You have view-only access to this offering (requires Editor, Admin, or Owner role on{" "}
          {offering.company.name}).
        </p>
      )}

      <p className="mt-4 text-xs text-ink-faint">
        This data belongs to {offering.company.name}&apos;s offering — not to the Product itself. Other companies
        offering the same product have independent roles, MOQ, lead time, and commercial terms.
      </p>
    </main>
  );
}
