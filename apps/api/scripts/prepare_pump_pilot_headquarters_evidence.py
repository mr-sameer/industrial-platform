#!/usr/bin/env python3
"""
Headquarters location evidence preparation — Stage A of pump pilot location curation.

This script ONLY prepares evidence (RawObservations + OBSERVED ProvenanceRecords).
It does NOT verify records, and does NOT apply them to Company records.

Stage B (human verification + application) is a separate, manual process
using the existing review APIs:
  - GET /api/v1/provenance/companies/{company_id} — list records
  - POST /api/v1/provenance/{record_id}/verify — verify a record
  - POST /api/v1/provenance/{record_id}/apply — apply verified record to Company

Facts to prepare (from approved source review):
- C.R.I. Pumps: city=Coimbatore, state=Tamilnadu (Corporate Office, Contact Us page)
- KSB Limited: city=Pune, state=Maharashtra (Headquarters, About Us page)
- Kirloskar Brothers Limited: city=Pune, state=NULL (Registered Office, catalogue page 1)

No changes for Grundfos India. KSB Nashik division deferred (Factory provenance pending).

Idempotent: safe to re-run. Skips if equivalent OBSERVED/VERIFIED record exists.
Never overwrites existing Company values. Never auto-verifies. Never auto-applies.
"""

import asyncio
import hashlib
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.core.logging import configure_logging
from app.db.session import AsyncSessionLocal
from app.models.company import Company
from app.models.provenance_record import EntityType, ExtractionMethod, ProvenanceStatus
from app.models.raw_observation import RawObservation
from app.models.source_registry import CollectionMethod, SourceClass, SourceRegistry
from app.models.user import User
from app.schemas.provenance import ProvenanceRecordCreate, RawObservationCreate, SourceRegistryCreate
from app.services import provenance_service


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _get_or_create_source(
    db,
    *,
    name: str,
    base_url: str,
    source_class: SourceClass,
    collection_method: CollectionMethod,
    geographic_scope: str,
    reliability_weight: float = 0.85,
    description: str | None = None,
) -> SourceRegistry:
    """Get existing SourceRegistry or create new one."""
    result = await db.execute(select(SourceRegistry).where(SourceRegistry.name == name))
    source = result.scalar_one_or_none()
    if source is not None:
        print(f"  SourceRegistry: reusing existing '{name}' ({source.id})")
        return source

    # Create new source
    source = await provenance_service.create_source(
        db,
        SourceRegistryCreate(
            name=name,
            source_class=source_class,
            description=description,
            base_url=base_url,
            reliability_weight=reliability_weight,
            collection_method=CollectionMethod.MANUAL,
            geographic_scope=geographic_scope,
        ),
    )
    print(f"  SourceRegistry: created '{name}' ({source.id})")
    return source


async def _check_existing_provenance(
    db,
    company_id: uuid.UUID,
    field_name: str,
    value_observed: str,
) -> bool:
    """Check if an equivalent OBSERVED/VERIFIED ProvenanceRecord already exists."""
    result = await db.execute(
        select(RawObservation.id)
        .join(
            ProvenanceRecord,
            ProvenanceRecord.raw_observation_id == RawObservation.id,
        )
        .where(
            ProvenanceRecord.company_id == company_id,
            ProvenanceRecord.field_name == field_name,
            ProvenanceRecord.value_observed == value_observed,
            ProvenanceRecord.status.in_([ProvenanceStatus.OBSERVED, ProvenanceStatus.VERIFIED]),
        )
    )
    return result.scalar_one_or_none() is not None


async def _prepare_field_evidence(
    db,
    *,
    company: Company,
    source: SourceRegistry,
    field_name: str,
    field_value: str,
    page_ref: str,
    transcribed_text: str,
) -> tuple[RawObservation | None, str]:
    """
    Prepare evidence for one field (city or state).
    Returns (RawObservation or None if skipped, status message).
    """
    # Check if company already has this value (idempotent)
    current_value = getattr(company, field_name)
    if current_value == field_value:
        return None, f"{field_name} already = {field_value!r} on Company — skipping"

    # Check if conflicting value exists on Company (never overwrite)
    if getattr(company, field_name):
        return None, f"{field_name} has different value ({getattr(company, field_name)!r}) — will not overwrite"

    # Check for existing equivalent evidence
    if await _check_existing_provenance(db, company.id, field_name, field_value):
        return None, f"equivalent OBSERVED/VERIFIED ProvenanceRecord already exists — skipping"

    # 1. Create RawObservation
    transcribed = f"Company.{field_name} from {source.name}: {transcribed_text}"
    raw_obs = await provenance_service.create_raw_observation(
        db,
        RawObservationCreate(
            source_id=source.id,
            external_reference=f"{source.base_url}#{page_ref}",
            raw_content={
                "document": source.name,
                "location": page_ref,
                "field": f"company.{field_name}",
                "transcribed_text": transcribed_text,
            },
            content_hash=_hash(transcribed + company.name + field_name),
            collection_method_used=CollectionMethod.MANUAL,
            collected_at=datetime.now(UTC),
        ),
    )
    print(f"  Created RawObservation: {raw_obs.id} (field={field_name})")

    # 2. Create ProvenanceRecord with status OBSERVED (never VERIFIED here)
    record, _conflict = await provenance_service.create_provenance_record(
        db,
        ProvenanceRecordCreate(
            entity_type=EntityType.COMPANY,
            company_id=company.id,
            field_name=field_name,
            raw_observation_id=raw_obs.id,
            value_observed=field_value,
            extraction_method=ExtractionMethod.MANUAL,
            confidence=0.9,
            status=ProvenanceStatus.OBSERVED,
        ),
    )
    print(f"  Created ProvenanceRecord: {record.id} (field={field_name}, status=OBSERVED)")

    return raw_obs, "created"


async def main() -> None:
    configure_logging()
    async with AsyncSessionLocal() as db:
        # Verify admin user exists (needed for later stages, not for this script)
        admin_result = await db.execute(
            select(User).where(User.email == "curation-admin@forgex.internal")
        )
        admin = admin_result.scalar_one_or_none()
        if admin is None:
            print("WARNING: curation-admin@forgex.internal not found — Stage B will need this")
        else:
            print(f"Admin user available: {admin.id} ({admin.email})")

        print("=== Pump Pilot Headquarters Evidence Preparation ===\n")

        # --- C.R.I. Pumps: Coimbatore, Tamilnadu (Corporate Office) ---
        print("\n=== C.R.I. Pumps (Corporate Office) ===")
        cri_company_result = await db.execute(select(Company).where(Company.name == "C.R.I. Pumps"))
        cri_company = cri_company_result.scalar_one_or_none()
        if not cri_company:
            print("FATAL: C.R.I. Pumps company not found")
        else:
            # Source: Contact Us webpage
            cri_source = await _get_or_create_source(
                db,
                name="C.R.I. Pumps — Contact Us webpage",
                base_url="https://www.crigroups.com",
                source_class=SourceClass.COMPANY_OWNED,
                collection_method=CollectionMethod.MANUAL,
                geographic_scope="IN",
                reliability_weight=0.9,
                description="C.R.I. Pumps official Contact Us webpage (crigroups.com/contact-us)",
            )

            cri_text = (
                "C.R.I. Pumps Private Limited, 7/46-1, Keeranatham Road, "
                "Saravanampatty, Coimbatore -641035, Tamilnadu, India"
            )

            # City
            await _prepare_field_evidence(
                db,
                company=cri_company,
                source=cri_source,
                field_name="city",
                field_value="Coimbatore",
                page_ref="contact-us",
                transcribed_text=cri_text,
            )

            # State
            await _prepare_field_evidence(
                db,
                company=cri_company,
                source=cri_source,
                field_name="state",
                field_value="Tamilnadu",
                page_ref="contact-us",
                transcribed_text=cri_text,
            )

        # --- KSB Limited: Pune, Maharashtra (Headquarters) ---
        print("\n=== KSB Limited (Headquarters) ===")
        ksb_company_result = await db.execute(select(Company).where(Company.name == "KSB Limited"))
        ksb_company = ksb_company_result.scalar_one_or_none()
        if not ksb_company:
            print("FATAL: KSB Limited company not found")
        else:
            # Source: About Us webpage
            ksb_source = await _get_or_create_source(
                db,
                name="KSB Limited — About Us webpage",
                base_url="https://ksbindia.in",
                source_class=SourceClass.COMPANY_OWNED,
                collection_method=CollectionMethod.MANUAL,
                geographic_scope="IN",
                reliability_weight=0.9,
                description="KSB Limited official About Us webpage (ksbindia.in/#aboutus)",
            )

            ksb_text = (
                "KSB Limited founded in the year 1960, is headquartered in Pune "
                "in the state of Maharashtra."
            )

            # City
            await _prepare_field_evidence(
                db,
                company=ksb_company,
                source=ksb_source,
                field_name="city",
                field_value="Pune",
                page_ref="#aboutus",
                transcribed_text=ksb_text,
            )

            # State
            await _prepare_field_evidence(
                db,
                company=ksb_company,
                source=ksb_source,
                field_name="state",
                field_value="Maharashtra",
                page_ref="#aboutus",
                transcribed_text=ksb_text,
            )

        # --- Kirloskar Brothers Limited: Pune (city only) ---
        print("\n=== Kirloskar Brothers Limited (Registered Office) ===")
        kbl_company_result = await db.execute(select(Company).where(Company.name == "Kirloskar Brothers Limited"))
        kbl_company = kbl_company_result.scalar_one_or_none()
        if not kbl_company:
            print("FATAL: Kirloskar Brothers Limited company not found")
        else:
            # Source: existing catalogue (already in SourceRegistry)
            kbl_source_result = await db.execute(
                select(SourceRegistry).where(
                    SourceRegistry.name == "Kirloskar Brothers Limited — MONOBLOC PUMPS THREE PHASE catalogue (SP-10-2017-01)"
                )
            )
            kbl_source = kbl_source_result.scalar_one_or_none()
            if not kbl_source:
                print("FATAL: KBL catalogue source not found")
            else:
                kbl_text = (
                    "Page 1 letterhead: 'Registered Office: Udyog Bhavan, Tilak Road, "
                    "Pune-411002. Tel: +91(20)24440770, Global Headquarters: \"Yamuna\", "
                    "Survey No. 98/(3.7), Baner, Pune-411045. Tel: +91(20)27214444, "
                    "Email: marketing@kbl.co.in, Website: www.kirloskarpumps.com, "
                    "CIN No.: L29113PN1920PLC000670.' Both the registered office and the "
                    "global headquarters address are in Pune."
                )

                # City only (state remains NULL per source)
                await _prepare_field_evidence(
                    db,
                    company=kbl_company,
                    source=kbl_source,
                    field_name="city",
                    field_value="Pune",
                    page_ref="page=1 (letterhead)",
                    transcribed_text=kbl_text,
                )

        print("\n" + "=" * 70)
        print("Evidence preparation complete.")
        print("Next step (Stage B): Human verification via review API, then application.")
        print("=" * 70)


if __name__ == "__main__":
    configure_logging()
    asyncio.run(main())