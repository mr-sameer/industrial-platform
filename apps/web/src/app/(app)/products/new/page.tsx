"use client";

import type { ProductAttributeInput, ProductSpecification } from "@platform/shared-types";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ProductCategorySelector } from "@/components/product/ProductCategorySelector";
import { ProductSpecificationEditor } from "@/components/product/ProductSpecificationEditor";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { PageLoading } from "@/components/ui/Spinner";
import { Textarea } from "@/components/ui/Textarea";
import { useRequireAuth } from "@/hooks/useRequireAuth";
import { createProduct, listCategorySpecifications } from "@/lib/products";
import { listIndustries } from "@/lib/taxonomy";

/**
 * Create Canonical Product — Phase 1 (Milestone 2).
 * Backend `POST /api/v1/products` creates products in `draft` status, after
 * which operators can inspect, link offerings, and publish from `/products/[id]`.
 */
export default function CreateProductPage() {
  const auth = useRequireAuth("/products/new");
  const router = useRouter();

  const [name, setName] = useState("");
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [productFamily, setProductFamily] = useState("");
  const [industry, setIndustry] = useState("");
  const [description, setDescription] = useState("");

  const [specs, setSpecs] = useState<ProductSpecification[]>([]);
  const [specsLoading, setSpecsLoading] = useState(false);
  const [specValues, setSpecValues] = useState<Record<string, string>>({});
  const [specErrors, setSpecErrors] = useState<Record<string, string>>({});

  const [nameError, setNameError] = useState<string | null>(null);
  const [categoryError, setCategoryError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [industrySuggestions, setIndustrySuggestions] = useState<string[]>([]);

  useEffect(() => {
    if (auth.status !== "authenticated" || typeof listIndustries !== "function") return;
    let active = true;
    Promise.resolve(listIndustries({ page_size: 100 }))
      .then((res) => {
        if (active && res?.success && Array.isArray(res.data?.items)) {
          setIndustrySuggestions(res.data.items.map((item) => item.name));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [auth.status]);

  const loadSpecsForCategory = useCallback(async (targetCategoryId: string) => {
    setSpecsLoading(true);
    const res = await listCategorySpecifications(targetCategoryId);
    setSpecsLoading(false);
    if (res.success) {
      setSpecs(res.data);
    } else {
      setSpecs([]);
      setSubmitError(res.error.message);
    }
  }, []);

  useEffect(() => {
    setSpecValues({});
    setSpecErrors({});
    if (categoryId) {
      loadSpecsForCategory(categoryId);
    } else {
      setSpecs([]);
    }
  }, [categoryId, loadSpecsForCategory]);

  if (auth.status === "loading") return <PageLoading />;
  if (auth.status === "unauthenticated") return null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!auth.accessToken) return;

    const trimmedName = name.trim();
    let hasValidationError = false;

    if (!trimmedName) {
      setNameError("Product name is required.");
      hasValidationError = true;
    } else {
      setNameError(null);
    }

    if (!categoryId) {
      setCategoryError("Select a product category.");
      hasValidationError = true;
    } else {
      setCategoryError(null);
    }

    const nextSpecErrors: Record<string, string> = {};
    const attributes: ProductAttributeInput[] = [];

    for (const spec of specs) {
      const rawValue = (specValues[spec.id] ?? "").trim();
      if (!rawValue) {
        if (spec.required) {
          nextSpecErrors[spec.id] = `${spec.name} is required.`;
          hasValidationError = true;
        }
        continue;
      }

      if (spec.datatype === "number" && Number.isNaN(Number(rawValue))) {
        nextSpecErrors[spec.id] = `${spec.name} must be a numeric value.`;
        hasValidationError = true;
        continue;
      }

      attributes.push({ specification_id: spec.id, value: rawValue });
    }

    setSpecErrors(nextSpecErrors);
    if (hasValidationError || !categoryId) return;

    setSubmitting(true);
    setSubmitError(null);

    const res = await createProduct(
      {
        name: trimmedName,
        category_id: categoryId,
        product_family: productFamily.trim() || undefined,
        industry: industry.trim() || undefined,
        description: description.trim() || undefined,
        attributes,
      },
      auth.accessToken
    );

    setSubmitting(false);

    if (!res.success) {
      setSubmitError(res.error.message);
      return;
    }

    router.push(`/products/${res.data.id}`);
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <p>
        <Link href="/products" className="text-sm text-accent hover:text-accent-hover">
          &larr; Back to products
        </Link>
      </p>
      <h1 className="mt-2 font-display text-xl font-semibold text-ink">Create Canonical Product</h1>
      <p className="mt-1 text-sm text-ink-muted">
        Products belong to the shared canonical catalog and are linked to companies via Offerings. New products start
        in <strong className="text-ink">draft</strong> status until published.
      </p>

      <form noValidate onSubmit={handleSubmit} className="mt-6 space-y-6">
        <section className="space-y-4 rounded-lg border border-border bg-canvas p-5">
          <h2 className="text-sm font-semibold text-ink">Product Identity</h2>

          <Input
            id="product_name"
            label="Product name *"
            required
            maxLength={255}
            error={nameError ?? undefined}
            placeholder="e.g. Multistage Centrifugal Pump MSP-2E/22"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (nameError) setNameError(null);
            }}
          />

          <ProductCategorySelector
            label="Category"
            required
            selectedCategoryId={categoryId}
            onSelect={(id) => {
              setCategoryId(id);
              if (categoryError) setCategoryError(null);
            }}
            error={categoryError ?? undefined}
          />

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              id="product_family"
              label="Product family"
              maxLength={255}
              placeholder="e.g. Multistage Pumps"
              value={productFamily}
              onChange={(e) => setProductFamily(e.target.value)}
            />
            <div>
              <Input
                id="product_industry"
                label="Industry"
                list={industrySuggestions.length > 0 ? "product-create-industries" : undefined}
                maxLength={120}
                placeholder="e.g. Water & Process Handling"
                value={industry}
                onChange={(e) => setIndustry(e.target.value)}
              />
              {industrySuggestions.length > 0 && (
                <datalist id="product-create-industries">
                  {industrySuggestions.map((ind) => (
                    <option key={ind} value={ind} />
                  ))}
                </datalist>
              )}
            </div>
          </div>

          <Textarea
            id="product_description"
            label="Description"
            rows={3}
            placeholder="Technical summary and typical operating domain…"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </section>

        <ProductSpecificationEditor
          categoryId={categoryId}
          specifications={specs}
          loading={specsLoading}
          values={specValues}
          errors={specErrors}
          accessToken={auth.accessToken}
          onChange={(specId, val) => {
            setSpecValues((prev) => ({ ...prev, [specId]: val }));
            setSpecErrors((prev) => {
              if (!prev[specId]) return prev;
              const next = { ...prev };
              delete next[specId];
              return next;
            });
          }}
          onSpecificationCreated={(created) => {
            setSpecs((prev) => [...prev, created]);
          }}
          onSpecificationDeleted={(deletedId) => {
            setSpecs((prev) => prev.filter((s) => s.id !== deletedId));
            setSpecValues((prev) => {
              const next = { ...prev };
              delete next[deletedId];
              return next;
            });
            setSpecErrors((prev) => {
              const next = { ...prev };
              delete next[deletedId];
              return next;
            });
          }}
        />

        {submitError && (
          <p role="alert" className="text-sm text-danger">
            {submitError}
          </p>
        )}

        <div className="flex flex-wrap gap-3">
          <Button type="submit" disabled={submitting}>
            {submitting ? "Creating product…" : "Create product"}
          </Button>
          <Button asChild variant="secondary">
            <Link href="/products">Cancel</Link>
          </Button>
        </div>
      </form>
    </main>
  );
}
