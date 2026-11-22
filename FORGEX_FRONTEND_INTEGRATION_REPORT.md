# ForgeX — Frontend Integration & Backend Contract Synchronization Report

**Repository:** `/Users/abdussameer/Desktop/ForgeX V1/industrial-platform-integrate`  
**Branch / HEAD:** `canonical-base` @ `0fadee2`  
**Owner:** Antigravity (Frontend)  
**Scope:** Milestone 2 & Migration 0023 Frontend API Synchronization, UI Integration, Live API/DB Verification, and Regression Testing (`apps/web/**` only — zero modifications to `apps/api/**`, migrations, `packages/**`, `docker-compose.yml`, or lockfiles).

---

## 1. API Clients Updated

| File | Summary of Changes |
|---|---|
| `apps/web/src/lib/products.ts` | Added optional `status` filter (`draft \| published \| archived`) to `searchProducts`; added `publishProduct`, `archiveProduct`, `deleteProduct`, `deleteCategory`, and `deleteCategorySpecification`. |
| `apps/web/src/lib/offerings.ts` | Replaced the published-product scan workaround with direct `GET /api/v1/companies/{id}/offerings` pagination and `role`/`status` filtering; added `getCompanyOffering` and `listCompanyProducts`; kept platform-admin `getCompanyGraphView` fallback strictly when non-member platform admins receive `FORBIDDEN`. |
| `apps/web/src/lib/graph.ts` | Replaced flat relationship payload with discriminated union `GraphRelationshipCreateRequest` (`CompanySubjectRelationshipCreateRequest` vs `FactorySubjectRelationshipCreateRequest`) and added `factory_subject_id` to `GraphRelationshipPublic`; added `updateFactory`, `deleteFactory`, `listFactoryCapabilities`, `listFactoryCertifications`, `listFactoryRelationships`, `updateGraphCapability`, and `deleteGraphCapability`. |
| `apps/web/src/lib/taxonomy.ts` | **Created** Stage 2.5A taxonomy client covering manufacturing processes, materials, industry applications, certification types, and specification aliases (`list*`, `get*`, `create*`, plus `listSpecificationAliases`, `createSpecificationAlias`, `deleteSpecificationAlias`). |
| `apps/web/src/lib/company-verification.ts` | Added optional `expiryDate` parameter (`expiry_date` FormData field) to `uploadDocument` (`POST`) and `replaceDocument` (`PATCH /replace`). |
| `apps/web/src/lib/admin-verification.ts` | Added `getAdminDocumentForReview` targeting `GET /api/v1/companies/admin/verification/documents/{documentId}` while preserving fallback across `GET /api/v1/companies/documents/pending`. |
| `apps/web/src/lib/api-client.ts` | Added bounded HTTP 429 retry logic (`RateLimitRetryConfig`, `parseRetryAfterMs`, `waitWithSignal`, `AI_RATE_LIMITED_PATHS`) honoring `Retry-After` headers and exponential backoff + jitter, returning explicit `RATE_LIMITED` failure on exhaustion. |
| `apps/web/src/lib/requirements-api.ts` | Added `inFlightExtractions` single-flight request deduplication and bounded `retryOnRateLimit` configuration on `extractRequirement`. |
| `apps/web/src/lib/requirement.ts` | Removed broad type assertion in `extractWithNemotron` integration path and logged explicit rate-limit fallback warnings when `/api/v1/requirements/extract` fails or hits 429. |

---

## 2. Backend Endpoints Integrated

### Products & Categories (`apps/web/src/lib/products.ts`)
- `GET /api/v1/products/search` (`name`, `category_id`, `industry`, `status`, `page`, `page_size`)
- `POST /api/v1/products/{product_id}/publish`
- `POST /api/v1/products/{product_id}/archive`
- `DELETE /api/v1/products/{product_id}`
- `DELETE /api/v1/product-categories/{category_id}`
- `DELETE /api/v1/product-categories/{category_id}/specifications/{spec_id}`

### Company Offerings (`apps/web/src/lib/offerings.ts`)
- `GET /api/v1/companies/{company_id}/offerings` (with `page`, `page_size`, `role`, `status`)
- `GET /api/v1/companies/{company_id}/offerings/{offering_id}`
- `GET /api/v1/companies/{company_id}/products`
- `POST /api/v1/companies/{company_id}/offerings`
- `PATCH /api/v1/companies/{company_id}/offerings/{offering_id}`
- `DELETE /api/v1/companies/{company_id}/offerings/{offering_id}`

### Knowledge Graph & Factories (`apps/web/src/lib/graph.ts`)
- `POST /api/v1/graph/factories`
- `GET /api/v1/graph/factories/{factory_id}`
- `PATCH /api/v1/graph/factories/{factory_id}`
- `DELETE /api/v1/graph/factories/{factory_id}`
- `GET /api/v1/graph/companies/{company_id}/factories`
- `GET /api/v1/graph/factories/{factory_id}/capabilities`
- `GET /api/v1/graph/factories/{factory_id}/certifications`
- `GET /api/v1/graph/factories/{factory_id}/relationships`
- `PATCH /api/v1/graph/capabilities/{capability_id}`
- `DELETE /api/v1/graph/capabilities/{capability_id}`
- `POST /api/v1/graph/relationships` (`subject_type: "company"` and `subject_type: "factory"`)
- `POST /api/v1/graph/relationships/{relationship_id}/verify`
- `POST /api/v1/graph/relationships/{relationship_id}/reject` (`{ note }`)
- `GET /api/v1/graph/companies/{company_id}/view`

### Stage 2.5A Taxonomy (`apps/web/src/lib/taxonomy.ts`)
- `GET /api/v1/taxonomy/processes`, `GET /api/v1/taxonomy/processes/{id}`, `POST /api/v1/taxonomy/processes`
- `GET /api/v1/taxonomy/materials`, `GET /api/v1/taxonomy/materials/{id}`, `POST /api/v1/taxonomy/materials`
- `GET /api/v1/taxonomy/industries`, `GET /api/v1/taxonomy/industries/{id}`, `POST /api/v1/taxonomy/industries`
- `GET /api/v1/taxonomy/certifications`, `GET /api/v1/taxonomy/certifications/{id}`, `POST /api/v1/taxonomy/certifications`
- `GET /api/v1/taxonomy/specifications/{spec_id}/aliases`, `POST /api/v1/taxonomy/specifications/{spec_id}/aliases`, `DELETE /api/v1/taxonomy/specifications/{spec_id}/aliases/{alias_id}`

### Verification Documents & Admin Review (`company-verification.ts`, `admin-verification.ts`)
- `POST /api/v1/companies/{company_id}/documents` (`document_type`, `file`, optional `expiry_date`)
- `PATCH /api/v1/companies/{company_id}/documents/{document_id}/replace` (`file`, optional `expiry_date`)
- `GET /api/v1/companies/admin/verification/documents/{document_id}` (and queue lookup via `GET /api/v1/companies/documents/pending`)

### AI Requirement Extraction (`requirements-api.ts`, `api-client.ts`)
- `POST /api/v1/requirements/extract`

---

## 3. UI Workflows Verified (Frontend Components & Pages)

All existing Milestone 1, Milestone 2, public `/` homepage, `/discover`, and `/consult` interfaces and layouts were preserved. The following screens were synchronized with the updated API clients and verified under Vitest + Next.js production compilation:

1. **Product Catalog & Lifecycle (`apps/web/src/app/(app)/products/**`, `apps/web/src/components/product/ProductSpecificationEditor.tsx`):**
   - Added `Status` filter (`draft` / `published` / `archived`) and empty-category deletion in `products/page.tsx`.
   - Populated `<datalist>` industry suggestions from `listIndustries` across `products/page.tsx`, `products/new/page.tsx`, `products/[id]/page.tsx`, `companies/[id]/settings/page.tsx`, and `companies/new/page.tsx` using non-blocking `Promise.resolve(...)` guards.
   - Wired `publishProduct`, `archiveProduct`, and two-step confirmed `deleteProduct` on `products/[id]/page.tsx`.
   - Added two-step specification deletion and lazy collapsible `Aliases` management (`listSpecificationAliases`, `createSpecificationAlias`, `deleteSpecificationAlias`) inside `ProductSpecificationEditor.tsx`.

2. **Offerings Workspace (`apps/web/src/app/(app)/companies/[id]/offerings/page.tsx`):**
   - Switched listing to direct `GET /api/v1/companies/{id}/offerings` pagination (`source: "company_api"`), enabling draft/archived product offerings and preserving Commercial Role (`manufacturer`, `supplier`, `distributor`, `exporter`, `service_provider`) semantics on Offering rather than Company or Product.

3. **Factories & Company Capabilities (`apps/web/src/app/(app)/companies/[id]/factories/**`, `capabilities/page.tsx`):**
   - Updated `factories/[factoryId]/page.tsx` with Factory edit/delete controls, Factory-level capability association/verification/rejection (`subject_type: "factory"`), taxonomy process/material lookup helpers, and Factory certifications display (`listFactoryCertifications` + `listCertifications`).
   - Updated `capabilities/page.tsx` to scope relationships strictly to `subject_type === "company"`, added capability rename/delete actions, and added Stage 2.5A process/material reference selectors.

4. **Business Info & Document Verification (`business-info/page.tsx`, `documents/page.tsx`):**
   - Wired `business-info/page.tsx` to load canonical processes (`listProcesses`) and industries (`listIndustries`) into expertise and secondary-industry pickers while preserving free-text fallback when lookup endpoints return empty or fail.
   - Wired upload expiry date picker and per-document replacement expiry date picker on `documents/page.tsx`.

---

## 4. Factory and Company Capability Relationship Validation

- **Type-safe Discriminated Contract (`apps/web/src/lib/graph.ts`):** `GraphRelationshipCreateRequest` is defined as the union of `CompanySubjectRelationshipCreateRequest` and `FactorySubjectRelationshipCreateRequest`. When `subject_type === "factory"`, `createGraphRelationship` explicitly serializes `company_subject_id: null` and `factory_subject_id` (required); when `subject_type === "company"`, it serializes `company_subject_id` (required) and `factory_subject_id: null`.
- **UI Subject Separation:**
  - `companies/[id]/factories/page.tsx` sends `subject_type: "company"` for `"owns"` / `"operates"` edges linking a Company to a Factory.
  - `companies/[id]/factories/[factoryId]/page.tsx` creates `"has_capability"` edges with `subject_type: "factory"` and `factory_subject_id: factoryId`, reading Factory relationships via `listFactoryRelationships` / `listFactoryCapabilities`.
  - `companies/[id]/capabilities/page.tsx` filters edges to `edge.subject_type === "company"` (and `edge.relationship_type === "has_capability"`) and submits `subject_type: "company"`, preventing Factory-subject edges from leaking into or overwriting Company-level capability views.
- Verified both in unit/component tests (`api-contracts-sync.test.ts`, `factories-management.test.tsx`, `capabilities-management.test.tsx`) and against live FastAPI + native PostgreSQL (`0023`), where `POST /api/v1/graph/relationships` created and verified a `subject_type: "factory"` relationship (`201 Created` + `200 OK` on `/verify`).

---

## 5. Document Expiry Integration

- **Upload (`uploadDocument`):** Appends `document_type`, `file`, and optional trimmed `expiry_date` (`YYYY-MM-DD`) to `FormData` via `uploadFetch` (leaving `Content-Type` unset so the browser generates the multipart boundary) to `POST /api/v1/companies/{companyId}/documents`.
- **Replace (`replaceDocument`):** Appends `file` and optional trimmed `expiry_date` to `FormData` and sends `PATCH /api/v1/companies/{companyId}/documents/{documentId}/replace`.
- **UI & Admin Verification:** `companies/[id]/documents/page.tsx` captures initial and replacement `expiry_date` values without altering existing file preview URLs (`/file`), busy guards, or review status/note badges. `admin-verification.ts` exposes `getAdminDocumentForReview` alongside `listPendingDocuments`.
- **Live Verification Note:** Live `GET /api/v1/companies/{id}/documents` and `GET /api/v1/companies/documents/pending` returned `200 OK` with `expiry_date` and `is_expired` fields populated; however, live `POST .../documents` and `PATCH .../documents/{id}/replace` currently fail with backend `HTTP 500` (`PydanticUserError` due to missing `from datetime import date` in `apps/api/app/api/v1/company_verification.py`).

---

## 6. Rate-Limit Handling

- **Bounded Retry Engine (`apps/web/src/lib/api-client.ts`):**
  - Automatically applies retry config on `AI_RATE_LIMITED_PATHS` (`/api/v1/requirements/extract`, `/api/v1/intelligence/`, `/api/v1/acquisition/jobs`, `/api/v1/extraction/`) with defaults `{ maxRetries: 2, baseDelayMs: 1000, maxDelayMs: 15_000 }` and a hard cap `HARD_MAX_RATE_LIMIT_RETRIES = 3`. Non-AI endpoints default to `maxRetries: 0` (no blind 429 retries).
  - `parseRetryAfterMs` parses both numeric seconds and HTTP-date `Retry-After` headers, clamping delays to `maxDelayMs`. When absent, uses exponential backoff (`baseDelayMs * 2^attempt + jitter`).
  - `waitWithSignal` aborts immediately if the request `AbortSignal` fires (or times out).
  - On exhausted retries, parses any backend `ApiResponse` envelope or returns `{ success: false, error: { code: "RATE_LIMITED", message: "... Retry after N seconds." } }` — never faking a successful result.
- **Deduplication & Deterministic Fallback (`requirements-api.ts`, `consult/page.tsx`):**
  - `extractRequirement` deduplicates concurrent identical `{accessToken, product_category_id, text}` calls via `inFlightExtractions`.
  - `consult/page.tsx` guards concurrent submits with `searchInFlightRef` and informs the user with `"AI extraction is temporarily rate-limited — continuing with deterministic requirement matching."` when HTTP 429 / `RATE_LIMITED` occurs, continuing cleanly with deterministic client criteria.

---

## 7. Tests and Results (Frontend Verification Suite — Phase 8)

All commands ran after the final frontend code and test edits:

| Check | Command | Exit Code | Result |
|---|---|---|---|
| Targeted Milestone 2 & Rate-Limit Suites | `./apps/web/node_modules/.bin/vitest run --root apps/web __tests__/products-management.test.tsx __tests__/factories-management.test.tsx __tests__/consult-search-flow.test.tsx __tests__/rate-limit-handling.test.tsx __tests__/api-contracts-sync.test.ts` | `0` | **5 test files passed (5), 33 tests passed (33)** |
| Full Frontend Vitest Suite | `./apps/web/node_modules/.bin/vitest run --root apps/web` | `0` | **67 test files passed (67), 630 tests passed (630)** |
| TypeScript Check | `./apps/web/node_modules/.bin/tsc -p apps/web/tsconfig.json --noEmit` | `0` | **0 errors** |
| ESLint (33 integrated/test files) | `cd apps/web && ./node_modules/.bin/eslint ...` | `0` | **0 errors**, 6 pre-existing warnings only in `src/app/consult/page.tsx` (`no-unused-vars` / `import/order`); **0 warnings** in the other 32 files |
| Next.js Production Build | `./apps/web/node_modules/.bin/next build apps/web` | `0` | Compiled & linted cleanly; 33/33 static pages + all dynamic/API routes built |

New / updated regression test files covering integration contracts:
- `apps/web/__tests__/api-contracts-sync.test.ts` (6 tests): Products search/publish/archive/delete, Offering company endpoint & admin graph fallback, `subject_type: "factory"` vs `"company"` mutual exclusion, Taxonomy lookups/aliases, Document upload/replace `expiry_date` FormData & admin document endpoint.
- `apps/web/__tests__/rate-limit-handling.test.tsx` (6 tests): `Retry-After` parsing/clamping, AI 429 retry success, `RATE_LIMITED` exhaustion error, non-AI non-retry default, `inFlightExtractions` deduplication, `ConsultPage` rate-limit UI notice + deterministic fallback.
- Updated Milestone 1 & 2 test suites: `products-management.test.tsx` (4), `offerings-management.test.tsx` (4), `factories-management.test.tsx` (3), `capabilities-management.test.tsx` (3), `company-business-info-page.test.tsx` (4), `company-documents-page.test.tsx` (4), `admin-verification-api.test.ts` (10), `api-client-resilience.test.ts` (9), `consult-search-flow.test.tsx` (14).

---

## 8. Live Integration Versus Mocked Testing

**Important distinction:** All 67 Vitest suites (`630/630` passing) run against mocked `fetch` / API client modules in `jsdom`/`node` and do **not** establish live backend runtime health. Independent live backend & database checks were performed cleanly (without altering `apps/api/**`, DB migrations, or persistent data):

### Infrastructure & Environment Findings
1. **Docker `platform-api` container is currently unhealthy:** `docker compose ps` shows `platform-api` `Up (unhealthy)` with `ModuleNotFoundError: No module named 'arq'` in `app/api/v1/acquisition.py`. `curl http://127.0.0.1:8000/api/v1/health` returns `Empty reply from server` (exit 52).
2. **PostgreSQL Split State Between Host & Docker:**
   - **Native host PostgreSQL (`127.0.0.1:5432`):** Listen socket shadows Docker `platform-postgres` on IPv4 `127.0.0.1:5432`. Has `alembic_version = 0023` applied (`graph_relationships.factory_subject_id` present) and seeded pilot companies/products, **but `0` rows** in all 5 Stage 2.5A taxonomy tables.
   - **Docker `platform-postgres`:** Has `alembic_version = 0022` (`factory_subject_id` column missing; old `ck_graph_relationship_subject_is_company` constraint still active), while taxonomy tables are seeded (`manufacturing_processes`: 53, `materials`: 123, `industry_applications`: 109, `certification_types`: 55, `specification_aliases`: 236).

### Live HTTP Workflow Verification (Ephemeral Host `uvicorn` on `127.0.0.1:8009` vs Native Postgres `0023` + Redis)
An ephemeral `uvicorn app.main:app` instance was booted temporarily from `apps/api` (read-only), exercised across all 6 workflows with disposable UUID records, then terminated cleanly and all temporary DB rows deleted (verified `0` leftover rows):

| Workflow | Live Passing Endpoints | Live Failing / Blocked Endpoints |
|---|---|---|
| **System** | `GET /api/v1/health` → `200` | `GET /openapi.json` → `500` (`PydanticUserError` on `ForwardRef('date \| None')`) |
| **Product** | `POST /api/v1/product-categories` (`201`), `POST .../specifications` (`201`), `POST /api/v1/products` (`201`), `GET /api/v1/products/{id}/specifications` (`200`), `PATCH /api/v1/products/{id}` (`200`) | `POST /products/{id}/publish` (`500`), `GET /products/search?status=...` (`500`), `POST /products/{id}/archive` (`500`), `DELETE /products/{id}` (`500`), `DELETE /product-categories/{catId}/specifications/{specId}` (`500`), `DELETE /product-categories/{catId}` (`500`) |
| **Offering** | `POST /companies/{id}/offerings` (`201`), `GET /companies/{id}/offerings/{offId}` (`200`), `GET /products/{id}/offerings` (`200`), `PATCH /companies/{id}/offerings/{offId}` edit + `inactive` + `active` (`200`), `DELETE` (`204`) | `GET /companies/{id}/offerings` (`500`), `GET /companies/{id}/products` (`500`) |
| **Factory & Graph** | `POST /graph/factories` (`201`), `GET/PATCH /graph/factories/{id}` (`200`), `POST/PATCH /graph/capabilities` (`201`/`200`), `POST /graph/relationships` for `subject_type="company"` & `"factory"` (`201`), `/verify` (`200`), `GET /graph/factories/{id}/relationships` (`200`), `GET /graph/factories/{id}/certifications` (`200`, empty `[]`), `GET /graph/companies/{id}/view` (`200`), `DELETE /graph/factories/{id}` guard (`400 FACTORY_HAS_RELATIONSHIPS`) | `GET /graph/factories/{id}/capabilities` (`500`), `DELETE /graph/capabilities/{id}` (`500`), `GET /graph/companies/{id}/relationships` (`404` — route is `/view`, not `/relationships`) |
| **Taxonomy** | `GET /taxonomy/{processes,materials,industries,certifications}` → `200` with `{items, total, page, page_size, total_pages}` (`total=0` in native Postgres) | `GET /taxonomy/specifications/{spec_id}/aliases` → `500` (`SpecificationAlias.is_primary` missing) |
| **Document** | `GET /companies/{id}/documents` (`200`, returns `expiry_date` & `is_expired`), `GET /companies/documents/pending` (`200`, returns `expiry_date`) | `POST /companies/{id}/documents` (`500`), `PATCH .../replace` (`500`), `GET /companies/admin/verification/documents/{id}` (`500`) |
| **Security & RBAC** | Unauthenticated `401`; Viewer creating offering or uploading doc `403 INSUFFICIENT_COMPANY_ROLE`; Cross-company outsider doc/offering access `404 COMPANY_NOT_FOUND`; Company owner calling `/graph/*` or admin doc review `403 Requires one of roles: admin` | Unauthenticated `/requirements/extract` → `401`; Authenticated `/requirements/extract` timed out (`ReadTimeout` at 15s) |

---

## 9. Remaining API Mismatches (Backend Ownership — Action Needed in `apps/api/**`)

Per parallel-ownership rules, Antigravity did **not** modify `apps/api/**` or migrations. Backend stabilization (Nemotron) is required for the following concrete runtime defects observed live and in backend source files:

1. **`apps/api/app/api/v1/products.py` & `offering_service` / `product_service`:**
   - Missing `ProductStatus` import (lines 450, 531, 536, 553, 558, 575) and missing `select` import cause `NameError` / `PydanticUserError` on `GET /products/search?status=...`, `POST /publish`, `POST /archive`, `DELETE /products/{id}`, and `DELETE /product-categories/{id}`.
   - Calls `product_service.get_specification(db, spec_id)` (line 356), which does not exist in `product_service.py` (`AttributeError`).
2. **`apps/api/app/api/v1/offerings.py`:**
   - `GET /companies/{id}/offerings` (line 162) calls missing `offering_service.list_company_offerings` (`AttributeError` → HTTP 500).
   - `GET /companies/{id}/products` (line 202) calls missing `offering_service.list_offerings_by_company` (`AttributeError` → HTTP 500).
3. **`apps/api/app/api/v1/graph.py`:**
   - `delete_capability` (line 181) references undefined `GraphRelationship` (`NameError` → HTTP 500).
   - `list_factory_capabilities` (line 251) references undefined `RelationshipType` (`NameError` → HTTP 500).
   - `GET /factories/{id}/certifications` currently returns a hardcoded empty list placeholder `[]`.
4. **`apps/api/app/api/v1/taxonomy.py` & `apps/api/app/schemas/taxonomy.py`:**
   - `GET/POST /taxonomy/specifications/{spec_id}/aliases` query and assign `SpecificationAlias.is_primary` (`taxonomy.py` lines 352, 377–386; `schemas/taxonomy.py` lines 66, 73), whereas the `SpecificationAlias` ORM model has no `is_primary` column (`AttributeError` → HTTP 500).
   - Code inspection also showed `TaxonomyPublic.created_at: str` vs ORM `datetime`, missing `slug` on `Material` / `IndustryApplication` `POST`, and `issuer` vs `issuing_body` on `CertificationType` `POST`.
5. **`apps/api/app/api/v1/company_verification.py`:**
   - Uses `date | None` in `Form()` annotations (`upload_document` line 433, `replace_document` line 485) under `from __future__ import annotations` without importing `date` from `datetime` — crashes `POST .../documents`, `PATCH .../documents/{id}/replace`, and `/openapi.json` with `PydanticUserError` (`ForwardRef('date | None')`).
   - `get_document_for_review` references `select(...)` without importing `select` from `sqlalchemy` (`NameError` → HTTP 500 on `GET /companies/admin/verification/documents/{id}`).
6. **Container & Environment Sync (`docker-compose.yml` / `apps/api` / DBs):**
   - Rebuild `platform-api` Docker image so `arq` is installed in the container image.
   - Reconcile host PostgreSQL (at `0023`, 0 taxonomy rows) and Docker `platform-postgres` (at `0022`, seeded taxonomy rows).
   - Verify `POST /api/v1/requirements/extract` completes within reasonable timeout / deterministic fallback budget when upstream Nemotron is slow or unreachable (`ReadTimeout` at 15s observed live).

---

## 10. Git Status and Changed Files

- **Mutating Git operations performed:** None (read-only checks only).
- **Files modified or created by this frontend integration inside `apps/web/**` (and this report):**
  - **API Clients (`apps/web/src/lib/`):** `api-client.ts`, `requirements-api.ts`, `requirement.ts`, `taxonomy.ts` *(new)*, `products.ts`, `offerings.ts`, `graph.ts`, `company-verification.ts`, `admin-verification.ts`
  - **Components & Pages (`apps/web/src/`):**
    - `components/product/ProductSpecificationEditor.tsx`
    - `app/consult/page.tsx`
    - `app/(app)/products/page.tsx`, `app/(app)/products/new/page.tsx`, `app/(app)/products/[id]/page.tsx`
    - `app/(app)/companies/new/page.tsx`, `app/(app)/companies/[id]/settings/page.tsx`, `app/(app)/companies/[id]/business-info/page.tsx`, `app/(app)/companies/[id]/documents/page.tsx`, `app/(app)/companies/[id]/offerings/page.tsx`, `app/(app)/companies/[id]/factories/page.tsx`, `app/(app)/companies/[id]/factories/[factoryId]/page.tsx`, `app/(app)/companies/[id]/capabilities/page.tsx`
  - **Tests (`apps/web/__tests__/`):** `api-contracts-sync.test.ts` *(new)*, `rate-limit-handling.test.tsx` *(new)*, plus regression updates in `api-client-resilience.test.ts`, `admin-verification-api.test.ts`, `company-documents-page.test.tsx`, `company-business-info-page.test.tsx`, `products-management.test.tsx`, `offerings-management.test.tsx`, `factories-management.test.tsx`, `capabilities-management.test.tsx`, `consult-search-flow.test.tsx`
  - **Report:** `FORGEX_FRONTEND_INTEGRATION_REPORT.md` *(new)*
- **Preserved pre-existing uncommitted repository files (untouched by this assignment):** All backend (`apps/api/**`, Alembic migrations `0022` & `0023`), `packages/shared-types/**`, `packages/ui/**`, `docker-compose.yml`, homepage & discovery/consult layout components, and existing audit/handoff Markdown documents remain untouched.
