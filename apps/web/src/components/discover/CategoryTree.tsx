"use client";

import { ChevronRight, ChevronDown } from "lucide-react";
import { useState, useMemo } from "react";

import { cn } from "@/lib/cn";
import { Checkbox } from "@/components/ui/Checkbox";
import type { ProductCategory } from "@platform/shared-types";

interface CategoryTreeProps {
  categories: ProductCategory[];
  selectedCategoryId?: string | null;
  onSelect: (categoryId: string | null) => void;
  multiSelect?: boolean;
  selectedCategoryIds?: string[];
  onMultiSelect?: (categoryIds: string[]) => void;
  showPath?: boolean;
  className?: string;
}

function CategoryNode({
  category,
  depth = 0,
  selectedCategoryId,
  selectedCategoryIds,
  onSelect,
  onMultiSelect,
  showPath,
  multiSelect,
  expandedIds,
  setExpandedIds,
}: {
  category: ProductCategory;
  depth?: number;
  selectedCategoryId?: string | null;
  selectedCategoryIds?: string[];
  onSelect: (categoryId: string | null) => void;
  onMultiSelect?: (categoryIds: string[]) => void;
  showPath?: boolean;
  multiSelect?: boolean;
  expandedIds: Set<string>;
  setExpandedIds: (ids: Set<string>) => void;
}) {
  const hasChildren = category.children && category.children.length > 0;
  const isExpanded = expandedIds.has(category.id);
  const isSelected = selectedCategoryId === category.id;
  const isMultiSelected = selectedCategoryIds?.includes(category.id) ?? false;

  const handleToggleExpand = () => {
    const newExpanded = new Set(expandedIds);
    if (isExpanded) {
      newExpanded.delete(category.id);
    } else {
      newExpanded.add(category.id);
    }
    setExpandedIds(newExpanded);
  };

  const handleSelect = () => {
    if (multiSelect && onMultiSelect) {
      const newSelection = selectedCategoryIds
        ? selectedCategoryIds.includes(category.id)
          ? selectedCategoryIds.filter((id) => id !== category.id)
          : [...selectedCategoryIds, category.id]
        : [category.id];
      onMultiSelect(newSelection);
    } else if (!multiSelect && onSelect) {
      onSelect(isSelected ? null : category.id);
    }
  };

  const indent = depth * 16;

  return (
    <div className="flex flex-col">
      <div
        className={cn(
          "flex items-center gap-2 py-1 px-2 rounded-md transition-colors",
          "hover:bg-surface cursor-pointer",
          isSelected && "bg-accent-subtle",
          isMultiSelected && "bg-accent-subtle"
        )}
        style={{ paddingLeft: `${12 + indent}px` }}
        onClick={handleSelect}
      >
        {hasChildren && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              handleToggleExpand();
            }}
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

        {multiSelect ? (
          <Checkbox
            checked={isMultiSelected}
            onCheckedChange={(checked) => {
              if (checked) {
                onMultiSelect?.([...(selectedCategoryIds ?? []), category.id]);
              } else {
                onMultiSelect?.(selectedCategoryIds?.filter((id) => id !== category.id) ?? []);
              }
            }}
            className="h-4 w-4"
            aria-label={category.name}
          />
        ) : (
          <span
            className={cn(
              "h-4 w-4 rounded border-2 border-border-strong flex items-center justify-center transition-colors",
              isSelected && "border-accent bg-accent",
              !isSelected && "text-transparent"
            )}
            aria-hidden="true"
          >
            {isSelected && <ChevronDown size={10} className="text-white" />}
          </span>
        )}

        <span className="flex-1 min-w-0 text-sm text-ink truncate">{category.name}</span>

        {showPath && category.path && category.path !== category.name && (
          <span className="text-xs text-ink-muted ml-2 whitespace-nowrap truncate max-w-[150px]">
            {category.path}
          </span>
        )}
      </div>

      {hasChildren && isExpanded && (
        <div className="space-y-0.5 pl-2 border-l border-border">
          {category.children!.map((child) => (
            <CategoryNode
              key={child.id}
              category={child}
              depth={depth + 1}
              selectedCategoryId={selectedCategoryId}
              selectedCategoryIds={selectedCategoryIds}
              onSelect={onSelect}
              onMultiSelect={onMultiSelect}
              showPath={showPath}
              multiSelect={multiSelect}
              expandedIds={expandedIds}
              setExpandedIds={setExpandedIds}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function CategoryTree({
  categories,
  selectedCategoryId = null,
  onSelect,
  multiSelect = false,
  selectedCategoryIds = [],
  onMultiSelect,
  showPath = false,
  className,
}: CategoryTreeProps) {
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());

  // Auto-expand ancestors of selected category
  useMemo(() => {
    if (!multiSelect && selectedCategoryId) {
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
      setExpandedIds(new Set(ancestors.slice(0, -1))); // Don't expand the selected node itself
    } else if (multiSelect && selectedCategoryIds.length > 0) {
      const findAncestors = (cats: ProductCategory[], targetIds: string[]): string[] => {
        const result: string[] = [];
        for (const cat of cats) {
          if (targetIds.includes(cat.id)) {
            result.push(cat.id);
          }
          if (cat.children) {
            result.push(...findAncestors(cat.children, targetIds));
          }
        }
        return result;
      };

      const ancestors = findAncestors(categories, selectedCategoryIds);
      setExpandedIds(new Set(ancestors));
    }
  }, [selectedCategoryId, selectedCategoryIds, multiSelect, categories]);

  return (
    <div className={cn("space-y-0.5", className)} role="tree" aria-label="Category tree">
      {categories.map((category) => (
        <CategoryNode
          key={category.id}
          category={category}
          selectedCategoryId={selectedCategoryId}
          selectedCategoryIds={selectedCategoryIds}
          onSelect={onSelect}
          onMultiSelect={onMultiSelect}
          showPath={showPath}
          multiSelect={multiSelect}
          expandedIds={expandedIds}
          setExpandedIds={setExpandedIds}
        />
      ))}
    </div>
  );
}