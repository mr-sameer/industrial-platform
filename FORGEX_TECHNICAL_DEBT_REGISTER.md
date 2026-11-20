# ForgeX Technical Debt Register

**Version:** 1.0  
**Date:** November 20, 2026  
**Repository:** `/Users/abdussameer/Desktop/ForgeX V1/industrial-platform-integrate`  
**Branch:** `canonical-base`  
**Base Commit:** `2ee8436` (feat: harden requirement intelligence completeness and aliases)  

---

## 1. Purpose

This register tracks known technical debt items across the ForgeX codebase, with focus on Stage 2.3 (WebsiteAdapter Integration) limitations that are documented but not blocking stage closure. Each entry includes severity, impact, resolution path, and target resolution timeline.

---

## 2. Stage 2.3 Technical Debt Items

### TD-001: E2E Test File Has Syntax Error

| Field | Value |
|-------|-------|
| **ID** | TD-001 |
| **Title** | E2E test file `test_e2e_crawl.py` has syntax error |
| **Stage** | 2.3 |
| **Component** | `tests/acquisition/test_e2e_crawl.py` |
| **Severity** | Medium |
| **Status** | Open |
| **Discovered** | 2026-11-20 (during independent verification) |
| **Root Cause** | File has malformed structure: class definition followed by raw JSON/HTML content at class level instead of proper fixture methods. IndentationError at line 44. |
| **Impact** | Cannot run automated E2E validation of full pipeline (API → Job → Outbox → ARQ → Adapter → Fetcher → Parser → RawObservation → Provenance → ER). Manual testing required. |
| **Root Cause** | Test file has malformed structure: class definition followed by raw JSON/HTML content at class level instead of proper fixture methods. IndentationError at line 44. |
| **Resolution Path** | Fix indentation and restructure fixtures as proper pytest fixtures. Estimated 2-4 hours. |
| **Target Resolution** | Sprint 1 (post Stage 2.3 closure) |
| **Blocked By** | None |
| **Blocks** | Automated E2E test execution in CI |

**Evidence:**
```
ERROR collecting tests/acquisition/test_e2e_crawl.py
IndentationError: unexpected indent at line 44
```

---

### TD-002: In-Process OutboxProcessor

| Field | Value |
|-------|-------|
| **ID** | TD-002 |
| **Title** | OutboxProcessor runs in main application process |
| **Stage** | 2.3 |
| **Component** | `apps/api/app/workers/outbox_processor.py`, `apps/api/app/main.py` |
| **Severity** | Medium |
| **Status** | Open |
| **Discovered** | 2026-11-20 (during independent verification) |
| **Root Cause** | OutboxProcessor started as asyncio background task within main FastAPI application lifespan (`main.py` lifespan). Not deployed as separate process. |
| **Impact** | - OutboxProcessor competes with API for CPU/memory resources<br>- If API process crashes, outbox processing stops<br>- Cannot scale outbox processing independently<br>- No horizontal scaling of outbox processing |
| **Resolution Path** | Deploy as separate process (systemd/docker) or as ARQ cron job. Estimated 2-4 hours. |
| **Target Resolution** | Sprint 1 (post Stage 2.3 closure) |
| **Blocked By** | Deployment infrastructure decisions |
| **Blocks** | Production deployment at scale |

**Evidence:**
```python
# main.py lines 292-311
outbox_task = asyncio.create_task(outbox_processor.start())
app.state.outbox_task = outbox_task
# Runs in same process as FastAPI app
```

---

### TD-003: No Separate ARQ Cron for Reconciler

| Field | Value |
|-------|-------|
| **ID** | TD-003 |
| **Title** | Reconciler runs in-process, not as scheduled ARQ cron job |
| **Stage** | 2.3 |
| **Component** | `apps/api/app/workers/outbox_processor.py` |
| **Severity** | Low |
| **Status** | Open |
| **Discovered** | 2026-11-20 (during independent verification) |
| **Root Cause** | Reconciler runs as part of `OutboxProcessor.start()` loop every 5 minutes (`_reconcile_interval = 300.0`). Not scheduled as separate ARQ cron job. |
| **Impact** | - If main app process crashes, reconciler stops<br>- Cannot run reconciler independently of API process<br>- No visibility into reconciler health separate from API |
| **Resolution Path** | Register `run_outbox_processor` or `reconcile_outbox` as ARQ cron job. Estimated 1-2 hours. |
| **Target Resolution** | Sprint 1 (post Stage 2.3 closure) |
| **Blocked By** | ARQ cron configuration |
| **Blocks** | Production observability of outbox health |

**Current Implementation:**
```python
# outbox_processor.py lines 59-70
async def start(self) -> None:
    self._running = True
    while self._running:
        await self._process_batch()
        # Periodic reconciliation
        if (now - self._last_reconcile).total_seconds() >= self._reconcile_interval:
            await self._reconcile()
            self._last_reconcile = now
        await asyncio.sleep(self._poll_interval)
```

---

### TD-004: Manual Deployment Configuration Required

| Field | Value |
|-------|-------|
| **ID** | TD-004 |
| **Title** | OutboxProcessor deployment not automated |
| **Stage** | 2.3 |
| **Component** | Deployment / DevOps |
| **Severity** | Low |
| **Status** | Open |
| **Discovered** | 2026-11-20 (during independent verification) |
| **Root Cause** | No docker-compose service, systemd unit, or ARQ cron configuration for OutboxProcessor. Requires manual process management. |
| **Impact** | - Manual intervention required for production deployment<br>- No standardized deployment procedure<br>- Risk of human error in production deployment |
| **Resolution Path** | Add to docker-compose.yml as separate service, or create systemd unit, or configure as ARQ cron job. Estimated 1-2 hours. |
| **Target Resolution** | Sprint 1 (post Stage 2.3 closure) |
| **Blocked By** | Deployment infrastructure decisions |
| **Blocks** | Production deployment automation |

**Required Deployment Artifacts (Missing):**
- [ ] `docker-compose.yml` service for outbox-processor
- [ ] Systemd unit file `forgex-outbox-processor.service`
- [ ] ARQ cron job configuration in `WorkerSettings`
- [ ] Health check endpoint for outbox processor

---

### TD-005: Missing HTTP Status Code in Crawl Events

| Field | Value |
|-------|-------|
| **ID** | TD-005 |
| **Title** | `status_code` field always `None` in crawl events |
| **Stage** | 2.3 |
| **Component** | `apps/api/app/models/acquisition_job_event.py`, `apps/api/app/api/v1/acquisition.py` |
| **Severity** | Low |
| **Status** | Open |
| **Discovered** | 2026-11-20 (during independent verification) |
| **Root Cause** | `AcquisitionJobEvent` model does not have `status_code` column. Crawl API endpoint hardcodes `status_code=None` in `WebsiteCrawlEventPublic`. |
| **Impact** | - Cannot distinguish HTTP error codes (404, 500, etc.) in crawl events<br>- Limits debugging and monitoring of crawl failures<br>- Incomplete audit trail for crawl operations |
| **Resolution Path** | Add `status_code` column to `AcquisitionJobEvent` model and migration. Update crawl API to populate from fetch result. Estimated 1-2 hours + migration. |
| **Target Resolution** | Sprint 2 (post Stage 2.3 closure) |
| **Blocked By** | Database migration required |
| **Blocks** | Full crawl observability, debugging failed crawls |

**Current Code (acquisition.py line 337):**
```python
status_code=None,  # Not stored in current model
```

**Required Model Change:**
```python
# acquisition_job_event.py
status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
```

---

## Summary

| ID | Title | Severity | Status | Target Resolution |
|----|-------|----------|--------|-------------------|
| TD-001 | E2E test file syntax error | Medium | Open | Sprint 1 |
| TD-002 | In-process OutboxProcessor | Medium | Open | Sprint 1 |
| TD-003 | No separate ARQ cron for reconciler | Low | Open | Sprint 1 |
| TD-004 | Manual deployment configuration | Low | Open | Sprint 1 |
| TD-005 | Missing HTTP status code in crawl events | Low | Open | Sprint 2 |

---

## Summary

| Severity | Count |
|----------|-------|
| Medium | 2 (TD-001, TD-002) |
| Low | 3 (TD-003, TD-004, TD-005) |
| **Total** | **5** |

---

## Resolution Priority

1. **TD-001** (E2E test syntax error) — Blocks automated E2E validation
2. **TD-002** (In-process OutboxProcessor) — Operational risk at scale
3. **TD-003** (No ARQ cron for reconciler) — Operational observability
4. **TD-004** (Manual deployment) — Deployment automation
5. **TD-005** (Missing status_code) — Observability completeness

---

## Related Documents

- `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md` — Stage 2.3 closure report
- `FORGEX_STAGE_2_3_INDEPENDENT_VERIFICATION_REPORT.md` — Independent verification
- `FORGEX_STAGE_2_3_FINAL_CLOSURE_REPORT.md` — Implementation details
- `FORGEX_IMPLEMENTATION_ROADMAP.md` — Central roadmap with debt tracking

---

**Register Maintained By:** Automated documentation session  
**Last Updated:** November 20, 2026  
**Next Review:** Sprint 1 planning