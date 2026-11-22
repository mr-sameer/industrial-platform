"use client";

import { ArrowRight, Sparkles, X, Bookmark, BookmarkCheck, Trash2, Loader2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, useEffect, useRef, useCallback, type FormEvent, type KeyboardEvent, type ChangeEvent } from "react";

import { useAuth } from "@/contexts/AuthContext";
import { getSuggestions, type DiscoverySuggestion, createSavedSearch, listSavedSearches, getSavedSearch, deleteSavedSearch, type SavedSearchDetail } from "@/lib/discover";

/**
 * A compact, persistent variant of the homepage's search input — same
 * visual language (Sparkles icon, rounded pill, accent focus ring) so
 * this page feels like it belongs to the same product, but not a reuse
 * of components/home/AISearchBar.tsx: that component is part of the
 * now-frozen homepage and owns its own hero-specific behavior (rotating
 * placeholder, inline dropdown). This one is simpler by design — it
 * always navigates (updates ?q=) rather than showing an inline
 * dropdown, since on this page the results ARE the page.
 * 
 * D4 Phase 2: Added autocomplete suggestions from ForgeX's internal
 * industrial knowledge. Debounced at 300ms, minimum 2 characters.
 * D4 Phase 3: Added saved searches for authenticated users.
 */
export function DiscoverySearchBar({ initialQuery }: { initialQuery: string }) {
  const { user, accessToken, resolveAuth } = useAuth();
  const [value, setValue] = useState(initialQuery);
  const [suggestions, setSuggestions] = useState<DiscoverySuggestion[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(-1);
  const [debouncedValue, setDebouncedValue] = useState("");
  const [savedSearches, setSavedSearches] = useState<SavedSearchDetail[]>([]);
  const [showSavedSearches, setShowSavedSearches] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [saveName, setSaveName] = useState("");
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const router = useRouter();
  const searchParams = useSearchParams();
  const inputRef = useRef<HTMLInputElement>(null);
  const suggestionsRef = useRef<HTMLDivElement>(null);
  const savedSearchesRef = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);

  // Load saved searches when auth resolves
  useEffect(() => {
    if (user && accessToken) {
      listSavedSearches(accessToken).then((result) => {
        if (result.ok && result.data) setSavedSearches(result.data.items);
      });
    } else {
      setSavedSearches([]);
    }
  }, [user, accessToken]);

  // Debounce the query for suggestions
  useEffect(() => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }
    debounceTimerRef.current = setTimeout(() => {
      setDebouncedValue(value);
    }, 300);
    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
    };
  }, [value]);

  // Fetch suggestions when debounced value changes
  useEffect(() => {
    if (debouncedValue.trim().length < 2) {
      setSuggestions([]);
      setShowSuggestions(false);
      return;
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;
    setIsLoading(true);

    getSuggestions(debouncedValue)
      .then(({ suggestions }) => {
        if (!controller.signal.aborted) {
          setSuggestions(suggestions);
          setShowSuggestions(suggestions.length > 0);
          setSelectedIndex(-1);
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          console.warn("Failed to fetch suggestions:", err);
          setSuggestions([]);
          setShowSuggestions(false);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [debouncedValue]);

  // Hide suggestions when clicking outside
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (inputRef.current && !inputRef.current.contains(event.target as Node)) {
        setShowSuggestions(false);
      }
      if (savedSearchesRef.current && !savedSearchesRef.current.contains(event.target as Node)) {
        setShowSavedSearches(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = value.trim();
    if (trimmed.length < 2) return;
    setShowSuggestions(false);
    setShowSavedSearches(false);
    router.push(`/discover?q=${encodeURIComponent(trimmed)}`);
  }

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    setValue(e.target.value);
    setShowSuggestions(true);
    setShowSavedSearches(false);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (!showSuggestions || suggestions.length === 0) {
      if (e.key === "Escape") {
        setShowSuggestions(false);
        setShowSavedSearches(false);
        inputRef.current?.blur();
      }
      return;
    }

    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setSelectedIndex((prev) => (prev + 1) % suggestions.length);
        break;
      case "ArrowUp":
        e.preventDefault();
        setSelectedIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length);
        break;
      case "Enter":
        e.preventDefault();
        if (selectedIndex >= 0 && selectedIndex < suggestions.length) {
          const suggestion = suggestions[selectedIndex];
          if (suggestion) {
            selectSuggestion(suggestion);
          } else {
            handleSubmit(e as unknown as FormEvent);
          }
        } else {
          handleSubmit(e as unknown as FormEvent);
        }
        break;
      case "Escape":
        setShowSuggestions(false);
        setShowSavedSearches(false);
        inputRef.current?.blur();
        break;
      case "Tab":
        // Allow tab to blur naturally
        setShowSuggestions(false);
        setShowSavedSearches(false);
        break;
    }
  }

  function selectSuggestion(suggestion: DiscoverySuggestion) {
    setValue(suggestion.text);
    setShowSuggestions(false);
    setShowSavedSearches(false);
    router.push(`/discover?q=${encodeURIComponent(suggestion.text)}`);
  }

  function handleClear() {
    setValue("");
    setSuggestions([]);
    setShowSuggestions(false);
    setShowSavedSearches(false);
    setSelectedIndex(-1);
    inputRef.current?.focus();
  }

  async function handleSaveSearch() {
    if (!accessToken || !user) {
      // Trigger login flow
      const resolved = await resolveAuth();
      if (resolved.status !== "authenticated" || !resolved.accessToken) {
        setShowSaveModal(false);
        return;
      }
    }
    const token = accessToken || (await resolveAuth()).accessToken;
    if (!token) return;

    setIsSaving(true);
    setSaveError("");

    const filters = getCurrentFilters();
    const result = await createSavedSearch(
      { name: saveName.trim(), query: value.trim(), filters },
      token
    );
    setIsSaving(false);

    if (result.ok) {
      setShowSaveModal(false);
      setSaveName("");
      // Refresh saved searches list
      const listResult = await listSavedSearches(token);
      if (listResult.ok && listResult.data) {
        setSavedSearches(listResult.data.items);
      }
    } else {
      setSaveError(result.message);
    }
  }

  function getCurrentFilters() {
    const params = new URLSearchParams(searchParams.toString());
    const filters: Record<string, string | null> = {};
    for (const key of ["country", "state", "city", "category_id", "role"]) {
      const val = params.get(key);
      if (val) filters[key] = val;
    }
    return Object.keys(filters).length > 0 ? filters : undefined;
  }

  async function handleLoadSavedSearch(saved: SavedSearchDetail) {
    setShowSavedSearches(false);
    // Build URL with saved query and filters
    const params = new URLSearchParams();
    params.set("q", saved.query);
    if (saved.filters.country) params.set("country", saved.filters.country);
    if (saved.filters.state) params.set("state", saved.filters.state);
    if (saved.filters.city) params.set("city", saved.filters.city);
    if (saved.filters.category_id) params.set("category_id", saved.filters.category_id);
    if (saved.filters.role) params.set("role", saved.filters.role);
    router.push(`/discover?${params.toString()}`);
  }

  async function handleDeleteSavedSearch(id: string) {
    if (!accessToken) return;
    setDeletingId(id);
    const result = await deleteSavedSearch(id, accessToken);
    setDeletingId(null);
    if (result.ok) {
      setSavedSearches(prev => prev.filter(s => s.id !== id));
    }
  }

  function openSaveModal() {
    if (!user || !accessToken) {
      // Store current query/filters and redirect to login
      setShowSaveModal(true);
      return;
    }
    setShowSaveModal(true);
    setSaveName("");
    setSaveError("");
  }

  function closeSaveModal() {
    setShowSaveModal(false);
    setSaveName("");
    setSaveError("");
  }

  const displaySuggestions = showSuggestions && suggestions.length > 0 && value.trim().length >= 2;
  const displaySavedSearches = showSavedSearches && user && accessToken;

  return (
    <div className="mx-auto w-full max-w-2xl relative">
      <form onSubmit={handleSubmit} className="relative">
        <div className="flex items-center gap-3 rounded-2xl border border-border-strong bg-canvas px-4 py-3 shadow-popover transition-shadow focus-within:border-accent focus-within:ring-4 focus-within:ring-accent/10">
          <Sparkles size={18} className="shrink-0 text-accent" aria-hidden />
          <input
            ref={inputRef}
            value={value}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
            placeholder="Ask ForgeX anything about industry…"
            aria-label="Ask ForgeX AI"
            aria-autocomplete="list"
            aria-controls="suggestions-list"
            aria-expanded={displaySuggestions}
            className="flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-ink-faint pr-10"
          />
          {value && (
            <button
              type="button"
              onClick={handleClear}
              aria-label="Clear search"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-faint hover:text-ink hover:bg-surface transition-colors"
            >
              <X size={14} aria-hidden />
            </button>
          )}
          {user && accessToken && (
            <button
              type="button"
              onClick={openSaveModal}
              aria-label="Save this search"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-faint hover:text-ink hover:bg-surface transition-colors"
            >
              <Bookmark size={16} aria-hidden />
            </button>
          )}
          <button
            type="submit"
            disabled={value.trim().length < 2}
            aria-label="Search"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ArrowRight size={14} aria-hidden />
          </button>
        </div>
        
        {displaySuggestions && (
          <div
            ref={suggestionsRef}
            id="suggestions-list"
            role="listbox"
            aria-label="Search suggestions"
            className="absolute top-full left-0 right-0 mt-1 rounded-xl border border-border-strong bg-canvas shadow-popover overflow-hidden z-50"
          >
            {isLoading && (
              <div className="px-4 py-3 flex items-center gap-2 text-sm text-ink-muted">
                <div className="h-4 w-4 animate-spin rounded-full border-2 border-border-strong border-t-accent" aria-hidden />
                <span>Loading suggestions…</span>
              </div>
            )}
            {!isLoading && suggestions.length > 0 && (
              <ul role="presentation" className="py-1 max-h-60 overflow-auto">
                {suggestions.map((suggestion, index) => (
                  <li
                    key={`${suggestion.type}-${suggestion.text}-${index}`}
                    role="option"
                    aria-selected={index === selectedIndex}
                    onClick={() => selectSuggestion(suggestion)}
                    onMouseEnter={() => setSelectedIndex(index)}
                    className={`px-4 py-2.5 text-sm text-ink cursor-pointer transition-colors flex items-center gap-2 ${
                      index === selectedIndex ? "bg-accent-subtle" : "hover:bg-surface"
                    }`}
                  >
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-surface text-ink-muted">
                      {suggestion.type === "company" && <span className="text-[10px]">🏢</span>}
                      {suggestion.type === "product" && <span className="text-[10px]">📦</span>}
                      {suggestion.type === "industry" && <span className="text-[10px]">🏭</span>}
                      {suggestion.type === "category" && <span className="text-[10px]">📁</span>}
                      {suggestion.type === "phrase" && <span className="text-[10px]">💡</span>}
                    </span>
                    <span className="truncate">{suggestion.text}</span>
                    {suggestion.metadata?.industry && (
                      <span className="ml-auto text-[10px] text-ink-faint capitalize">{suggestion.metadata.industry}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {!isLoading && suggestions.length === 0 && value.trim().length >= 2 && (
              <div className="px-4 py-3 text-sm text-ink-faint text-center">
                No suggestions found
              </div>
            )}
          </div>
        )}

        {displaySavedSearches && (
          <div
            ref={savedSearchesRef}
            id="saved-searches-list"
            role="menu"
            aria-label="Saved searches"
            className="absolute top-full left-0 right-0 mt-1 rounded-xl border border-border-strong bg-canvas shadow-popover overflow-hidden z-50 max-w-[calc(100vw-2rem)]"
          >
            <div className="px-3 py-2 border-b border-border-strong flex items-center justify-between">
              <span className="text-sm font-medium text-ink">Saved Searches</span>
              <button
                type="button"
                onClick={() => setShowSavedSearches(false)}
                aria-label="Close saved searches"
                className="text-ink-faint hover:text-ink"
              >
                <X size={14} aria-hidden />
              </button>
            </div>
            {savedSearches.length === 0 ? (
              <div className="px-4 py-6 text-center text-sm text-ink-faint">
                No saved searches yet. Click the bookmark icon to save this search.
              </div>
            ) : (
              <ul role="presentation" className="py-1 max-h-60 overflow-auto">
                {savedSearches.map((saved, index) => (
                  <li
                    key={saved.id}
                    role="menuitem"
                    className="px-4 py-2.5 text-sm text-ink cursor-pointer transition-colors flex items-center gap-2 hover:bg-surface"
                    onClick={() => handleLoadSavedSearch(saved)}
                  >
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-surface text-ink-muted">
                      <BookmarkCheck size={14} aria-hidden />
                    </span>
                    <span className="truncate flex-1">{saved.name}</span>
                    <span className="text-[10px] text-ink-faint capitalize">
                      {saved.query.slice(0, 30)}{saved.query.length > 30 ? "…" : ""}
                    </span>
                    <button
                      type="button"
                      onClick={(e) => { e.stopPropagation(); handleDeleteSavedSearch(saved.id); }}
                      disabled={deletingId === saved.id}
                      aria-label="Delete saved search"
                      className="text-ink-faint hover:text-destructive transition-colors disabled:opacity-50"
                    >
                      {deletingId === saved.id ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={14} />}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* Save Search Modal */}
        {showSaveModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={closeSaveModal}>
            <div className="bg-canvas rounded-xl border border-border-strong p-6 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-medium text-ink">Save Search</h3>
                <button onClick={closeSaveModal} className="text-ink-faint hover:text-ink" aria-label="Close">
                  <X size={20} />
                </button>
              </div>
              <p className="text-sm text-ink-muted mb-4">
                Save <span className="font-medium">&ldquo;{value}&rdquo;</span> with current filters for quick access later.
              </p>
              {saveError && (
                <div className="mb-4 p-3 text-sm text-destructive bg-destructive-subtle rounded-lg">
                  {saveError}
                </div>
              )}
              <div className="mb-4">
                <label htmlFor="save-name" className="block text-sm font-medium text-ink mb-1">
                  Name for this search
                </label>
                <input
                  id="save-name"
                  type="text"
                  value={saveName}
                  onChange={e => setSaveName(e.target.value)}
                  placeholder="e.g., Pump suppliers in Gujarat"
                  className="w-full px-3 py-2 rounded-lg border border-border-strong bg-surface text-ink outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
                  maxLength={255}
                  autoFocus
                />
              </div>
              <div className="flex gap-2 justify-end">
                <button
                  onClick={closeSaveModal}
                  className="px-4 py-2 rounded-lg border border-border-strong text-ink hover:bg-surface transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={handleSaveSearch}
                  disabled={isSaving || saveName.trim().length === 0}
                  className="px-4 py-2 rounded-lg bg-accent text-white hover:bg-accent-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isSaving ? <Loader2 size={14} className="animate-spin" /> : "Save"}
                </button>
              </div>
            </div>
          </div>
        )}
      </form>
    </div>
  );
}
