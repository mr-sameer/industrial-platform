"use client";

import type { Capability, CompanyDetail } from "@platform/shared-types";
import { Award, CheckCircle2, Edit3, Factory as FactoryIcon, Info, Plus, ShieldCheck, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { CompanySubNav } from "@/components/company/CompanySubNav";
import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import {
  createGraphCapability,
  createGraphRelationship,
  deleteFactory,
  getCompanyGraphView,
  getFactory,
  listFactoryCapabilities,
  listFactoryCertifications,
  listFactoryRelationships,
  listGraphCapabilities,
  rejectGraphRelationship,
  updateFactory,
  verifyGraphRelationship,
  type FactoryCertification,
  type FactoryPublic,
  type GraphRelationshipCreateStatus,
  type GraphRelationshipPublic,
} from "@/lib/graph";
import {
  listCertifications,
  listMaterials,
  listProcesses,
  type CertificationTaxonomyItem,
  type TaxonomyItem,
} from "@/lib/taxonomy";
import { formatDisplayDateTime } from "@/lib/url-safety";

const REL_STATUS_VARIANT: Record<string, BadgeVariant> = {
  verified: "success",
  rejected: "danger",
  expired: "danger",
  observed: "warning",
  extracted: "info",
  claimed: "neutral",
  under_review: "warning",
};

/**
 * Factory Detail, CRUD, Factory-Level Capabilities (`subject_type: "factory"`),
 * Certifications & Company↔Factory Relationship Verification — Phase 3 / Milestone 2.
 */
export default function FactoryDetailPage() {
  const params = useParams<{ id: string; factoryId: string }>();
  const router = useRouter();
  const auth = useRequireAuth(`/companies/${params.id}/factories/${params.factoryId}`);

  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [factory, setFactory] = useState<FactoryPublic | null>(null);
  const [companyEdges, setCompanyEdges] = useState<GraphRelationshipPublic[]>([]);
  const [factoryEdges, setFactoryEdges] = useState<GraphRelationshipPublic[]>([]);
  const [factoryCapabilities, setFactoryCapabilities] = useState<Capability[]>([]);
  const [factoryCertifications, setFactoryCertifications] = useState<FactoryCertification[]>([]);
  const [controlledCapabilities, setControlledCapabilities] = useState<Capability[]>([]);

  const [processTaxonomy, setProcessTaxonomy] = useState<TaxonomyItem[]>([]);
  const [materialTaxonomy, setMaterialTaxonomy] = useState<TaxonomyItem[]>([]);
  const [certTaxonomy, setCertTaxonomy] = useState<CertificationTaxonomyItem[]>([]);
  const [taxonomyError, setTaxonomyError] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [editingFactory, setEditingFactory] = useState(false);
  const [editName, setEditName] = useState("");
  const [editCountry, setEditCountry] = useState("");
  const [editState, setEditState] = useState("");
  const [editCity, setEditCity] = useState("");
  const [savingFactory, setSavingFactory] = useState(false);
  const [confirmDeleteFactory, setConfirmDeleteFactory] = useState(false);
  const [deletingFactory, setDeletingFactory] = useState(false);

  const [relType, setRelType] = useState<"owns" | "operates">("operates");
  const [relStatus, setRelStatus] = useState<GraphRelationshipCreateStatus>("observed");
  const [addingRel, setAddingRel] = useState(false);

  const [selectedCapId, setSelectedCapId] = useState("");
  const [capRelStatus, setCapRelStatus] = useState<GraphRelationshipCreateStatus>("observed");
  const [addingCapRel, setAddingCapRel] = useState(false);
  const [taxonomySelection, setTaxonomySelection] = useState("");

  const [confirmVerifyId, setConfirmVerifyId] = useState<string | null>(null);
  const [rejectTargetId, setRejectTargetId] = useState<string | null>(null);
  const [rejectNote, setRejectNote] = useState("");
  const [busyRelId, setBusyRelId] = useState<string | null>(null);
  const [relError, setRelError] = useState<string | null>(null);

  const isPlatformAdmin = auth.user?.role === "admin";

  const hydrateEditFields = useCallback((fac: FactoryPublic) => {
    setEditName(fac.name);
    setEditCountry(fac.country ?? "");
    setEditState(fac.state ?? "");
    setEditCity(fac.city ?? "");
  }, []);

  const loadData = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);
    setTaxonomyError(null);

    if (!isPlatformAdmin) {
      setLoading(false);
      return;
    }

    const token = auth.accessToken;
    const [
      factoryRes,
      viewRes,
      companyRes,
      factoryRelsRes,
      factoryCapsRes,
      factoryCertsRes,
      graphCapsRes,
      processesSettled,
      materialsSettled,
      certsSettled,
    ] = await Promise.all([
      getFactory(params.factoryId, token),
      getCompanyGraphView(params.id, token),
      getCompany(params.id, token),
      typeof listFactoryRelationships === "function"
        ? listFactoryRelationships(params.factoryId, token)
        : Promise.resolve(null),
      typeof listFactoryCapabilities === "function"
        ? listFactoryCapabilities(params.factoryId, token)
        : Promise.resolve(null),
      typeof listFactoryCertifications === "function"
        ? listFactoryCertifications(params.factoryId, token)
        : Promise.resolve(null),
      typeof listGraphCapabilities === "function"
        ? listGraphCapabilities(token)
        : Promise.resolve(null),
      typeof listProcesses === "function"
        ? listProcesses({ page_size: 100 }).catch(() => null)
        : Promise.resolve(null),
      typeof listMaterials === "function"
        ? listMaterials({ page_size: 100 }).catch(() => null)
        : Promise.resolve(null),
      typeof listCertifications === "function"
        ? listCertifications({ page_size: 100 }).catch(() => null)
        : Promise.resolve(null),
    ]);

    if (!factoryRes.success) {
      setError(factoryRes.error.message);
      setLoading(false);
      return;
    }

    if (factoryRes.data.company_id !== params.id) {
      setError("Factory does not belong to the requested company.");
      setLoading(false);
      return;
    }

    setFactory(factoryRes.data);
    hydrateEditFields(factoryRes.data);
    if (companyRes.success) setCompany(companyRes.data);

    if (viewRes.success) {
      setCompanyEdges(
        viewRes.data.relationship_edges.filter(
          (edge) =>
            edge.subject_type === "company" &&
            edge.object_type === "factory" &&
            edge.factory_object_id === params.factoryId
        )
      );
    }

    if (factoryRelsRes && factoryRelsRes.success) {
      setFactoryEdges(
        factoryRelsRes.data.filter(
          (edge) =>
            edge.subject_type === "factory" && edge.factory_subject_id === params.factoryId
        )
      );
    }

    if (factoryCapsRes && factoryCapsRes.success) {
      setFactoryCapabilities(factoryCapsRes.data);
    }

    if (factoryCertsRes && factoryCertsRes.success) {
      setFactoryCertifications(factoryCertsRes.data);
    }

    if (graphCapsRes && graphCapsRes.success) {
      setControlledCapabilities(graphCapsRes.data);
      if (graphCapsRes.data.length > 0) {
        setSelectedCapId((prev) => prev || graphCapsRes.data[0]!.id);
      }
    }

    if (processesSettled?.success) setProcessTaxonomy(processesSettled.data.items);
    if (materialsSettled?.success) setMaterialTaxonomy(materialsSettled.data.items);
    if (certsSettled?.success) setCertTaxonomy(certsSettled.data.items);
    if (
      (processesSettled && !processesSettled.success) ||
      (materialsSettled && !materialsSettled.success) ||
      (certsSettled && !certsSettled.success)
    ) {
      setTaxonomyError("Some reference taxonomy options could not be loaded.");
    }

    setLoading(false);
  }, [auth.accessToken, hydrateEditFields, isPlatformAdmin, params.factoryId, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      loadData();
    }
  }, [auth.status, loadData]);

  const capabilityNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of controlledCapabilities) {
      map.set(c.id, c.name);
    }
    for (const c of factoryCapabilities) {
      map.set(c.id, c.name);
    }
    return map;
  }, [controlledCapabilities, factoryCapabilities]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  if (!isPlatformAdmin) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <CompanySubNav companyId={params.id} activeSection="factories" />
        <div role="alert" className="rounded-lg border border-border bg-canvas p-5 text-sm text-ink-muted">
          Platform Admin permissions are required to inspect or manage individual Factory records.
        </div>
      </main>
    );
  }

  if (error || !factory) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <CompanySubNav companyId={params.id} activeSection="factories" />
        <p role="alert" className="text-sm text-danger">
          {error ?? "Factory not found."}
        </p>
        <Link
          href={`/companies/${params.id}/factories`}
          className="mt-2 inline-block text-sm text-accent hover:text-accent-hover"
        >
          &larr; Back to factories
        </Link>
      </main>
    );
  }

  async function handleSaveFactory(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !factory || typeof updateFactory !== "function") return;
    const trimmedName = editName.trim();
    if (!trimmedName) {
      setRelError("Factory name is required.");
      return;
    }

    setSavingFactory(true);
    setRelError(null);
    setFeedback(null);

    const res = await updateFactory(
      factory.id,
      {
        company_id: factory.company_id,
        name: trimmedName,
        country: editCountry.trim() || null,
        state: editState.trim() || null,
        city: editCity.trim() || null,
      },
      auth.accessToken
    );

    setSavingFactory(false);

    if (!res.success) {
      setRelError(res.error.message);
      return;
    }

    setFactory(res.data);
    hydrateEditFields(res.data);
    setEditingFactory(false);
    setFeedback(`Updated factory "${res.data.name}".`);
  }

  async function handleDeleteFactory() {
    if (!auth.accessToken || !factory || typeof deleteFactory !== "function") return;
    setDeletingFactory(true);
    setRelError(null);
    setFeedback(null);

    const res = await deleteFactory(factory.id, auth.accessToken);
    setDeletingFactory(false);

    if (!res.success) {
      setConfirmDeleteFactory(false);
      setRelError(res.error.message);
      return;
    }

    router.push(`/companies/${params.id}/factories`);
  }

  async function handleAddCompanyRelationship(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !factory) return;
    setAddingRel(true);
    setRelError(null);
    setFeedback(null);

    const res = await createGraphRelationship(
      {
        subject_type: "company",
        company_subject_id: params.id,
        relationship_type: relType,
        object_type: "factory",
        factory_object_id: factory.id,
        status: relStatus,
        confidence: 0.8,
      },
      auth.accessToken
    );
    setAddingRel(false);

    if (!res.success) {
      setRelError(res.error.message);
      return;
    }

    setFeedback(`Recorded "${res.data.relationship_type}" relationship (${res.data.status}).`);
    await loadData();
  }

  async function handleAssociateFactoryCapability(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !factory || !selectedCapId) {
      setRelError("Select a capability to associate with this factory.");
      return;
    }

    setAddingCapRel(true);
    setRelError(null);
    setFeedback(null);

    const res = await createGraphRelationship(
      {
        subject_type: "factory",
        factory_subject_id: factory.id,
        relationship_type: "has_capability",
        object_type: "capability",
        capability_object_id: selectedCapId,
        status: capRelStatus,
        confidence: 0.85,
      },
      auth.accessToken
    );
    setAddingCapRel(false);

    if (!res.success) {
      setRelError(res.error.message);
      return;
    }

    const capName = capabilityNameById.get(selectedCapId) ?? selectedCapId;
    setFeedback(`Associated factory capability "${capName}" (${res.data.status}).`);
    await loadData();
  }

  async function handleAddCapabilityFromTaxonomy() {
    if (!auth.accessToken || !taxonomySelection || typeof createGraphCapability !== "function") return;
    setAddingCapRel(true);
    setRelError(null);
    const created = await createGraphCapability({ name: taxonomySelection }, auth.accessToken);
    setAddingCapRel(false);
    if (!created.success) {
      setRelError(created.error.message);
      return;
    }
    setControlledCapabilities((prev) =>
      prev.some((c) => c.id === created.data.id) ? prev : [...prev, created.data]
    );
    setSelectedCapId(created.data.id);
    setTaxonomySelection("");
    setFeedback(`Added "${created.data.name}" to controlled capabilities.`);
  }

  function applyEdgeUpdate(updated: GraphRelationshipPublic) {
    if (updated.subject_type === "factory") {
      setFactoryEdges((prev) => prev.map((edge) => (edge.id === updated.id ? updated : edge)));
    } else {
      setCompanyEdges((prev) => prev.map((edge) => (edge.id === updated.id ? updated : edge)));
    }
  }

  async function handleVerify(relId: string) {
    if (!auth.accessToken) return;
    setBusyRelId(relId);
    setRelError(null);
    setFeedback(null);

    const res = await verifyGraphRelationship(relId, auth.accessToken);
    setBusyRelId(null);
    setConfirmVerifyId(null);

    if (!res.success) {
      setRelError(res.error.message);
      return;
    }

    applyEdgeUpdate(res.data);
    setFeedback(
      res.data.subject_type === "factory"
        ? "Factory capability relationship verified."
        : "Factory relationship verified."
    );
  }

  async function handleReject(relId: string) {
    if (!auth.accessToken) return;
    const trimmed = rejectNote.trim();
    if (!trimmed) {
      setRelError("Provide a rejection note before rejecting this relationship.");
      return;
    }

    setBusyRelId(relId);
    setRelError(null);
    setFeedback(null);

    const res = await rejectGraphRelationship(relId, trimmed, auth.accessToken);
    setBusyRelId(null);

    if (!res.success) {
      setRelError(res.error.message);
      return;
    }

    setRejectTargetId(null);
    setRejectNote("");
    applyEdgeUpdate(res.data);
    setFeedback(
      res.data.subject_type === "factory"
        ? "Factory capability relationship rejected."
        : "Factory relationship rejected."
    );
  }

  const physicalLocation =
    [factory.city, factory.state, factory.country].filter(Boolean).join(", ") || "Not specified";
  const hqLocation = company
    ? [company.city, company.state, company.country].filter(Boolean).join(", ") || "Not set"
    : null;

  const factoryCapabilityEdges = factoryEdges.filter(
    (edge) => edge.relationship_type === "has_capability" && edge.object_type === "capability"
  );

  function renderRelationshipRow(edge: GraphRelationshipPublic, label: string) {
    const isVerified = edge.status === "verified";
    const isRejected = edge.status === "rejected";
    const isBusy = busyRelId === edge.id;

    return (
      <div key={edge.id} className="rounded-md border border-border bg-surface p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-ink">{label}</span>
            <Badge variant={REL_STATUS_VARIANT[edge.status] ?? "neutral"}>
              {edge.status.toUpperCase()}
            </Badge>
            <span className="font-mono text-xs text-ink-muted">
              Subject: {edge.subject_type} · Confidence: {Math.round(edge.confidence * 100)}%
            </span>
          </div>

          {!isVerified && !isRejected && (
            <div className="flex gap-2">
              <Button
                type="button"
                variant="primary"
                size="sm"
                disabled={isBusy}
                onClick={() => setConfirmVerifyId(edge.id)}
              >
                <CheckCircle2 size={14} aria-hidden />
                Verify
              </Button>
              <Button
                type="button"
                variant="danger"
                size="sm"
                disabled={isBusy}
                onClick={() => {
                  setRejectTargetId(edge.id);
                  setRelError(null);
                }}
              >
                <XCircle size={14} aria-hidden />
                Reject
              </Button>
            </div>
          )}
        </div>

        {edge.review_note && <p className="mt-2 text-xs text-danger">Note: {edge.review_note}</p>}

        {confirmVerifyId === edge.id && (
          <div className="mt-3 rounded border border-border-strong bg-canvas p-3">
            <p className="text-xs text-ink">Mark this {edge.subject_type} relationship as verified?</p>
            <div className="mt-2 flex gap-2">
              <Button type="button" size="sm" disabled={isBusy} onClick={() => handleVerify(edge.id)}>
                Confirm verify
              </Button>
              <Button type="button" variant="secondary" size="sm" onClick={() => setConfirmVerifyId(null)}>
                Cancel
              </Button>
            </div>
          </div>
        )}

        {rejectTargetId === edge.id && (
          <div className="mt-3 space-y-2 rounded border border-danger bg-canvas p-3">
            <Textarea
              id={`reject-note-${edge.id}`}
              label="Rejection reason *"
              rows={2}
              value={rejectNote}
              onChange={(e) => setRejectNote(e.target.value)}
            />
            <div className="flex gap-2">
              <Button type="button" variant="danger" size="sm" disabled={isBusy} onClick={() => handleReject(edge.id)}>
                Confirm reject
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => {
                  setRejectTargetId(null);
                  setRejectNote("");
                }}
              >
                Cancel
              </Button>
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <CompanySubNav companyId={params.id} activeSection="factories" />

      <Link
        href={`/companies/${params.id}/factories`}
        className="text-sm text-accent hover:text-accent-hover"
      >
        &larr; Back to factories
      </Link>

      <header className="mt-4 flex flex-wrap items-start justify-between gap-4 border-b border-border pb-5">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg bg-accent-subtle text-accent">
            <FactoryIcon size={22} aria-hidden />
          </div>
          <div>
            <h1 className="font-display text-xl font-semibold text-ink">{factory.name}</h1>
            <p className="mt-0.5 text-sm text-ink-muted">{physicalLocation}</p>
            <p className="mt-1 font-mono text-xs text-ink-faint">Factory ID: {factory.id}</p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              setEditingFactory((prev) => !prev);
              setRelError(null);
            }}
          >
            <Edit3 size={14} aria-hidden />
            {editingFactory ? "Cancel edit" : "Edit factory"}
          </Button>
          <Button
            type="button"
            variant="danger"
            size="sm"
            onClick={() => {
              setConfirmDeleteFactory(true);
              setRelError(null);
            }}
          >
            <Trash2 size={14} aria-hidden />
            Delete factory
          </Button>
        </div>
      </header>

      {confirmDeleteFactory && (
        <div
          role="region"
          aria-label="Confirm delete factory"
          className="mt-4 rounded-lg border border-danger bg-surface p-4"
        >
          <p className="text-sm font-semibold text-ink">Delete physical factory?</p>
          <p className="mt-1 text-xs text-ink-muted">
            Factories with existing graph relationships cannot be deleted until relationships are removed.
          </p>
          <div className="mt-3 flex gap-2">
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={deletingFactory}
              onClick={handleDeleteFactory}
            >
              {deletingFactory ? "Deleting…" : "Confirm delete factory"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={deletingFactory}
              onClick={() => setConfirmDeleteFactory(false)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {editingFactory && (
        <form
          onSubmit={handleSaveFactory}
          className="mt-6 space-y-4 rounded-lg border border-border-strong bg-canvas p-5"
        >
          <h2 className="text-sm font-semibold text-ink">Edit Factory Details</h2>
          <Input
            id="edit_factory_name"
            label="Factory name *"
            required
            maxLength={255}
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
          />
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Input
              id="edit_factory_country"
              label="Country"
              maxLength={120}
              value={editCountry}
              onChange={(e) => setEditCountry(e.target.value)}
            />
            <Input
              id="edit_factory_state"
              label="State / Region"
              maxLength={120}
              value={editState}
              onChange={(e) => setEditState(e.target.value)}
            />
            <Input
              id="edit_factory_city"
              label="City"
              maxLength={120}
              value={editCity}
              onChange={(e) => setEditCity(e.target.value)}
            />
          </div>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={savingFactory}>
              {savingFactory ? "Saving…" : "Save factory"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                hydrateEditFields(factory);
                setEditingFactory(false);
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      )}

      <section className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Physical Facility Location</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-ink-muted">Country</dt>
              <dd className="text-ink">{factory.country ?? "Not set"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-muted">State</dt>
              <dd className="text-ink">{factory.state ?? "Not set"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-muted">City</dt>
              <dd className="text-ink">{factory.city ?? "Not set"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-ink-muted">Created</dt>
              <dd className="text-xs text-ink-muted">
                {formatDisplayDateTime(factory.created_at) ?? factory.created_at}
              </dd>
            </div>
          </dl>
        </div>

        <div className="rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Associated Company</h2>
          {company ? (
            <div className="mt-3 space-y-2 text-sm">
              <p className="font-medium text-ink">{company.name}</p>
              <p className="text-xs text-ink-muted">Registered HQ: {hqLocation}</p>
              <p className="text-xs text-ink-muted">
                Factory-level <code className="font-mono">has_capability</code> relationships are stored independently
                of company-level capabilities at{" "}
                <Link href={`/companies/${params.id}/capabilities`} className="text-accent hover:text-accent-hover">
                  Company Capabilities
                </Link>
                .
              </p>
            </div>
          ) : (
            <p className="mt-3 font-mono text-xs text-ink-muted">{factory.company_id}</p>
          )}
        </div>
      </section>

      {feedback && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {feedback}
        </p>
      )}
      {relError && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {relError}
        </p>
      )}

      <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
          <ShieldCheck size={16} className="text-accent" aria-hidden />
          Factory Capabilities (Subject: Factory)
        </h2>
        <p className="mt-1 text-xs text-ink-muted">
          Capabilities bound directly to this physical plant (<code className="font-mono">subject_type=&quot;factory&quot;</code>
          ) remain distinct from Company-level capability claims and never auto-propagate to{" "}
          <code className="font-mono">Company.capabilities</code>.
        </p>

        {factoryCapabilities.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {factoryCapabilities.map((cap) => (
              <Badge key={cap.id} variant="accent">
                {cap.name}
              </Badge>
            ))}
          </div>
        )}

        {(processTaxonomy.length > 0 || materialTaxonomy.length > 0) && (
          <div className="mt-4 flex flex-wrap items-end gap-2 rounded-md border border-border bg-surface p-3">
            <Select
              id="factory_taxonomy_picker"
              label="Promote backend process/material into capability vocabulary"
              value={taxonomySelection}
              onChange={(e) => setTaxonomySelection(e.target.value)}
            >
              <option value="">Select manufacturing process or material…</option>
              {processTaxonomy.map((p) => (
                <option key={`proc-${p.id}`} value={p.name}>
                  Process: {p.name}
                </option>
              ))}
              {materialTaxonomy.map((m) => (
                <option key={`mat-${m.id}`} value={m.name}>
                  Material: {m.name}
                </option>
              ))}
            </Select>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!taxonomySelection || addingCapRel}
              onClick={handleAddCapabilityFromTaxonomy}
            >
              Add to vocabulary
            </Button>
          </div>
        )}
        {taxonomyError && <p className="mt-2 text-xs text-ink-muted">{taxonomyError}</p>}

        <form onSubmit={handleAssociateFactoryCapability} className="mt-4 flex flex-wrap items-end gap-3">
          <Select
            id="factory_cap_select"
            label="Capability *"
            value={selectedCapId}
            onChange={(e) => setSelectedCapId(e.target.value)}
          >
            <option value="">Select controlled capability…</option>
            {controlledCapabilities.map((cap) => (
              <option key={cap.id} value={cap.id}>
                {cap.name}
              </option>
            ))}
          </Select>
          <Select
            id="factory_cap_status"
            label="Initial trust state"
            value={capRelStatus}
            onChange={(e) => setCapRelStatus(e.target.value as GraphRelationshipCreateStatus)}
          >
            <option value="observed">Observed</option>
            <option value="claimed">Claimed</option>
            <option value="extracted">Extracted</option>
          </Select>
          <Button type="submit" size="sm" disabled={addingCapRel}>
            <Plus size={14} aria-hidden />
            {addingCapRel ? "Associating…" : "Associate factory capability"}
          </Button>
        </form>

        <div className="mt-4 space-y-2">
          {factoryCapabilityEdges.length === 0 ? (
            <p className="text-sm text-ink-muted">No factory-level capabilities linked to this plant yet.</p>
          ) : (
            factoryCapabilityEdges.map((edge) => {
              const capName =
                (edge.capability_object_id && capabilityNameById.get(edge.capability_object_id)) ??
                edge.capability_object_id ??
                "Unknown capability";
              return renderRelationshipRow(edge, capName);
            })
          )}
        </div>
      </section>

      <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
        <h2 className="text-sm font-semibold text-ink">Company↔Factory Graph Relationships</h2>
        <p className="mt-1 text-xs text-ink-muted">
          Track whether the company owns or operates this facility with explicit provenance and verification.
        </p>

        <form onSubmit={handleAddCompanyRelationship} className="mt-4 flex flex-wrap items-end gap-3">
          <Select
            id="factory_add_rel_type"
            label="Relationship type"
            value={relType}
            onChange={(e) => setRelType(e.target.value as "owns" | "operates")}
          >
            <option value="operates">Operates</option>
            <option value="owns">Owns</option>
          </Select>
          <Select
            id="factory_add_rel_status"
            label="Initial trust state"
            value={relStatus}
            onChange={(e) => setRelStatus(e.target.value as GraphRelationshipCreateStatus)}
          >
            <option value="observed">Observed</option>
            <option value="claimed">Claimed</option>
            <option value="extracted">Extracted</option>
          </Select>
          <Button type="submit" size="sm" disabled={addingRel}>
            <Plus size={14} aria-hidden />
            {addingRel ? "Linking…" : "Add relationship"}
          </Button>
        </form>

        <div className="mt-4 space-y-2">
          {companyEdges.length === 0 && (
            <p className="text-sm text-ink-muted">No company-to-factory relationship links recorded yet.</p>
          )}
          {companyEdges.map((edge) => renderRelationshipRow(edge, edge.relationship_type.toUpperCase()))}
        </div>
      </section>

      <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Award size={16} className="text-accent" aria-hidden />
          Factory Certifications
        </h2>
        <p className="mt-1 flex items-center gap-1.5 text-xs text-ink-muted">
          <Info size={13} className="text-accent" aria-hidden />
          Factory-specific certifications from <code className="font-mono">/api/v1/graph/factories/&#123;id&#125;/certifications</code> alongside reference standards from{" "}
          <code className="font-mono">/api/v1/taxonomy/certifications</code>.
        </p>

        {factoryCertifications.length === 0 ? (
          <p className="mt-3 text-sm text-ink-muted">
            No factory-specific certifications recorded on this facility yet.
          </p>
        ) : (
          <div className="mt-3 flex flex-wrap gap-2">
            {factoryCertifications.map((cert, idx) => (
              <Badge key={cert.id ?? String(idx)} variant="success">
                {cert.name ?? cert.id ?? "Certification"}
              </Badge>
            ))}
          </div>
        )}

        {certTaxonomy.length > 0 && (
          <div className="mt-4 border-t border-border pt-3">
            <p className="text-xs font-medium text-ink">Reference Certification Types ({certTaxonomy.length})</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {certTaxonomy.slice(0, 15).map((cert) => (
                <Badge key={cert.id} variant="neutral">
                  {cert.short_name || cert.name}
                </Badge>
              ))}
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
