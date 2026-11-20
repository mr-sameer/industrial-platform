"use client";

import { ChevronRight, ChevronDown, Search, X } from "lucide-react";
import { useState, useEffect, useRef, useCallback, useMemo, type ChangeEvent } from "react";

import { cn } from "@/lib/cn";
import { getCategoryTree, getCategoryPath } from "@/lib/products";
import type { ProductCategory } from "@platform/shared-types";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";

interface ProductCategorySelectorProps {
  selectedCategoryId?: string | null;
  onSelect: (categoryId: string | null) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  required?: boolean;
  label?: string;
  error?: string;
}

function CategoryTreeNode({
  category,
  depth = 0,
  selectedCategoryId,
  onSelect,
  searchQuery,
  expandedIds,
  setExpandedIds,
}: {
  category: ProductCategory;
  depth?: number;
  selectedCategoryId?: string | null;
  onSelect: (categoryId: string | null) => void;
  searchQuery?: string;
  expandedIds: Set<string>;
  setExpandedIds: (ids: Set<string>) => void;
}) {
  const hasChildren = category.children && category.children.length > 0;
  const isExpanded = expandedIds.has(category.id);
  const isSelected = selectedCategoryId === category.id;
  const matchesSearch = !searchQuery || category.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    (category.path && category.path.toLowerCase().includes(searchQuery.toLowerCase()));

  // Check if any descendant matches search
  const hasMatchingDescendant = useCallback((cat: ProductCategory): boolean => {
    if (!searchQuery) return true;
    if (cat.children) {
      return cat.children.some(child => 
        child.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        (child.path && child.path.toLowerCase().includes(searchQuery.toLowerCase())) ||
        hasMatchingDescendant(child)
      );
    }
    return false;
  }, [searchQuery]);

  const shouldShow = matchesSearch || (hasChildren && hasMatchingDescendant(category));
  if (!shouldShow) return null;

  const handleToggleExpand = (e: React.MouseEvent) => {
    e.stopPropagation();
    const newExpanded = new Set(expandedIds);
    if (isExpanded) {
      newExpanded.delete(category.id);
    } else {
      newExpanded.add(category.id);
    }
    setExpandedIds(newExpanded);
  };

  const handleSelect = (e: React.MouseEvent) => {
    e.stopPropagation();
    onSelect(isSelected ? null : category.id);
  };

  const indent = depth * 16;

  return (
    <div className="flex flex-col">
      <div
        className={cn(
          "flex items-center gap-2 py-1.5 px-2 rounded-md transition-colors",
          "hover:bg-surface cursor-pointer",
          isSelected && "bg-accent-subtle text-accent",
          !matchesSearch && "opacity-50"
        )}
        style={{ paddingLeft: `${12 + indent}px` }}
        onClick={handleSelect}
      >
        {hasChildren && (
          <button
            type="button"
            onClick={handleToggleExpand}
            className={cn(
              "flex h-6 w-6 items-center justify-center text-ink-muted hover:text-ink transition-colors",
              isExpanded && "rotate-90"
            )}
            aria-expanded={isExpanded}
            aria-label={isExpanded ? `Collapse ${category.name}` : `Expand ${category.name}`}
          >
            <ChevronRight size={12} />
          </button>
        )}
        {!hasChildren && <span className="w-6" aria-hidden="true" />}

        <span
          className={cn(
            "flex-1 min-w-0 text-sm truncate flex items-center gap-2",
            isSelected && "font-medium"
          )}
        >
          {category.name}
          {category.path && category.path !== category.name && (
            <span className="text-xs text-ink-muted ml-1 whitespace-nowrap">
              {category.path}
            </span>
          )}
        </span>

        {isSelected && <ChevronDown size={12} className="text-accent" />}
      </div>

      {hasChildren && isExpanded && (
        <div className="space-y-0.5 pl-2 border-l border-border">
          {category.children!.map((child) => (
            <CategoryTreeNode
              key={child.id}
              category={child}
              depth={depth + 1}
              selectedCategoryId={selectedCategoryId}
              onSelect={onSelect}
              searchQuery={searchQuery}
              expandedIds={expandedIds}
              setExpandedIds={setExpandedIds}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function ProductCategorySelector({
  selectedCategoryId = null,
  onSelect,
  placeholder = "Select a category…",
  disabled = false,
  className,
  required = false,
  label,
  error,
}: ProductCategorySelectorProps) {
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [isOpen, setIsOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const dropdownRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  // Load categories on mount
  useEffect(() => {
    getCategoryTree().then((result) => {
      if (result.success && result.data) {
        setCategories(result.data);
      }
      setCategoriesLoading(false);
    });
  }, []);

  // Auto-expand ancestors of selected category
  useEffect(() => {
    if (selectedCategoryId) {
      const findAncestors = (cats: ProductCategory[], targetId: string): string[] => {
        for (const cat of cats) {
          if (cat.id === targetId) return [cat.id];
          if (cat.children) {
            const found = findAncestors(cat.children, targetId);
            if (found.length > 0) return [cat.id, ...found];
          }
        }
        return [];
      };

      const ancestors = findAncestors(categories, selectedCategoryId);
      setExpandedIds(new Set(ancestors.slice(0, -1)));
    }
  }, [selectedCategoryId, categories]);

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        if (triggerRef.current && !triggerRef.current.contains(event.target as Node)) {
          setIsOpen(false);
        }
      }
    };

    if (isOpen) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isOpen]);

  const handleTriggerClick = () => {
    if (!disabled) setIsOpen(!isOpen);
  };

  const handleSelect = useCallback((categoryId: string | null) => {
    onSelect(categoryId);
    setIsOpen(false);
  }, [onSelect]);

  const handleClear = (e: React.MouseEvent) => {
    e.stopPropagation();
    onSelect(null);
  };

  const handleSearchChange = (e: ChangeEvent<HTMLInputElement>) => {
    setSearchQuery(e.target.value);
    // Auto-expand all nodes that match search
    if (e.target.value) {
      const findMatching = (cats: ProductCategory[], query: string): string[] => {
        const result: string[] = [];
        for (const cat of cats) {
          if (cat.name.toLowerCase().includes(query.toLowerCase()) ||
              (cat.path && cat.path.toLowerCase().includes(query.toLowerCase()))) {
            result.push(cat.id);
          }
          if (cat.children) {
            result.push(...findMatching(cat.children, query));
          }
        }
        return result;
      };
      const matching = findMatching(categories, e.target.value);
      setExpandedIds(new Set(matching));
    } else {
      setExpandedIds(new Set());
    }
  };

  // Get selected category path for display
  const selectedCategoryPath = useMemo(() => {
    if (!selectedCategoryId) return null;
    const findCat = (cats: ProductCategory[], id: string): ProductCategory | null => {
      for (const cat of cats) {
        if (cat.id === id) return cat;
        if (cat.children) {
          const found = findCat(cat.children, id);
          if (found) return found;
        }
      }
      return null;
    };
    return findCat(categories, selectedCategoryId);
  }, [selectedCategoryId, categories]);

  return (
    <div className={cn("relative w-full", className)}>
      {label && (
        <label className="block text-xs font-medium text-ink-muted mb-1.5" htmlFor="category-selector">
          {label} {required && <span className="text-accent" aria-hidden="true">*</span>}
        </label>
      )}

      <div className="relative">
        <button
          ref={triggerRef}
          type="button"
          id="category-selector"
          onClick={handleTriggerClick}
          disabled={disabled}
          className={cn(
            "w-full flex items-center justify-between gap-2 px-3 py-2 rounded-md border bg-surface text-ink",
            "outline-none focus:border-accent focus:ring-2 focus:ring-accent/20",
            "transition-colors",
            disabled && "opacity-50 cursor-not-allowed",
            error && "border-red-300 focus:border-red-500 focus:ring-red-500/20",
            !error && "border-border-strong hover:border-border"
          )}
          aria-haspopup="listbox"
          aria-expanded={isOpen}
          aria-label={label ?? "Select category"}
        >
          <span className="flex-1 min-w-0 text-sm truncate flex items-center gap-2">
            {selectedCategoryPath ? (
              <>
                {selectedCategoryPath.name}
                {selectedCategoryPath.path && selectedCategoryPath.path !== selectedCategoryPath.name && (
                  <span className="text-xs text-ink-muted">({selectedCategoryPath.path})</span>
                )}
              </>
            ) : (
              <span className="text-ink-muted">{placeholder}</span>
            )}
          </span>
          {selectedCategoryId && (
            <button
              type="button"
              onClick={handleClear}
              className="flex h-6 w-6 items-center justify-center rounded hover:bg-accent/10 text-ink-muted hover:text-accent transition-colors"
              aria-label="Clear selection"
            >
              <X size={14} />
            </button>
          )}
          <ChevronDown size={16} className={cn("text-ink-muted transition-transform", isOpen && "rotate-180")} />
        </button>

        {isOpen && (
          <div
            ref={dropdownRef}
            className={cn(
              "absolute z-50 mt-1 w-full max-h-96 overflow-auto rounded-md border border-border-strong bg-canvas shadow-xl",
              "animate-fade-in"
            )}
            role="listbox"
            aria-label="Categories"
          >
            <div className="p-2 border-b border-border">
              <div className="relative">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted" aria-hidden="true" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={handleSearchChange}
                  placeholder="Search categories…"
                  className="w-full pl-9 pr-3 py-1.5 h-10 rounded-md border border-border-strong bg-canvas px-3 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-50 disabled:cursor-not-allowed"
                  disabled={disabled}
                  aria-label="Search categories"
                />
              </div>
            </div>

            <div className="max-h-[500px] overflow-auto p-2">
              {categoriesLoading ? (
                <div className="py-4 text-center text-sm text-ink-muted">
                  Loading categories…
                </div>
              ) : categories.length === 0 ? (
                <div className="py-4 text-center text-sm text-ink-muted">
                  No categories available
                </div>
              ) : (
                <div className="space-y-0.5" role="listbox">
                  {categories.map((category) => (
                    <CategoryTreeNode
                      key={category.id}
                      category={category}
                      selectedCategoryId={selectedCategoryId}
                      onSelect={handleSelect}
                      searchQuery={searchQuery}
                      expandedIds={expandedIds}
                      setExpandedIds={setExpandedIds}
                    />
                  ))}
                </div>
              )}
            </div>

            <div className="p-2 border-t border-border flex items-center justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setIsOpen(false)}
                disabled={disabled}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => {
                  handleSelect(selectedCategoryId);
                }}
                disabled={disabled || !selectedCategoryId}
              >
                Confirm
              </Button>
            </div>
          </div>
        )}
      </div>

      {error && (
        <p className="mt-1.5 text-xs text-red-500" role="alert">{error}</p>
      )}
    </div>
  );
}