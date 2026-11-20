"use client";

import { Search, X, Check, ChevronDown, ChevronUp, Loader2 } from "lucide-react";
import { useState, useEffect, useRef, useCallback } from "react";

import { cn } from "@/lib/cn";
import type { Capability } from "@platform/shared-types";
import { Button } from "@/components/ui/Button";

interface CapabilitySelectorProps {
  selectedIds: string[];
  onChange: (ids: string[]) => void;
  loading?: boolean;
  disabled?: boolean;
  placeholder?: string;
}

export function CapabilitySelector({
  selectedIds,
  onChange,
  loading = false,
  disabled = false,
  placeholder = "Search capabilities…",
}: CapabilitySelectorProps) {
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [capabilitiesLoading, setCapabilitiesLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [isOpen, setIsOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const fetchCapabilities = async () => {
      try {
        setCapabilitiesLoading(true);
        setError(null);
        const { getCapabilities } = await import("@/lib/discover");
        const data = await getCapabilities();
        setCapabilities(data);
      } catch (err) {
        setError("Failed to load capabilities");
      } finally {
        setCapabilitiesLoading(false);
      }
    };
    fetchCapabilities();
  }, []);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const filteredCapabilities = capabilities.filter((cap) =>
    cap.name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const isSelected = (id: string) => selectedIds.includes(id);

  const toggleCapability = (id: string) => {
    const newIds = isSelected(id)
      ? selectedIds.filter((x) => x !== id)
      : [...selectedIds, id];
    onChange(newIds);
  };

  const handleInputClick = () => {
    if (!disabled) setIsOpen(true);
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setSearchQuery(e.target.value);
    setIsOpen(true);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") {
      setIsOpen(false);
      inputRef.current?.blur();
    }
  };

  const selectedCapabilities = capabilities.filter((c) => selectedIds.includes(c.id));

  return (
    <div className={cn("relative w-full", disabled && "opacity-50 pointer-events-none")}>
      <div
        ref={dropdownRef}
        className="relative"
      >
        <div
          onClick={handleInputClick}
          className={cn(
            "relative flex items-center gap-2 rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-ink outline-none transition-colors",
            "focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20",
            "min-h-[42px]",
            disabled && "cursor-not-allowed bg-surface-hover"
          )}
          role="combobox"
          aria-expanded={isOpen}
          aria-haspopup="listbox"
          aria-label="Capabilities"
        >
          <Search size={16} className="text-ink-muted shrink-0" aria-hidden />
          
          {selectedCapabilities.length > 0 ? (
            <div className="flex flex-wrap gap-1.5 flex-1 min-w-0">
              {selectedCapabilities.map((cap) => (
                <span
                  key={cap.id}
                  className="inline-flex items-center gap-1 rounded-full bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent truncate max-w-[150px]"
                >
                  <span>{cap.name}</span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      toggleCapability(cap.id);
                    }}
                    className="flex h-4 w-4 items-center justify-center rounded-full hover:bg-accent/20 text-accent"
                    aria-label={`Remove ${cap.name}`}
                  >
                    <X size={10} />
                  </button>
                </span>
              ))}
              {selectedCapabilities.length > 3 && (
                <span className="text-xs text-ink-muted">+{selectedCapabilities.length - 3} more</span>
              )}
            </div>
          ) : (
            <span className="text-sm text-ink-faint flex-1">{placeholder}</span>
          )}

          {capabilitiesLoading && (
            <Loader2 size={16} className="animate-spin text-ink-muted" aria-hidden />
          )}

          {isOpen ? (
            <ChevronUp size={16} className="text-ink-muted shrink-0" aria-hidden />
          ) : (
            <ChevronDown size={16} className="text-ink-muted shrink-0" aria-hidden />
          )}
        </div>

        {isOpen && !capabilitiesLoading && (
          <div
            className="absolute z-50 mt-1.5 w-full max-h-[300px] overflow-y-auto rounded-md border border-border-strong bg-canvas shadow-lg"
            role="listbox"
            aria-label="Capabilities"
          >
            <div className="p-2 border-b border-border">
              <input
                ref={inputRef}
                type="text"
                value={searchQuery}
                onChange={handleInputChange}
                onKeyDown={handleKeyDown}
                placeholder="Filter capabilities…"
                className="h-9 w-full rounded-md border border-border-strong bg-canvas px-3 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20"
                autoFocus
              />
            </div>
            
            {error && (
              <div className="p-3 text-sm text-danger border-b border-border">
                {error}
              </div>
            )}

            {filteredCapabilities.length === 0 && !error && (
              <div className="p-3 text-sm text-ink-muted">
                {searchQuery ? "No matching capabilities" : "No capabilities available"}
              </div>
            )}

            <div className="py-1">
              {filteredCapabilities.map((cap) => (
                <button
                  key={cap.id}
                  type="button"
                  onClick={() => toggleCapability(cap.id)}
                  className={cn(
                    "w-full flex items-center gap-2 px-3 py-2 text-sm text-left text-ink hover:bg-surface transition-colors",
                    isSelected(cap.id) && "bg-accent-subtle text-accent"
                  )}
                  role="option"
                  aria-selected={isSelected(cap.id)}
                >
                  {isSelected(cap.id) ? (
                    <Check size={14} className="text-accent shrink-0" aria-hidden />
                  ) : (
                    <span className="w-4 shrink-0" aria-hidden />
                  )}
                  <span className="truncate">{cap.name}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}