"""
ARQ worker for async extraction job execution — Stage 2.5C.

Follows the same transactional outbox pattern as acquisition_worker.
Processes ExtractionJob records by running the extraction pipeline
against RawObservation content.

Pipeline:
1. Load ExtractionJob (must be PENDING)
2. Load RawObservation
3. Parse raw_content back to ParsedHTML
4. Run IndustrialContentClassifier
5. Run CompanyInfoExtractor for Company/Role/Factory extraction
6. Run ProductExtractor for Product/Specification extraction
7. Run SpecificationExtractor for deep spec extraction from tables
8. Update job with results
9. Handle retries/errors via outbox pattern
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


async def _get_category_specifications(db, parsed, classification) -> list[dict] | None:
    """
    Determine category specifications for product validation.
    Attempts to infer category from page content or company context.
    """
    # For now, return None - in future stages we can infer from:
    # - Page content analysis
    # - Company's known product categories
    # - Product family detection
    return None


async def execute_extraction_job(ctx, job_id: uuid.UUID) -> dict:
    """
    ARQ job function: executes a single extraction job.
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

            # Reconstruct ParsedHTML from raw_content
            raw_content = observation.raw_content
            if not isinstance(raw_content, dict):
                raise ValueError("Invalid raw_content format")

            parsed = _reconstruct_parsed_html(raw_content, observation.source_url)

            # Run classifier
            from app.extraction.classifier import IndustrialContentClassifier, PageType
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

            page_type = classification.page_types[0].value if classification.page_types else "other_industrial"
            category_specifications = await _get_category_specifications(db, parsed, classification)

            # Initialize extraction tracking
            total_company_count = 0
            total_product_count = 0
            total_spec_count = 0
            total_capability_count = 0
            total_industry_app_count = 0
            total_evidence_created = 0
            all_warnings = []
            all_errors = []
            all_confidences = []

            # --- CompanyInfoExtractor (Company, Role, Factory) ---
            from app.extraction.company_extractor import CompanyInfoExtractor
            company_extractor = CompanyInfoExtractor()
            company_result = await company_extractor.extract_from_parsed_html(
                parsed=parsed,
                source_url=observation.source_url,
                page_type=page_type,
                category_specifications=category_specifications,
            )

            total_company_count = 1 if company_result.company else 0
            total_capability_count = len(company_result.company.capabilities) if company_result.company else 0
            total_industry_app_count = 1 if company_result.company and company_result.company.industry else 0
            all_confidences.append(company_result.overall_confidence)
            all_warnings.extend(company_result.warnings)
            all_errors.extend(company_result.errors)

            # --- ProductExtractor (Product, Specifications) ---
            from app.extraction.product_extractor import ProductExtractor
            product_extractor = ProductExtractor()
            product_result = await product_extractor.extract_from_parsed_html(
                parsed=parsed,
                source_url=observation.source_url,
                raw_observation_id=observation.id,
                page_type=page_type,
                category_specifications=category_specifications,
            )

            total_product_count = len(product_result.products)
            total_spec_count = len(product_result.specifications)
            all_confidences.append(product_result.overall_confidence)
            all_warnings.extend(product_result.warnings)
            all_errors.extend(product_result.errors)

            # --- SpecificationExtractor (Deep spec extraction from tables) ---
            if category_specifications and product_result.products:
                from app.extraction.product_extractor import SpecificationExtractor
                spec_extractor = SpecificationExtractor()
                for product in product_result.products:
                    deep_specs = await spec_extractor.extract_specifications_from_parsed_html(
                        parsed=parsed,
                        category_specifications=category_specifications,
                        source_url=observation.source_url,
                        raw_observation_id=observation.id,
                    )
                    # Merge deep specs with existing (deduplicate by spec_id)
                    existing_spec_ids = {s.specification_id for s in product_result.specifications if s.specification_id}
                    for spec in deep_specs:
                        if spec.specification_id not in existing_spec_ids:
                            product_result.specifications.append(spec)
                            total_spec_count += 1

            # Update job with extraction results
            job.company_count = total_company_count
            job.product_count = total_product_count
            job.spec_count = total_spec_count
            job.capability_count = total_capability_count
            job.industry_app_count = total_industry_app_count
            job.evidence_created = total_evidence_created
            job.avg_confidence = sum(all_confidences) / len(all_confidences) if all_confidences else 0.0
            job.warnings = all_warnings
            job.errors = all_errors
            job.status = ExtractionJobStatus.SUCCEEDED
            job.completed_at = datetime.now(UTC)

            # Store detailed extraction results in extraction_result JSONB
            job.extraction_result = {
                "page_type": page_type,
                "company": {
                    "name": company_result.company.name if company_result.company else None,
                    "confidence": company_result.company.confidence if company_result.company else 0.0,
                } if company_result.company else None,
                "products": [
                    {
                        "name": p.name,
                        "category": p.category,
                        "product_family": p.product_family,
                        "model_number": p.model_number,
                        "part_number": p.part_number,
                        "specifications_count": len(p.specifications),
                        "confidence": p.confidence,
                    }
                    for p in product_result.products
                ],
                "specifications": [
                    {
                        "specification_id": str(s.specification_id) if s.specification_id else None,
                        "specification_name": s.specification_name,
                        "value_observed": s.value_observed,
                        "unit_observed": s.unit_observed,
                        "normalized_value": s.normalized_value,
                        "normalized_unit": s.normalized_unit,
                        "confidence": s.confidence,
                        "confidence_level": s.confidence_level,
                    }
                    for s in product_result.specifications
                ],
                "roles": [
                    {
                        "product_name": r.product_name,
                        "role": r.role,
                        "confidence": r.confidence,
                    }
                    for r in company_result.roles
                ],
                "factories": [
                    {
                        "name": f.name,
                        "confidence": f.confidence,
                    }
                    for f in company_result.factories
                ],
                "overall_confidence": job.avg_confidence,
            }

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

    parsed = ParsedHTML(
        url=raw_content.get("url", source_url),
        extracted_at=dt.fromisoformat(raw_content["extracted_at"]) if raw_content.get("extracted_at") else dt.now(UTC),
        content_hash=raw_content.get("content_hash"),
    )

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

    for sd in raw_content.get("structured_data", {}).get("schema_org", []):
        from app.acquisition.html_parser import SchemaOrgRecord
        parsed.schema_org.append(SchemaOrgRecord(
            id=sd["id"],
            types=sd["types"],
            properties=sd["properties"],
            raw_json=sd["raw_json"],
            evidence=[_dict_to_evidence(e) for e in sd.get("evidence", [])],
        ))

    for h in raw_content.get("content", {}).get("headings", []):
        parsed.headings.append(ExtractedField(
            name=h.get("name", "heading"),
            value=h.get("value"),
            evidence=[_dict_to_evidence(e) for e in h.get("evidence", [])],
            confidence=h.get("confidence", 1.0),
        ))

    for p in raw_content.get("content", {}).get("paragraphs", []):
        parsed.paragraphs.append(ExtractedField(
            name=p.get("name", "paragraph"),
            value=p.get("value"),
            evidence=[_dict_to_evidence(e) for e in p.get("evidence", [])],
            confidence=p.get("confidence", 1.0),
        ))

    mt = raw_content.get("content", {}).get("main_text")
    if mt:
        parsed.main_text = ExtractedField(
            name=mt.get("name", "main_text"),
            value=mt.get("value"),
            evidence=[_dict_to_evidence(e) for e in mt.get("evidence", [])],
            confidence=mt.get("confidence", 1.0),
        )

    # Tables
    for table_data in raw_content.get("content", {}).get("tables", []):
        from app.acquisition.html_parser import ExtractedTable
        parsed.tables.append(ExtractedTable(
            id=table_data.get("id", ""),
            caption=table_data.get("caption"),
            headers=table_data.get("headers", []),
            rows=table_data.get("rows", []),
            evidence=[_dict_to_evidence(e) for e in table_data.get("evidence", [])],
        ))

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