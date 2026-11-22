"use client";

import type { Capability, CompanyDetail } from "@platform/shared-types";
import { CheckCircle2, Edit3, Info, Plus, RefreshCw, ShieldCheck, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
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
import { getBusinessInfo } from "@/lib/company-verification";
import { getCapabilities } from "@/lib/discover";
import {
  createGraphCapability,
  createGraphRelationship,
  deleteGraphCapability,
  getCompanyGraphView,
  listGraphCapabilities,
  rejectGraphRelationship,
  syncCompanyCapabilities,
  updateGraphCapability,
  verifyGraphRelationship,
  type GraphRelationshipCreateStatus,
  type GraphRelationshipPublic,
} from "@/lib/graph";
import { listMaterials, listProcesses, type TaxonomyItem } from "@/lib/taxonomy";

const STATUS_BADGE: Record<string, BadgeVariant> = {
  verified: "success",
  rejected: "danger",
  expired: "danger",
  observed: "warning",
  extracted: "info",
  claimed: "neutral",
  under_review: "warning",
};

/**
 * Capability Management & Knowledge Graph Verification — Phase 4 (Milestone 2).
 * Connects Company-level (`subject_type: "company"`) `has_capability` GraphRelationships
 * with controlled Capability CRUD, Stage 2.5A reference taxonomies, and Company profile sync.
 */
export default function CompanyCapabilitiesPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/capabilities`);

  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [profileCapabilities, setProfileCapabilities] = useState<string[]>([]);
  const [controlledCapabilities, setControlledCapabilities] = useState<Capability[]>([]);
  const [capabilityEdges, setCapabilityEdges] = useState<GraphRelationshipPublic[]>([]);

  const [processes, setProcesses] = useState<TaxonomyItem[]>([]);
  const [materials, setMaterials] = useState<TaxonomyItem[]>([]);
  const [taxonomyLoading, setTaxonomyLoading] = useState(false);
  const [taxonomyError, setTaxonomyError] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [newCapName, setNewCapName] = useState("");
  const [creatingCap, setCreatingCap] = useState(false);

  const [editingCapId, setEditingCapId] = useState<string | null>(null);
  const [editingCapName, setEditingCapName] = useState("");
  const [savingCapEdit, setSavingCapEdit] = useState(false);
  const [confirmDeleteCapId, setConfirmDeleteCapId] = useState<string | null>(null);
  const [deletingCapId, setDeletingCapId] = useState<string | null>(null);

  const [capSearch, setCapSearch] = useState("");
  const [selectedCapId, setSelectedCapId] = useState("");
  const [relStatus, setRelStatus] = useState<GraphRelationshipCreateStatus>("observed");
  const [confidence, setConfidence] = useState("0.8");
  const [linkingRel, setLinkingRel] = useState(false);

  const [confirmVerifyId, setConfirmVerifyId] = useState<string | null>(null);
  const [rejectTargetId, setRejectTargetId] = useState<string | null>(null);
  const [rejectNote, setRejectNote] = useState("");
  const [busyRelId, setBusyRelId] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);

  const isPlatformAdmin = auth.user?.role === "admin";

  const loadData = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);
    setTaxonomyLoading(true);
    setTaxonomyError(null);

    const [companySettled, businessInfoSettled, processesSettled, materialsSettled] = await Promise.allSettled([
      getCompany(params.id, auth.accessToken),
      getBusinessInfo(params.id, auth.accessToken),
      typeof listProcesses === "function" ? listProcesses({ page_size: 50 }) : Promise.resolve(null),
      typeof listMaterials === "function" ? listMaterials({ page_size: 50 }) : Promise.resolve(null),
    ]);

    if (companySettled.status === "fulfilled" && companySettled.value.success) {
      setCompany(companySettled.value.data);
    }

    if (businessInfoSettled.status === "fulfilled" && businessInfoSettled.value.success) {
      setProfileCapabilities(businessInfoSettled.value.data.capabilities ?? []);
    }

    if (processesSettled.status === "fulfilled" && processesSettled.value?.success) {
      setProcesses(processesSettled.value.data.items);
    } else if (processesSettled.status === "rejected" || (processesSettled.status === "fulfilled" && processesSettled.value && !processesSettled.value.success)) {
      setTaxonomyError("Reference manufacturing processes could not be loaded.");
    }

    if (materialsSettled.status === "fulfilled" && materialsSettled.value?.success) {
      setMaterials(materialsSettled.value.data.items);
    }
    setTaxonomyLoading(false);

    if (isPlatformAdmin) {
      const [capsRes, viewRes] = await Promise.all([
        listGraphCapabilities(auth.accessToken),
        getCompanyGraphView(params.id, auth.accessToken),
      ]);

      if (!capsRes.success) {
        setError(capsRes.error.message);
      } else {
        setControlledCapabilities(capsRes.data);
        if (capsRes.data.length > 0) {
          setSelectedCapId((prev) => prev || capsRes.data[0]!.id);
        }
      }

      if (!viewRes.success) {
        setError(viewRes.error.message);
      } else {
        setCapabilityEdges(
          viewRes.data.relationship_edges.filter(
            (edge) =>
              edge.subject_type === "company" &&
              edge.company_subject_id === params.id &&
              edge.object_type === "capability" &&
              edge.relationship_type === "has_capability"
          )
        );
      }
    } else {
      const publicCaps = await getCapabilities();
      setControlledCapabilities(publicCaps);
    }

    setLoading(false);
  }, [auth.accessToken, isPlatformAdmin, params.id]);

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
    return map;
  }, [controlledCapabilities]);

  const filteredControlledCapabilities = useMemo(() => {
    const q = capSearch.trim().toLowerCase();
    if (!q) return controlledCapabilities;
    return controlledCapabilities.filter((c) => c.name.toLowerCase().includes(q));
  }, [capSearch, controlledCapabilities]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  async function handleCreateCapability(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !isPlatformAdmin) return;
    const trimmed = newCapName.trim();
    if (!trimmed) {
      setError("Capability name is required.");
      return;
    }

    setCreatingCap(true);
    setError(null);
    setFeedback(null);

    const res = await createGraphCapability({ name: trimmed }, auth.accessToken);
    setCreatingCap(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setNewCapName("");
    setSelectedCapId(res.data.id);
    setFeedback(`Capability "${res.data.name}" is ready in controlled vocabulary.`);
    await loadData();
  }

  async function handleSaveCapabilityEdit(capabilityId: string) {
    if (!auth.accessToken || !isPlatformAdmin || typeof updateGraphCapability !== "function") return;
    const trimmed = editingCapName.trim();
    if (!trimmed) {
      setError("Capability name cannot be empty.");
      return;
    }

    setSavingCapEdit(true);
    setError(null);
    setFeedback(null);
    const res = await updateGraphCapability(capabilityId, { name: trimmed }, auth.accessToken);
    setSavingCapEdit(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setControlledCapabilities((prev) => prev.map((c) => (c.id === capabilityId ? res.data : c)));
    setEditingCapId(null);
    setEditingCapName("");
    setFeedback(`Renamed capability to "${res.data.name}".`);
  }

  async function handleDeleteCapability(capabilityId: string) {
    if (!auth.accessToken || !isPlatformAdmin || typeof deleteGraphCapability !== "function") return;
    setDeletingCapId(capabilityId);
    setError(null);
    setFeedback(null);
    const res = await deleteGraphCapability(capabilityId, auth.accessToken);
    setDeletingCapId(null);
    setConfirmDeleteCapId(null);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setControlledCapabilities((prev) => prev.filter((c) => c.id !== capabilityId));
    if (selectedCapId === capabilityId) {
      setSelectedCapId("");
    }
    setFeedback("Deleted unused capability from controlled vocabulary.");
  }

  async function handleLinkCapability(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !isPlatformAdmin || !selectedCapId) {
      setError("Select a capability to associate.");
      return;
    }

    const parsedConfidence = Number(confidence);
    if (Number.isNaN(parsedConfidence) || parsedConfidence < 0 || parsedConfidence > 1) {
      setError("Confidence must be between 0.0 and 1.0.");
      return;
    }

    setLinkingRel(true);
    setError(null);
    setFeedback(null);

    const res = await createGraphRelationship(
      {
        subject_type: "company",
        company_subject_id: params.id,
        relationship_type: "has_capability",
        object_type: "capability",
        capability_object_id: selectedCapId,
        status: relStatus,
        confidence: parsedConfidence,
      },
      auth.accessToken
    );

    setLinkingRel(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    const capName = capabilityNameById.get(selectedCapId) ?? selectedCapId;
    setFeedback(`Associated capability "${capName}" (${res.data.status}).`);
    await loadData();
  }

  async function handleVerify(relId: string) {
    if (!auth.accessToken || !isPlatformAdmin) return;
    setBusyRelId(relId);
    setError(null);
    setFeedback(null);

    const res = await verifyGraphRelationship(relId, auth.accessToken);
    setBusyRelId(null);
    setConfirmVerifyId(null);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setCapabilityEdges((prev) => prev.map((edge) => (edge.id === relId ? res.data : edge)));
    setFeedback("Capability relationship verified.");
  }

  async function handleReject(relId: string) {
    if (!auth.accessToken || !isPlatformAdmin) return;
    const trimmed = rejectNote.trim();
    if (!trimmed) {
      setError("Provide a rejection note before rejecting this capability relationship.");
      return;
    }

    setBusyRelId(relId);
    setError(null);
    setFeedback(null);

    const res = await rejectGraphRelationship(relId, trimmed, auth.accessToken);
    setBusyRelId(null);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setRejectTargetId(null);
    setRejectNote("");
    setCapabilityEdges((prev) => prev.map((edge) => (edge.id === relId ? res.data : edge)));
    setFeedback("Capability relationship rejected.");
  }

  async function handleSyncCapabilities() {
    if (!auth.accessToken || !isPlatformAdmin) return;
    setSyncing(true);
    setError(null);
    setFeedback(null);

    const res = await syncCompanyCapabilities(params.id, auth.accessToken);
    setSyncing(false);

    if (!res.success) {
      setError(res.error.message);
      return;
    }

    setProfileCapabilities(res.data.capabilities);
    setFeedback(
      res.data.added.length > 0
        ? `Synced verified capabilities to company profile: ${res.data.added.join(", ")}.`
        : "Company profile already includes all verified graph capabilities."
    );
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <CompanySubNav companyId={params.id} activeSection="capabilities" />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">
            {company ? `${company.name} — Capabilities` : "Capabilities & Taxonomy"}
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Manage Company-level Knowledge Graph capabilities and review self-reported profile claims.
          </p>
        </div>

        {isPlatformAdmin && (
          <Button type="button" variant="secondary" size="sm" disabled={syncing} onClick={handleSyncCapabilities}>
            <RefreshCw size={14} aria-hidden />
            {syncing ? "Syncing…" : "Sync verified to profile"}
          </Button>
        )}
      </div>

      <div className="mt-5 rounded-lg border border-border bg-surface p-4 text-xs text-ink-muted">
        <p className="flex items-center gap-1.5 font-semibold text-ink">
          <Info size={14} className="text-accent" aria-hidden />
          Company vs. Factory Capability Model
        </p>
        <p className="mt-1">
          Relationships below are scoped to <strong className="text-ink">Company</strong> subjects (
          <code className="font-mono">subject_type=&quot;company&quot;</code>). Physical plant-specific capabilities (
          <code className="font-mono">subject_type=&quot;factory&quot;</code>) are managed independently on each plant under{" "}
          <Link href={`/companies/${params.id}/factories`} className="text-accent hover:text-accent-hover">
            Company Factories
          </Link>{" "}
          and do not automatically propagate to <code className="font-mono">Company.capabilities</code>.
        </p>
      </div>

      {feedback && (
        <p role="status" className="mt-4 rounded-md border border-success/30 bg-success-subtle px-4 py-2.5 text-sm text-success">
          {feedback}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {error}
        </p>
      )}

      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Self-Reported Company Capabilities</h2>
          <p className="mt-1 text-xs text-ink-muted">
            Stored on the company&apos;s <code className="font-mono">business-info</code> profile. Edit text claims at{" "}
            <Link href={`/companies/${params.id}/business-info`} className="text-accent hover:text-accent-hover">
              Business Information
            </Link>
            .
          </p>
          {profileCapabilities.length === 0 ? (
            <p className="mt-4 text-sm text-ink-muted">No profile capabilities recorded yet.</p>
          ) : (
            <div className="mt-4 flex flex-wrap gap-2">
              {profileCapabilities.map((cap) => (
                <Badge key={cap} variant="neutral">
                  {cap}
                </Badge>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-lg border border-border bg-canvas p-5">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <ShieldCheck size={16} className="text-accent" aria-hidden />
            {isPlatformAdmin ? "Controlled Graph Vocabulary" : "Public Verified Capability Vocabulary"}
          </h2>
          <p className="mt-1 text-xs text-ink-muted">
            {isPlatformAdmin
              ? "Canonical capabilities loaded from GET /api/v1/graph/capabilities."
              : "Platform Admin permissions are required to associate or verify Knowledge Graph capabilities. Showing verified catalog capabilities from Discovery."}
          </p>
          {controlledCapabilities.length === 0 ? (
            <p className="mt-4 text-sm text-ink-muted">No capabilities found in backend vocabulary.</p>
          ) : isPlatformAdmin ? (
            <div className="mt-4 space-y-2 max-h-64 overflow-y-auto pr-1">
              {controlledCapabilities.map((cap) => (
                <div
                  key={cap.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-surface px-2.5 py-1.5 text-xs"
                >
                  {editingCapId === cap.id ? (
                    <div className="flex flex-1 flex-wrap items-center gap-1.5">
                      <input
                        type="text"
                        aria-label={`Edit capability name ${cap.name}`}
                        value={editingCapName}
                        onChange={(e) => setEditingCapName(e.target.value)}
                        className="h-7 flex-1 rounded border border-border-strong bg-canvas px-2 text-xs text-ink"
                      />
                      <Button
                        type="button"
                        size="sm"
                        disabled={savingCapEdit}
                        onClick={() => handleSaveCapabilityEdit(cap.id)}
                      >
                        Save
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setEditingCapId(null);
                          setEditingCapName("");
                        }}
                      >
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <>
                      <span className="font-medium text-ink">{cap.name}</span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          aria-label={`Edit capability ${cap.name}`}
                          onClick={() => {
                            setEditingCapId(cap.id);
                            setEditingCapName(cap.name);
                            setConfirmDeleteCapId(null);
                          }}
                          className="text-ink-muted hover:text-ink"
                        >
                          <Edit3 size={13} aria-hidden />
                        </button>
                        {confirmDeleteCapId === cap.id ? (
                          <>
                            <Button
                              type="button"
                              variant="danger"
                              size="sm"
                              disabled={deletingCapId === cap.id}
                              onClick={() => handleDeleteCapability(cap.id)}
                            >
                              Confirm delete
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => setConfirmDeleteCapId(null)}
                            >
                              Cancel
                            </Button>
                          </>
                        ) : (
                          <button
                            type="button"
                            aria-label={`Delete capability ${cap.name}`}
                            onClick={() => setConfirmDeleteCapId(cap.id)}
                            className="text-ink-muted hover:text-danger"
                          >
                            <Trash2 size={13} aria-hidden />
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-4 flex flex-wrap gap-1.5">
              {controlledCapabilities.slice(0, 20).map((cap) => (
                <Badge key={cap.id} variant="accent">
                  {cap.name}
                </Badge>
              ))}
              {controlledCapabilities.length > 20 && (
                <span className="text-xs text-ink-muted">+{controlledCapabilities.length - 20} more</span>
              )}
            </div>
          )}
        </section>
      </div>

      <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
        <h2 className="text-sm font-semibold text-ink">Reference Manufacturing Processes &amp; Materials</h2>
        <p className="mt-1 text-xs text-ink-muted">
          Canonical Stage 2.5A taxonomy records loaded from <code className="font-mono">/api/v1/taxonomy/processes</code> and{" "}
          <code className="font-mono">/api/v1/taxonomy/materials</code>.
        </p>
        {taxonomyLoading && <p className="mt-3 text-xs text-ink-muted">Loading backend taxonomy…</p>}
        {taxonomyError && <p className="mt-3 text-xs text-danger">{taxonomyError}</p>}
        {!taxonomyLoading && processes.length === 0 && materials.length === 0 && !taxonomyError && (
          <p className="mt-3 text-xs text-ink-muted">No reference process or material taxonomies returned yet.</p>
        )}
        {(processes.length > 0 || materials.length > 0) && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {processes.slice(0, 12).map((p) => (
              <button
                key={`p-${p.id}`}
                type="button"
                onClick={() => setNewCapName(p.name)}
                className="rounded-md border border-border bg-surface px-2 py-1 text-xs text-ink-muted hover:border-accent hover:text-ink"
              >
                + {p.name}
              </button>
            ))}
            {materials.slice(0, 8).map((m) => (
              <button
                key={`m-${m.id}`}
                type="button"
                onClick={() => setNewCapName(m.name)}
                className="rounded-md border border-border bg-surface px-2 py-1 text-xs text-ink-muted hover:border-accent hover:text-ink"
              >
                + {m.name}
              </button>
            ))}
          </div>
        )}
      </section>

      {isPlatformAdmin && (
        <>
          <section className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
            <form onSubmit={handleCreateCapability} className="space-y-3 rounded-lg border border-border bg-canvas p-5">
              <h2 className="text-sm font-semibold text-ink">Add Capability to Controlled Vocabulary</h2>
              <Input
                id="new_capability_name"
                label="Capability name *"
                maxLength={120}
                placeholder="e.g. 5-Axis CNC Machining"
                value={newCapName}
                onChange={(e) => setNewCapName(e.target.value)}
              />
              <Button type="submit" size="sm" variant="secondary" disabled={creatingCap}>
                <Plus size={14} aria-hidden />
                {creatingCap ? "Creating…" : "Create capability"}
              </Button>
            </form>

            <form onSubmit={handleLinkCapability} className="space-y-3 rounded-lg border border-border bg-canvas p-5">
              <h2 className="text-sm font-semibold text-ink">Associate Capability with Company</h2>
              <Input
                id="search_controlled_capability"
                label="Filter vocabulary"
                placeholder="Type to filter capabilities…"
                value={capSearch}
                onChange={(e) => setCapSearch(e.target.value)}
              />
              <Select
                id="associate_capability_id"
                label="Capability *"
                value={selectedCapId}
                onChange={(e) => setSelectedCapId(e.target.value)}
              >
                <option value="">Select capability…</option>
                {filteredControlledCapabilities.map((cap) => (
                  <option key={cap.id} value={cap.id}>
                    {cap.name}
                  </option>
                ))}
              </Select>
              <div className="grid grid-cols-2 gap-3">
                <Select
                  id="associate_capability_status"
                  label="Initial trust state"
                  value={relStatus}
                  onChange={(e) => setRelStatus(e.target.value as GraphRelationshipCreateStatus)}
                >
                  <option value="observed">Observed</option>
                  <option value="claimed">Claimed</option>
                  <option value="extracted">Extracted</option>
                </Select>
                <Input
                  id="associate_capability_confidence"
                  label="Confidence (0–1)"
                  type="number"
                  step="0.05"
                  min={0}
                  max={1}
                  value={confidence}
                  onChange={(e) => setConfidence(e.target.value)}
                />
              </div>
              <Button type="submit" size="sm" disabled={linkingRel}>
                {linkingRel ? "Associating…" : "Associate capability"}
              </Button>
            </form>
          </section>

          <section className="mt-6 rounded-lg border border-border bg-canvas p-5">
            <h2 className="text-sm font-semibold text-ink">Company Capability Graph Relationships</h2>
            <p className="mt-1 text-xs text-ink-muted">
              Verified Company-level <code className="font-mono">has_capability</code> relationships power Discovery
              capability filtering and can be synced back into the company profile.
            </p>

            {capabilityEdges.length === 0 ? (
              <p className="mt-4 text-sm text-ink-muted">No graph capabilities associated with this company yet.</p>
            ) : (
              <div className="mt-4 space-y-2">
                {capabilityEdges.map((edge) => {
                  const capName =
                    (edge.capability_object_id && capabilityNameById.get(edge.capability_object_id)) ??
                    edge.capability_object_id ??
                    "Unknown capability";
                  const isVerified = edge.status === "verified";
                  const isRejected = edge.status === "rejected";
                  const isBusy = busyRelId === edge.id;

                  return (
                    <div key={edge.id} className="rounded-md border border-border bg-surface p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-medium text-ink">{capName}</span>
                          <Badge variant={STATUS_BADGE[edge.status] ?? "neutral"}>
                            {edge.status.toUpperCase()}
                          </Badge>
                          <span className="font-mono text-xs text-ink-muted">
                            Confidence: {Math.round(edge.confidence * 100)}%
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
                                setError(null);
                              }}
                            >
                              <XCircle size={14} aria-hidden />
                              Reject
                            </Button>
                          </div>
                        )}
                      </div>

                      {edge.review_note && (
                        <p className="mt-2 text-xs text-danger">Rejection note: {edge.review_note}</p>
                      )}

                      {confirmVerifyId === edge.id && (
                        <div className="mt-3 rounded border border-border-strong bg-canvas p-3">
                          <p className="text-xs text-ink">Verify capability &ldquo;{capName}&rdquo;?</p>
                          <div className="mt-2 flex gap-2">
                            <Button
                              type="button"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => handleVerify(edge.id)}
                            >
                              Confirm verify
                            </Button>
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              onClick={() => setConfirmVerifyId(null)}
                            >
                              Cancel
                            </Button>
                          </div>
                        </div>
                      )}

                      {rejectTargetId === edge.id && (
                        <div className="mt-3 space-y-2 rounded border border-danger bg-canvas p-3">
                          <Textarea
                            id={`cap-reject-note-${edge.id}`}
                            label="Rejection reason *"
                            rows={2}
                            value={rejectNote}
                            onChange={(e) => setRejectNote(e.target.value)}
                          />
                          <div className="flex gap-2">
                            <Button
                              type="button"
                              variant="danger"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => handleReject(edge.id)}
                            >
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
                })}
              </div>
            )}
          </section>
        </>
      )}
    </main>
  );
}
