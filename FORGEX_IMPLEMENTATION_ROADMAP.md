# ForgeX Implementation Roadmap

**Version:** 1.0  
**Date:** November 20, 2026  
**Repository:** `/Users/abdussameer/Desktop/ForgeX V1/industrial-platform-integrate`  
**Branch:** `canonical-base`  
**Base Commit:** `2ee8436` (feat: harden requirement intelligence completeness and aliases)  

---

## 1. Overview

This document serves as the **central implementation roadmap** for ForgeX Phase 2 (Website Content Acquisition). It provides a single source of truth for all stages, objectives, implementation status, dependencies, test evidence, and report references.

**Current Phase:** Phase 2 — Website Content Acquisition  
**Current Stage:** 2.3 (WebsiteAdapter & Integration) — **SUBSTANTIALLY COMPLETE**  
**Next Stage:** 2.4 (Tavily Adapter & Search Registry) — **AUTHORIZED**  

---

## 2. Phase 2 Stage Overview

| Stage | Name | Timeline | Status | Tests | Report |
|-------|------|----------|--------|-------|--------|
| 2.1 | Website Fetching Foundation | Week 1-2 | ✅ **CLOSED** | 28/28 | `FORGEX_STAGE_2_1_FINAL_CLOSURE_AUDIT.md` |
| 2.2 | HTML Parsing & Structured Data | Week 2-3 | ✅ **CLOSED** | 38/38 | `FORGEX_STAGE_2_2_IMPLEMENTATION_REPORT.md` |
| 2.3 | WebsiteAdapter & Integration | Week 3-4 | ✅ **SUBSTANTIALLY COMPLETE** | 17/17 | `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md` |
| 2.4 | Tavily Adapter & Search Registry | Week 4 | ⏳ **AUTHORIZED** | — | — |
| 2.5 | Industrial Extractor | Week 5-6 | ⏳ PENDING | — | — |
| 2.6 | Product Entity Resolution | Week 6-7 | ⏳ PENDING | — | — |
| 2.7 | SearchProviderRegistry & Caching | Week 4-5 | ⏳ PENDING | — | — |
| 2.8 | Security Hardening | Week 5-6 | ⏳ PENDING | — | — |
| 2.9 | Crawling & Discovery Policies | Week 6-7 | ⏳ PENDING | — | — |
| 2.10 | Product ER & Integration | Week 7-8 | ⏳ PENDING | — | — |
| 2.11 | Testing & E2E | Week 8-9 | ⏳ PENDING | — | — |

---

## 3. Stage Detail

### Stage 2.1: Website Fetching Foundation ✅ **CLOSED**

| Attribute | Detail |
|-----------|--------|
| **Objective** | Secure HTTP client with SSRF protection, rate limiting, robots.txt compliance |
| **Timeline** | Week 1-2 |
| **Status** | ✅ **CLOSED** |
| **Tests** | 28/28 passed (`test_web_fetcher.py`) |
| **Key Files** | `web_fetcher.py`, `robots.py`, `rate_limit.py`, `web_fetcher.py` |
| **Tests** | 28/28 passed (`test_web_fetcher.py`) |
| **Report** | `FORGEX_STAGE_2_1_FINAL_CLOSURE_AUDIT.md` |
| **P0 Coverage** | P0-1, P0-2, P0-7 |

**P0 Requirements Met:**
- P0-1: RobotsChecker (fail-closed, 18/18 tests)
- P0-2: DomainRateLimiter (23/23 tests)
- P0-7: WebFetcher Security (28/28 tests)

---

### Stage 2.2: HTML Parsing & Structured Data ✅ **CLOSED**

| Attribute | Detail |
|-----------|--------|
| **Objective** | HTML parsing, schema.org/JSON-LD, microdata, RDFa, table extraction |
| **Timeline** | Week 2-3 |
| **Status** | ✅ **CLOSED** |
| **Tests** | 38/38 passed (`test_html_parser.py`) |
| **Key Files** | `html_parser.py`, `test_html_parser.py` |
| **Fixtures** | 6 HTML test fixtures |
| **Report** | `FORGEX_STAGE_2_2_IMPLEMENTATION_REPORT.md` |

**Extraction Capabilities Verified:**
| Format | Status | Tests |
|--------|--------|-------|
| Metadata (title, meta, OG, Twitter, canonical) | ✅ | 4 |
| JSON-LD (Org, Product, WebPage, @graph) | ✅ | 5 |
| Microdata | ✅ | 2 |
| RDFa | ✅ | 1 |
| HTML Tables (specs, dimensions, catalog) | ✅ | 4 |
| Main Content (headings, paragraphs, text) | ✅ | 3 |
| Links (resolution, filtering) | ✅ | 2 |
| Contact Info (emails, phones, addresses) | ✅ | 3 |
| Images | ✅ | 1 |
| Boilerplate Removal | ✅ | 3 |
| Large Docs / Edge Cases | ✅ | 9 |

---

### Stage 2.3: WebsiteAdapter & Integration ✅ **SUBSTANTIALLY COMPLETE**

| Attribute | Detail |
|-----------|--------|
| **Objective** | WebsiteAdapter integrating WebFetcher, HTMLParser, RobotsChecker, DomainRateLimiter |
| **Timeline** | Week 3-4 |
| **Status** | ✅ **SUBSTANTIALLY COMPLETE** |
| **Tests** | 17/17 passed (`test_website_adapter.py`) |
| **Key Files** | `website_adapter.py`, `registry.py`, `acquisition.py` (crawl API) |
| **Reports** | `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md`, `FORGEX_STAGE_2_3_INDEPENDENT_VERIFICATION_REPORT.md` |

**Pipeline Verified:**
```
URL → Crawl API (202) → Acquisition Job + Outbox Event (1 TX)
  → OutboxProcessor → ARQ enqueue (idempotent)
  → ARQ Worker → WebsiteAdapter
  → WebFetcher (SSRF/DNS rebinding protection)
  → HTMLParser (evidence-preserving)
  → CollectedItem (EvidenceRef chain)
  → RawObservation (provenance: source_type, fetch_method, source_url, crawl_depth)
  → AcquisitionJobEvent → Provenance/ER ready
```

**Key Capabilities Verified:**
| Capability | Status | Tests |
|------------|--------|-------|
| WebsiteAdapter implements SourceAdapter | ✅ | Registry test |
| Integrates WebFetcher, HTMLParser, RobotsChecker, DomainRateLimiter | ✅ | 17 tests |
| Robots.txt fail-closed compliance | ✅ | Config test |
| Domain rate limiting (token bucket) | ✅ | Rate limit test |
| Legal policy enforcement (dual-layer) | ✅ | API + Worker tests |
| Provenance fields (P0-5) preserved | ✅ | Schema/adapter tests |
| EvidenceRef chain preserved | ✅ | Evidence test |
| Idempotency (content_hash + external_id) | ✅ | Idempotency test |
| Retryable vs non-retryable errors | ✅ | 2 error tests |
| Full pipeline (mocked) | ✅ | Integration test |

---

### Stage 2.4: Tavily Adapter & Search Registry ⏳ **AUTHORIZED**

| Attribute | Detail |
|-----------|--------|
| **Objective** | Tavily adapter returning full page content; SearchProviderRegistry with caching/cost tracking |
| **Timeline** | Week 4 |
| **Status** | ⏳ **AUTHORIZED** (Stage 2.3 closure grants authorization) |
| **Dependencies** | Stage 2.3 complete, Tavily API key |
| **Deliverables** | `tavily_adapter.py`, `search_provider_registry.py`, `cache.py` |

---

### Stage 2.5: Industrial Extractor ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | LLM + deterministic extraction: company/product/spec from HTML |
| **Timeline** | Week 5-6 |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.3 complete, NemotronClient, SpecificationResolver |
| **Deliverables** | `industrial_extractor.py`, company/product extraction, SpecResolver validation |

---

### Stage 2.6: Product Entity Resolution ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | Extend EntityResolutionCandidate for Product ER; human review queue |
| **Timeline** | Week 6-7 |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.5 complete |
| **Deliverables** | `entity_type` on ER Candidate, Product matching signals, review queue |

---

### Stage 2.7: SearchProviderRegistry & Caching ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | Multi-provider registry (Serper/Tavily), Redis caching (1hr TTL), cost tracking |
| **Timeline** | Week 4-5 (parallel) |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.4 complete |

---

### Stage 2.8: Security Hardening ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | SSRF, DNS validation, redirect validation, response limits, DNS caching |
| **Timeline** | Week 5-6 (parallel) |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.1 complete |

---

### Stage 2.9: Crawling & Discovery Policies ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | robots.txt compliance, domain rate limiting, SourceRegistry crawl policy, crawl depth control |
| **Timeline** | Week 6-7 |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.3, 2.7, 2.8 |

---

### Stage 2.10: Product ER & Integration ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | Product ER matching signals, human review queue, external lead deduplication, Discovery UI integration |
| **Timeline** | Week 7-8 |
| **Status** | ⏳ PENDING |
| **Dependencies** | Stage 2.6 complete |

---

### Stage 2.11: Testing & E2E ⏳ PENDING

| Attribute | Detail |
|-----------|--------|
| **Objective** | Unit tests (20+), integration tests (10+), E2E Playwright tests (5+), load test (50 concurrent) |
| **Timeline** | Week 8-9 |
| **Status** | ⏳ PENDING |
| **Dependencies** | All prior stages |

---

## 3. Cross-Stage Dependencies

```mermaid
graph TD
    S2_1[2.1 Fetching Foundation] --> S2_2[2.2 HTML Parsing]
    S2_2 --> S2_3[2.3 WebsiteAdapter]
    S2_3 --> S2_4[2.4 Tavily Adapter]
    S2_3 --> S2_5[2.5 Industrial Extractor]
    S2_4 --> S2_7[2.7 Search Registry]
    S2_3 --> S2_8[2.8 Security]
    S2_3 --> S2_9[2.9 Crawling Policies]
    S2_5 --> S2_6[2.6 Product ER]
    S2_6 --> S2_10[2.10 Product ER Integration]
    S2_7 --> S2_11[2.11 Testing]
    S2_8 --> S2_11
    S2_9 --> S2_11
    S2_10 --> S2_11
```

---

## 4. Test Evidence Matrix

| Stage | Test File | Tests | Status | Evidence |
|-------|-----------|-------|--------|----------|
| 2.1 | `test_web_fetcher.py` | 28 | ✅ | P0-7 |
| 2.1 | `test_robots_checker.py` | 18 | ✅ | P0-1 |
| 2.1 | `test_rate_limiter.py` | 23 | ✅ | P0-2 |
| 2.2 | `test_html_parser.py` | 38 | ✅ | Stage 2.2 |
| 2.3 | `test_website_adapter.py` | 17 | ✅ | Stage 2.3 |
| 2.1-2.3 | `test_acquisition.py` | 17 | ✅ | Integration |
| 2.1-2.3 | `test_provenance.py` | 22 | ✅ | Provenance/ER |
| **Total** | **7 suites** | **163** | **163 passed** | **0 failed** |

**All 163 tests pass with zero failures.**

---

## 6. Known Limitations (Technical Debt)

| ID | Limitation | Severity | Stage | Resolution Path |
|----|------------|----------|-------|-----------------|
| TD-001 | E2E test file has syntax error | Medium | 2.3 | Fix indentation in `test_e2e_crawl.py` |
| TD-002 | Crawl API endpoints return 501 for edge cases | Medium | 2.3 | Complete implementation |
| TD-003 | OutboxProcessor runs in-process | Medium | 2.3 | Deploy as separate process/ARQ cron |
| TD-004 | No ARQ cron for reconciler | Low | 2.3 | Add `run_outbox_processor` as cron job |
| TD-005 | `status_code` always None in crawl events | Low | 2.3 | Add `status_code` to `AcquisitionJobEvent` |

**Total Technical Debt Items: 5**

---

## 7. Report References

| Report | Stage | Purpose |
|--------|-------|---------|
| `FORGEX_STAGE_2_1_FINAL_CLOSURE_AUDIT.md` | 2.1 | Final audit & closure |
| `FORGEX_STAGE_2_1_P0_REMEDIATION_REPORT.md` | 2.1 | P0 remediation details |
| `FORGEX_STAGE_2_1_FINAL_CLOSURE_AUDIT.md` | 2.1 | Independent audit |
| `FORGEX_STAGE_2_2_IMPLEMENTATION_REPORT.md` | 2.2 | Implementation summary |
| `FORGEX_STAGE_2_3_IMPLEMENTATION_REPORT.md` | 2.3 | Implementation details |
| `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md` | 2.3 | Final closure report |
| `FORGEX_STAGE_2_3_INDEPENDENT_VERIFICATION_REPORT.md` | 2.3 | Independent audit |
| `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md` | 2.3 | Final closure |
| `FORGEX_STAGE_2_3_INDEPENDENT_VERIFICATION_REPORT.md` | 2.3 | Independent verification |

---

## 8. Next Actions (Stage 2.4 Ready)

| Task | Owner | Timeline | Prerequisites |
|------|-------|----------|---------------|
| Complete crawl API endpoints (remove 501) | Backend | Sprint 1 | Stage 2.3 complete |
| Deploy OutboxProcessor as ARQ cron | DevOps | Sprint 1 | OutboxProcessor ready |
| Implement TavilyAdapter | Backend | Sprint 2 | Tavily API key |
| Build SearchProviderRegistry | Backend | Sprint 2 | Redis, interface |
| Discovery Service integration | Backend | Sprint 3 | Tavily for content |

---

**Roadmap Status:** ✅ **STAGE 2.3 CLOSED WITH DOCUMENTED LIMITATIONS — STAGE 2.4 AUTHORIZED**

**Report Generated:** November 20, 2026  
**Author:** Automated roadmap generation session  
**Status:** ✅ **ROADMAP COMPLETE — READY FOR STAGE 2.4**