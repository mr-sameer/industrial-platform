"use client";

import type { CompanyDetail, CompanySize, CompanyUpdateRequest } from "@platform/shared-types";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { deleteCompany, getCompany, updateCompany } from "@/lib/companies";
import { listIndustries } from "@/lib/taxonomy";
import { isSafeHttpUrl } from "@/lib/url-safety";

const COMPANY_SIZES: CompanySize[] = ["1-10", "11-50", "51-200", "201-1000", "1000+"];
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

interface SettingsFormState {
  name: string;
  legal_name: string;
  description: string;
  industry: string;
  website: string;
  email: string;
  phone: string;
  year_established: string;
  company_size: CompanySize | "";
  country: string;
  state: string;
  city: string;
}

type FieldErrors = Partial<Record<keyof SettingsFormState, string>>;

function toFormState(company: CompanyDetail): SettingsFormState {
  return {
    name: company.name,
    legal_name: company.legal_name,
    description: company.description ?? "",
    industry: company.industry ?? "",
    website: company.website ?? "",
    email: company.email ?? "",
    phone: company.phone ?? "",
    year_established: company.year_established !== null ? String(company.year_established) : "",
    company_size: company.company_size ?? "",
    country: company.country ?? "",
    state: company.state ?? "",
    city: company.city ?? "",
  };
}

function normalizeOptionalString(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * Company Settings — Module 3A (extended in Milestone 1 to expose all editable
 * company profile, contact, scale, and headquarters location fields).
 */
export default function CompanySettingsPage() {
  const params = useParams<{ id: string }>();
  const auth = useRequireAuth(`/companies/${params.id}/settings`);
  const router = useRouter();
  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [form, setForm] = useState<SettingsFormState>(() => ({
    name: "",
    legal_name: "",
    description: "",
    industry: "",
    website: "",
    email: "",
    phone: "",
    year_established: "",
    company_size: "",
    country: "",
    state: "",
    city: "",
  }));
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [industrySuggestions, setIndustrySuggestions] = useState<string[]>([]);

  const fetchCompany = useCallback(async () => {
    if (!auth.accessToken) return;
    setLoadError(null);
    const result = await getCompany(params.id, auth.accessToken);
    if (result.success) {
      setCompany(result.data);
      setForm(toFormState(result.data));
    } else {
      setLoadError(result.error.message);
    }
  }, [auth.accessToken, params.id]);

  useEffect(() => {
    if (auth.status === "authenticated") {
      fetchCompany();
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
  }, [auth.status, fetchCompany]);

  if (auth.status === "loading") return <PageLoading />;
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
  if (!company) return <PageLoading />;

  const isEditor = company.my_role === "editor";
  const canEdit = company.my_role === "owner" || company.my_role === "admin" || isEditor;
  const canDelete = company.my_role === "owner";

  function updateField<K extends keyof SettingsFormState>(key: K, value: SettingsFormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setFieldErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
    if (statusMessage) setStatusMessage(null);
  }

  function validateForm(): FieldErrors {
    const errors: FieldErrors = {};
    const trimmedName = form.name.trim();
    if (trimmedName.length === 0) {
      errors.name = "Company name is required.";
    } else if (trimmedName.length > 255) {
      errors.name = "Company name must be 255 characters or fewer.";
    }

    if (!isEditor) {
      const trimmedLegalName = form.legal_name.trim();
      if (trimmedLegalName.length === 0) {
        errors.legal_name = "Legal name is required.";
      } else if (trimmedLegalName.length > 255) {
        errors.legal_name = "Legal name must be 255 characters or fewer.";
      }
    }

    const trimmedEmail = form.email.trim();
    if (trimmedEmail.length > 0 && !EMAIL_PATTERN.test(trimmedEmail)) {
      errors.email = "Enter a valid contact email address.";
    }

    const trimmedWebsite = form.website.trim();
    if (trimmedWebsite.length > 0 && !isSafeHttpUrl(trimmedWebsite)) {
      errors.website = "Website must be a valid http:// or https:// URL.";
    }

    const trimmedYear = form.year_established.trim();
    if (trimmedYear.length > 0) {
      const parsedYear = Number(trimmedYear);
      if (!Number.isInteger(parsedYear) || parsedYear < 1800 || parsedYear > 2100) {
        errors.year_established = "Year established must be an integer between 1800 and 2100.";
      }
    }

    return errors;
  }

  function buildDiffPayload(currentCompany: CompanyDetail): CompanyUpdateRequest {
    const patch: CompanyUpdateRequest = {};

    const nextName = form.name.trim();
    if (nextName !== currentCompany.name) patch.name = nextName;

    if (!isEditor) {
      const nextLegalName = form.legal_name.trim();
      if (nextLegalName !== currentCompany.legal_name) patch.legal_name = nextLegalName;
    }

    const nextDescription = normalizeOptionalString(form.description);
    if (nextDescription !== (currentCompany.description ?? null)) patch.description = nextDescription;

    const nextIndustry = normalizeOptionalString(form.industry);
    if (nextIndustry !== (currentCompany.industry ?? null)) patch.industry = nextIndustry;

    const nextWebsite = normalizeOptionalString(form.website);
    if (nextWebsite !== (currentCompany.website ?? null)) patch.website = nextWebsite;

    const nextEmail = normalizeOptionalString(form.email);
    if (nextEmail !== (currentCompany.email ?? null)) patch.email = nextEmail;

    const nextPhone = normalizeOptionalString(form.phone);
    if (nextPhone !== (currentCompany.phone ?? null)) patch.phone = nextPhone;

    const trimmedYear = form.year_established.trim();
    const nextYear = trimmedYear.length > 0 ? Number(trimmedYear) : null;
    if (nextYear !== (currentCompany.year_established ?? null)) patch.year_established = nextYear;

    const nextSize = form.company_size ? form.company_size : null;
    if (nextSize !== (currentCompany.company_size ?? null)) patch.company_size = nextSize;

    const nextCountry = normalizeOptionalString(form.country);
    if (nextCountry !== (currentCompany.country ?? null)) patch.country = nextCountry;

    const nextState = normalizeOptionalString(form.state);
    if (nextState !== (currentCompany.state ?? null)) patch.state = nextState;

    const nextCity = normalizeOptionalString(form.city);
    if (nextCity !== (currentCompany.city ?? null)) patch.city = nextCity;

    return patch;
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken || !company || !canEdit) return;

    const errors = validateForm();
    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      setSaveError(null);
      setStatusMessage(null);
      return;
    }

    const patch = buildDiffPayload(company);
    if (Object.keys(patch).length === 0) {
      setSaveError(null);
      setStatusMessage("No changes to save.");
      return;
    }

    setSaving(true);
    setSaveError(null);
    setStatusMessage(null);

    const result = await updateCompany(params.id, patch, auth.accessToken);
    setSaving(false);

    if (!result.success) {
      setSaveError(result.error.message);
      return;
    }

    setCompany(result.data);
    setForm(toFormState(result.data));
    setStatusMessage("Saved.");
  }

  async function handleDelete() {
    if (!auth.accessToken) return;
    setDeleting(true);
    const result = await deleteCompany(params.id, auth.accessToken);
    setDeleting(false);
    if (result.success) {
      router.push("/companies");
    } else {
      setSaveError(result.error.message);
    }
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <p>
        <Link href={`/companies/${params.id}`} className="text-sm text-accent hover:text-accent-hover">
          &larr; Back to dashboard
        </Link>
      </p>
      <h1 className="mt-2 font-display text-xl font-semibold text-ink">Company settings</h1>

      {!canEdit && (
        <p className="mt-1 text-sm text-ink-muted">You have view-only access to this company&apos;s settings.</p>
      )}

      <form
        noValidate
        onSubmit={handleSave}
        className="mt-6 flex max-w-[620px] flex-col gap-6"
        style={{ opacity: canEdit ? 1 : 0.6 }}
      >
        <fieldset disabled={!canEdit} className="space-y-6 border-none p-0">
          <section className="space-y-4">
            <h2 className="text-sm font-semibold text-ink">Core Profile</h2>
            <Input
              label="Company name"
              id="name"
              required
              maxLength={255}
              error={fieldErrors.name}
              value={form.name}
              onChange={(e) => updateField("name", e.target.value)}
            />
            <Input
              label={
                isEditor ? (
                  <>
                    Legal name <span className="text-ink-muted">(Admin/Owner only)</span>
                  </>
                ) : (
                  "Legal name"
                )
              }
              id="legal_name"
              required={!isEditor}
              maxLength={255}
              disabled={isEditor}
              error={fieldErrors.legal_name}
              value={form.legal_name}
              onChange={(e) => updateField("legal_name", e.target.value)}
            />
            <Textarea
              label="Description"
              id="description"
              rows={3}
              maxLength={5000}
              value={form.description}
              onChange={(e) => updateField("description", e.target.value)}
            />
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <Input
                  label="Industry"
                  id="industry"
                  list={industrySuggestions.length > 0 ? "company-settings-industries" : undefined}
                  maxLength={120}
                  value={form.industry}
                  onChange={(e) => updateField("industry", e.target.value)}
                />
                {industrySuggestions.length > 0 && (
                  <datalist id="company-settings-industries">
                    {industrySuggestions.map((ind) => (
                      <option key={ind} value={ind} />
                    ))}
                  </datalist>
                )}
              </div>
              <Input
                label="Website"
                id="website"
                type="url"
                maxLength={2048}
                placeholder="https://example.com"
                error={fieldErrors.website}
                value={form.website}
                onChange={(e) => updateField("website", e.target.value)}
              />
            </div>
          </section>

          <section className="space-y-4 border-t border-border pt-6">
            <h2 className="text-sm font-semibold text-ink">Contact &amp; Scale</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Contact email"
                id="email"
                type="email"
                error={fieldErrors.email}
                value={form.email}
                onChange={(e) => updateField("email", e.target.value)}
              />
              <Input
                label="Phone"
                id="phone"
                type="tel"
                maxLength={32}
                value={form.phone}
                onChange={(e) => updateField("phone", e.target.value)}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Year established"
                id="year_established"
                type="number"
                min={1800}
                max={2100}
                error={fieldErrors.year_established}
                value={form.year_established}
                onChange={(e) => updateField("year_established", e.target.value)}
              />
              <Select
                label="Company size"
                id="company_size"
                value={form.company_size}
                onChange={(e) => updateField("company_size", e.target.value as CompanySize | "")}
              >
                <option value="">Select…</option>
                {COMPANY_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size} employees
                  </option>
                ))}
              </Select>
            </div>
          </section>

          <section className="space-y-4 border-t border-border pt-6">
            <h2 className="text-sm font-semibold text-ink">Headquarters Location</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Input
                label="Country"
                id="country"
                maxLength={120}
                value={form.country}
                onChange={(e) => updateField("country", e.target.value)}
              />
              <Input
                label="State"
                id="state"
                maxLength={120}
                value={form.state}
                onChange={(e) => updateField("state", e.target.value)}
              />
              <Input
                label="City"
                id="city"
                maxLength={120}
                value={form.city}
                onChange={(e) => updateField("city", e.target.value)}
              />
            </div>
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

      <hr className="my-10 border-t border-border" />

      <section>
        <h2 className="font-display text-lg font-semibold text-ink">Transfer ownership</h2>
        <p className="mt-2 text-sm text-ink-muted">
          Ownership transfer is available via the API (
          <code className="font-mono text-xs">PATCH /companies/{"{id}"}/members/{"{member}"}</code> with{" "}
          <code className="font-mono text-xs">role: &quot;owner&quot;</code>) — see{" "}
          <code className="font-mono text-xs">docs/adr/0024-ownership-transfer-mechanism.md</code>. A full
          member-picker UI for this is out of Module 3A&apos;s scope; this placeholder confirms the settings page
          has a home for it.
        </p>
        <Button type="button" variant="secondary" disabled className="mt-3 cursor-not-allowed">
          Transfer ownership (coming soon)
        </Button>
      </section>

      {canDelete && (
        <section className="mt-10">
          <h2 className="font-display text-lg font-semibold text-ink">Danger zone</h2>
          {!confirmingDelete ? (
            <Button type="button" variant="danger" className="mt-3" onClick={() => setConfirmingDelete(true)}>
              Delete company
            </Button>
          ) : (
            <div className="mt-3 rounded-lg border border-danger bg-canvas p-5">
              <p className="text-sm text-ink">
                This archives <strong>{company.name}</strong>. It will no longer appear in search or be
                accessible via its public profile. This cannot be undone from the UI.
              </p>
              <div className="mt-3 flex gap-3">
                <Button type="button" variant="danger" disabled={deleting} onClick={handleDelete}>
                  {deleting ? "Deleting…" : "Confirm delete"}
                </Button>
                <Button type="button" variant="secondary" onClick={() => setConfirmingDelete(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
