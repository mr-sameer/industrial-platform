"use client";

import { Check, Plus, X } from "lucide-react";
import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";

export interface TagSelectorFieldProps {
  id: string;
  label: string;
  badge?: ReactNode;
  description?: string;
  values: string[];
  onChange: (nextValues: string[]) => void;
  options?: string[];
  optionsLoading?: boolean;
  emptyOptionsMessage?: string;
  allowCustom?: boolean;
  maxItems: number;
  disabled?: boolean;
  placeholder?: string;
}

const MAX_VISIBLE_OPTIONS = 24;

/**
 * Reusable searchable multi-select and controlled tag-entry field for
 * company industrial classifications and capabilities.
 */
export function TagSelectorField({
  id,
  label,
  badge,
  description,
  values,
  onChange,
  options,
  optionsLoading = false,
  emptyOptionsMessage,
  allowCustom = true,
  maxItems,
  disabled = false,
  placeholder = "Search or add item…",
}: TagSelectorFieldProps) {
  const [query, setQuery] = useState("");
  const [limitError, setLimitError] = useState<string | null>(null);

  const selectedLower = useMemo(
    () => new Set(values.map((v) => v.toLowerCase())),
    [values]
  );

  const filteredOptions = useMemo(() => {
    if (!options || options.length === 0) return [];
    const seen = new Set<string>();
    const deduped: string[] = [];
    for (const raw of options) {
      const trimmed = raw.trim();
      const lower = trimmed.toLowerCase();
      if (trimmed && !seen.has(lower)) {
        seen.add(lower);
        deduped.push(trimmed);
      }
    }
    const q = query.trim().toLowerCase();
    if (!q) return deduped;
    return deduped.filter((opt) => opt.toLowerCase().includes(q));
  }, [options, query]);

  const visibleOptions = filteredOptions.slice(0, MAX_VISIBLE_OPTIONS);

  function addValue(raw: string) {
    if (disabled) return;
    const trimmed = raw.trim();
    if (!trimmed) return;

    if (selectedLower.has(trimmed.toLowerCase())) {
      setQuery("");
      setLimitError(null);
      return;
    }

    if (values.length >= maxItems) {
      setLimitError(`Maximum of ${maxItems} items reached.`);
      return;
    }

    setLimitError(null);
    onChange([...values, trimmed]);
    setQuery("");
  }

  function removeValue(target: string) {
    if (disabled) return;
    setLimitError(null);
    onChange(values.filter((v) => v.toLowerCase() !== target.toLowerCase()));
  }

  function toggleOption(option: string) {
    if (disabled) return;
    if (selectedLower.has(option.toLowerCase())) {
      removeValue(option);
    } else {
      addValue(option);
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (!query.trim()) return;

    if (allowCustom) {
      addValue(query);
      return;
    }

    const exact = filteredOptions.find(
      (opt) => opt.toLowerCase() === query.trim().toLowerCase()
    );
    if (exact) {
      toggleOption(exact);
    } else if (filteredOptions.length === 1 && filteredOptions[0]) {
      toggleOption(filteredOptions[0]);
    }
  }

  const trimmedQuery = query.trim();
  const canShowCustomAdd =
    allowCustom &&
    !disabled &&
    trimmedQuery.length > 0 &&
    !selectedLower.has(trimmedQuery.toLowerCase());

  return (
    <div className="rounded-lg border border-border bg-canvas p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={id} className="inline-flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
          <span>{label}</span>
          {badge}
        </label>
        <span className="font-mono text-xs text-ink-muted">
          {values.length}/{maxItems}
        </span>
      </div>

      {description && <p className="mt-1 text-xs text-ink-muted">{description}</p>}

      {values.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5" aria-label={`Selected ${label}`}>
          {values.map((val) => (
            <span
              key={val}
              className="inline-flex items-center gap-1 rounded-full border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink"
            >
              <span>{val}</span>
              {!disabled && (
                <button
                  type="button"
                  aria-label={`Remove ${val}`}
                  onClick={() => removeValue(val)}
                  className="rounded-full p-0.5 text-ink-muted transition-colors hover:bg-surface-hover hover:text-ink"
                >
                  <X size={12} aria-hidden />
                </button>
              )}
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-2.5 text-xs text-ink-faint">None selected yet.</p>
      )}

      {!disabled && (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <input
              id={id}
              type="text"
              value={query}
              placeholder={placeholder}
              onKeyDown={handleKeyDown}
              onChange={(e) => {
                setQuery(e.target.value);
                if (limitError) setLimitError(null);
              }}
              className={cn(
                "h-9 min-w-[200px] flex-1 rounded-md border border-border-strong bg-canvas px-3 text-sm text-ink",
                "placeholder:text-ink-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20"
              )}
            />
            {canShowCustomAdd && (
              <Button type="button" variant="secondary" size="sm" onClick={() => addValue(trimmedQuery)}>
                <Plus size={14} aria-hidden />
                Add &ldquo;{trimmedQuery}&rdquo;
              </Button>
            )}
          </div>

          {limitError && (
            <p role="alert" className="mt-2 text-xs text-danger">
              {limitError}
            </p>
          )}

          {optionsLoading && (
            <p className="mt-2.5 text-xs text-ink-muted">Loading taxonomy options…</p>
          )}

          {!optionsLoading && options && options.length === 0 && emptyOptionsMessage && (
            <p className="mt-2.5 text-xs text-ink-muted">{emptyOptionsMessage}</p>
          )}

          {!optionsLoading && visibleOptions.length > 0 && (
            <div className="mt-3">
              <div className="flex flex-wrap gap-1.5" role="group" aria-label={`${label} options`}>
                {visibleOptions.map((option) => {
                  const isSelected = selectedLower.has(option.toLowerCase());
                  return (
                    <button
                      key={option}
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => toggleOption(option)}
                      className={cn(
                        "inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-xs transition-colors",
                        isSelected
                          ? "border-accent bg-accent-subtle font-medium text-accent-hover"
                          : "border-border bg-surface text-ink-muted hover:border-border-strong hover:text-ink"
                      )}
                    >
                      {isSelected && <Check size={12} aria-hidden />}
                      <span>{option}</span>
                    </button>
                  );
                })}
              </div>
              {filteredOptions.length > MAX_VISIBLE_OPTIONS && (
                <p className="mt-2 text-xs text-ink-muted">
                  Showing {MAX_VISIBLE_OPTIONS} of {filteredOptions.length} options — type above to filter.
                </p>
              )}
            </div>
          )}

          {!optionsLoading && options && options.length > 0 && visibleOptions.length === 0 && trimmedQuery.length > 0 && (
            <p className="mt-2 text-xs text-ink-muted">
              No matching options found.{allowCustom ? " Press Enter or click Add to enter a custom value." : ""}
            </p>
          )}
        </>
      )}
    </div>
  );
}
