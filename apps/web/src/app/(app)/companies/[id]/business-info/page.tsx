"use client";

import type { BusinessType, LegalEntityType } from "@platform/shared-types";
import { Info } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { TagSelectorField } from "@/components/company/TagSelectorField";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { getCompany } from "@/lib/companies";
import {
  getBusinessInfo,
  updateBusinessInfo,
  type BusinessInfoPatchRequest,
} from "@/lib/company-verification";
import { getCapabilities } from "@/lib/discover";
import { listCategories } from "@/lib/products";
import { listIndustries, listProcesses } from "@/lib/taxonomy";

const LEGAL_ENTITY_TYPES: LegalEntityType[] = [
  "private_limited",
  "llp",
  "proprietorship",
  "partnership",
  "public_limited",
  "government",
  "ngo",
  "other",
];
const BUSINESS_TYPES: BusinessType[] = ["manufacturer", "trader", "both"];

interface BusinessInfoFormState {
  legal_entity_type: LegalEntityType | "";
  business_type: BusinessType | "";
  export_capable: boolean;
  gst_number: string;
  pan: string;
  cin: string;
  msme_number: string;
  iec_number: string;
  tax_registration: string;
  naics_sic_code: string;
  business_registration_date: string;
  short_description: string;
  description: string;
  mission: string;
  vision: string;
  core_values: string[];
  capabilities: string[];
  manufacturing_expertise: string[];
  secondary_industries: string[];
  product_categories: string[];
  manufacturing_categories: string[];
  export_categories: string[];
}

const EMPTY_FORM: BusinessInfoFormState = {
  legal_entity_type: "",
  business_type: "",
  export_capable: false,
  gst_number: "",
  pan: "",
  cin: "",
  msme_number: "",
  iec_number: "",
  tax_registration: "",
  naics_sic_code: "",
  business_registration_date: "",
  short_description: "",
  description: "",
  mission: "",
  vision: "",
  core_values: [],
  capabilities: [],
  manufacturing_expertise: [],
  secondary_industries: [],
  product_categories: [],
  manufacturing_categories: [],
  export_categories: [],
};

function toFormState(data: BusinessInfoPatchRequest & { export_capable?: boolean }): BusinessInfoFormState {
  return {
    legal_entity_type: data.legal_entity_type ?? "",
    business_type: data.business_type ?? "",
    export_capable: Boolean(data.export_capable),
    gst_number: data.gst_number ?? "",
    pan: data.pan ?? "",
    cin: data.cin ?? "",
    msme_number: data.msme_number ?? "",
    iec_number: data.iec_number ?? "",
    tax_registration: data.tax_registration ?? "",
    naics_sic_code: data.naics_sic_code ?? "",
    business_registration_date: data.business_registration_date ?? "",
    short_description: data.short_description ?? "",
    description: data.description ?? "",
    mission: data.mission ?? "",
    vision: data.vision ?? "",
    core_values: data.core_values ? [...data.core_values] : [],
    capabilities: data.capabilities ? [...data.capabilities] : [],
    manufacturing_expertise: data.manufacturing_expertise ? [...data.manufacturing_expertise] : [],
    secondary_industries: data.secondary_industries ? [...data.secondary_industries] : [],
    product_categories: data.product_categories ? [...data.product_categories] : [],
    manufacturing_categories: data.manufacturing_categories ? [...data.manufacturing_categories] : [],
    export_categories: data.export_categories ? [...data.export_categories] : [],
  };
}

function normalizeOptionalString(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function arraysEqual(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  return a.every((val, idx) => val === b[idx]);
}

function extractUniqueSortedNames(names: string[]): string[] {
  const seen = new Set<string>();
  const unique: string[] = [];
  for (const name of names) {
    const trimmed = name.trim();
    const key = trimmed.toLowerCase();
    if (trimmed && !seen.has(key)) {
      seen.add(key);
      unique.push(trimmed);
    }
  }
  return unique.sort((a, b) => a.localeCompare(b));
}

/**
 * Business Information — Module 3B (completed in Milestone 1 to expose all 22
 * backend registration, narrative, industrial classification, and capability fields).
 */
export default function BusinessInfoPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/business-info`);
  const [form, setForm] = useState<BusinessInfoFormState>(EMPTY_FORM);
  const [initialForm, setInitialForm] = useState<BusinessInfoFormState>(EMPTY_FORM);
  const [categoryOptions, setCategoryOptions] = useState<string[]>([]);
  const [capabilityOptions, setCapabilityOptions] = useState<string[]>([]);
  const [processOptions, setProcessOptions] = useState<string[]>([]);
  const [industryOptions, setIndustryOptions] = useState<string[]>([]);
  const [taxonomyLoading, setTaxonomyLoading] = useState(true);
  const [canEdit, setCanEdit] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const fetchCompany = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoadError(null);
    setTaxonomyLoading(true);

    const [
      companySettled,
      businessInfoSettled,
      categoriesSettled,
      capabilitiesSettled,
      processesSettled,
      industriesSettled,
    ] = await Promise.allSettled([
      getCompany(params.id, auth.accessToken),
      getBusinessInfo(params.id, auth.accessToken),
      listCategories(),
      getCapabilities(),
      typeof listProcesses === "function" ? listProcesses({ page_size: 100 }) : Promise.resolve(null),
      typeof listIndustries === "function" ? listIndustries({ page_size: 100 }) : Promise.resolve(null),
    ]);

    if (categoriesSettled.status === "fulfilled" && categoriesSettled.value.success) {
      setCategoryOptions(extractUniqueSortedNames(categoriesSettled.value.data.map((c) => c.name)));
    } else {
      setCategoryOptions([]);
    }

    if (capabilitiesSettled.status === "fulfilled") {
      setCapabilityOptions(extractUniqueSortedNames(capabilitiesSettled.value.map((cap) => cap.name)));
    } else {
      setCapabilityOptions([]);
    }

    if (processesSettled.status === "fulfilled" && processesSettled.value?.success) {
      setProcessOptions(
        extractUniqueSortedNames(processesSettled.value.data.items.map((item) => item.name))
      );
    } else {
      setProcessOptions([]);
    }

    if (industriesSettled.status === "fulfilled" && industriesSettled.value?.success) {
      setIndustryOptions(
        extractUniqueSortedNames(industriesSettled.value.data.items.map((item) => item.name))
      );
    } else {
      setIndustryOptions([]);
    }
    setTaxonomyLoading(false);

    const companyRes = companySettled.status === "fulfilled" ? companySettled.value : null;
    if (!companyRes) {
      setLoadError("Unable to load company details.");
      setLoaded(true);
      return;
    }
    if (!companyRes.success) {
      setLoadError(companyRes.error.message);
      setLoaded(true);
      return;
    }

    const companyRole = companyRes.data.my_role;
    setCanEdit(companyRole === "owner" || companyRole === "admin" || companyRole === "editor");

    const businessInfoRes = businessInfoSettled.status === "fulfilled" ? businessInfoSettled.value : null;
    if (!businessInfoRes) {
      setLoadError("Unable to load business information.");
    } else if (!businessInfoRes.success) {
      setLoadError(businessInfoRes.error.message);
    } else {
      const hydrated = toFormState(businessInfoRes.data);
      setForm(hydrated);
      setInitialForm(hydrated);
    }
    setLoaded(true);
  }, [auth.accessToken, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") fetchCompany();
  }, [auth.status, fetchCompany]);

  if (auth.status === "loading" || !loaded) return <PageLoading />;
  if (auth.status === "unauthenticated") return null;
  if (loadError) {
    return (
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p role="alert" className="text-sm text-danger">
          {loadError}
        </p>
      </main>
    );
  }

  function updateField<K extends keyof BusinessInfoFormState>(key: K, value: BusinessInfoFormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
    if (statusMessage) setStatusMessage(null);
  }

  function buildDiffPayload(): BusinessInfoPatchRequest {
    const patch: BusinessInfoPatchRequest = {};

    if (form.legal_entity_type !== initialForm.legal_entity_type) {
      patch.legal_entity_type = form.legal_entity_type || null;
    }
    if (form.business_type !== initialForm.business_type) {
      patch.business_type = form.business_type || null;
    }
    if (form.export_capable !== initialForm.export_capable) {
      patch.export_capable = form.export_capable;
    }

    const stringKeys = [
      "gst_number",
      "pan",
      "cin",
      "msme_number",
      "iec_number",
      "tax_registration",
      "naics_sic_code",
      "business_registration_date",
      "short_description",
      "description",
      "mission",
      "vision",
    ] as const;

    for (const key of stringKeys) {
      const nextVal = normalizeOptionalString(form[key]);
      const prevVal = normalizeOptionalString(initialForm[key]);
      if (nextVal !== prevVal) {
        patch[key] = nextVal;
      }
    }

    const arrayKeys = [
      "core_values",
      "capabilities",
      "manufacturing_expertise",
      "secondary_industries",
      "product_categories",
      "manufacturing_categories",
      "export_categories",
    ] as const;

    for (const key of arrayKeys) {
      if (!arraysEqual(form[key], initialForm[key])) {
        patch[key] = form[key];
      }
    }

    return patch;
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !canEdit) return;

    const patch = buildDiffPayload();
    if (Object.keys(patch).length === 0) {
      setSaveError(null);
      setStatusMessage("No changes to save.");
      return;
    }

    setSaving(true);
    setSaveError(null);
    setStatusMessage(null);
    const result = await updateBusinessInfo(params.id, patch, auth.accessToken);
    setSaving(false);

    if (!result.success) {
      setSaveError(result.error.message);
      return;
    }

    const refreshedSnapshot = toFormState({
      legal_entity_type: form.legal_entity_type || null,
      business_type: form.business_type || null,
      export_capable: form.export_capable,
      gst_number: normalizeOptionalString(form.gst_number),
      pan: normalizeOptionalString(form.pan),
      cin: normalizeOptionalString(form.cin),
      msme_number: normalizeOptionalString(form.msme_number),
      iec_number: normalizeOptionalString(form.iec_number),
      tax_registration: normalizeOptionalString(form.tax_registration),
      naics_sic_code: normalizeOptionalString(form.naics_sic_code),
      business_registration_date: normalizeOptionalString(form.business_registration_date),
      short_description: normalizeOptionalString(form.short_description),
      description: normalizeOptionalString(form.description),
      mission: normalizeOptionalString(form.mission),
      vision: normalizeOptionalString(form.vision),
      core_values: [...form.core_values],
      capabilities: [...form.capabilities],
      manufacturing_expertise: [...form.manufacturing_expertise],
      secondary_industries: [...form.secondary_industries],
      product_categories: [...form.product_categories],
      manufacturing_categories: [...form.manufacturing_categories],
      export_categories: [...form.export_categories],
    });
    setForm(refreshedSnapshot);
    setInitialForm(refreshedSnapshot);
    setStatusMessage("Saved.");
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <p>
        <Link href={`/companies/${params.id}/verification`} className="text-sm text-accent hover:text-accent-hover">
          &larr; Back to verification
        </Link>
      </p>
      <h1 className="mt-2 font-display text-xl font-semibold text-ink">Business information</h1>
      <p className="mt-1 text-sm text-ink-muted">
        Legal registration identifiers, company narrative, industrial classifications, and self-reported capabilities.
      </p>
      {!canEdit && <p className="mt-2 text-sm text-ink-muted">You have view-only access.</p>}

      <form
        onSubmit={handleSave}
        className="mt-6 flex max-w-[700px] flex-col gap-8"
        style={{ opacity: canEdit ? 1 : 0.7 }}
      >
        <fieldset disabled={!canEdit} className="space-y-8 border-none p-0">
          <section className="space-y-4">
            <h2 className="text-sm font-semibold text-ink">Legal Identity &amp; Registration</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Select
                label="Legal entity type"
                id="legal_entity_type"
                value={form.legal_entity_type}
                onChange={(e) => updateField("legal_entity_type", e.target.value as LegalEntityType | "")}
              >
                <option value="">Select…</option>
                {LEGAL_ENTITY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t.replace(/_/g, " ")}
                  </option>
                ))}
              </Select>

              <Select
                label="Manufacturer or trader?"
                id="business_type"
                value={form.business_type}
                onChange={(e) => updateField("business_type", e.target.value as BusinessType | "")}
              >
                <option value="">Select…</option>
                {BUSINESS_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </Select>
            </div>

            <label className="flex items-center gap-2 text-sm text-ink">
              <input
                type="checkbox"
                id="export_capable"
                className="h-4 w-4 rounded border-border-strong accent-accent"
                checked={form.export_capable}
                onChange={(e) => updateField("export_capable", e.target.checked)}
              />
              Export capable
            </label>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
                Registration identifiers
              </h3>
              <p className="mt-1 text-xs text-ink-muted">
                At least one government ID — GSTIN, PAN, or CIN — is required toward Business Verified. MSME, IEC,
                and additional tax/NAICS codes provide industrial trade context.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label={
                  <span className="inline-flex items-center gap-1.5">
                    GSTIN <Badge variant="accent">One required</Badge>
                  </span>
                }
                id="gst_number"
                className="font-mono"
                maxLength={32}
                value={form.gst_number}
                onChange={(e) => updateField("gst_number", e.target.value)}
              />
              <Input
                label={
                  <span className="inline-flex items-center gap-1.5">
                    PAN <Badge variant="accent">One required</Badge>
                  </span>
                }
                id="pan"
                className="font-mono"
                maxLength={16}
                value={form.pan}
                onChange={(e) => updateField("pan", e.target.value)}
              />
              <Input
                label={
                  <span className="inline-flex items-center gap-1.5">
                    CIN <Badge variant="accent">One required</Badge>
                  </span>
                }
                id="cin"
                className="font-mono"
                maxLength={32}
                value={form.cin}
                onChange={(e) => updateField("cin", e.target.value)}
              />
              <Input
                label={
                  <span className="inline-flex items-center gap-1.5">
                    MSME number <Badge variant="neutral">Optional</Badge>
                  </span>
                }
                id="msme_number"
                className="font-mono"
                maxLength={32}
                value={form.msme_number}
                onChange={(e) => updateField("msme_number", e.target.value)}
              />
              <Input
                label={
                  <span className="inline-flex items-center gap-1.5">
                    IEC number <Badge variant="neutral">Optional</Badge>
                  </span>
                }
                id="iec_number"
                className="font-mono"
                maxLength={32}
                value={form.iec_number}
                onChange={(e) => updateField("iec_number", e.target.value)}
              />
              <Input
                label="Tax registration"
                id="tax_registration"
                className="font-mono"
                maxLength={64}
                value={form.tax_registration}
                onChange={(e) => updateField("tax_registration", e.target.value)}
              />
              <Input
                label="NAICS / SIC code"
                id="naics_sic_code"
                className="font-mono"
                maxLength={16}
                placeholder="e.g. 333914"
                value={form.naics_sic_code}
                onChange={(e) => updateField("naics_sic_code", e.target.value)}
              />
              <Input
                label="Registration date"
                id="business_registration_date"
                type="date"
                value={form.business_registration_date}
                onChange={(e) => updateField("business_registration_date", e.target.value)}
              />
            </div>
          </section>

          <section className="space-y-4 border-t border-border pt-6">
            <h2 className="text-sm font-semibold text-ink">Profile &amp; Narrative</h2>
            <Input
              label="Short description"
              id="short_description"
              maxLength={500}
              value={form.short_description}
              onChange={(e) => updateField("short_description", e.target.value)}
            />
            <Textarea
              label="Detailed company description"
              id="description"
              rows={4}
              maxLength={5000}
              value={form.description}
              onChange={(e) => updateField("description", e.target.value)}
            />
            <Textarea
              label="Mission"
              id="mission"
              rows={2}
              maxLength={2000}
              value={form.mission}
              onChange={(e) => updateField("mission", e.target.value)}
            />
            <Textarea
              label="Vision"
              id="vision"
              rows={2}
              maxLength={2000}
              value={form.vision}
              onChange={(e) => updateField("vision", e.target.value)}
            />
            <TagSelectorField
              id="core_values"
              label="Core values"
              description="Company operating principles and quality commitments."
              values={form.core_values}
              onChange={(next) => updateField("core_values", next)}
              maxItems={20}
              allowCustom
              disabled={!canEdit}
              placeholder="Add a core value (e.g. Zero-defect QA)…"
            />
          </section>

          <section className="space-y-4 border-t border-border pt-6">
            <div>
              <h2 className="text-sm font-semibold text-ink">Industrial Classification</h2>
              <p className="mt-1 text-xs text-ink-muted">
                Category selectors reuse the canonical product category taxonomy from the backend. Existing saved
                classifications are always preserved.
              </p>
            </div>

            <TagSelectorField
              id="manufacturing_categories"
              label="Manufacturing categories"
              badge={<Badge variant="accent">Factory Verified requirement</Badge>}
              description="Categories this company directly manufactures. Required alongside factory license toward Factory Verified."
              values={form.manufacturing_categories}
              onChange={(next) => updateField("manufacturing_categories", next)}
              options={categoryOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend product categories loaded; you can still enter values."
              maxItems={30}
              allowCustom
              disabled={!canEdit}
              placeholder="Search or add manufacturing category…"
            />

            <TagSelectorField
              id="product_categories"
              label="Product categories"
              description="Product families supplied, traded, or engineered by this company."
              values={form.product_categories}
              onChange={(next) => updateField("product_categories", next)}
              options={categoryOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend product categories loaded; you can still enter values."
              maxItems={30}
              allowCustom
              disabled={!canEdit}
              placeholder="Search or add product category…"
            />

            <TagSelectorField
              id="export_categories"
              label="Export categories"
              badge={<Badge variant="info">Premium Verified requirement</Badge>}
              description="Product lines actively exported (used with Export capable status)."
              values={form.export_categories}
              onChange={(next) => updateField("export_categories", next)}
              options={categoryOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend product categories loaded; you can still enter values."
              maxItems={30}
              allowCustom
              disabled={!canEdit}
              placeholder="Search or add export category…"
            />

            <TagSelectorField
              id="manufacturing_expertise"
              label="Manufacturing expertise"
              description="Canonical manufacturing processes loaded from the backend Stage 2.5A taxonomy."
              values={form.manufacturing_expertise}
              onChange={(next) => updateField("manufacturing_expertise", next)}
              options={processOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend processes loaded; you can still enter custom expertise."
              maxItems={30}
              allowCustom
              disabled={!canEdit}
              placeholder="Add expertise (e.g. Investment Casting)…"
            />

            <TagSelectorField
              id="secondary_industries"
              label="Secondary industries"
              description="Canonical industry applications loaded from the backend Stage 2.5A taxonomy."
              values={form.secondary_industries}
              onChange={(next) => updateField("secondary_industries", next)}
              options={industryOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend industry applications loaded; you can still enter values."
              maxItems={20}
              allowCustom
              disabled={!canEdit}
              placeholder="Add secondary industry (e.g. Water Treatment)…"
            />
          </section>

          <section className="space-y-4 border-t border-border pt-6">
            <div className="rounded-md border border-border bg-surface p-3.5 text-xs text-ink-muted">
              <p className="flex items-center gap-1.5 font-semibold text-ink">
                <Info size={14} className="text-accent" aria-hidden />
                Company-Submitted vs. Verified Capabilities
              </p>
              <p className="mt-1">
                Capabilities entered below are stored as <strong className="text-ink">self-reported claims</strong> on
                the company profile and are <strong>not</strong> automatically marked as verified. Independent
                verification happens separately through <code className="font-mono">VERIFIED</code> Knowledge Graph
                relationships.
              </p>
            </div>

            <TagSelectorField
              id="capabilities"
              label="Capabilities"
              badge={<Badge variant="warning">Self-reported claim</Badge>}
              description="Select known ForgeX capabilities or add a company-claimed capability."
              values={form.capabilities}
              onChange={(next) => updateField("capabilities", next)}
              options={capabilityOptions}
              optionsLoading={taxonomyLoading}
              emptyOptionsMessage="No backend capabilities loaded; you can still record custom claims."
              maxItems={30}
              allowCustom
              disabled={!canEdit}
              placeholder="Search controlled capabilities or enter claim…"
            />
          </section>

          {saveError && (
            <p role="alert" className="text-sm text-danger">
              {saveError}
            </p>
          )}
          {statusMessage && (
            <p role="status" className="text-sm text-success">
              {statusMessage}
            </p>
          )}

          {canEdit && (
            <Button type="submit" disabled={saving} className="self-start">
              {saving ? "Saving…" : "Save changes"}
            </Button>
          )}
        </fieldset>
      </form>
    </main>
  );
}
