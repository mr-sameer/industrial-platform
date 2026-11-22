"use client";

import type {
  ApiResponse,
  DiscoverySuggestion,
  DiscoverySuggestionsResponse,
} from "@platform/shared-types";
import {
  ArrowRight,
  Building2,
  Factory,
  FolderTree,
  Loader2,
  Package,
  Search,
  Sparkles,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { apiFetch } from "@/lib/api-client";
import { cn } from "@/lib/cn";

const SUGGESTION_ICONS: Record<DiscoverySuggestion["type"], LucideIcon> = {
  company: Building2,
  product: Package,
  industry: Factory,
  category: FolderTree,
  phrase: Sparkles,
};

const SUGGESTION_TYPE_LABELS: Record<DiscoverySuggestion["type"], string> = {
  company: "Company",
  product: "Product",
  industry: "Industry",
  category: "Category",
  phrase: "Query",
};

async function defaultFetchSuggestions(
  query: string,
  signal: AbortSignal
): Promise<ApiResponse<DiscoverySuggestionsResponse>> {
  const params = new URLSearchParams({ q: query });
  return apiFetch<DiscoverySuggestionsResponse>(
    `/api/v1/discovery/suggestions?${params.toString()}`,
    { signal }
  );
}

export interface IntelligentSearchComposerProps {
  variant?: "studio" | "editorial";
  initialQuery?: string;
  placeholder?: string;
  debounceMs?: number;
  showConsultAction?: boolean;
  onSubmitQuery?: (query: string) => void;
  fetchSuggestions?: (
    query: string,
    signal: AbortSignal
  ) => Promise<ApiResponse<DiscoverySuggestionsResponse>>;
  className?: string;
}

export function IntelligentSearchComposer({
  variant = "editorial",
  initialQuery = "",
  placeholder = "Ask anything about industrial manufacturers, specifications, or suppliers…",
  debounceMs = 250,
  showConsultAction = true,
  onSubmitQuery,
  fetchSuggestions = defaultFetchSuggestions,
  className,
}: IntelligentSearchComposerProps) {
  const router = useRouter();
  const listboxId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const [query, setQuery] = useState(initialQuery);
  const [hasInteracted, setHasInteracted] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<DiscoverySuggestion[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(-1);

  useEffect(() => {
    setQuery(initialQuery);
  }, [initialQuery]);

  useEffect(() => {
    if (!hasInteracted) return;
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      setErrorMessage(null);
      setIsLoading(false);
      setSelectedIndex(-1);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorMessage(null);

    const timer = setTimeout(() => {
      fetchSuggestions(trimmed, controller.signal)
        .then((res) => {
          if (controller.signal.aborted) return;
          if (res.success) {
            setSuggestions(res.data.suggestions);
            setSelectedIndex(-1);
            setErrorMessage(null);
          } else if (res.error.code !== "ABORTED") {
            setSuggestions([]);
            setSelectedIndex(-1);
            setErrorMessage(res.error.message || "Unable to load suggestions.");
          }
        })
        .catch(() => {
          if (controller.signal.aborted) return;
          setSuggestions([]);
          setSelectedIndex(-1);
          setErrorMessage("Unable to load suggestions.");
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setIsLoading(false);
          }
        });
    }, debounceMs);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, hasInteracted, debounceMs, fetchSuggestions]);

  useEffect(() => {
    function handleOutsideMouseDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideMouseDown);
    return () => document.removeEventListener("mousedown", handleOutsideMouseDown);
  }, []);

  const submitQuery = useCallback(
    (rawValue: string) => {
      const trimmed = rawValue.trim();
      if (trimmed.length < 2) return;
      setIsOpen(false);
      setSelectedIndex(-1);
      if (onSubmitQuery) {
        onSubmitQuery(trimmed);
        return;
      }
      router.push(`/discover?q=${encodeURIComponent(trimmed)}`);
    },
    [onSubmitQuery, router]
  );

  function handleFormSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    submitQuery(query);
  }

  function handleInputChange(e: ChangeEvent<HTMLInputElement>) {
    setHasInteracted(true);
    setQuery(e.target.value);
    setIsOpen(true);
    setSelectedIndex(-1);
  }

  function handleSelectSuggestion(suggestion: DiscoverySuggestion) {
    setQuery(suggestion.text);
    setIsOpen(false);
    setSelectedIndex(-1);
    submitQuery(suggestion.text);
  }

  function handleClear() {
    setQuery("");
    setSuggestions([]);
    setErrorMessage(null);
    setIsOpen(false);
    setSelectedIndex(-1);
    inputRef.current?.focus();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      if (suggestions.length > 0) {
        e.preventDefault();
        setIsOpen(true);
        setSelectedIndex((prev) => (prev + 1) % suggestions.length);
      }
      return;
    }

    if (e.key === "ArrowUp") {
      if (suggestions.length > 0) {
        e.preventDefault();
        setIsOpen(true);
        setSelectedIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
      }
      return;
    }

    if (e.key === "Escape") {
      setIsOpen(false);
      setSelectedIndex(-1);
      return;
    }

    if (e.key === "Enter") {
      e.preventDefault();
      if (isOpen && selectedIndex >= 0 && selectedIndex < suggestions.length) {
        const chosen = suggestions[selectedIndex];
        if (chosen) {
          handleSelectSuggestion(chosen);
          return;
        }
      }
      submitQuery(query);
    }
  }

  const isStudio = variant === "studio";
  const trimmedQuery = query.trim();
  const canSubmit = trimmedQuery.length >= 2;
  const showDropdown =
    isOpen && canSubmit && (isLoading || errorMessage !== null || suggestions.length > 0);
  const consultHref = canSubmit
    ? `/consult?q=${encodeURIComponent(trimmedQuery)}`
    : "/consult";
  const activeDescendant =
    showDropdown && selectedIndex >= 0 ? `${listboxId}-option-${selectedIndex}` : undefined;

  return (
    <div ref={containerRef} className={cn("w-full max-w-2xl", className)}>
      <div className="relative">
        <form onSubmit={handleFormSubmit} role="search" aria-label="Search industrial intelligence">
          <div
            className={cn(
              "flex items-center gap-2.5 rounded-2xl border px-4 py-2.5 transition-all",
              isStudio
                ? "border-studio-border bg-studio-surface text-ink-inverse shadow-popover focus-within:border-accent focus-within:ring-2 focus-within:ring-accent"
                : "border-border-strong bg-canvas text-ink shadow-popover focus-within:border-accent focus-within:ring-2 focus-within:ring-accent"
            )}
          >
            <Search
              size={18}
              className={cn("shrink-0", isStudio ? "text-accent" : "text-ink-muted")}
              aria-hidden
            />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={handleInputChange}
              onKeyDown={handleKeyDown}
              onFocus={() => {
                if (canSubmit && (suggestions.length > 0 || errorMessage !== null)) {
                  setIsOpen(true);
                }
              }}
              placeholder={placeholder}
              role="combobox"
              aria-label="Ask ForgeX"
              aria-autocomplete="list"
              aria-expanded={showDropdown}
              aria-controls={showDropdown ? listboxId : undefined}
              aria-activedescendant={activeDescendant}
              className={cn(
                "min-w-0 flex-1 bg-transparent text-sm outline-none focus:outline-none focus-visible:outline-none sm:text-base",
                isStudio
                  ? "text-ink-inverse placeholder:text-ink-inverse-muted"
                  : "text-ink placeholder:text-ink-faint"
              )}
            />

            {isLoading && (
              <Loader2
                size={16}
                className="shrink-0 animate-spin text-accent"
                aria-label="Loading suggestions"
              />
            )}

            {query.length > 0 && (
              <button
                type="button"
                onClick={handleClear}
                aria-label="Clear search"
                className={cn(
                  "flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-colors",
                  isStudio
                    ? "text-ink-inverse-muted hover:bg-studio hover:text-ink-inverse"
                    : "text-ink-muted hover:bg-surface hover:text-ink"
                )}
              >
                <X size={14} aria-hidden />
              </button>
            )}

            <button
              type="submit"
              disabled={!canSubmit}
              aria-label="Submit search"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
            >
              <ArrowRight size={16} aria-hidden />
            </button>
          </div>
        </form>

        {showDropdown && (
          <div
            id={listboxId}
            role="listbox"
            aria-label="Industrial search suggestions"
            className={cn(
              "absolute left-0 right-0 top-full z-50 mt-2 overflow-hidden rounded-xl border shadow-dialog",
              isStudio
                ? "border-studio-border bg-studio-surface text-ink-inverse"
                : "border-border-strong bg-canvas text-ink"
            )}
          >
            {isLoading && suggestions.length === 0 && !errorMessage && (
              <div
                className={cn(
                  "px-4 py-3 text-sm",
                  isStudio ? "text-ink-inverse-muted" : "text-ink-muted"
                )}
              >
                Searching industrial knowledge…
              </div>
            )}

            {errorMessage && (
              <div
                role="status"
                className="bg-danger-subtle px-4 py-3 text-sm text-danger"
              >
                {errorMessage}
              </div>
            )}

            {suggestions.length > 0 && (
              <ul role="presentation" className="max-h-72 overflow-y-auto py-1">
                {suggestions.map((suggestion, idx) => {
                  const Icon = SUGGESTION_ICONS[suggestion.type] ?? Sparkles;
                  const isSelected = idx === selectedIndex;

                  return (
                    <li
                      key={`${suggestion.type}-${suggestion.text}-${idx}`}
                      id={`${listboxId}-option-${idx}`}
                      role="option"
                      aria-selected={isSelected}
                      onMouseDown={(event) => {
                        event.preventDefault();
                      }}
                      onClick={() => handleSelectSuggestion(suggestion)}
                      onMouseEnter={() => setSelectedIndex(idx)}
                      className={cn(
                        "flex cursor-pointer items-center gap-3 px-4 py-2.5 text-sm transition-colors",
                        isStudio
                          ? isSelected
                            ? "bg-studio text-ink-inverse"
                            : "hover:bg-studio"
                          : isSelected
                            ? "bg-accent-subtle text-ink"
                            : "hover:bg-surface"
                      )}
                    >
                      <span
                        className={cn(
                          "flex h-7 w-7 shrink-0 items-center justify-center rounded-md border",
                          isStudio
                            ? "border-studio-border bg-studio text-accent"
                            : "border-border bg-surface text-ink-muted"
                        )}
                      >
                        <Icon size={14} aria-hidden />
                      </span>
                      <span className="min-w-0 flex-1 truncate font-medium">{suggestion.text}</span>
                      <span
                        className={cn(
                          "shrink-0 text-[11px] font-medium uppercase tracking-wide",
                          isStudio ? "text-ink-inverse-muted" : "text-ink-faint"
                        )}
                      >
                        {SUGGESTION_TYPE_LABELS[suggestion.type]}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>

      {showConsultAction && (
        <div className="mt-2.5 flex flex-col gap-1.5 px-1 text-xs sm:flex-row sm:items-center sm:justify-between">
          <span className={isStudio ? "text-ink-inverse-muted" : "text-ink-faint"}>
            Search internal industrial records, specifications, and verified profiles.
          </span>
          <Link
            href={consultHref}
            className={cn(
              "inline-flex shrink-0 items-center gap-1 font-medium transition-colors",
              isStudio
                ? "text-accent-subtle hover:text-white"
                : "text-accent-hover hover:text-accent"
            )}
          >
            <Sparkles size={12} aria-hidden />
            <span>Requirement matching</span>
          </Link>
        </div>
      )}
    </div>
  );
}
