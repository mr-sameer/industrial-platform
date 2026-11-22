"use client";

import type { ProductSpecification, SpecificationDataType } from "@platform/shared-types";
import { ChevronDown, ChevronUp, Plus, Tags, Trash2 } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { createCategorySpecification, deleteCategorySpecification } from "@/lib/products";
import {
  createSpecificationAlias,
  deleteSpecificationAlias,
  listSpecificationAliases,
  type SpecificationAlias,
} from "@/lib/taxonomy";

const DATATYPES: SpecificationDataType[] = ["number", "text", "enum", "boolean", "range"];

export interface ProductSpecificationEditorProps {
  categoryId: string | null;
  specifications: ProductSpecification[];
  loading?: boolean;
  values: Record<string, string>;
  onChange: (specificationId: string, value: string) => void;
  accessToken?: string | null;
  onSpecificationCreated?: (created: ProductSpecification) => void;
  onSpecificationDeleted?: (specificationId: string) => void;
  disabled?: boolean;
  errors?: Record<string, string>;
}

/**
 * Shared dynamic specification editor for canonical Products. Renders controls
 * matching each ProductSpecification's datatype & unit, manages category
 * specification creation/deletion, and lazily manages specification aliases.
 */
export function ProductSpecificationEditor({
  categoryId,
  specifications,
  loading = false,
  values,
  onChange,
  accessToken,
  onSpecificationCreated,
  onSpecificationDeleted,
  disabled = false,
  errors = {},
}: ProductSpecificationEditorProps) {
  const [showAddForm, setShowAddForm] = useState(false);
  const [specName, setSpecName] = useState("");
  const [specUnit, setSpecUnit] = useState("");
  const [specDatatype, setSpecDatatype] = useState<SpecificationDataType>("text");
  const [specEnumOptions, setSpecEnumOptions] = useState("");
  const [specRequired, setSpecRequired] = useState(false);
  const [addingSpec, setAddingSpec] = useState(false);
  const [addSpecError, setAddSpecError] = useState<string | null>(null);

  const [confirmDeleteSpecId, setConfirmDeleteSpecId] = useState<string | null>(null);
  const [deletingSpecId, setDeletingSpecId] = useState<string | null>(null);
  const [specActionError, setSpecActionError] = useState<string | null>(null);

  const [expandedAliasSpecId, setExpandedAliasSpecId] = useState<string | null>(null);
  const [aliasesBySpec, setAliasesBySpec] = useState<Record<string, SpecificationAlias[]>>({});
  const [aliasLoadingSpecId, setAliasLoadingSpecId] = useState<string | null>(null);
  const [aliasError, setAliasError] = useState<string | null>(null);
  const [newAliasText, setNewAliasText] = useState("");
  const [savingAlias, setSavingAlias] = useState(false);

  async function handleAddSpecification() {
    if (!categoryId || !accessToken) return;
    const trimmedName = specName.trim();
    if (!trimmedName) {
      setAddSpecError("Specification name is required.");
      return;
    }

    let parsedOptions: string[] | null = null;
    if (specDatatype === "enum") {
      parsedOptions = specEnumOptions
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (parsedOptions.length === 0) {
        setAddSpecError("Provide at least one comma-separated option for enum datatype.");
        return;
      }
    }

    setAddingSpec(true);
    setAddSpecError(null);
    const res = await createCategorySpecification(
      categoryId,
      {
        name: trimmedName,
        unit: specUnit.trim() || null,
        datatype: specDatatype,
        enum_options: parsedOptions,
        required: specRequired,
      },
      accessToken
    );
    setAddingSpec(false);

    if (!res.success) {
      setAddSpecError(res.error.message);
      return;
    }

    setSpecName("");
    setSpecUnit("");
    setSpecDatatype("text");
    setSpecEnumOptions("");
    setSpecRequired(false);
    setShowAddForm(false);
    onSpecificationCreated?.(res.data);
  }

  async function handleDeleteSpecification(specId: string) {
    if (!categoryId || !accessToken || typeof deleteCategorySpecification !== "function") return;
    setDeletingSpecId(specId);
    setSpecActionError(null);
    const res = await deleteCategorySpecification(categoryId, specId, accessToken);
    setDeletingSpecId(null);

    if (!res.success) {
      setSpecActionError(res.error.message);
      setConfirmDeleteSpecId(null);
      return;
    }

    setConfirmDeleteSpecId(null);
    if (expandedAliasSpecId === specId) {
      setExpandedAliasSpecId(null);
    }
    onSpecificationDeleted?.(specId);
  }

  async function handleToggleAliases(specId: string) {
    if (expandedAliasSpecId === specId) {
      setExpandedAliasSpecId(null);
      setAliasError(null);
      return;
    }

    setExpandedAliasSpecId(specId);
    setAliasError(null);
    setNewAliasText("");

    if (aliasesBySpec[specId] || typeof listSpecificationAliases !== "function") {
      return;
    }

    setAliasLoadingSpecId(specId);
    const res = await listSpecificationAliases(specId);
    setAliasLoadingSpecId(null);
    if (!res.success) {
      setAliasError(res.error.message);
      return;
    }
    setAliasesBySpec((prev) => ({ ...prev, [specId]: res.data }));
  }

  async function handleCreateAlias(specId: string) {
    if (!accessToken || typeof createSpecificationAlias !== "function") return;
    const trimmed = newAliasText.trim();
    if (!trimmed) {
      setAliasError("Enter an alias label first.");
      return;
    }

    setSavingAlias(true);
    setAliasError(null);
    const res = await createSpecificationAlias(specId, { alias: trimmed }, accessToken);
    setSavingAlias(false);

    if (!res.success) {
      setAliasError(res.error.message);
      return;
    }

    setAliasesBySpec((prev) => ({
      ...prev,
      [specId]: [...(prev[specId] ?? []), res.data],
    }));
    setNewAliasText("");
  }

  async function handleDeleteAlias(specId: string, aliasId: string) {
    if (!accessToken || typeof deleteSpecificationAlias !== "function") return;
    setSavingAlias(true);
    setAliasError(null);
    const res = await deleteSpecificationAlias(specId, aliasId, accessToken);
    setSavingAlias(false);

    if (!res.success) {
      setAliasError(res.error.message);
      return;
    }

    setAliasesBySpec((prev) => ({
      ...prev,
      [specId]: (prev[specId] ?? []).filter((a) => a.id !== aliasId),
    }));
  }

  return (
    <section className="rounded-lg border border-border bg-canvas p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">Technical Specifications</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            Values are scoped to specifications defined on this product&apos;s category.
          </p>
        </div>
        {categoryId && accessToken && !disabled && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              setAddSpecError(null);
              setShowAddForm((prev) => !prev);
            }}
          >
            <Plus size={14} aria-hidden />
            {showAddForm ? "Close spec form" : "Add specification"}
          </Button>
        )}
      </div>

      {specActionError && (
        <p role="alert" className="mt-3 text-xs text-danger">
          {specActionError}
        </p>
      )}

      {showAddForm && categoryId && accessToken && !disabled && (
        <div className="mt-4 rounded-md border border-border-strong bg-surface p-4 space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
            New Category Specification
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Input
              id="new_spec_name"
              label="Specification name *"
              maxLength={120}
              placeholder="e.g. Flow Rate"
              value={specName}
              onChange={(e) => setSpecName(e.target.value)}
            />
            <Input
              id="new_spec_unit"
              label="Unit (optional)"
              maxLength={40}
              placeholder="e.g. L/min, bar, kW"
              value={specUnit}
              onChange={(e) => setSpecUnit(e.target.value)}
            />
            <Select
              id="new_spec_datatype"
              label="Datatype"
              value={specDatatype}
              onChange={(e) => setSpecDatatype(e.target.value as SpecificationDataType)}
            >
              {DATATYPES.map((dt) => (
                <option key={dt} value={dt}>
                  {dt}
                </option>
              ))}
            </Select>
          </div>
          {specDatatype === "enum" && (
            <Input
              id="new_spec_enum_options"
              label="Enum options (comma-separated)"
              placeholder="e.g. SS304, SS316, Cast Iron"
              value={specEnumOptions}
              onChange={(e) => setSpecEnumOptions(e.target.value)}
            />
          )}
          <label className="flex items-center gap-2 text-xs text-ink">
            <input
              type="checkbox"
              checked={specRequired}
              onChange={(e) => setSpecRequired(e.target.checked)}
              className="h-4 w-4 rounded border-border-strong accent-accent"
            />
            Required specification for products in this category
          </label>
          {addSpecError && (
            <p role="alert" className="text-xs text-danger">
              {addSpecError}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="button" size="sm" disabled={addingSpec} onClick={handleAddSpecification}>
              {addingSpec ? "Saving spec…" : "Create specification"}
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowAddForm(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      {!categoryId && (
        <p className="mt-4 text-sm text-ink-muted">
          Select a product category first to configure technical specifications.
        </p>
      )}

      {categoryId && loading && (
        <p className="mt-4 text-sm text-ink-muted">Loading category specifications…</p>
      )}

      {categoryId && !loading && specifications.length === 0 && (
        <p className="mt-4 text-sm text-ink-muted">
          No specifications defined for this category yet.
        </p>
      )}

      {categoryId && !loading && specifications.length > 0 && (
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          {specifications.map((spec) => {
            const val = values[spec.id] ?? "";
            const inputId = `spec-${spec.id}`;
            const aliasesOpen = expandedAliasSpecId === spec.id;
            const aliases = aliasesBySpec[spec.id] ?? [];
            const labelNode = (
              <span className="inline-flex flex-wrap items-center gap-1.5">
                <span>{spec.name}</span>
                {spec.unit && <span className="font-mono text-xs text-ink-muted">({spec.unit})</span>}
                {spec.required && <Badge variant="accent">Required</Badge>}
              </span>
            );

            let fieldControl: JSX.Element;
            if (spec.datatype === "enum" && spec.enum_options && spec.enum_options.length > 0) {
              fieldControl = (
                <Select
                  id={inputId}
                  label={`${spec.name}${spec.unit ? ` (${spec.unit})` : ""}${spec.required ? " *" : ""}`}
                  disabled={disabled}
                  error={errors[spec.id]}
                  value={val}
                  onChange={(e) => onChange(spec.id, e.target.value)}
                >
                  <option value="">Not specified</option>
                  {spec.enum_options.map((opt) => (
                    <option key={opt} value={opt}>
                      {opt}
                    </option>
                  ))}
                </Select>
              );
            } else if (spec.datatype === "boolean") {
              fieldControl = (
                <Select
                  id={inputId}
                  label={`${spec.name}${spec.unit ? ` (${spec.unit})` : ""}${spec.required ? " *" : ""}`}
                  disabled={disabled}
                  error={errors[spec.id]}
                  value={val}
                  onChange={(e) => onChange(spec.id, e.target.value)}
                >
                  <option value="">Not specified</option>
                  <option value="true">Yes (true)</option>
                  <option value="false">No (false)</option>
                </Select>
              );
            } else {
              fieldControl = (
                <Input
                  id={inputId}
                  label={labelNode}
                  type={spec.datatype === "number" ? "number" : "text"}
                  step={spec.datatype === "number" ? "any" : undefined}
                  disabled={disabled}
                  error={errors[spec.id]}
                  placeholder={
                    spec.datatype === "range"
                      ? "e.g. 10-50"
                      : spec.unit
                        ? `Value in ${spec.unit}`
                        : "Enter value"
                  }
                  value={val}
                  onChange={(e) => onChange(spec.id, e.target.value)}
                />
              );
            }

            return (
              <div key={spec.id} className="space-y-2 rounded-md border border-border/70 bg-surface/40 p-3">
                {fieldControl}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => handleToggleAliases(spec.id)}
                    className="inline-flex items-center gap-1 text-xs text-ink-muted hover:text-ink"
                  >
                    <Tags size={12} aria-hidden />
                    <span>Aliases</span>
                    {aliasesOpen ? <ChevronUp size={12} aria-hidden /> : <ChevronDown size={12} aria-hidden />}
                  </button>

                  {categoryId && accessToken && !disabled && (
                    confirmDeleteSpecId === spec.id ? (
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="danger"
                          size="sm"
                          disabled={deletingSpecId === spec.id}
                          onClick={() => handleDeleteSpecification(spec.id)}
                        >
                          {deletingSpecId === spec.id ? "Deleting…" : "Confirm remove"}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setConfirmDeleteSpecId(null)}
                        >
                          Cancel
                        </Button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setSpecActionError(null);
                          setConfirmDeleteSpecId(spec.id);
                        }}
                        className="inline-flex items-center gap-1 text-xs text-ink-muted hover:text-danger"
                      >
                        <Trash2 size={12} aria-hidden />
                        <span>Remove spec</span>
                      </button>
                    )
                  )}
                </div>

                {aliasesOpen && (
                  <div className="space-y-2 rounded border border-border bg-canvas p-2.5 text-xs">
                    {aliasLoadingSpecId === spec.id && (
                      <p className="text-ink-muted">Loading specification aliases…</p>
                    )}
                    {aliasError && (
                      <p role="alert" className="text-danger">
                        {aliasError}
                      </p>
                    )}
                    {aliasLoadingSpecId !== spec.id && aliases.length === 0 && !aliasError && (
                      <p className="text-ink-muted">No aliases recorded for this specification yet.</p>
                    )}
                    {aliases.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {aliases.map((item) => (
                          <span
                            key={item.id}
                            className="inline-flex items-center gap-1 rounded border border-border bg-surface px-2 py-0.5 text-ink"
                          >
                            <span>{item.alias}</span>
                            {accessToken && !disabled && (
                              <button
                                type="button"
                                aria-label={`Delete alias ${item.alias}`}
                                disabled={savingAlias}
                                onClick={() => handleDeleteAlias(spec.id, item.id)}
                                className="text-ink-faint hover:text-danger"
                              >
                                &times;
                              </button>
                            )}
                          </span>
                        ))}
                      </div>
                    )}
                    {accessToken && !disabled && (
                      <div className="flex gap-1.5 pt-1">
                        <input
                          type="text"
                          aria-label={`Add alias for ${spec.name}`}
                          placeholder="Add alias label…"
                          value={newAliasText}
                          onChange={(e) => setNewAliasText(e.target.value)}
                          className="h-7 flex-1 rounded border border-border-strong bg-canvas px-2 text-xs text-ink placeholder:text-ink-faint"
                        />
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          disabled={savingAlias}
                          onClick={() => handleCreateAlias(spec.id)}
                        >
                          Add alias
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
