#!/usr/bin/env python3
"""
First-pilot CRI curation — proves ForgeX preserves uncertainty instead
of fabricating completeness. A thin CLI orchestration script, in the
same spirit as scripts/run_company_pilot.py and
scripts/promote_mca_pilot_observations.py: it calls ONLY the real,
existing, unmodified service-layer functions the real API routes call
(provenance_service, data_quality_service, product_service,
product_attribute_evidence_service, offering_service) — no schema
change, no migration, no new model, no shortcut around VERIFY/APPLY.

Real source: apps/api/uploads/source-documents/validation/
841cf68ab1cd-cri-2024-catalogue.pdf — C.R.I. Pumps' own 2024
"High-Pressure Centrifugal Pumps Performance Catalogue" (20 pages,
footer-dated "Feb '24"). Every value_observed below is a literal
transcription of what that PDF's pages actually show (verified by
direct visual inspection of pages 1, 4, 5, 20 before writing this
script) — nothing here is inferred, interpolated, or converted from a
family range.

Product curated: MSP-2E/22 (C.R.I. MSP series, vertical multistage
centrifugal pump).

VERIFIED in this run (real, product-specific table cells):
  - Motor Power = 2.2 kW — page 5 (printed "02"), BOTH the Dimension
    table row "MSP-2E/22 | 2.2 | 3 | ..." AND the Performance Chart
    table row "MSP-2E/22 | 2.2 | 3 | 22 | ...".
  - Pump Type = "Vertical Multistage Centrifugal Pump" — page 4
    (printed "01") header: "C.R.I. VERTICAL MULTISTAGE CENTRIFUGAL
    PUMPS" / "MSP SERIES" section banner, which covers every model
    listed under it, MSP-2E/22 included.

DELIBERATELY NOT sourced (left absent — no ProductAttributeEvidence,
no ProductAttribute row created at all):
  - Flow Rate: page 4 states only a FAMILY range ("Flow Range in
    Meters: 1 m3/hr to 4 m3/hr") covering the whole MSP series, not a
    single MSP-2E/22 value. Page 5's Performance Chart gives head at
    8 different flow points (0..4 m3/hr) for MSP-2E/22 — a curve, not
    one rated flow figure. Picking any one point, or the family range,
    or its midpoint, would be fabrication. Not done.
  - Head: same page 4 family range ("Head Range in Meters: 11 Mtrs to
    193 Mtrs") and same page 5 curve problem — 193/181/171/164/147/
    117/100/60 m depending on flow. No single "the Head" value is
    stated for this model without picking a flow point the source
    itself does not designate as "the" rated point. Not done.

Usage:
    cd apps/api && python scripts/curate_cri_msp_2e_22_pilot.py
"""

import asyncio
import hashlib
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.logging import configure_logging, get_logger  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.company import Company  # noqa: E402
from app.models.offering import Offering, OfferingRole  # noqa: E402
from app.models.product import Product, ProductStatus  # noqa: E402
from app.models.product_category import ProductCategory  # noqa: E402
from app.models.product_specification import ProductSpecification, SpecificationDataType  # noqa: E402
from app.models.provenance_record import EntityType, ExtractionMethod, ProvenanceStatus  # noqa: E402
from app.models.source_registry import CollectionMethod, SourceClass  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from app.schemas.company import CompanyCreate  # noqa: E402
from app.schemas.product import OfferingCreate, ProductCreate, ProductUpdate  # noqa: E402
from app.schemas.product_attribute_evidence import ProductAttributeEvidenceCreate  # noqa: E402
from app.schemas.provenance import (  # noqa: E402
    ProvenanceRecordCreate,
    RawObservationCreate,
    SourceRegistryCreate,
)
from app.services import (  # noqa: E402
    company_service,
    data_quality_service,
    offering_service,
    product_attribute_evidence_service,
    product_service,
    provenance_service,
)

logger = get_logger(__name__)

REAL_PDF_PATH = (
    "uploads/source-documents/validation/841cf68ab1cd-cri-2024-catalogue.pdf"
)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _get_or_create_reviewer(db: AsyncSession) -> User:
    result = await db.execute(
        select(User).where(User.email == "curation-admin@forgex.internal")
    )
    existing = result.scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(
        email="curation-admin@forgex.internal",
        hashed_password=hash_password(str(uuid.uuid4())),
        full_name="ForgeX Curation Pilot Admin",
        role=Role.ADMIN,
        is_active=True,
        is_email_verified=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def main() -> None:
    configure_logging()
    async with AsyncSessionLocal() as db:
        admin = await _get_or_create_reviewer(db)
        print(f"Reviewer/admin user: {admin.id} ({admin.email})")

        # ---- 1. Source Registry ----
        source = await provenance_service.create_source(
            db,
            SourceRegistryCreate(
                name="C.R.I. Pumps — High-Pressure Centrifugal Pumps Performance Catalogue (2024, PDF)",
                source_class=SourceClass.COMPANY_OWNED,
                description=(
                    "C.R.I. Pumps' own official product catalogue PDF, footer-dated "
                    "'A&R / High-Pressure Pump Catalog / Feb '24'. Local file: "
                    f"{REAL_PDF_PATH}"
                ),
                base_url="https://www.crigroups.com",
                reliability_weight=0.9,
                collection_method=CollectionMethod.MANUAL,
                geographic_scope="IN",
            ),
        )
        print(f"SourceRegistry: {source.id}")

        # ---- 2. RawObservations (one per real source location, manually transcribed) ----
        now = datetime.now(UTC)

        company_text = (
            "Page 1 (cover): logo + tagline 'C.R.I. PUMPS — Pumping trust... "
            "Worldwide.' banner: 'HIGH-PRESSURE CENTRIFUGAL PUMPS | PERFORMANCE "
            "CATALOGUE'. Page 20 (back cover): 'C.R.I. PUMPS — Pumping trust... "
            "Worldwide.' TOLL FREE 1800 121 1243, www.crigroups.com, chatbot "
            "+91 9500401115. Footer: 'A&R / High-Pressure Pump Catalog / Feb '24'."
        )
        raw_obs_company = await provenance_service.create_raw_observation(
            db,
            RawObservationCreate(
                source_id=source.id,
                external_reference=f"{REAL_PDF_PATH}#page=1,20",
                raw_content={
                    "document": "CRI 2024 High-Pressure Centrifugal Pumps Catalogue",
                    "pages_pdf": [1, 20],
                    "pages_printed": ["cover", "back cover"],
                    "transcribed_text": company_text,
                },
                content_hash=_hash(company_text),
                collection_method_used=CollectionMethod.MANUAL,
                collected_at=now,
            ),
        )
        print(f"RawObservation (company identity, pages 1 & 20): {raw_obs_company.id}")

        pump_type_text = (
            "Page 4 (printed '01') heading: 'C.R.I. VERTICAL MULTISTAGE "
            "CENTRIFUGAL PUMPS' / 'MSP / MTP / MTC / MVC SERIES'. Body: 'C.R.I. "
            "Multistage Vertical pumps are powered by a Totally Enclosed Fan "
            "Cooled, A.C. induction motor, suitable for continuous duty...'. "
            "Section banner directly above the MSP SPECIFICATIONS block: "
            "'MSP SERIES'. This heading covers every model listed under it in "
            "the Dimension/Performance tables on the following page, "
            "MSP-2E/22 included."
        )
        raw_obs_pump_type = await provenance_service.create_raw_observation(
            db,
            RawObservationCreate(
                source_id=source.id,
                external_reference=f"{REAL_PDF_PATH}#page=4",
                raw_content={
                    "document": "CRI 2024 High-Pressure Centrifugal Pumps Catalogue",
                    "page_pdf": 4,
                    "page_printed": "01",
                    "section": "MSP SERIES",
                    "transcribed_text": pump_type_text,
                },
                content_hash=_hash(pump_type_text),
                collection_method_used=CollectionMethod.MANUAL,
                collected_at=now,
            ),
        )
        print(f"RawObservation (pump type, page 4): {raw_obs_pump_type.id}")

        motor_power_text = (
            "Page 5 (printed '02'), DIMENSION table, row 'MSP-2E/22': "
            "Power kW=2.2, HP=3, L(3Ph)=940, L(1Ph)=940, X(3Ph)=121, X(1Ph)=157, "
            "ØY(3Ph)=163, ØY(1Ph)=163, Weight(3Ph)=28, Weight(1Ph)=28.5. "
            "Same page, PERFORMANCE CHART table, row 'MSP-2E/22': kW=2.2, HP=3, "
            "STAGE=22, Head in Metres at m3/hr [0,1,1.5,2,2.5,3,3.5,4] = "
            "[193,181,171,164,147,117,100,60]."
        )
        raw_obs_motor_power = await provenance_service.create_raw_observation(
            db,
            RawObservationCreate(
                source_id=source.id,
                external_reference=f"{REAL_PDF_PATH}#page=5",
                raw_content={
                    "document": "CRI 2024 High-Pressure Centrifugal Pumps Catalogue",
                    "page_pdf": 5,
                    "page_printed": "02",
                    "tables": ["DIMENSION", "PERFORMANCE CHART"],
                    "model_row": "MSP-2E/22",
                    "transcribed_text": motor_power_text,
                },
                content_hash=_hash(motor_power_text),
                collection_method_used=CollectionMethod.MANUAL,
                collected_at=now,
            ),
        )
        print(f"RawObservation (motor power, page 5): {raw_obs_motor_power.id}")

        # ---- 3. Company + provenance (description field only — the sole
        # scalar Company field this catalogue can honestly source; name/
        # legal_name/industry are deliberately NOT provenance-applied here,
        # see data_quality_service's own field allowlist) ----
        company_result = await db.execute(select(Company).where(Company.name == "C.R.I. Pumps"))
        company = company_result.scalar_one_or_none()
        if company is None:
            company = await company_service.create_company(
                db,
                admin.id,
                CompanyCreate(
                    name="C.R.I. Pumps",
                    legal_name="C.R.I. Pumps",
                    website="https://www.crigroups.com",
                    country="India",
                ),
            )
        print(f"Company: {company.id} ({company.name})")

        prov_record, _conflict = await provenance_service.create_provenance_record(
            db,
            ProvenanceRecordCreate(
                entity_type=EntityType.COMPANY,
                company_id=company.id,
                field_name="description",
                raw_observation_id=raw_obs_company.id,
                value_observed=(
                    "C.R.I. Pumps — Pumping trust... Worldwide. "
                    "High-Pressure Centrifugal Pumps Performance Catalogue."
                ),
                extraction_method=ExtractionMethod.MANUAL,
                confidence=0.9,
                status=ProvenanceStatus.OBSERVED,
            ),
        )
        print(f"ProvenanceRecord (company.description): {prov_record.id}")
        if prov_record.status != ProvenanceStatus.VERIFIED:
            prov_record = await provenance_service.verify_provenance_record(
                db, prov_record, verified_by=admin.id
            )
        print(f"  verified: {prov_record.status.value} by {prov_record.verified_by}")
        if not company.description:
            await data_quality_service.apply_reviewed_field_to_company(
                db, prov_record, company, reviewer_id=admin.id, overwrite=False
            )
            await db.refresh(company)
        print(f"  applied -> company.description = {company.description!r}")

        # ---- 4. Category + specifications (dynamic spec system — adding
        # rows here is the established, designed mechanism, not a schema
        # redefinition) ----
        cat_result = await db.execute(
            select(ProductCategory).where(ProductCategory.name == "Centrifugal Pumps")
        )
        category = cat_result.scalar_one_or_none()
        if category is None:
            category = await product_service.create_category(db, "Centrifugal Pumps", None)
        print(f"ProductCategory: {category.id} ({category.name})")

        wanted_specs = [
            ("Motor Power", "kW", SpecificationDataType.NUMBER),
            ("Pump Type", None, SpecificationDataType.TEXT),
            ("Flow Rate", "m3/hr", SpecificationDataType.NUMBER),
            ("Head", "m", SpecificationDataType.NUMBER),
        ]
        existing_specs = await product_service.list_specifications_for_category(db, category.id)
        specs_by_name: dict[str, ProductSpecification] = {s.name: s for s in existing_specs}
        for name, unit, datatype in wanted_specs:
            if name not in specs_by_name:
                specs_by_name[name] = await product_service.create_specification(
                    db, category.id, name=name, unit=unit, datatype=datatype,
                    enum_options=None, required=False,
                )
            print(f"  Specification {name!r}: {specs_by_name[name].id} (unit={specs_by_name[name].unit})")

        motor_power_spec = specs_by_name["Motor Power"]
        pump_type_spec = specs_by_name["Pump Type"]
        flow_rate_spec = specs_by_name["Flow Rate"]
        head_spec = specs_by_name["Head"]

        # ---- 5. Product (DRAFT, no attributes at creation — every value
        # goes through the evidence workflow, not a shortcut) ----
        product_result = await db.execute(select(Product).where(Product.name == "MSP-2E/22"))
        product = product_result.scalar_one_or_none()
        if product is None:
            product = await product_service.create_product(
                db,
                ProductCreate(
                    name="MSP-2E/22",
                    description=None,
                    product_family="MSP Series",
                    category_id=category.id,
                    industry=None,
                    attributes=[],
                ),
            )
        print(f"Product: {product.id} ({product.name}), status={product.status.value}")

        # ---- 6. ProductAttributeEvidence — Motor Power + Pump Type ONLY.
        # No evidence row is created for Flow Rate or Head. ----
        motor_power_evidence, _c1 = await product_attribute_evidence_service.create_attribute_evidence(
            db,
            ProductAttributeEvidenceCreate(
                product_id=product.id,
                specification_id=motor_power_spec.id,
                raw_observation_id=raw_obs_motor_power.id,
                value_observed="2.2",
                extraction_method=ExtractionMethod.MANUAL,
                confidence=0.95,
                status=ProvenanceStatus.OBSERVED,
                extraction_context={
                    "document": "CRI 2024 catalogue",
                    "page_pdf": 5,
                    "page_printed": "02",
                    "tables": ["DIMENSION", "PERFORMANCE CHART"],
                    "model_row": "MSP-2E/22",
                    "note": "kW column value, consistent across both real tables for this exact model row.",
                },
            ),
        )
        print(f"ProductAttributeEvidence (Motor Power): {motor_power_evidence.id} = {motor_power_evidence.value_observed} kW")

        pump_type_evidence, _c2 = await product_attribute_evidence_service.create_attribute_evidence(
            db,
            ProductAttributeEvidenceCreate(
                product_id=product.id,
                specification_id=pump_type_spec.id,
                raw_observation_id=raw_obs_pump_type.id,
                value_observed="Vertical Multistage Centrifugal Pump",
                extraction_method=ExtractionMethod.MANUAL,
                confidence=0.85,
                status=ProvenanceStatus.OBSERVED,
                extraction_context={
                    "document": "CRI 2024 catalogue",
                    "page_pdf": 4,
                    "page_printed": "01",
                    "section": "MSP SERIES banner / C.R.I. Vertical Multistage Centrifugal Pumps heading",
                    "note": "Series-level pump-type descriptor covering every MSP model, including MSP-2E/22.",
                },
            ),
        )
        print(f"ProductAttributeEvidence (Pump Type): {pump_type_evidence.id} = {pump_type_evidence.value_observed!r}")

        # Confirm no Flow Rate / Head evidence exists for this product.
        fr_items, fr_total = await product_attribute_evidence_service.list_attribute_evidence(
            db, product_id=product.id, specification_id=flow_rate_spec.id, page=1, page_size=1
        )
        head_items, head_total = await product_attribute_evidence_service.list_attribute_evidence(
            db, product_id=product.id, specification_id=head_spec.id, page=1, page_size=1
        )
        print(f"  Flow Rate evidence rows for this product: {fr_total} (expected 0)")
        print(f"  Head evidence rows for this product: {head_total} (expected 0)")
        assert fr_total == 0, "Flow Rate evidence must NOT exist — fabrication guard tripped"
        assert head_total == 0, "Head evidence must NOT exist — fabrication guard tripped"

        # ---- 7. ADMIN VERIFY ----
        motor_power_evidence = await product_attribute_evidence_service.verify_product_attribute_evidence(
            db, motor_power_evidence, verified_by=admin.id
        )
        pump_type_evidence = await product_attribute_evidence_service.verify_product_attribute_evidence(
            db, pump_type_evidence, verified_by=admin.id
        )
        print(f"  Motor Power evidence verified: {motor_power_evidence.status.value}")
        print(f"  Pump Type evidence verified: {pump_type_evidence.status.value}")

        # ---- 8. ADMIN APPLY ----
        motor_power_attr = await product_attribute_evidence_service.apply_reviewed_attribute_to_product(
            db, motor_power_evidence, reviewer_id=admin.id
        )
        pump_type_attr = await product_attribute_evidence_service.apply_reviewed_attribute_to_product(
            db, pump_type_evidence, reviewer_id=admin.id
        )
        print(f"ProductAttribute (Motor Power): {motor_power_attr.id} = {motor_power_attr.value} kW")
        print(f"ProductAttribute (Pump Type): {pump_type_attr.id} = {pump_type_attr.value!r}")

        # ---- 9. Publish ----
        product = await product_service.update_product(
            db, product, ProductUpdate(status=ProductStatus.PUBLISHED)
        )
        print(f"Product published: status={product.status.value}")

        # ---- 10. Manufacturer Offering ----
        existing_offering_result = await db.execute(
            select(Offering).where(
                Offering.company_id == company.id,
                Offering.product_id == product.id,
                Offering.role == OfferingRole.MANUFACTURER,
            )
        )
        offering = existing_offering_result.scalar_one_or_none()
        if offering is None:
            offering = await offering_service.create_offering(
                db,
                company.id,
                OfferingCreate(
                    product_id=product.id,
                    role=OfferingRole.MANUFACTURER,
                    country="India",
                ),
            )
        print(f"Offering: {offering.id} status={offering.status.value} role={offering.role.value}")

        print()
        print("=" * 70)
        print("SUMMARY")
        print("=" * 70)
        print(f"Company ID:                {company.id}")
        print(f"Category ID:               {category.id}")
        print(f"Product ID:                {product.id}")
        print(f"Offering ID:               {offering.id}")
        print(f"Motor Power spec ID:       {motor_power_spec.id}")
        print(f"Pump Type spec ID:         {pump_type_spec.id}")
        print(f"Flow Rate spec ID:         {flow_rate_spec.id}  (NO evidence/attribute)")
        print(f"Head spec ID:              {head_spec.id}  (NO evidence/attribute)")
        print(f"Motor Power evidence ID:   {motor_power_evidence.id}")
        print(f"Pump Type evidence ID:     {pump_type_evidence.id}")
        print(f"Motor Power attribute ID:  {motor_power_attr.id}")
        print(f"Pump Type attribute ID:    {pump_type_attr.id}")
        print(f"RawObservation (company):  {raw_obs_company.id}")
        print(f"RawObservation (pump type):{raw_obs_pump_type.id}")
        print(f"RawObservation (motor pw): {raw_obs_motor_power.id}")


if __name__ == "__main__":
    asyncio.run(main())
