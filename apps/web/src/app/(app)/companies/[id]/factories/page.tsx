"use client";

import type { CompanyDetail } from "@platform/shared-types";
import { ArrowRight, Factory as FactoryIcon, MapPin, Plus } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { CompanySubNav } from "@/components/company/CompanySubNav";
import { Badge, type BadgeVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import {
  createFactory,
  createGraphRelationship,
  getCompanyGraphView,
  listCompanyFactories,
  type FactoryPublic,
  type GraphRelationshipPublic,
} from "@/lib/graph";

type FactoryRelationOption = "none" | "owns" | "operates";

const REL_BADGE_VARIANT: Record<string, BadgeVariant> = {
  verified: "success",
  rejected: "danger",
  expired: "danger",
  observed: "warning",
  extracted: "info",
  claimed: "neutral",
  under_review: "warning",
};

/**
 * Company Factory Management — Phase 3 (Milestone 2).
 * Enforces domain separation: a Company's registered headquarters location is
 * distinct from its physical Factory locations (`factories` table).
 */
export default function CompanyFactoriesPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/factories`);

  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [factories, setFactories] = useState<FactoryPublic[]>([]);
  const [relationships, setRelationships] = useState<GraphRelationshipPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [name, setName] = useState("");
  const [country, setCountry] = useState("");
  const [stateValue, setStateValue] = useState("");
  const [city, setCity] = useState("");
  const [initialRelation, setInitialRelation] = useState<FactoryRelationOption>("operates");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const isPlatformAdmin = auth.user?.role === "admin";

  const loadData = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoading(true);
    setError(null);

    const companyRes = await getCompany(params.id, auth.accessToken);
    if (companyRes.success) {
      setCompany(companyRes.data);
    }

    if (!isPlatformAdmin) {
      setLoading(false);
      return;
    }

    const [factoriesRes, viewRes] = await Promise.all([
      listCompanyFactories(params.id, auth.accessToken),
      getCompanyGraphView(params.id, auth.accessToken),
    ]);

    if (!factoriesRes.success) {
      setError(factoriesRes.error.message);
      setLoading(false);
      return;
    }

    setFactories(factoriesRes.data);

    if (viewRes.success) {
      setRelationships(viewRes.data.relationship_edges.filter((edge) => edge.object_type === "factory"));
    }

    setLoading(false);
  }, [auth.accessToken, isPlatformAdmin, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      loadData();
    }
  }, [auth.status, loadData]);

  if (auth.status === "loading" || loading) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  async function handleCreateFactory(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !isPlatformAdmin) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setCreateError("Factory name is required.");
      return;
    }

    setCreating(true);
    setCreateError(null);
    setFeedback(null);

    const factoryRes = await createFactory(
      {
        company_id: params.id,
        name: trimmedName,
        country: country.trim() || null,
        state: stateValue.trim() || null,
        city: city.trim() || null,
      },
      auth.accessToken
    );

    if (!factoryRes.success) {
      setCreating(false);
      setCreateError(factoryRes.error.message);
      return;
    }

    if (initialRelation !== "none") {
      const relRes = await createGraphRelationship(
        {
          subject_type: "company",
          company_subject_id: params.id,
          relationship_type: initialRelation,
          object_type: "factory",
          factory_object_id: factoryRes.data.id,
          status: "observed",
          confidence: 0.8,
        },
        auth.accessToken
      );
      if (!relRes.success) {
        setCreateError(`Factory created, but linking "${initialRelation}" failed: ${relRes.error.message}`);
      }
    }

    setCreating(false);
    setName("");
    setCountry("");
    setStateValue("");
    setCity("");
    setShowCreateForm(false);
    setFeedback(`Created factory "${factoryRes.data.name}".`);
    await loadData();
  }

  const hqLocation = company
    ? [company.city, company.state, company.country].filter(Boolean).join(", ") || "Not set"
    : "Unavailable";

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <CompanySubNav companyId={params.id} activeSection="factories" />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">
            {company ? `${company.name} — Factories` : "Company Factories"}
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Physical industrial facilities operated or owned by this company, tracked independently from registered
            office address.
          </p>
        </div>

        {isPlatformAdmin && (
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setCreateError(null);
              setShowCreateForm((prev) => !prev);
            }}
          >
            <Plus size={15} aria-hidden />
            {showCreateForm ? "Close form" : "Add factory"}
          </Button>
        )}
      </div>

      {company && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1.5">
            <MapPin size={14} className="text-ink-faint" aria-hidden />
            <strong className="text-ink">Registered HQ Location:</strong> {hqLocation}
          </span>
          <span>A factory location is stored independently per plant and never mirrors the company HQ automatically.</span>
        </div>
      )}

      {!isPlatformAdmin && (
        <div role="alert" className="mt-6 rounded-lg border border-border bg-canvas p-5 text-sm text-ink-muted">
          <p className="font-semibold text-ink">Platform Admin access required for Factory Management</p>
          <p className="mt-1">
            Factory records and Knowledge Graph relationships are currently exposed only under platform-admin
            endpoints (<code className="font-mono text-xs">/api/v1/graph/*</code>). Company-member factory read/write
            routes are not yet implemented on the backend.
          </p>
        </div>
      )}

      {isPlatformAdmin && (
        <>
          <p className="mt-4 rounded-md border border-border bg-canvas px-4 py-2.5 text-xs text-ink-muted">
            Factories track physical plant sites (<code className="font-mono">name</code>,{" "}
            <code className="font-mono">country</code>, <code className="font-mono">state</code>,{" "}
            <code className="font-mono">city</code>) independently of the company HQ. Open any factory to edit, delete,
            or manage factory-level <code className="font-mono">has_capability</code> relationships.
          </p>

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

          {showCreateForm && (
            <form
              onSubmit={handleCreateFactory}
              className="mt-6 space-y-4 rounded-lg border border-border-strong bg-canvas p-5"
            >
              <h2 className="text-sm font-semibold text-ink">Register Physical Factory</h2>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Input
                  id="factory_name"
                  label="Factory name *"
                  required
                  maxLength={255}
                  placeholder="e.g. Coimbatore Foundry Plant II"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
                <Select
                  id="factory_relationship_type"
                  label="Initial company relationship"
                  value={initialRelation}
                  onChange={(e) => setInitialRelation(e.target.value as FactoryRelationOption)}
                >
                  <option value="operates">Operates</option>
                  <option value="owns">Owns</option>
                  <option value="none">None (create factory only)</option>
                </Select>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <Input
                  id="factory_country"
                  label="Country"
                  maxLength={120}
                  placeholder="e.g. India"
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                />
                <Input
                  id="factory_state"
                  label="State / Region"
                  maxLength={120}
                  placeholder="e.g. Tamil Nadu"
                  value={stateValue}
                  onChange={(e) => setStateValue(e.target.value)}
                />
                <Input
                  id="factory_city"
                  label="City"
                  maxLength={120}
                  placeholder="e.g. Coimbatore"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                />
              </div>

              {createError && (
                <p role="alert" className="text-sm text-danger">
                  {createError}
                </p>
              )}

              <div className="flex gap-2">
                <Button type="submit" size="sm" disabled={creating}>
                  {creating ? "Creating factory…" : "Create factory"}
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={() => setShowCreateForm(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}

          {!error && factories.length === 0 && (
            <div className="mt-6 rounded-lg border border-border bg-canvas p-10 text-center">
              <p className="text-sm text-ink-muted">No factories registered for this company yet.</p>
            </div>
          )}

          {factories.length > 0 && (
            <div className="mt-6 grid grid-cols-1 gap-3">
              {factories.map((factory) => {
                const factoryEdges = relationships.filter((r) => r.factory_object_id === factory.id);
                const physicalLocation =
                  [factory.city, factory.state, factory.country].filter(Boolean).join(", ") ||
                  "Physical location not set";

                return (
                  <Link
                    key={factory.id}
                    href={`/companies/${params.id}/factories/${factory.id}`}
                    className="group flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-canvas p-5 transition-colors hover:border-accent"
                  >
                    <div className="flex items-start gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-accent-subtle text-accent">
                        <FactoryIcon size={18} aria-hidden />
                      </div>
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-semibold text-ink">{factory.name}</h3>
                          {factoryEdges.map((edge) => (
                            <Badge key={edge.id} variant={REL_BADGE_VARIANT[edge.status] ?? "neutral"}>
                              {edge.relationship_type.toUpperCase()} · {edge.status.toUpperCase()}
                            </Badge>
                          ))}
                        </div>
                        <p className="mt-1 text-xs text-ink-muted">{physicalLocation}</p>
                      </div>
                    </div>
                    <span className="inline-flex items-center gap-1 text-sm font-medium text-accent group-hover:text-accent-hover">
                      Inspect
                      <ArrowRight size={14} aria-hidden />
                    </span>
                  </Link>
                );
              })}
            </div>
          )}
        </>
      )}
    </main>
  );
}
