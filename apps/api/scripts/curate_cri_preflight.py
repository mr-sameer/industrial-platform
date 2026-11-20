#!/usr/bin/env python3
"""
CRI Pilot Preflight — Read-Only Database Inspection

This script is DIAGNOSTIC ONLY. It performs SELECT queries only.
It does NOT create, update, delete, or commit any records.
It does NOT call service functions that may write to the database.

Purpose: Inspect the existing CRI pilot state and report intended
actions (REUSE/SKIP/CONFLICT/UNRESOLVED) without making changes.

Usage:
    cd apps/api && python scripts/curate_cri_preflight.py

Exit codes:
    0 - Success (inspection completed, may report conflicts)
    1 - Database connection/inspection failure
    2 - Required relationships ambiguous (e.g., company identity unresolved)
"""

import asyncio
import sys
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal
from app.models.company import Company
from app.models.product_category import ProductCategory
from app.models.product_specification import ProductSpecification, SpecificationDataType
from app.models.product import Product
from app.models.product_attribute import ProductAttribute
from app.models.product_attribute_evidence import ProductAttributeEvidence
from app.models.source_registry import SourceRegistry
from app.models.raw_observation import RawObservation
from app.models.provenance_record import ProvenanceRecord, EntityType
from app.models.offering import Offering, OfferingRole
from app.models.product import ProductStatus


class Action(Enum):
    REUSE = "REUSE"       # Existing record is valid and should be reused
    SKIP = "SKIP"         # Intentionally not created (e.g., unsupported fields)
    CONFLICT = "CONFLICT" # Existing record conflicts with intended action
    UNRESOLVED = "UNRESOLVED"  # Ambiguous, needs manual resolution
    CREATE = "CREATE"     # Would create new record (no existing match)


@dataclass
class PreflightItem:
    entity: str
    action: Action
    detail: str
    entity_id: Optional[str] = None


@dataclass
class PreflightReport:
    items: list[PreflightItem] = field(default_factory=list)
    has_conflicts: bool = False
    has_unresolved: bool = False

    def add(self, entity: str, action: Action, detail: str, entity_id: Optional[str] = None):
        self.items.append(PreflightItem(entity, action, detail, entity_id))
        if action == Action.CONFLICT:
            self.has_conflicts = True
        if action == Action.UNRESOLVED:
            self.has_unresolved = True

    def print(self):
        print("=" * 70)
        print("CRI PILOT PREFLIGHT REPORT")
        print("=" * 70)
        for item in self.items:
            print(f"[{item.action.value}] {item.entity}: {item.detail}"
                  f"{f' (id={item.entity_id})' if item.entity_id else ''}")
        print("=" * 70)
        print(f"Conflicts: {self.has_conflicts} | Unresolved: {self.has_unresolved}")

    def exit_code(self) -> int:
        if self.has_conflicts or self.has_unresolved:
            return 2
        return 0


REAL_PDF_PATH = "uploads/source-documents/validation/841cf68ab1cd-cri-2024-catalogue.pdf"


async def check_company_identity(db: AsyncSession, report: PreflightReport):
    """Check company identity: C.R.I. Pumps vs CRI Pumps Private Limited"""
    # Check for exact "C.R.I. Pumps"
    cri_result = await db.execute(
        select(Company).where(Company.name == "C.R.I. Pumps")
    )
    cri_company = cri_result.scalar_one_or_none()

    # Check for existing similar company
    cri_ppl_result = await db.execute(
        select(Company).where(Company.name == "CRI Pumps Private Limited")
    )
    crippl_company = cri_ppl_result.scalar_one_or_none()

    if cri_company:
        return {"action": "REUSE", "detail": f"Company 'C.R.I. Pumps' exists: {cri_company.id}",
                "entity_id": str(cri_company.id)}
    elif crippl_company:
        # Check if CIN/GSTIN could match - but we don't have that in PDF transcription
        return {"action": "UNRESOLVED",
                "detail": (f"Found 'CRI Pumps Private Limited' ({crippl_company.id}) but not 'C.R.I. Pumps'. "
                           f"CIN/GSTIN match NOT verified. Cannot assume legal identity from name similarity alone."),
                "entity_id": str(crippl_company.id)}
    else:
        return {"action": "CREATE", "detail": "Would create 'C.R.I. Pumps'", "entity_id": None}


async def check_category(db: AsyncSession, report: PreflightReport):
    """Check product category: Centrifugal Pumps vs Industrial Pumps"""
    cat_cent = await db.execute(
        select(ProductCategory).where(ProductCategory.name == "Centrifugal Pumps")
    )
    cat_cent = cat_cent.scalar_one_or_none()

    cat_ind = await db.execute(
        select(ProductCategory).where(ProductCategory.name == "Industrial Pumps")
    )
    cat_ind = cat_ind.scalar_one_or_none()

    if cat_cent:
        return {"action": "REUSE", "detail": f"Category 'Centrifugal Pumps' exists: {cat_cent.id}",
                "entity_id": str(cat_cent.id)}
    elif cat_ind:
        # Check specs match
        specs = await db.execute(
            select(ProductSpecification).where(ProductSpecification.category_id == cat_ind.id)
        )
        spec_names = [s.name for s in specs.scalars().all()]
        required = {"Motor Power", "Pump Type", "Flow Rate", "Head"}
        if required.issubset(set(spec_names)):
            return {"action": "REUSE",
                    "detail": (f"'Industrial Pumps' ({cat_ind.id}) has all 4 required specs: {', '.join(spec_names)}. "
                               f"Frontend resolver maps 'centrifugal pump' aliases to this category. RECOMMEND REUSE."),
                    "entity_id": str(cat_ind.id)}
        else:
            return {"action": "CONFLICT",
                    "detail": f"'Industrial Pumps' exists but missing required specs: {required - set(spec_names)}",
                    "entity_id": str(cat_ind.id)}
    else:
        return {"action": "CREATE", "detail": "Would create 'Centrifugal Pumps'", "entity_id": None}


async def check_specifications(db: AsyncSession, category_id: uuid.UUID, report: PreflightReport):
    """Check required specifications exist on the target category"""
    required_specs = [
        ("Motor Power", "kW", "number"),
        ("Pump Type", None, "text"),
        ("Flow Rate", "m3/hr", "number"),
        ("Head", "m", "number"),
    ]

    existing = await db.execute(
        select(ProductSpecification).where(ProductSpecification.category_id == category_id)
    )
    existing_specs = {s.name: s for s in existing.scalars().all()}

    results = {}
    for name, unit, datatype in [
        ("Motor Power", "kW", SpecificationDataType.NUMBER),
        ("Pump Type", None, SpecificationDataType.TEXT),
        ("Flow Rate", "m3/hr", SpecificationDataType.NUMBER),
        ("Head", "m", SpecificationDataType.NUMBER),
    ]:
        if name in existing_specs:
            spec = existing_specs[name]
            results[name] = {"action": "REUSE",
                             "detail": f"Exists: {spec.id} (unit={spec.unit}, datatype={spec.datatype.value})",
                             "entity_id": str(spec.id)}
        else:
            results[name] = {"action": "CREATE", "detail": f"Would create spec '{name}'", "entity_id": None}
    return results


async def check_product(db: AsyncSession, category_id: uuid.UUID, report: PreflightReport):
    """Check existing MSP-2E/22 product"""
    prod_result = await db.execute(select(Product).where(Product.name == "MSP-2E/22"))
    prod = prod_result.scalar_one_or_none()

    if not prod:
        return {"action": "CREATE", "detail": "Would create product 'MSP-2E/22'", "entity_id": None}

    detail = f"MSP-2E/22 exists: {prod.id}, status={prod.status.value}, family={prod.product_family}, category_id={prod.category_id}"
    if prod.category_id != category_id:
        return {"action": "CONFLICT",
                "detail": f"Product exists but in category {prod.category_id}, expected {category_id}",
                "entity_id": str(prod.id)}

    return {"action": "REUSE", "detail": detail, "entity_id": str(prod.id)}


async def check_attributes_and_evidence(db: AsyncSession, product_id: uuid.UUID, spec_ids: dict, report: PreflightReport):
    """Check existing ProductAttributes and ProductAttributeEvidence"""
    results = {}

    # Check Motor Power
    motor_power_spec_id = spec_ids.get("Motor Power")
    if motor_power_spec_id:
        attr = await db.execute(select(ProductAttribute).where(
            ProductAttribute.product_id == product_id,
            ProductAttribute.specification_id == motor_power_spec_id
        ))
        attr = attr.scalar_one_or_none()
        if attr:
            evid = await db.execute(select(ProductAttributeEvidence).where(
                ProductAttributeEvidence.product_id == product_id,
                ProductAttributeEvidence.specification_id == motor_power_spec_id
            ))
            evid_list = evid.scalars().all()
            if evid_list:
                statuses = [e.status.value for e in evid_list]
                results["Motor Power"] = {"action": "REUSE",
                        "detail": f"Motor Power attribute exists: {attr.id}, value={attr.value}, evidence count={len(evid_list)}, statuses={statuses}",
                        "entity_id": str(attr.id)}
            else:
                results["Motor Power"] = {"action": "CONFLICT", "detail": "Motor Power attribute exists but no evidence", "entity_id": str(attr.id)}
        else:
            results["Motor Power"] = {"action": "CONFLICT", "detail": "Motor Power attribute missing", "entity_id": None}

    # Check Pump Type
    pump_type_spec_id = spec_ids.get("Pump Type")
    if pump_type_spec_id:
        attr = await db.execute(select(ProductAttribute).where(
            ProductAttribute.product_id == product_id,
            ProductAttribute.specification_id == pump_type_spec_id
        ))
        attr = attr.scalar_one_or_none()
        if attr:
            evid = await db.execute(select(ProductAttributeEvidence).where(
                ProductAttributeEvidence.product_id == product_id,
                ProductAttributeEvidence.specification_id == pump_type_spec_id
            ))
            evid_list = evid.scalars().all()
            if evid_list:
                statuses = [e.status.value for e in evid_list]
                results["Pump Type"] = {"action": "REUSE",
                        "detail": f"Pump Type attribute exists: {attr.id}, value={attr.value}, evidence count={len(evid_list)}, statuses={statuses}",
                        "entity_id": str(attr.id)}
            else:
                results["Pump Type"] = {"action": "CONFLICT", "detail": "Pump Type attribute exists but no evidence", "entity_id": str(attr.id)}
        else:
            results["Pump Type"] = {"action": "CONFLICT", "detail": "Pump Type attribute missing", "entity_id": None}

    return results


async def check_unsupported_specs(db: AsyncSession, product_id: uuid.UUID, spec_ids: dict, report: PreflightReport):
    """Check Flow Rate and Head - should have no evidence"""
    results = {}
    for name in ["Flow Rate", "Head"]:
        spec_id = spec_ids.get(name)
        if spec_id:
            evid = await db.execute(select(ProductAttributeEvidence).where(
                ProductAttributeEvidence.product_id == product_id,
                ProductAttributeEvidence.specification_id == spec_id
            ))
            evid_list = evid.scalars().all()
            if evid_list:
                return {name: {"action": "CONFLICT",
                              "detail": f"Unexpected evidence exists for {name}: {len(evid_list)} rows",
                              "entity_id": str(evid_list[0].id) if evid_list else None}}
            else:
                results[name] = {"action": "SKIP",
                                 "detail": f"Correctly unsourced (curves only in source, no single rated value)",
                                 "entity_id": None}
    return results


async def check_source_and_observations(db: AsyncSession, report: PreflightReport):
    """Check SourceRegistry and RawObservations for CRI PDF"""
    # SourceRegistry by name pattern
    src_result = await db.execute(
        select(SourceRegistry).where(SourceRegistry.name.like("%C.R.I. Pumps%"))
    )
    sources = src_result.scalars().all()

    # RawObservations by external_reference pattern
    obs_result = await db.execute(
        select(RawObservation).where(
            RawObservation.external_reference.like(f"%{REAL_PDF_PATH}%")
        )
    )
    observations = obs_result.scalars().all()

    # Check for missing pages 1,20 (company identity) and existing pages 4,5
    page_refs = {}
    for o in observations:
        page_refs[o.external_reference] = o.id

    return {
        "sources": len(sources),
        "observations": len(observations),
        "has_page_1_20": f"{REAL_PDF_PATH}#page=1,20" in page_refs,
        "has_page_4": f"{REAL_PDF_PATH}#page=4" in page_refs,
        "has_page_5": f"{REAL_PDF_PATH}#page=5" in page_refs,
    }


async def check_provenance(db: AsyncSession, company_id: Optional[uuid.UUID], product_id: Optional[uuid.UUID]):
    """Check ProvenanceRecords for company and product"""
    results = {}

    if company_id:
        provs = await db.execute(
            select(ProvenanceRecord).where(ProvenanceRecord.company_id == company_id)
        )
        provs = provs.scalars().all()
        results["company"] = len(provs)

    if product_id:
        provs = await db.execute(
            select(ProvenanceRecord).where(ProvenanceRecord.product_id == product_id)
        )
        provs = provs.scalars().all()
        results["product"] = len(provs)

    return results


async def check_offering(db: AsyncSession, product_id: uuid.UUID, company_id: Optional[uuid.UUID]):
    """Check existing Offering for product"""
    offering_result = await db.execute(
        select(Offering).where(
            Offering.product_id == product_id,
            Offering.role == OfferingRole.MANUFACTURER
        )
    )
    offering = offering_result.scalar_one_or_none()

    if offering:
        return {"action": "REUSE", "detail": f"Manufacturer offering exists: {offering.id}, company_id={offering.company_id}",
                "entity_id": str(offering.id)}
    return {"action": "CREATE", "detail": "Would create manufacturer offering", "entity_id": None}


async def main() -> int:
    report = PreflightReport()

    try:
        async with AsyncSessionLocal() as db:
            print("Starting CRI Pilot Preflight Inspection...")
            print("=" * 70)

            # 1. Company Identity
            print("\n[1/8] Checking company identity...")
            company_result = await check_company_identity(db, report)
            report.add("Company", Action(company_result["action"]), company_result["detail"],
                       company_result.get("entity_id"))

            # 2. Category
            print("[2/8] Checking product category...")
            cat_result = await check_category(db, report)
            report.add("Category", Action(cat_result["action"]), cat_result["detail"],
                       cat_result.get("entity_id"))
            category_id = uuid.UUID(cat_result["entity_id"]) if cat_result.get("entity_id") else None

            # 3. Specifications
            print("[3/8] Checking specifications...")
            spec_results = {}
            if category_id:
                spec_results = await check_specifications(db, category_id, report)
                for name, result in spec_results.items():
                    report.add(f"Specification {name}", Action(result["action"]), result["detail"],
                               result.get("entity_id"))
                    spec_results[name] = result
            else:
                spec_results = {}

            # 4. Product
            print("[4/8] Checking product MSP-2E/22...")
            if category_id:
                product_result = await check_product(db, category_id, report)
                report.add("Product MSP-2E/22", Action(product_result["action"]), product_result["detail"],
                           product_result.get("entity_id"))
                product_id = uuid.UUID(product_result["entity_id"]) if product_result.get("entity_id") else None
            else:
                product_result = {"action": "SKIP", "detail": "Category not resolved, skipping product check"}
                product_id = None

            # 5. Attributes and Evidence
            print("[5/8] Checking attributes and evidence...")
            if product_id and category_id:
                # Get spec IDs
                spec_ids = {}
                for name in ["Motor Power", "Pump Type", "Flow Rate", "Head"]:
                    spec_result = await db.execute(
                        select(ProductSpecification).where(
                            ProductSpecification.category_id == category_id,
                            ProductSpecification.name == name
                        )
                    )
                    spec = spec_result.scalar_one_or_none()
                    if spec:
                        spec_ids[name] = spec.id

                # Check supported attributes
                if spec_ids.get("Motor Power") or spec_ids.get("Pump Type"):
                    attr_results = await check_attributes_and_evidence(db, product_id, spec_ids, report)
                    for name, result in attr_results.items():
                        report.add(f"Attribute {name}", Action(result["action"]), result["detail"],
                                   result.get("entity_id"))

                # Check unsupported
                unsupported_results = await check_unsupported_specs(db, product_id, spec_ids, report)
                for name, result in unsupported_results.items():
                    report.add(f"Evidence {name}", Action(result["action"]), result["detail"],
                               result.get("entity_id"))

            # 6. Source and Observations
            print("[6/8] Checking source and observations...")
            source_obs = await check_source_and_observations(db, report)
            report.add("SourceRegistry", Action("REUSE" if source_obs["sources"] > 0 else "CREATE"),
                       f"Sources: {source_obs['sources']}",
                       None if not source_obs["sources"] else None)
            report.add("RawObservations", Action("REUSE" if source_obs["observations"] >= 2 else "CREATE"),
                       f"Observations: {source_obs['observations']} (pages 4,5={source_obs['has_page_4']},{source_obs['has_page_5']}; "
                       f"pages 1&20={source_obs['has_page_1_20']})",
                       None)

            # 7. Provenance
            print("[7/8] Checking provenance records...")
            company_id = None
            # Find company for provenance check
            crippl = await db.execute(select(Company).where(Company.name == "CRI Pumps Private Limited"))
            crippl_company = crippl.scalar_one_or_none()
            if crippl_company:
                company_id = crippl_company.id

            product_id = None
            prod = await db.execute(select(Product).where(Product.name == "MSP-2E/22"))
            prod = prod.scalar_one_or_none()
            if prod:
                product_id = prod.id

            prov_results = await check_provenance(db, company_id, product_id)
            for entity, count in prov_results.items():
                report.add(f"ProvenanceRecords ({entity})", Action("REUSE" if count > 0 else "SKIP"),
                           f"Records: {count}", None)

            # 8. Offering
            print("[8/8] Checking offering...")
            if product_id:
                offering_result = await check_offering(db, product_id, None)
                report.add("Offering (Manufacturer)", Action(offering_result["action"]),
                           offering_result["detail"], offering_result.get("entity_id"))

    except Exception as e:
        print(f"Preflight inspection failed: {e}", file=sys.stderr)
        return 1

    report.print()
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))


# Module-level constants
REAL_PDF_PATH = "uploads/source-documents/validation/841cf68ab1cd-cri-2024-catalogue.pdf"