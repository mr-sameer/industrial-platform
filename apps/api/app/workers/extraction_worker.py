"""
ARQ worker for async extraction job execution — Stage 2.5B.

Follows the same transactional outbox pattern as acquisition_worker.
Processes ExtractionJob records by running the extraction pipeline
against RawObservation content.
"""

import uuid
from datetime import UTC, datetime as dt

from arq import Retry
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.acquisition_outbox import AcquisitionOutbox, OutboxEventType, create_outbox_event
from app.models.extraction_job import ExtractionJob, ExtractionJobStatus
from app.models.raw_observation import RawObservation
from app.acquisition.html_parser import EvidenceRef, ParsedElementType


MAX_RETRIES = 3
EXTRACTION_VERSION = "2.5.0-deterministic-v1"


def _content_hash_of(raw_content: dict[str, object]) -> str:
    import hashlib
    import json
    canonical = json.dumps(raw_content, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_existing_extraction_job(
    db, raw_observation_id: uuid.UUID
) -> ExtractionJob | None:
    """Idempotency check: same raw_observation + version = skip."""
    result = await db.execute(
        select(ExtractionJob).where(
            ExtractionJob.raw_observation_id == raw_observation_id,
            ExtractionJob.extraction_version == EXTRACTION_VERSION,
        )
    )
    return result.scalar_one_or_none()


async def execute_extraction_job(ctx, job_id: uuid.UUID) -> dict:
    """
    ARQ job function: executes a single extraction job.

    Pipeline:
    1. Load ExtractionJob (must be PENDING)
    2. Load RawObservation
    3. Parse raw_content back to ParsedHTML (or use stored structure)
    4. Run IndustrialContentClassifier
    5. Run CompanyInfoExtractor for Company/Product/Role/Factory extraction
    6. Update job with results
    7. Handle retries/errors via outbox pattern
    """
    async with AsyncSessionLocal() as db:
        # Load job
        job = await db.get(ExtractionJob, job_id)
        if not job or job.status != ExtractionJobStatus.PENDING:
            return {"status": "skipped", "reason": "Job not found or not pending"}

        job.status = ExtractionJobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        await db.flush()

        try:
            # Load RawObservation
            observation = await db.get(RawObservation, job.raw_observation_id)
            if observation is None:
                raise ValueError(f"RawObservation {job.raw_observation_id} not found")

            # Stage 2.5B: Full extraction pipeline with CompanyInfoExtractor
            from app.extraction.classifier import IndustrialContentClassifier, PageType
            from app.extraction.company_extractor import CompanyInfoExtractor, ExtractionResult

            # Reconstruct ParsedHTML from raw_content
            # raw_content stores the ParsedHTML serialized by WebsiteAdapter
            raw_content = observation.raw_content
            if not isinstance(raw_content, dict):
                raise ValueError("Invalid raw_content format")

            # Reconstruct ParsedHTML from raw_content
            parsed = _reconstruct_parsed_html(raw_content, observation.source_url)

            # Run classifier
            classifier = IndustrialContentClassifier()
            classification = classifier.classify(parsed)

            if not classification.is_industrial:
                job.status = ExtractionJobStatus.SUCCEEDED
                job.completed_at = datetime.now(UTC)
                job.warnings = ["Page classified as non-industrial"]
                job.company_count = 0
                job.product_count = 0
                job.spec_count = 0
                job.capability_count = 0
                job.industry_app_count = 0
                job.evidence_created = 0
                job.avg_confidence = 0.0
                await db.commit()
                return {
                    "status": "succeeded",
                    "classification": {
                        "is_industrial": False,
                        "page_types": [],
                        "confidence": 0.0,
                    },
                }

            # Get category specifications for product validation if needed
            # This would be determined from the page content or company's product categories
            category_specifications = None  # Could be determined from page content

            # Run CompanyInfoExtractor
            extractor = CompanyInfoExtractor()
            extraction_result = await extractor.extract_from_parsed_html(
                parsed=parsed,
                source_url=observation.source_url,
                page_type=classification.page_types[0].value if classification.page_types else "other_industrial",
                category_specifications=category_specifications,
            )

            # Update job with extraction results
            job.company_count = 1 if extraction_result.company else 0
            job.product_count = len(extraction_result.products)
            job.spec_count = sum(len(p.specifications) for p in extraction_result.products)
            job.capability_count = len(extraction_result.company.capabilities) if extraction_result.company else 0
            job.industry_app_count = 1 if extraction_result.company and extraction_result.company.industry else 0
            job.evidence_created = 0  # Evidence creation in 2.5C+
            job.avg_confidence = extraction_result.overall_confidence
            job.warnings = extraction_result.warnings
            job.errors = extraction_result.errors
            job.status = ExtractionJobStatus.SUCCEEDED
            job.completed_at = datetime.now(UTC)

            # Store extraction results in job (could be extended to store detailed results)
            # For now, store summary in warnings/errors JSONB
            if extraction_result.company:
                job.warnings.append(f"Company: {extraction_result.company.name}")
            for p in extraction_result.products:
                job.warnings.append(f"Product: {p.name}")
            for r in extraction_result.roles:
                job.warnings.append(f"Role: {r.role} for {r.product_name}")
            for f in extraction_result.factories:
                job.warnings.append(f"Factory: {f.name}")

        except Exception as exc:  # noqa: BLE001
            job.status = ExtractionJobStatus.FAILED
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
            job.errors = [{"stage": "extraction", "error": str(exc)}]
            await db.commit()
            return {"status": "failed", "error": str(exc)}

        await db.commit()
        return {
            "status": job.status.value,
            "classification": {
                "is_industrial": classification.is_industrial,
                "page_types": [pt.value for pt in classification.page_types],
                "confidence": classification.confidence,
            },
            "extraction": {
                "company_count": job.company_count,
                "product_count": job.product_count,
                "spec_count": job.spec_count,
                "capability_count": job.capability_count,
                "industry_app_count": job.industry_app_count,
                "evidence_created": job.evidence_created,
                "avg_confidence": job.avg_confidence,
            },
        }


def _reconstruct_parsed_html(raw_content: dict, source_url: str) -> "ParsedHTML":
    """Reconstruct a minimal ParsedHTML from stored raw_content."""
    from app.acquisition.html_parser import ParsedHTML, ExtractedField, EvidenceRef, ParsedElementType

    # raw_content from WebsiteAdapter contains the full ParsedHTML serialized
    # We'll extract what we need for classification

    parsed = ParsedHTML(
        url=raw_content.get("url", source_url),
        extracted_at=dt.fromisoformat(raw_content["extracted_at"]) if raw_content.get("extracted_at") else dt.now(UTC),
        content_hash=raw_content.get("content_hash"),
    )

    # Metadata
    meta = raw_content.get("metadata", {})
    if meta.get("title"):
        t = meta["title"]
        parsed.title = ExtractedField(
            name=t.get("name", "title"),
            value=t.get("value"),
            evidence=[_dict_to_evidence(e) for e in t.get("evidence", [])],
            confidence=t.get("confidence", 1.0),
        )
    if meta.get("meta_description"):
        d = meta["meta_description"]
        parsed.meta_description = ExtractedField(
            name=d.get("name", "description"),
            value=d.get("value"),
            evidence=[_dict_to_evidence(e) for e in d.get("evidence", [])],
            confidence=d.get("confidence", 1.0),
        )

    # Structured data
    for sd in raw_content.get("structured_data", {}).get("schema_org", []):
        from app.acquisition.html_parser import SchemaOrgRecord
        parsed.schema_org.append(SchemaOrgRecord(
            id=sd["id"],
            types=sd["types"],
            properties=sd["properties"],
            raw_json=sd["raw_json"],
            evidence=[_dict_to_evidence(e) for e in sd.get("evidence", [])],
        ))

    # Headings
    for h in raw_content.get("content", {}).get("headings", []):
        parsed.headings.append(ExtractedField(
            name=h.get("name", "heading"),
            value=h.get("value"),
            evidence=[_dict_to_evidence(e) for e in h.get("evidence", [])],
            confidence=h.get("confidence", 1.0),
        ))

    # Paragraphs
    for p in raw_content.get("content", {}).get("paragraphs", []):
        parsed.paragraphs.append(ExtractedField(
            name=p.get("name", "paragraph"),
            value=p.get("value"),
            evidence=[_dict_to_evidence(e) for e in p.get("evidence", [])],
            confidence=p.get("confidence", 1.0),
        ))

    # Main text
    mt = raw_content.get("content", {}).get("main_text")
    if mt:
        parsed.main_text = ExtractedField(
            name=mt.get("name", "main_text"),
            value=mt.get("value"),
            evidence=[_dict_to_evidence(e) for e in mt.get("evidence", [])],
            confidence=mt.get("confidence", 1.0),
        )

    return parsed


def _dict_to_evidence(d: dict) -> EvidenceRef:
    return EvidenceRef(
        element_type=ParsedElementType(d["element_type"]),
        selector=d["selector"],
        attribute=d.get("attribute"),
        raw_value=d.get("raw_value"),
        line_number=d.get("line_number"),
    )


# Re-export for main.py
from app.workers.settings import WorkerSettings as ExtractionWorkerSettings

__all__ = ["execute_extraction_job", "ExtractionWorkerSettings"]