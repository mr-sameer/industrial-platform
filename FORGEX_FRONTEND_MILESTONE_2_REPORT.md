# ForgeX Frontend Milestone 2 Completion Report

**Repository:** `/Users/abdussameer/Desktop/ForgeX V1/industrial-platform-integrate`  
**Branch:** `canonical-base` (HEAD: `0fadee2`)  
**Scope:** Product, Offering, Factory & Capability Management + Company Profile Integration  
**Status:** Complete & Verified (Frontend Mocked Suites, TypeScript, ESLint, Production Build)

---

## 1. Features Implemented

### Phase 1 — Product Management (`/products`, `/products/new`, `/products/[id]`)
- **Catalog Search & Category Management (`/products`):** Searchable and filterable catalog over canonical `Product` entities (`name`, hierarchical `ProductCategorySelector` for `category_id`, `industry`) with pagination, Reset, loading/empty/error+Retry states, inline `"New category"` creation form (`POST /api/v1/product-categories`), and a direct `"Open draft by Product UUID"` lookup for managing `draft` or `archived` products.
- **Canonical Product Creation (`/products/new`):** Validated creation form with required `name`, `ProductCategorySelector`, `product_family`, `industry`, `description`, and live dynamic technical specifications fetched from the selected category (`ProductSpecificationEditor` supporting `number`, `text`, `enum`, `boolean`, and `range` datatypes, units, and inline category specification creation).
- **Product Detail, Editing & Lifecycle (`/products/[id]`):** Full canonical product view showing category, slug, status (`DRAFT`, `PUBLISHED`, `ARCHIVED`), metadata timestamps, technical specifications with units, inline editing (`PATCH /api/v1/products/{id}`), confirmation-gated `Publish` and `Archive` transitions, and an interactive `"Offered by Companies"` list with inline `"Add company offering"` association.

### Phase 2 — Offering Management (`/companies/[id]/offerings`, `/products/[id]/offerings/[offeringId]`)
- **Company-Scoped Offering Management (`/companies/[id]/offerings`):** Full offering creation (searchable product selector or draft Product UUID entry), client-side search/role/status filtering, inline editing (`role`, `moq`, `lead_time`, `capacity`, `country`, `status`), confirmation-gated deactivate/reactivate, two-step delete, and company `owner`/`admin`/`editor` vs `viewer` role gating.
- **Product-Scoped Offering Detail & Lifecycle (`/products/[id]/offerings/[offeringId]`):** Upgraded from read-only view to full edit, deactivate/reactivate, and delete controls for authorized members of the offering's company, with back-links to both canonical Product and Company Offerings.
- **Domain Rule Enforcement:** Explicitly enforces and communicates that `manufacturer`, `supplier`, `distributor`, `exporter`, and `service_provider` roles belong strictly to the `Offering` (`Company ↔ Product`), never globally to a `Company`.

### Phase 3 — Factory Management (`/companies/[id]/factories`, `/companies/[id]/factories/[factoryId]`)
- **Factory Listing & Registration (`/companies/[id]/factories`):** Displays registered company HQ separately from physical plant sites (`Factory`), enforces Platform Admin access cleanly against `/api/v1/graph/*` routes (preventing non-admin calls and unauthorized controls), lists physical factory locations with graph `owns`/`operates` status badges, and creates factories + initial `owns`/`operates` graph relationships.
- **Factory Detail & Graph Relationships (`/companies/[id]/factories/[factoryId]`):** Inspects physical location (`country`, `state`, `city`), company association, and `Company ↔ Factory` (`owns`/`operates`) relationships with add, confirmation-gated Verify (`POST .../verify`), and note-required Reject (`POST .../reject`) actions.

### Phase 4 — Capability Management (`/companies/[id]/capabilities`)
- **Controlled Knowledge Graph Capabilities & Profile Sync:** Connects controlled `Capability` records (`GET/POST /api/v1/graph/capabilities`), `has_capability` graph relationships (`observed`/`extracted`/`claimed` → confirmation-gated Verify / note-required Reject), explicit `Sync verified capabilities to profile` (`POST /api/v1/graph/companies/{id}/sync-capabilities`), and read-only view of public verified Discovery capabilities (`GET /api/v1/discovery/capabilities`) alongside self-reported `Company.capabilities`.

### Phase 5 — Company Profile Integration & Navigation
- Added shared `CompanySubNav` tab navigation across Company Overview and Milestone 2 company workspaces (`Overview`, `Offerings`, `Factories`, `Capabilities`, `Verification`, `Documents`, `Business Info`, `Settings`).
- Integrated an **Industrial Profile & Supply Graph** hub on `/companies/[id]` linking Companies, Offerings, Factories, Capabilities, Verification/Documents, and Canonical Products while preserving uploaded branding logo display.
- Added `Products` to `Sidebar.tsx` (`NAV_ITEMS`), updated `Breadcrumbs.tsx` (`factories`, `capabilities`, `edit`, and context-aware `offerings`), and added a **Canonical Product Catalog** card to `/admin`.

---

## 2. Files Created & Modified

### Created Files (15)
1. `apps/web/src/lib/graph.ts` — Knowledge Graph, Factory, Capability & Relationship API client
2. `apps/web/src/lib/offerings.ts` — Company Offering CRUD & real-endpoint offering discovery adapter
3. `apps/web/src/components/product/ProductSpecificationEditor.tsx` — Dynamic category specification editor + inline spec creator
4. `apps/web/src/components/company/CompanySubNav.tsx` — Company workspace navigation tabs
5. `apps/web/src/app/(app)/products/new/page.tsx` — Canonical Product creation route
6. `apps/web/src/app/(app)/companies/[id]/offerings/page.tsx` — Company Offerings management route
7. `apps/web/src/app/(app)/companies/[id]/factories/page.tsx` — Company Factories list & creation route
8. `apps/web/src/app/(app)/companies/[id]/factories/[factoryId]/page.tsx` — Factory detail & graph relationships route
9. `apps/web/src/app/(app)/companies/[id]/capabilities/page.tsx` — Capability & graph verification route
10. `apps/web/__tests__/products-management.test.tsx` — Vitest suite for Product CRUD, categories & specs
11. `apps/web/__tests__/offerings-management.test.tsx` — Vitest suite for Offering CRUD, roles & detail page
12. `apps/web/__tests__/factories-management.test.tsx` — Vitest suite for Factory management & RBAC
13. `apps/web/__tests__/capabilities-management.test.tsx` — Vitest suite for Capabilities & sync
14. `apps/web/__tests__/company-profile-integration.test.tsx` — Vitest suite for Company Overview, Sidebar & Breadcrumbs
15. `FORGEX_FRONTEND_MILESTONE_2_REPORT.md` — This completion report

### Modified Files (9)
1. `apps/web/src/lib/products.ts` — Added `createCategory`, `updateCategory`, `createCategorySpecification`, `getProductSpecifications`, `updateProduct` (all existing exports preserved)
2. `apps/web/src/components/product/ProductCategorySelector.tsx` — Fixed nested `<button>` HTML, added optional `refreshKey`, resolved unused-var/import-order ESLint warnings
3. `apps/web/src/components/shell/Sidebar.tsx` — Added `/products` navigation entry
4. `apps/web/src/components/shell/Breadcrumbs.tsx` — Added `factories`, `capabilities`, `edit` labels; fixed `/companies/[id]/offerings` vs `/products/[id]/offerings` link routing
5. `apps/web/src/app/(app)/admin/page.tsx` — Added Canonical Product Catalog card (`/products`)
6. `apps/web/src/app/(app)/products/page.tsx` — Upgraded to full Product search/filter/pagination + Category creation
7. `apps/web/src/app/(app)/products/[id]/page.tsx` — Added Product editing, spec updates, Publish/Archive confirmation, and Add Company Offering
8. `apps/web/src/app/(app)/products/[id]/offerings/[offeringId]/page.tsx` — Added Offering edit, deactivate/reactivate, and delete controls for authorized company members
9. `apps/web/src/app/(app)/companies/[id]/page.tsx` — Added `CompanySubNav` and Industrial Profile Workspace integration cards

---

## 3. API Endpoints Consumed (Verified Existing Backend Routes)

| Domain | Endpoints Used | Source Router (`apps/api/app/api/v1/`) |
|---|---|---|
| Categories & Specs | `GET /api/v1/product-categories`, `GET /api/v1/product-categories/tree`, `POST /api/v1/product-categories`, `GET /api/v1/product-categories/{id}/specifications`, `POST /api/v1/product-categories/{id}/specifications` | `products.py` |
| Products | `GET /api/v1/products/search`, `POST /api/v1/products`, `GET /api/v1/products/{id}`, `PATCH /api/v1/products/{id}`, `GET /api/v1/products/{id}/specifications`, `GET /api/v1/products/{id}/offerings` | `products.py` |
| Offerings | `POST /api/v1/companies/{id}/offerings`, `PATCH /api/v1/companies/{id}/offerings/{offering_id}`, `DELETE /api/v1/companies/{id}/offerings/{offering_id}` | `offerings.py` |
| Companies & Verification | `GET /api/v1/companies`, `GET /api/v1/companies/{id}`, `GET /api/v1/companies/{id}/branding`, `GET /api/v1/companies/{id}/business-info` | `companies.py`, `company_verification.py` |
| Graph Factories & Capabilities | `POST /api/v1/graph/factories`, `GET /api/v1/graph/factories/{id}`, `GET /api/v1/graph/companies/{id}/factories`, `GET /api/v1/graph/capabilities`, `POST /api/v1/graph/capabilities`, `POST /api/v1/graph/companies/{id}/sync-capabilities`, `POST /api/v1/graph/relationships`, `POST /api/v1/graph/relationships/{id}/verify`, `POST /api/v1/graph/relationships/{id}/reject`, `GET /api/v1/graph/companies/{id}/view` | `graph.py` |
| Public Discovery Capabilities | `GET /api/v1/discovery/capabilities` | `discovery.py` |

---

## 4. API Contract Gaps vs `FORGEX_ANTIGRAVITY_MILESTONE_2_API_HANDOFF.md`

During Phase 0 verification, direct inspection of `apps/api/app/api/v1/**`, `apps/api/app/schemas/**`, and `apps/api/app/main.py` showed that several routes documented in `FORGEX_ANTIGRAVITY_MILESTONE_2_API_HANDOFF.md` **do not exist yet in the backend codebase**. In accordance with strict truthfulness rules, the frontend integrates only with the real mounted endpoints above and documents each mismatch below:

1. **Taxonomy APIs Absent (`taxonomy.py` missing):** `/api/v1/taxonomy/{processes,materials,industries,certifications}` and `/api/v1/capabilities/{processes,materials,industries,certifications}` do not exist in `apps/api/app/api/v1/` (though `FORGEX_BACKEND_STABILIZATION_REPORT.md` mentions `taxonomy.py`, the file is not present on disk).
2. **No Standalone `/api/v1/factories` Router or Factory CRUD/Links:** Only `/api/v1/graph/factories` (`POST`, `GET /{id}`) and `/api/v1/graph/companies/{id}/factories` (`GET`) exist, all gated by `RequireAdmin`. Missing: company-member read/write endpoints, `PATCH`/`DELETE /factories/{id}`, extended fields (`address`, `description`, `operational_status`), `/factories/{id}/capabilities`, `/factories/{id}/certifications`, and `/factories/{id}/products`.
3. **No Company Offerings Read Endpoint (`GET /api/v1/companies/{id}/offerings` or `/products`):** Backend exposes `POST/PATCH/DELETE` on `/companies/{id}/offerings` and `GET /products/{id}/offerings`, plus `GET /graph/companies/{id}/view` (`RequireAdmin`). Non-admin members cannot automatically list offerings on `draft` products without knowing the product UUID.
4. **Product Lifecycle & Category/Spec Delete Endpoints Missing:** No `POST /products/{id}/publish` or `DELETE /products/{id}` (handled cleanly via existing `PATCH /products/{id}` `{ status }`), no `/products/{id}/attributes` routes, no `status` filter parameter on `GET /products` or `/products/search` (`published` only), and no `DELETE /product-categories/{id}` or `PATCH/DELETE .../specifications/{spec_id}`.
5. **Product & Category Write RBAC Loose on Backend:** `POST /product-categories`, `PATCH /product-categories/{id}`, `POST /.../specifications`, `POST /products`, and `PATCH /products/{id}` currently check `CurrentUser` rather than `Editor+`/`Admin` as stated in the handoff doc.
6. **Graph Capability Relationship Model:** `GraphRelationship` binds `has_capability` strictly to a `Company` subject (`ck_graph_relationship_subject_is_company`), not a `Factory`, and supports reject (`POST .../reject`) rather than `DELETE`.

*(Milestone 1 note: Nemotron also added `Form(expiry_date)` to `company_verification.py` upload/replace and `GET /api/v1/companies/admin/verification/documents/{document_id}` during backend stabilization; wiring those into Milestone 1 `documents/page.tsx` and `admin-verification.ts` remains cleanly outside Milestone 2 scope.)*

---

## 5. Screens & Workflows Completed

- `/products` — Search & filter published catalog, open draft/archived products by UUID, create product categories (`ProductCategorySelector` parent tree).
- `/products/new` — Create canonical products with category selection and live category specification inputs + inline specification definition creation.
- `/products/[id]` — Inspect canonical product, edit fields & specifications, publish/archive with confirmation, view and add company offerings.
- `/products/[id]/offerings/[offeringId]` — View, edit role/commercial terms, deactivate/reactivate, and delete an offering (role-gated to `owner`/`admin`/`editor` of the offering company).
- `/companies/[id]/offerings` — Company offerings management workspace with product search + draft UUID support, role/status filtering, create/edit/deactivate/delete, and strict Offering-level role clarity.
- `/companies/[id]/factories` & `/companies/[id]/factories/[factoryId]` — Platform-admin physical factory creation, HQ vs plant separation, and `owns`/`operates` graph relationship verification/rejection.
- `/companies/[id]/capabilities` — Controlled `Capability` vocabulary management, `has_capability` graph association/verify/reject, `sync-capabilities` bridge, self-reported claim visibility, and non-admin public capability display.
- `/companies/[id]` & Shell (`/admin`, `Sidebar`, `Breadcrumbs`) — Unified workspace navigation linking Overview, Offerings, Factories, Capabilities, Documents, Business Info, Settings, and Canonical Products.

---

## 6. Tests & Actual Results

> **Important Verification Distinction:** All Vitest suites in `apps/web/__tests__/` execute against mocked `@/lib/*` and `@/contexts/AuthContext` modules in JSDOM to verify UI state, validation, permissions, and exact request payloads. Live end-to-end PostgreSQL/FastAPI HTTP integration tests were **not** run in this turn.

Because corepack `pnpm` cannot reach npm signature metadata inside the offline sandbox, workspace binaries under `./apps/web/node_modules/.bin/` were executed directly after all code edits:

- **Targeted Milestone 2 + Shell/Company Suites (`./apps/web/node_modules/.bin/vitest run --root apps/web ...` on 10 files):**  
  **10 passed (10) test files, 30 passed (30) tests.**
- **Full Frontend Vitest Suite (`./apps/web/node_modules/.bin/vitest run --root apps/web`):**  
  **65 passed (65) test files, 615 passed (615) tests, 0 failed, 0 skipped.**
- **TypeScript Typecheck (`./apps/web/node_modules/.bin/tsc -p apps/web/tsconfig.json --noEmit`):**  
  Exit **0** (**0 errors**).
- **ESLint (`./apps/web/node_modules/.bin/eslint --config apps/web/.eslintrc.js --resolve-plugins-relative-to apps/web ...` on all 23 created/modified Milestone 2 code & test files):**  
  Exit **0** (**0 errors, 0 warnings**).
- **Next.js Production Build (`./apps/web/node_modules/.bin/next build apps/web`):**  
  Exit **0** — `✓ Linting and checking validity of types`, `✓ Generating static pages (33/33)`.

---

## 7. Known Limitations

1. **Taxonomy Pickers (Processes, Materials, Industries, Certifications):** Deferred until Nemotron restores/mounts `/api/v1/taxonomy/*` or `/api/v1/capabilities/*` endpoints.
2. **Factory Edit/Delete & Factory-Level Capabilities/Certifications:** Factory updates (`address`, `description`, operational status), soft-delete, and binding capabilities directly to a `Factory` require backend schema/router work.
3. **Non-Admin Offering Discovery for Draft Products:** Without `GET /api/v1/companies/{id}/offerings`, non-admin members automatically see offerings on published products (and can still view/attach draft products by UUID via `/products/[id]` or `/companies/[id]/offerings`).
4. **Factory/Graph Non-Admin Access:** Platform Admin role is currently required by all `/api/v1/graph/*` endpoints.

---

## 8. Git Status & Preservation Confirmation

- `git status --short` (branch `canonical-base`, HEAD `0fadee2`) confirms:
  - Zero files in `apps/api/**`, `packages/shared-types/**`, `packages/ui/**`, `docker-compose.yml`, root configs/lockfiles, Milestone 1 pages, public homepage (`app/page.tsx`, `components/home/**`, `components/public/**`), `/discover`, or `/consult` were modified or reverted.
  - No Git commits, pushes, resets, stashes, or file deletions were performed.

---

## 9. Backend Tasks Required (For Nemotron)

1. **Implement/Restore Taxonomy Lookup Endpoints:** Mount `GET /api/v1/taxonomy/{processes,materials,industries,certifications}` (and `/{id}`) over the seeded Stage 2.5A tables.
2. **Add Company-Scoped Offerings Read Endpoints:** Add `GET /api/v1/companies/{id}/offerings`, `GET /api/v1/companies/{id}/offerings/{offering_id}`, and `GET /api/v1/companies/{id}/products` (including offerings on draft products).
3. **Expand Factory Model & Endpoints:** Add `PATCH`/`DELETE` for factories, extended fields (`description`, `address`, `operational_status`), member-scoped `/companies/{id}/factories`, and factory-level capability/certification associations (`FactoryCapability`).
4. **Product & Category Governance:** Add `status` filter on `/products/search` for authorized editors/admins, add `DELETE` endpoints for categories/specifications as needed, and tighten RBAC from `CurrentUser` to `Editor+`/`Admin` where intended.
