# ForgeX — Antigravity Discovery Engine Alignment Report

**Repository:** `/Users/abdussameer/Desktop/ForgeX V1/industrial-platform-integrate`  
**Branch:** `canonical-base` (`HEAD: 0fadee2`)  
**Audit Type:** Read-Only Discovery Engine & Frontend Alignment Audit  
**Date:** 2026-11-22  
**Owner:** Antigravity (`apps/web/**`) — coordinated with Nemotron (`apps/api/**`)

---

## Executive Summary

Following the completion and live end-to-end verification of **Milestone 1** (Admin Document Review & Company Industrial Profile UI) and **Milestone 2** (Product, Offering, Factory & Capability Management + Taxonomy Contract Synchronization), this read-only audit inspects the current state of the **ForgeX Discovery Engine** across `apps/web/**` and `apps/api/**`.

The audit reconciles earlier planning artifacts (`BROADER_FORGEX_VISION_ROADMAP.md`, `FORGEX_FRONTEND_BACKEND_INTEGRATION_CONTRACT.md`, `FORGEX_FRONTEND_DESIGN_SYSTEM.md`, `FORGEX_FRONTEND_IMPLEMENTATION_PLAN.md`, `FORGEX_FOUNDER_UNIVERSITY_ALIGNMENT_REPORT.md`) against the **actual live codebase on disk**, establishing what is already built and verified, where frontend/backend contracts diverge, what is real versus client-computed, and the exact sequence for the next frontend Discovery milestone.

---

## 1. Current Frontend Implementation Inventory

### 1.1 Public & Discovery Routes (`apps/web/src/app/**`)

| Route | File | Rendering Mode | Current Responsibility & Status |
|---|---|---|---|
| `/` | `apps/web/src/app/page.tsx` | Server + Client Islands | **Phase 2 Cinematic Studio Homepage (Live).** Wraps `Hero`, `IndustrialGraphShowcase`, `IntelligencePathways`, `FeaturedCompanies`, and `WhyForgeX` inside `PublicShell` (`variant="studio"`). Uses `IntelligentSearchComposer` as the primary interaction routing to `/discover?q=...` or `/consult?q=...`. |
| `/discover` | `apps/web/src/app/discover/page.tsx` | Client (`"use client"`) | **Unified Public Discovery Search (Live, Legacy Shell).** Supports query (`?q=`), pagination (`?page=`), structured filters (`country`, `state`, `city`, `category_id`, `role`, `roles`, `capability_ids`), saved-search bookmarking, internal results (`ResultCard` + `ExplanationSection`), external leads section, and `?requirement_id=` match-preview mode. Still uses a custom inline header instead of `PublicShell`. |
| `/saved-searches` | `apps/web/src/app/saved-searches/page.tsx` | Client (`"use client"`) | **Authenticated Saved Searches Manager (Live, Legacy Shell).** Lists user's saved searches (`GET /api/v1/discovery/saved`), displays filter summaries with category paths, supports expanding details, deleting (`DELETE /api/v1/discovery/saved/{id}`), and reopening searches in `/discover`. Redirects unauthenticated visitors to `/login?redirect=/saved-searches`. |
| `/consult` | `apps/web/src/app/consult/page.tsx` | Client (`"use client"`) | **Requirement Intelligence & Matching Flow (Live, Legacy Shell).** Conversational requirement builder (up to 4 clarifying questions) backed by deterministic extraction (`lib/requirement.ts`) plus hybrid server extraction (`POST /api/v1/requirements/extract`), requirement persistence (`POST /api/v1/requirements`), evidence-backed candidate ranking (`GET /api/v1/requirements/{id}/matches`), and supplementary requirement-aware discovery (`GET /api/v1/discovery/from-requirement/{id}`). Preserves pending search across `/login` detours via `sessionStorage`. |
| `/company/[slug]` | `apps/web/src/app/company/[slug]/page.tsx` | Server Component | **Public Company Profile (Live, Inline Styles).** Fetches `GET /api/v1/companies/slug/{slug}` via `serverEnv.apiBaseUrl`. Renders basic company metadata (`name`, `verification_status`, `description`, `industry`, `city/country`, `member_count`, `website`) and decodes `?match=` URL context from `/consult` (`parseMatchContext`). Does **not** yet display company offerings, factories, capabilities, verification breakdown, or provenance records. |
| `/companies/search` | `apps/web/src/app/companies/search/page.tsx` | Client (`"use client"`) | **Legacy Module 3A Company Search.** Calls `GET /api/v1/companies/search`. Superseded by `/discover` for unified multi-entity search, though `/company/[slug]` still links back to `/companies/search`. |

### 1.2 Discovery, Consult & Public Component Inventory (`apps/web/src/components/**`)

| Category | Component File | Current Role & Status |
|---|---|---|
| **Discovery UI** | `components/discover/DiscoverySearchBar.tsx` | Search input on `/discover` with 250ms debounced autocomplete (`GET /api/v1/discovery/suggestions`), keyboard navigation, saved-search dropdown (`listSavedSearches`), and "Save Search" modal (`createSavedSearch`). |
| **Discovery UI** | `components/discover/ResultCard.tsx` | Renders a `DiscoveryResult` (`company`, `product`, or `offering`), matched fields, `Verified` badge, external `source_provider` pill, `matchPreview` criteria/location/certification/trust badges, progressive `verification` score (`enrichWithVerification`), and `ExplanationSection`. |
| **Discovery UI** | `components/discover/ExplanationSection.tsx` | Expandable "Why this matched" disclosure rendering `Explanation` (`term_field_contributions`, `trust.role_in_ranking`, `ranking_factors`, `source_matches`) with fallback to `matched_fields`. |
| **Discovery UI** | `components/discover/FilterSidebar.tsx` | Desktop (`lg:block`) filter rail with collapsible `Location` (Country select, State input, City input), `Category` (`CategoryTree`), `Capability` (`CapabilitySelector`), and `Role` (multi-checkbox `roles`). |
| **Discovery UI** | `components/discover/FilterDrawer.tsx` | Mobile (`lg:hidden`) slide-over modal duplicating `FilterSidebar` controls. |
| **Discovery UI** | `components/discover/AppliedFilters.tsx` | Removable filter pills above results with category path and capability name resolution + "Clear all" action. |
| **Discovery UI** | `components/discover/CategoryTree.tsx` | Recursive hierarchical category tree with single-select and multi-select modes and automatic ancestor expansion. |
| **Discovery UI** | `components/discover/CapabilitySelector.tsx` | Searchable combobox dropdown fetching `/api/v1/discovery/capabilities` and allowing multi-capability selection. |
| **Consult UI** | `components/consult/RequirementCard.tsx` | Displays the structured `RequirementObject` ("What ForgeX understood") with field-level confidence icons (`explicit`, `inferred`, `missing`) and overall confidence percentage. |
| **Consult UI** | `components/consult/TechnicalUnderstandingCard.tsx` | Displays resolved technical criteria, regional preferences, ambiguous technical mentions, and unsupported technical/commercial mentions, plus the 3-state completeness gate (`fully_evaluated`, `partially_evaluated`, `cannot_safely_qualify`). |
| **Consult UI** | `components/consult/RecommendationCard.tsx` | Renders `RequirementMatchCandidate` with match score, offering role & verification status, company verification tier, `score_breakdown` points, `ProcurementFact` rows (`moq`, `lead_time`, `capacity` labeled `Observed`), requested specifications, certification evidence, location evidence, trust evidence, product evidence, and link to `/company/{slug}?match=...`. |
| **Consult UI** | `components/consult/FollowUpChips.tsx` & `ThinkingIndicator.tsx` | Interactive quick-reply chips and animated thinking indicator for `/consult`. |
| **Phase 1 Public System** | `components/public/PublicShell.tsx`, `PublicNavbar.tsx`, `PublicFooter.tsx` | **Phase 1 Foundation (Live on `/`).** Supports `"studio"` (dark `#0B1220`) and `"editorial"` (light `#F7F8FA`) variants, skip-to-content accessibility link, and responsive navigation. |
| **Phase 1 Public System** | `components/public/IntelligentSearchComposer.tsx` | **Phase 1 Foundation (Live on `/`).** Accessible combobox with `AbortController` request cancellation, debounced `/api/v1/discovery/suggestions`, error visibility, and dual routing (`Submit` -> `/discover?q=...`, `Requirement matching` -> `/consult?q=...`). |
| **Phase 1 Public System** | `components/public/ProvenanceBadge.tsx` | Renders all 7 backend `ProvenanceStatus` states (`verified`, `observed`, `extracted`, `claimed`, `under_review`, `rejected`, `expired`) + `external_unverified` and `unknown`. |
| **Phase 1 Public System** | `components/public/VerificationBadge.tsx` | Renders all 5 `VerificationLevel` tiers (`unverified` through `premium_verified`) with clamped percentage badge. |
| **Phase 1 Public System** | `components/public/CitationChip.tsx` | Safe HTTP/HTTPS external citation link with hostname extraction, `ProvenanceBadge`, and formatted UTC date. |
| **Phase 1 Public System** | `components/public/SpecTable.tsx` | Tabular technical specification component with monospace values/units, `ProvenanceBadge`, `CitationChip`, and evidence action slot. |
| **Phase 1 Public System** | `components/public/StateBlock.tsx` | Standardized `LoadingSkeleton`, `EmptyState`, `ErrorState`, `PartialResultBanner`, and `AuthGateCard`. |

### 1.3 Frontend API Clients & Domain Libraries (`apps/web/src/lib/**`)

- **`lib/api-client.ts`**: Hardened `apiFetch<T>` with `ApiResponse<T>` normalization, 204 handling, `AbortError` -> `code: "ABORTED"` mapping, and bounded 429 `Retry-After` exponential backoff.
- **`lib/discover.ts`**: Client functions for `discover()`, `discoverFromRequirementMatchPreview()`, `enrichWithVerification()`, `createSavedSearch()`, `listSavedSearches()`, `getSavedSearch()`, `deleteSavedSearch()`, and `getCapabilities()`.
- **`lib/requirements-api.ts`**: Client functions for `createRequirement()`, `getRequirementMatches()`, `extractRequirement()` (with single-flight deduplication and 429 retry), `discoverFromRequirement()`, and `discoverFromRequirementMatchPreview()`.
- **`lib/requirement.ts`**: 1,733-line deterministic requirement extraction engine (`extractFromText`, `extractTechnicalCriteria`, `detectAmbiguousTechnicalMentions`, `detectUnsupportedTechnicalMentions`, `detectUnsupportedCommercialMentions`, `resolveCategoryId`).
- **`lib/taxonomy.ts`**, **`lib/offerings.ts`**, **`lib/graph.ts`**, **`lib/products.ts`**, **`lib/companies.ts`**: Live, verified API clients for Taxonomy (`/api/v1/taxonomy/*`), Offerings (`/api/v1/companies/{id}/offerings`), Graph (`/api/v1/graph/*`), Products/Categories (`/api/v1/products*`, `/api/v1/product-categories*`), and Companies/Verification (`/api/v1/companies*`).

---

## 2. Existing Discovery User Journey

ForgeX currently exposes **two primary public entry pathways** from the homepage (`/`), converging on three downstream discovery/evaluation surfaces:

```
                                   ┌──────────────────────────────────────┐
                                   │           Homepage (/)               │
                                   │   "Ask anything about Industry."     │
                                   │      IntelligentSearchComposer       │
                                   └──────────┬────────────────┬──────────┘
                                              │                │
                        [Enter / Submit Search]                [Click "Requirement matching"
                         or Pathway 01/03]                      or Pathway 02]
                                              ▼                ▼
┌─────────────────────────────────────────────────┐        ┌─────────────────────────────────────────────────┐
│          1. Direct Discovery (/discover)        │        │       2. Conversational Consult (/consult)      │
│  • Autocomplete: GET /discovery/suggestions     │        │  • Client deterministic extraction (4 Q max)    │
│  • Search: GET /discovery?q=...&filters...      │        │  • Summary card ("What ForgeX understood")      │
│  • Sidebar/Drawer filters: Location, Category   │        │  • Auth gate at "Search now" (sessionStorage)   │
│    tree, Capabilities, multi-Role checkboxes    │        │  • Hybrid extraction: POST /requirements/extract│
│  • Progressive N+1 trust enrichment per company │        │  • Persist: POST /requirements                  │
│  • Expandable "Why this matched" explanation    │        │  • Rank: GET /requirements/{id}/matches         │
│  • Save search modal & /saved-searches page     │        │  • Broader: GET /discovery/from-requirement/{id}│
└────────────────────────┬────────────────────────┘        └────────────────────────┬────────────────────────┘
                         │                                                          │
           [Click Company ResultCard]                                 [Click RecommendationCard]
           (/company/{slug})                                          (/company/{slug}?match=<base64url>)
                         ▼                                                          ▼
                         ┌──────────────────────────────────────────────────────────┐
                         │           3. Public Company Profile (/company/[slug])    │
                         │  • Server-rendered GET /api/v1/companies/slug/{slug}     │
                         │  • Displays basic company summary + carried-over         │
                         │    ?match= procurement/evidence context from /consult    │
                         └──────────────────────────────────────────────────────────┘
```

### Step-by-Step Journey Walkthrough

1. **Homepage Entry (`/`):**
   - Visitor types into `IntelligentSearchComposer` (`variant="studio"`).
   - After 2+ characters (debounced 250ms), `GET /api/v1/discovery/suggestions?q=...` populates company, product, industry, category, and phrase suggestions.
   - Pressing **Enter** or clicking the submit arrow navigates to `/discover?q=<query>`.
   - Clicking **"Requirement matching"** below the composer (or the "Match Complex Sourcing Requirements" pathway card) navigates to `/consult?q=<query>`.

2. **Discovery Search & Filtering (`/discover`):**
   - When `/discover` mounts with `?q=...` (minimum 2 characters), it fires `discover(query, page, 10, filters)` -> `GET /api/v1/discovery`.
   - In parallel on mount, `DiscoverForm` fetches `getCategoryTree()` (`GET /api/v1/product-categories/tree`) and `getCapabilities()` (`GET /api/v1/discovery/capabilities`).
   - Once internal results return, the page renders immediately with `verification: null`, then fires `enrichWithVerification()` in the background (`GET /api/v1/companies/slug/{slug}/verification` for each unique company on the page) to progressively populate verification level and percentage badges.
   - Users can refine results via `FilterSidebar` (desktop) or `FilterDrawer` (mobile) by Country, State, City, Product Category (`CategoryTree`), Company Capability (`CapabilitySelector`), and Company Roles (`manufacturer`, `supplier`, `distributor`, `exporter`, `service_provider`).
   - Each `ResultCard` includes an expandable **"Why this matched"** (`ExplanationSection`) displaying term-field point contributions, ranking factors, and trust tie-breaker rules.
   - Logged-in users can bookmark a search (`POST /api/v1/discovery/saved`) and manage/reopen saved searches via the search bar dropdown or `/saved-searches`.

3. **Conversational Requirement Matching (`/consult`):**
   - A buyer arriving with `?q=...` sees their opening message immediately, followed after 450ms by deterministic extraction (`extractFromText`) and up to 4 clarifying questions (`intent`, `productOrCategory`, `country`, `certifications`).
   - Once required fields are answered (or the 4-question ceiling is reached), `RequirementCard` displays the extracted fields and confidence score (`0–100%`) with **"Search now"** and **"Start over"** chips.
   - Clicking **"Search now"** checks authentication via `auth.resolveAuth()`. If unauthenticated, `requirement` and `messages` are saved to `sessionStorage` (`forgex:consult:pending-search`) and the user is prompted to log in (`/login?next=/consult`), restoring the summary state automatically after login.
   - When authenticated, `handleSearch()` resolves the product category (`listCategories()`), extracts client-side technical criteria and completeness warnings (`listCategorySpecifications()`), calls `POST /api/v1/requirements/extract` (hybrid deterministic + optional Nemotron extraction), creates the requirement (`POST /api/v1/requirements`), fetches ranked evidence-backed matches (`GET /api/v1/requirements/{id}/matches`), and fetches broader requirement-aware discovery results (`GET /api/v1/discovery/from-requirement/{id}`).
   - Ranked matches render via `RecommendationCard` (with `TechnicalUnderstandingCard` above them), while broader discovery results render underneath in an **"Explore Additional Suppliers"** section using `ResultCard`.

4. **Entity Inspection (`/company/[slug]`):**
   - Clicking a company `ResultCard` in `/discover` navigates to `/company/{slug}`.
   - Clicking a `RecommendationCard` in `/consult` navigates to `/company/{slug}?match=<encodedContext>`, carrying over the matched offering's MOQ, lead time, capacity, certifications, and product evidence into a temporary card on the company profile.

---

## 3. Frontend/Backend Contract Mismatches

Inspection of the live codebase against `FORGEX_FRONTEND_BACKEND_INTEGRATION_CONTRACT.md` reveals two important categories: **(A) Active Contract & Wiring Mismatches** still present in code, and **(B) Previously Reported Mismatches Already Resolved in the Working Tree**.

### 3.1 Active Contract & Wiring Mismatches (Require Remediation in Next Milestone)

| ID | Location | Frontend Behavior | Backend Contract | Runtime Impact |
|---|---|---|---|---|
| **ACM-01** | `apps/web/src/lib/discover.ts` (`L105-139`) & `apps/web/src/lib/requirements-api.ts` (`L97-100`) | `discoverFromRequirementMatchPreview()` calls `GET /api/v1/discovery/from-requirement/${requirementId}/match-preview`. In `lib/discover.ts` it also omits the `Authorization: Bearer` header. | Backend `apps/api/app/api/v1/discovery.py` (`L235`) mounts **only** `GET /api/v1/discovery/from-requirement/{requirement_id}` (which already populates `match_preview` on internal company candidates and requires `CurrentUser`). No `/match-preview` sub-route exists. | Visiting `/discover?requirement_id=<uuid>` always fails with `HTTP 404` (or `HTTP 401` if unauthenticated) and renders 0 results. |
| **ACM-02** | `apps/web/src/lib/discover.ts` (`L72-102`) & `apps/web/src/lib/requirements-api.ts` (`L91-95`) | Neither `discover()` nor `discoverFromRequirement()` passes `include_external` in the query string. | Backend `GET /api/v1/discovery` (`L195`) and `GET /api/v1/discovery/from-requirement/{id}` (`L240`) default `include_external: bool = Query(False)` and only populate `external_leads` when `include_external=True` (`L212`, `L265`). | `external_leads` is always returned as `[]` by the API unless `include_external=true` is passed. The external leads UI in `/discover` (`L394-431`) and `/consult` (`L694-728`) can never receive external leads in live usage. |
| **ACM-03** | `apps/web/src/lib/discover.ts` (`L72-102`) | `discover()` swallows all non-2xx responses: `if (!response.success) return { results: [], total: 0, ... }` and discards `internal_coverage_status`, `internal_coverage_reason`, `external_search_status`, `external_search_error`, `external_search_provider`, and `more_results_may_exist`. | Backend `DiscoveryPage` (`apps/api/app/schemas/discovery.py` `L179-197`) returns full D2 internal-first coverage assessment metadata and standard error envelopes on failure. | Backend errors (HTTP 500, 422, network offline) are silently rendered as `"No ForgeX results match '{query}' yet."` on `/discover`, and D2 coverage/external-search status metadata is discarded before reaching the UI. |
| **ACM-04** | `apps/web/src/lib/discover.ts` (`L158-181`) & `apps/api/app/services/saved_search_service.py` (`L43`) | Frontend `FilterSidebar` uses multi-role array `filters.roles: string[]`, and `DiscoverySearchBar.tsx` (`L181`) saves `role: filters?.role || undefined` (which is cleared to `""` whenever multi-select checkboxes in `FilterSidebar` are used!). Furthermore, `saved_search_service.py` `_VALID_FILTER_KEYS` allows singular `"role"` and `"capability_ids"`, not `"roles"`, and `SavedSearchFilters` in `apps/api/app/schemas/discovery.py` (`L231-239`) does not declare `capability_ids` or `roles`. | Backend `GET /api/v1/discovery` accepts both `role` and repeated/comma-separated `roles`, plus `capability_ids`. However, `SavedSearchPage` (`apps/web/src/app/saved-searches/page.tsx` `L156-165`) does not restore `capability_ids` or `roles` when reopening a saved search. | Selecting roles via checkboxes in `FilterSidebar` clears `filters.role` (`role: ""`), so saving a search drops the selected role filter; reopening a saved search with `capability_ids` from `/saved-searches` drops `capability_ids`. |
| **ACM-05** | `apps/api/app/api/v1/discovery.py` (`L193-209`) | Backend `GET /api/v1/discovery` declares `verified_only: bool = Query(False)` and `sort: str = Query("relevance", pattern="^(relevance|name|trust|newest)$")` in the FastAPI route signature, but does **not** forward `verified_only` or `sort` into `discovery_service.discover(...)`. | Frontend does not yet expose `verified_only` or `sort` controls on `/discover`, and backend route currently ignores those two query parameters. | If frontend adds sort or verified-only toggles on `/discover`, Nemotron must wire `verified_only` and `sort` through `discovery_service.discover()`. |
| **ACM-06** | `apps/api/app/api/v1/discovery.py` (`L371-390`, `L405-453`) | Backend exposes `PATCH /api/v1/discovery/saved/{search_id}` and `POST /api/v1/discovery/saved/{search_id}/run`, but `update_saved_search` calls `saved_search_service.update_saved_search(...)` (which does not exist in `saved_search_service.py`) and `run_saved_search` reads `filters.get("q", "")` on a `SavedSearchFilters` Pydantic model instead of `saved_search.query`. | Frontend currently does **not** call `PATCH /saved/{id}` or `POST /saved/{id}/run` (it uses `POST /saved`, `GET /saved`, `GET /saved/{id}`, `DELETE /saved/{id}`, and client-side router navigation to `/discover?q=...`), all 4 of which work properly. | Frontend should continue re-executing saved searches via `/discover?q=...` (or Nemotron must fix `/saved/{id}/run` and `PATCH /saved/{id}` before frontend adopts those two endpoints). |
| **ACM-07** | `apps/api/app/api/v1/intelligence.py` (`L185-248`) | Backend `POST /api/v1/intelligence/extract` references undefined `get_db()` (`L226`) and `ExtractionResponse` (`L248`). By contrast, `POST /api/v1/requirements/extract` (`apps/api/app/api/v1/requirements.py` `L399-462`) is properly wired to `DbSession` and `requirement_extraction_service.extract`. | Frontend `apps/web/src/lib/requirements-api.ts` (`L78`) calls `POST /api/v1/requirements/extract`, which works properly. | Frontend must continue using `POST /api/v1/requirements/extract` until Nemotron fixes `POST /api/v1/intelligence/extract`. |

### 3.2 Reconciled Status of Previously Reported Contract Items (`CM-01` – `CM-07`)

For historical clarity, several items flagged in the earlier `FORGEX_FRONTEND_BACKEND_INTEGRATION_CONTRACT.md` have **already been resolved** in the current working tree:

- **`CM-01` (Saved Searches Path):** **RESOLVED.** Both frontend (`apps/web/src/lib/discover.ts` `L164-202`) and backend (`apps/api/app/api/v1/discovery.py` `L313-404`) now use `/api/v1/discovery/saved` and `/api/v1/discovery/saved/{search_id}`.
- **`CM-03` (Verification Nested Path):** **RESOLVED.** Both frontend (`apps/web/src/lib/companies.ts`) and backend (`apps/api/app/api/v1/company_verification.py`) are aligned on `/api/v1/companies/{id}/verification` and `/api/v1/companies/slug/{slug}/verification`.
- **`CM-06` (Multi-Role Query Serialization):** **RESOLVED.** Backend `parse_roles_compat` (`apps/api/app/api/v1/discovery.py` `L145-179`) now supports repeated `roles` params, comma-separated `roles`, and legacy singular `role`.
- **`CM-07` (`api-extensions.ts` Types):** **RESOLVED in Phase 1.** `apps/web/src/types/api-extensions.ts` defines frontend types for `ProvenanceRecordPublic`, `SourceRegistryPublic`, `DataConflictPublic`, and `ProductAttributeEvidencePublic`.
- **Taxonomy Endpoints (`/api/v1/taxonomy/*`):** **RESOLVED in Milestone 2.** All 5 endpoints (`/taxonomy/processes`, `/taxonomy/materials`, `/taxonomy/industries`, `/taxonomy/certifications`, `/taxonomy/specifications/{id}/aliases`) are live and verified (`HTTP 200`) against PostgreSQL (Alembic `0023`).

---

## 4. Actual Versus Mocked Functionality

Every Discovery and Intelligence surface in `apps/web/**` was audited to distinguish real database-backed API integration from deterministic client-side logic or static educational visuals. **There are zero fake/hardcoded search results or fabricated provenance records anywhere in the frontend.**

| Surface / Feature | Implementation Classification | Evidence & Details |
|---|---|---|
| **Homepage Search Autocomplete (`/`)** | **100% Real Backend API** | `IntelligentSearchComposer` calls `GET /api/v1/discovery/suggestions?q=...` with 250ms debounce and `AbortController`. |
| **Homepage Featured Companies (`/`)** | **100% Real Backend API** | `FeaturedCompanies.tsx` calls `searchCompanies({ page: 1, page_size: 6, sort_by: "created_at", sort_order: "desc" })` -> `GET /api/v1/companies/search`. |
| **Homepage Industrial Graph Showcase (`/`)** | **Interactive Educational Schematic (Static Data)** | `IndustrialGraphShowcase.tsx` is an interactive 4-tab SVG architectural diagram explaining how ForgeX models `Companies`, `Products`, `Capabilities`, and `Evidence`. It does not query live graph nodes. |
| **Discovery Search & Ranking (`/discover`)** | **100% Real Backend API** | Calls `GET /api/v1/discovery` backed by `discovery_service.discover()` across PostgreSQL `companies`, `products`, and `offerings`, returning weighted relevance scores, `score_breakdown`, and structured `Explanation`. |
| **Discovery Category & Capability Filters (`/discover`)** | **100% Real Backend API** | `CategoryTree` loads `GET /api/v1/product-categories/tree`; `CapabilitySelector` loads `GET /api/v1/discovery/capabilities`. |
| **Discovery Location Country Filter (`/discover`)** | **Hardcoded `<select>` Option List Passed to Real API** | `FilterSidebar.tsx` (`L178-187`) and `FilterDrawer.tsx` (`L180-189`) use a static list of 9 countries (`India`, `China`, `Germany`, `USA`, `Japan`, `South Korea`, `Italy`, `France`, `United Kingdom`), passed as a real `country` filter to `GET /api/v1/discovery`. |
| **Discovery Progressive Verification Enrichment (`/discover`)** | **100% Real Backend API (N+1 Client Fan-out)** | `enrichWithVerification()` in `lib/discover.ts` calls `GET /api/v1/companies/slug/{slug}/verification` for each unique company in the current page of results. |
| **Discovery External Web Leads (`/discover`)** | **Real Backend Pipeline, Inactive from Frontend** | Backend `discovery_service.py` implements real Serper/Tavily external search (`D2`/`D3`) and persists observations/entity-resolution candidates, but `lib/discover.ts` never passes `include_external=true`, so external leads are never returned to `/discover`. |
| **Saved Searches (`/discover`, `/saved-searches`)** | **100% Real Backend API** | `createSavedSearch`, `listSavedSearches`, `getSavedSearch`, and `deleteSavedSearch` call `POST/GET/DELETE /api/v1/discovery/saved*` backed by PostgreSQL `saved_searches`. |
| **Consult Conversational Q&A (`/consult`)** | **Client-Side Deterministic State Machine** | Turn-by-turn extraction during the Q&A phase (up to 4 questions) runs entirely in the browser via deterministic regex/keyword rules in `apps/web/src/lib/requirement.ts` (450ms simulated thinking delay on initial homepage handoff). |
| **Consult Requirement Extraction & Matching (`/consult` -> "Search now")** | **100% Real Backend API (Hybrid Deterministic + Optional Nemotron)** | On "Search now", `/consult` calls `GET /api/v1/product-categories`, `GET /api/v1/product-categories/{id}/specifications`, `POST /api/v1/requirements/extract` (with 429 backoff and deterministic fallback), `POST /api/v1/requirements`, `GET /api/v1/requirements/{id}/matches`, and `GET /api/v1/discovery/from-requirement/{id}`. |
| **Public Company Profile (`/company/[slug]`)** | **Real Backend API (Partial Entity Coverage)** | Server-renders `GET /api/v1/companies/slug/{slug}`, plus decodes URL `?match=` context from `/consult`. Does not yet fetch the company's offerings, capabilities, verification breakdown, or provenance ledger from their respective live APIs. |

---

## 5. UX and Information Architecture Gaps

### 5.1 Visual & Layout Fragmentation Across Public Discovery Routes
- **Homepage (`/`) vs Discovery (`/discover`), Consult (`/consult`), Saved Searches (`/saved-searches`), and Company Profile (`/company/[slug]`):**
  - Phase 1 and Phase 2 established `PublicShell`, `PublicNavbar`, `PublicFooter`, and the Studio/Editorial design system on `/`.
  - However, `/discover`, `/consult`, and `/saved-searches` still render isolated, custom `<header>` bars with different max-widths (`max-w-3xl` on `/discover` and `/saved-searches`, `max-w-2xl` on `/consult`) and no shared navigation or footer.
  - `/company/[slug]` still uses legacy inline CSS objects from `apps/web/src/lib/ui-styles.ts` (`style={ui.page}`, `style={ui.cardGrid}`) and has a broken/legacy footer link (`← Back to search` pointing to `/companies/search` instead of `/discover`).

### 5.2 Redundant Network Fetches & N+1 Request Amplification on `/discover`
- **Triple Category Tree Fetch & Double Capability Fetch:**
  - `apps/web/src/app/discover/page.tsx` (`L128-159`) fetches `getCategoryTree()` and `getCapabilities()` on mount so it can pass `categories` and `capabilities` to `AppliedFilters`.
  - Simultaneously, `FilterSidebar.tsx` (`L66-90`) fetches `getCategoryTree()` again on mount instead of receiving `categories` via props, and `CapabilitySelector.tsx` (`L33-48`) dynamically imports `@/lib/discover` and calls `getCapabilities()` again on mount (both in `FilterSidebar` and when `FilterDrawer` opens)!
  - Furthermore, `AppliedFilters.tsx` (`L54`) does a flat `categories.find((c) => c.id === value)` on the root array returned by `getCategoryTree()`, which fails to find nested child categories when displaying the active category chip label.
- **N+1 Verification Requests:**
  - Every search or filter change on `/discover` triggers `enrichWithVerification()`, firing up to 10 individual `GET /api/v1/companies/slug/{slug}/verification` HTTP requests concurrently.

### 5.3 Interactive Element Nesting & Dead-End Product Cards in `ResultCard.tsx`
- **Invalid Nested Interactive Controls (`<a>` wrapping `<button>` and `<a>`):**
  - In `apps/web/src/components/discover/ResultCard.tsx` (`L192-195`), whenever `company` is non-null (which is true for both `company` and `offering` results), the entire card is wrapped in `<Link href={/company/${company.slug}}>`.
  - Inside that `<Link>`, `ResultCard` renders `ExplanationSection` (which contains a `<button type="button">` to toggle `"Why this matched"`) and external source `<a href={result.source_url}>` links. Clicking links or buttons inside an anchor tag is invalid HTML and causes accessibility and navigation issues.
- **Non-Clickable Product Results:**
  - When `result.result_type === "product"` (`company === null`), `ResultCard` renders a plain, non-clickable `<div>` (`L194`) with no link to view the product's specifications, category hierarchy, offerings, or attribute evidence, because there is no public `/product/[slug]` (or `/products/[slug]`) intelligence page—only the auth-gated workspace page `/products/[id]`.

### 5.4 Silent Error States & Missing Coverage Explainability on `/discover`
- Because `discover()` in `lib/discover.ts` returns an empty result set on API error, `/discover` has no `ErrorState` rendering when the backend is unreachable or returns `HTTP 422/500`.
- Backend `DiscoveryPage` returns rich D2 internal-first coverage assessment fields (`internal_coverage_status: "sufficient" | "insufficient" | "none"`, `internal_coverage_reason`, `external_search_status`, `external_search_provider`), but `/discover` neither displays coverage status banners (`PartialResultBanner`) nor offers an explicit toggle or automatic fallback for `include_external=true`.

### 5.5 Shallow Public Company Profile (`/company/[slug]`)
- When a buyer clicks a company from `/discover` or `/consult`, `/company/[slug]` only shows 4 basic fields (Industry, Location, Members count, Website) unless they arrived via a `/consult` `?match=` link.
- Even though public backend endpoints already exist for:
  - Company Verification Breakdown (`GET /api/v1/companies/slug/{slug}/verification`)
  - Company Offerings (`GET /api/v1/companies/{id}/offerings`)
  - Company Capabilities (`GET /api/v1/graph/companies/{id}/capabilities`)
  - Company Provenance Ledger (`GET /api/v1/provenance?entity_type=company&entity_id={id}`)
  none of these are surfaced on `/company/[slug]` today.

---

## 6. Missing API Dependencies

To evaluate what the frontend can build immediately versus what requires backend changes, below is the exact availability matrix of backend APIs for the Discovery Engine and Entity Intelligence surfaces:

### 6.1 Already Available Public/Authenticated Endpoints (Ready for Frontend Consumption Now)

| Capability | Backend Endpoint | Auth Policy | Frontend Client Status |
|---|---|---|---|
| Unified Discovery Search | `GET /api/v1/discovery` | Public | Partial (`lib/discover.ts` — needs `include_external`, error propagation, coverage metadata) |
| Discovery Autocomplete | `GET /api/v1/discovery/suggestions` | Public | Complete (`IntelligentSearchComposer`, `DiscoverySearchBar`) |
| Discovery Capabilities List | `GET /api/v1/discovery/capabilities` | Public | Complete (`lib/discover.ts`) |
| Companies by Capability | `GET /api/v1/discovery/capabilities/{id}/companies` | Public | Missing client helper in `lib/discover.ts` |
| Requirement-Aware Discovery | `GET /api/v1/discovery/from-requirement/{id}` | `CurrentUser` | Complete in `lib/requirements-api.ts`; broken path `/match-preview` in `lib/discover.ts` |
| Saved Searches CRUD | `POST/GET /api/v1/discovery/saved`, `GET/DELETE /api/v1/discovery/saved/{id}` | `CurrentUser` | Complete (`lib/discover.ts`) |
| Company Public Profile | `GET /api/v1/companies/slug/{slug}` | Public | Complete (`lib/companies.ts`) |
| Company Verification Score | `GET /api/v1/companies/slug/{slug}/verification` | Public | Complete (`lib/companies.ts`) |
| Company Offerings List | `GET /api/v1/companies/{id}/offerings` | Public | Complete (`lib/offerings.ts`) |
| Company Graph Capabilities | `GET /api/v1/graph/companies/{id}/capabilities` | Public | Complete (`lib/graph.ts`) |
| Company Graph Relationships | `GET /api/v1/graph/companies/{id}/relationships` | Public | Complete (`lib/graph.ts`) |
| Product Detail by Slug / ID | `GET /api/v1/products/slug/{slug}`, `GET /api/v1/products/{id}` | Public | Complete (`lib/products.ts`) |
| Product Offerings List | `GET /api/v1/products/{id}/offerings` | Public | Complete (`lib/products.ts`) |
| Category Tree & Specs | `GET /api/v1/product-categories/tree`, `GET /api/v1/product-categories/{id}/specifications` | Public | Complete (`lib/products.ts`) |
| Entity Provenance Ledger | `GET /api/v1/provenance?entity_type={company\|product}&entity_id={id}` | Public | Types in `api-extensions.ts`; needs read client function in `lib/provenance.ts` |
| Product Attribute Evidence | `GET /api/v1/products/{id}/attributes/{spec_id}/evidence` | Public | Types in `api-extensions.ts`; needs read client function in `lib/provenance.ts` |
| Industrial Taxonomy | `GET /api/v1/taxonomy/{processes,materials,industries,certifications}` | Public | Complete & Verified (`lib/taxonomy.ts`) |

### 6.2 Missing or Incomplete Backend API Dependencies

1. **Batch or Inline Verification Level in `DiscoveryCompanySummary` (Optional Performance Enhancement):**
   - Currently `DiscoveryCompanySummary` returns `verification_status: "unverified" | "verified"`, plus `DiscoveryResult` returns `trust_score` (0–8) and `trust_level` (-1, 0, 1) and `explanation.trust.level` (`"unverified" | "email_verified" | "business_verified" | "factory_verified" | "premium_verified"`).
   - Notice that `result.explanation?.trust?.level` and `result.explanation?.trust?.score` are **already computed by `discovery_service.py` on the backend**! If `DiscoveryCompanySummary` (or `ResultCard` reading `result.explanation.trust`) is used directly, the frontend can eliminate or drastically reduce the N+1 `enrichWithVerification()` calls on `/discover`.
2. **Saved Search `roles` (Array) & `capability_ids` Schema Alignment:**
   - `SavedSearchFilters` in `apps/api/app/schemas/discovery.py` (`L231-239`) only declares `country`, `state`, `city`, `category_id`, `role` (with `extra="allow"`), while `saved_search_service.py` (`L43`) validates `_VALID_FILTER_KEYS = frozenset({"country", "state", "city", "category_id", "role", "capability_ids"})` (rejecting `"roles"`).
3. **`GET /api/v1/discovery` `sort` and `verified_only` Forwarding:**
   - Accepted by the FastAPI endpoint signature in `apps/api/app/api/v1/discovery.py` (`L193-194`) but not forwarded to `discovery_service.discover()`.
4. **Public Company Industrial Profile Fields (`business_description`, `primary_industries`, `export_countries`, `annual_turnover_range`, `year_established`, `employee_count_range`) & Factories:**
   - `GET /api/v1/companies/slug/{slug}` returns `CompanyPublic` (`id`, `name`, `slug`, `description`, `industry`, `website`, `logo_url`, `country`, `state`, `city`, `verification_status`, `member_count`, `created_at`), while `/api/v1/companies/{id}/business-info` and `/api/v1/companies/{id}/factories` require authenticated company membership (`require_company_roles`). If public company profiles should display industrial profile metadata or factory locations, a public read projection or inclusion in `CompanyPublic` would be needed from Nemotron.

---

## 7. Recommended Frontend Implementation Sequence

To advance the ForgeX Discovery Engine cleanly without regressions or backend bottlenecks, frontend work in `apps/web/**` should proceed in **four structured stages**:

### Stage 1 — Discovery Client & Contract Alignment (`apps/web/src/lib/discover.ts`)
1. **Preserve Error & Coverage Semantics in `discover()`:**
   - Return `ApiResponse<DiscoveryPage>` (or an explicit `{ ok: true, data: DiscoveryPage } | { ok: false, error: ApiErrorDetail }` result) instead of swallowing errors into `{ results: [], total: 0 }`.
   - Preserve `internal_coverage_status`, `internal_coverage_reason`, `external_search_status`, `external_search_error`, `external_search_provider`, `more_results_may_exist`, and `applied_filters`.
   - Support passing `include_external?: boolean` to `GET /api/v1/discovery`.
2. **Fix Requirement Match-Preview Discovery (`ACM-01`):**
   - Point `discoverFromRequirementMatchPreview` to the real backend route `GET /api/v1/discovery/from-requirement/${requirementId}` with optional `accessToken` header (and graceful handling when unauthenticated).
3. **Fix Saved Search Filter Serialization (`ACM-04`):**
   - Ensure `DiscoverySearchBar` and `/saved-searches` consistently serialize and restore `role` (mapping single/first selected role from `filters.roles` so `_VALID_FILTER_KEYS` on the backend accepts it) and `capability_ids`.
4. **Add Read-Only Provenance Client (`apps/web/src/lib/provenance.ts`):**
   - Implement public read helpers for `GET /api/v1/provenance?entity_type=...&entity_id=...` and `GET /api/v1/products/{id}/attributes/{spec_id}/evidence` using the types already defined in `apps/web/src/types/api-extensions.ts`.

### Stage 2 — `/discover` & `/saved-searches` Experience Upgrade (Design System + IA)
1. **Unify Shell & Layout:**
   - Wrap `/discover` and `/saved-searches` in `PublicShell` (`variant="editorial"`) for consistent navigation across `/`, `/discover`, `/consult`, and `/saved-searches`.
2. **Eliminate Redundant Category/Capability Fetches:**
   - Pass `categories` and `capabilities` fetched in `DiscoverForm` down into `FilterSidebar`, `FilterDrawer`, and `AppliedFilters` (with recursive tree lookup for nested category names/paths) instead of re-fetching on mount in every child component.
3. **Fix `ResultCard` Interactive Nesting & Entity Links:**
   - Restructure `ResultCard.tsx` so the card container is not a giant `<Link>` wrapping `<button>` (`ExplanationSection`) and external `<a href>` tags; use dedicated title/CTA links for `/company/${company.slug}` and `/product/${product.slug}`.
   - Use Phase 1 `VerificationBadge`, `ProvenanceBadge`, and `CitationChip` consistently for internal results and external leads.
4. **Surface D2 Coverage & External Discovery Controls:**
   - Render `ErrorState` with retry when `discover()` fails, `EmptyState` when 0 results match, and `PartialResultBanner` when `internal_coverage_status === "insufficient"` or `"none"`, with a user-controllable toggle to include external web leads (`include_external=true`).

### Stage 3 — Public Company & Product Intelligence Pages (`/company/[slug]` & `/product/[slug]`)
1. **Upgrade `/company/[slug]` from Legacy Inline Styles to Editorial Intelligence Dossier:**
   - Replace `lib/ui-styles.ts` inline styles with `PublicShell` (`variant="editorial"`) and design-system tokens.
   - Surface live public data already supported by the backend:
     - Multi-tier verification standing (`GET /api/v1/companies/slug/{slug}/verification` -> `VerificationBadge` + check breakdown).
     - Active commercial offerings (`GET /api/v1/companies/{id}/offerings` -> role, MOQ, lead time, capacity with `ProvenanceBadge status="observed"` and links to `/product/{slug}`).
     - Declared & verified capabilities (`GET /api/v1/graph/companies/{id}/capabilities`).
     - Field-level company provenance citations (`GET /api/v1/provenance?entity_type=company&entity_id={id}` -> `CitationChip` + `ProvenanceBadge`).
     - Preserve the `?match=` procurement context banner when navigating from `/consult`.
2. **Add Public Product Intelligence Page (`/product/[slug]`):**
   - Enable clicking product results in `/discover` and product rows on `/company/[slug]`.
   - Fetch `GET /api/v1/products/slug/{slug}`, `GET /api/v1/products/{id}/offerings`, and `GET /api/v1/provenance?entity_type=product&entity_id={id}` (plus on-demand `GET /api/v1/products/{id}/attributes/{spec_id}/evidence`).
   - Render `SpecTable` with monospace units, `ProvenanceBadge`, `CitationChip`, and supplier offerings table.

### Stage 4 — `/consult` Visual Unification & Discovery Bridge Polish
1. Wrap `/consult` in `PublicShell` (`variant="editorial"`) while preserving every existing Phase 3B/7A state transition, `sessionStorage` login persistence, 429 retry resilience, and test contract.
2. Link product names inside `RecommendationCard` to `/product/{product.slug}` alongside the existing `/company/{company.slug}?match=...` link.

---

## 8. Dependencies on Nemotron

None of the core Stage 1–4 frontend improvements above are blocked on backend work, because the primary public read endpoints are already live. However, the following backend fixes/enhancements owned by **Nemotron (`apps/api/**`)** will unlock full parity:

| Priority | Backend Item (`apps/api/**`) | File(s) | Purpose |
|---|---|---|---|
| **P1** | Support `roles` (list of strings) in Saved Searches | `apps/api/app/schemas/discovery.py` (`SavedSearchFilters`), `apps/api/app/services/saved_search_service.py` (`_VALID_FILTER_KEYS`, `_validate_filters`) | Allow multi-role filter selections from `/discover` to be persisted in `POST /api/v1/discovery/saved` alongside `capability_ids`. |
| **P1** | Fix `POST /api/v1/discovery/saved/{id}/run` & `PATCH /api/v1/discovery/saved/{id}` | `apps/api/app/api/v1/discovery.py` (`L371-452`), `apps/api/app/services/saved_search_service.py` | Fix attribute error (`saved_search.query` vs `filters.get("q")`), pass all saved filters into `discovery_service.discover()`, and implement `saved_search_service.update_saved_search()`. |
| **P2** | Wire `verified_only` and `sort` in `GET /api/v1/discovery` | `apps/api/app/api/v1/discovery.py` (`L193-209`), `apps/api/app/services/discovery_service.py` | Forward `verified_only` and `sort` (`relevance`, `name`, `trust`, `newest`) from the router into `discovery_service.discover()`. |
| **P2** | Fix `POST /api/v1/intelligence/extract` undefined symbols | `apps/api/app/api/v1/intelligence.py` (`L226`, `L248`) | Replace undefined `get_db()` with `db` (`DbSession`) and undefined `ExtractionResponse` with `ExtractResponse`. |
| **P3** | Expose `verification_level` / `verification_percentage` directly on `DiscoveryCompanySummary` | `apps/api/app/schemas/discovery.py`, `apps/api/app/api/v1/discovery.py` | Eliminate the need for client-side N+1 `GET /api/v1/companies/slug/{slug}/verification` requests on `/discover`. |

---

## 9. Existing Components and Code That Must Be Reused

To maintain architectural integrity and avoid duplicating logic or breaking existing tests, the next frontend implementation milestone **must reuse**:

1. **Public Design System Primitives (`apps/web/src/components/public/**`):**
   - `PublicShell`, `PublicNavbar`, `PublicFooter` — for unified layout across `/`, `/discover`, `/saved-searches`, `/consult`, `/company/[slug]`, and `/product/[slug]`.
   - `IntelligentSearchComposer` — for search input and suggestions.
   - `ProvenanceBadge` — for all provenance states (`verified`, `observed`, `extracted`, `claimed`, `under_review`, `rejected`, `expired`, `external_unverified`, `unknown`).
   - `VerificationBadge` — for all 5 company verification tiers (`unverified` through `premium_verified`).
   - `CitationChip` — for sanitized external source URLs and observation dates.
   - `SpecTable` — for product specifications, units, provenance badges, and evidence drawer triggers.
   - `LoadingSkeleton`, `EmptyState`, `ErrorState`, `PartialResultBanner`, `AuthGateCard` (`StateBlock.tsx`) — for standardized loading, empty, error, coverage, and auth states.
2. **Discovery & Filter Components (`apps/web/src/components/discover/**`):**
   - `CategoryTree`, `CapabilitySelector`, `FilterSidebar`, `FilterDrawer`, `AppliedFilters`, `ExplanationSection`, `ResultCard`, and `DiscoverySearchBar` (upgraded in place rather than replaced with duplicate components).
3. **Consult & Requirement Intelligence Engine (`apps/web/src/components/consult/**`, `apps/web/src/lib/requirement.ts`, `apps/web/src/lib/requirements-api.ts`):**
   - `RequirementCard`, `TechnicalUnderstandingCard`, `RecommendationCard`, `FollowUpChips`, `ThinkingIndicator`.
   - `lib/requirement.ts` (1,733 lines of tested deterministic extraction, category concept aliases, technical criteria extraction, and completeness gating).
   - `lib/company-match-context.ts` (`encodeMatchContext`, `parseMatchContext`) carrying Consult match context to `/company/[slug]`.
4. **Core API Clients & Type Extensions (`apps/web/src/lib/**`, `apps/web/src/types/api-extensions.ts`):**
   - `apiFetch` (`lib/api-client.ts`) with 429 `Retry-After` backoff and `AbortController` handling.
   - `lib/companies.ts`, `lib/products.ts`, `lib/offerings.ts`, `lib/graph.ts`, `lib/taxonomy.ts`, and `types/api-extensions.ts`.

---

## 10. Recommended Next Implementation Milestone

### Milestone Title: **ForgeX — Frontend Milestone 3: Unified Discovery Experience & Public Entity Intelligence Pages**

### Scope & Deliverables
1. **Discovery Client & Contract Hardening (`apps/web/src/lib/discover.ts`, `apps/web/src/lib/provenance.ts`):**
   - Fix `discover()` error propagation and surface D2 internal-first coverage & external search status metadata.
   - Support opt-in/automatic `include_external=true` query parameter for external web leads.
   - Fix `discoverFromRequirementMatchPreview()` to call `/api/v1/discovery/from-requirement/{id}` with proper auth handling (`ACM-01`).
   - Fix saved search filter serialization/restoration for roles and `capability_ids` (`ACM-04`).
   - Add read-only provenance and product-attribute-evidence client functions in `apps/web/src/lib/provenance.ts`.
2. **Discovery (`/discover`) & Saved Searches (`/saved-searches`) Alignment:**
   - Adopt `PublicShell` (`variant="editorial"`), `StateBlock` (`ErrorState`, `EmptyState`, `PartialResultBanner`), `VerificationBadge`, `ProvenanceBadge`, and `CitationChip`.
   - Fix `ResultCard.tsx` nested interactive element hierarchy (`<Link>` vs `<button>` / `<a>`) and link product results to `/product/[slug]`.
   - Deduplicate `getCategoryTree()` and `getCapabilities()` fetches across `DiscoverForm`, `FilterSidebar`, `FilterDrawer`, and `AppliedFilters` (with recursive category tree lookup).
3. **Public Company & Product Intelligence Dossiers (`/company/[slug]` & `/product/[slug]`):**
   - Upgrade `/company/[slug]` from inline styles to the Editorial design system, surfacing live verification breakdown, offerings, capabilities, provenance records, and `?match=` context.
   - Implement public `/product/[slug]` displaying category breadcrumbs, `SpecTable` with attribute provenance/evidence citations, and active supplier offerings.
4. **Verification Gate:**
   - Full Vitest unit/component test coverage, `tsc --noEmit` (0 errors), `eslint` (0 errors), `next build`, and live Docker E2E browser verification.
