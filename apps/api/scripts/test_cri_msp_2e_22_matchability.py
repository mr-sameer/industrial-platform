#!/usr/bin/env python3
"""
Matchability test for the MSP-2E/22 curation pilot
(scripts/curate_cri_msp_2e_22_pilot.py). Calls ONLY the real, existing,
unmodified requirement_service.create_requirement and
requirement_matching_service.compute_matches — no matcher code is
read differently than production would read it, nothing here weakens
or bypasses the hard-criterion filter.

Runs three real Requirement rows through the real matcher:

  A. "Live Consult UI" replica — the exact payload
     apps/web/src/app/consult/page.tsx:337 sends: criteria=[] always,
     regardless of what the buyer typed (confirmed by static read of
     that file — 'criteria' appears nowhere else in apps/web/src, so
     no other code path ever populates it). This is simultaneously the
     answer to "does the live UI send criteria" AND "what happens when
     Flow Rate is not required" — those are the same case, because the
     UI never sends ANY specification criterion.

  B. Direct backend Requirement with an explicit, real hard criterion:
     Flow Rate >= 20 (m3/hr) against the real Flow Rate specification
     id. Expected, correct outcome: MSP-2E/22 has no Flow Rate
     ProductAttribute (never created — see the curation script's own
     assertion), so requirement_matching_service._evaluate_criterion
     must return False for it (candidate_value is None -> always
     False, unconditionally, before this script ever runs — read
     directly from app/services/requirement_matching_service.py lines
     247-257) and the candidate must be excluded, not scored.

Usage:
    cd apps/api && python scripts/test_cri_msp_2e_22_matchability.py
"""

import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.logging import configure_logging  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.product import Product  # noqa: E402
from app.models.product_category import ProductCategory  # noqa: E402
from app.models.product_specification import ProductSpecification  # noqa: E402
from app.models.requirement import CriterionOperator  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from app.schemas.requirement import RequirementCreate, RequirementSpecificationCriterionInput  # noqa: E402
from app.services import requirement_matching_service, requirement_service  # noqa: E402


async def _get_or_create_buyer(db) -> User:
    result = await db.execute(select(User).where(User.email == "buyer-pilot@forgex.internal"))
    existing = result.scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(
        email="buyer-pilot@forgex.internal",
        hashed_password=hash_password(str(uuid.uuid4())),
        full_name="ForgeX Matchability Pilot Buyer",
        role=Role.VIEWER,
        is_active=True,
        is_email_verified=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


def _report(label: str, result, product_id: uuid.UUID) -> None:
    print(f"--- {label} ---")
    print(f"  status: {result.status}")
    print(f"  total_candidates_considered: {result.total_candidates_considered}")
    print(f"  excluded_for_hard_criteria: {result.excluded_for_hard_criteria}")
    matched_ids = {m.product.id for m in result.candidates}
    cri_present = product_id in matched_ids
    print(f"  candidates returned: {len(result.candidates)}")
    print(f"  MSP-2E/22 present in candidates: {cri_present}")
    for m in result.candidates:
        print(f"    - {m.product.name} (offering {m.offering.id}) score={m.score}")
    print()


async def main() -> None:
    configure_logging()
    async with AsyncSessionLocal() as db:
        buyer = await _get_or_create_buyer(db)
        print(f"Buyer user: {buyer.id} ({buyer.email})\n")

        category_result = await db.execute(
            select(ProductCategory).where(ProductCategory.name == "Centrifugal Pumps")
        )
        category = category_result.scalar_one_or_none()
        if category is None:
            print("FATAL: 'Centrifugal Pumps' category not found — run "
                  "curate_cri_msp_2e_22_pilot.py first.")
            return

        product_result = await db.execute(select(Product).where(Product.name == "MSP-2E/22"))
        product = product_result.scalar_one_or_none()
        if product is None:
            print("FATAL: MSP-2E/22 product not found — run curate_cri_msp_2e_22_pilot.py first.")
            return

        flow_rate_result = await db.execute(
            select(ProductSpecification).where(
                ProductSpecification.category_id == category.id,
                ProductSpecification.name == "Flow Rate",
            )
        )
        flow_rate_spec = flow_rate_result.scalar_one_or_none()
        if flow_rate_spec is None:
            print("FATAL: Flow Rate specification not found.")
            return

        print(f"Category: {category.id}")
        print(f"Product (MSP-2E/22): {product.id}")
        print(f"Flow Rate specification: {flow_rate_spec.id}\n")

        raw_query = (
            "I need an industrial centrifugal pump manufacturer in India "
            "with a flow rate of at least 20 m3/hr."
        )

        # ---- A. Live Consult UI replica: criteria=[] always (see docstring) ----
        req_ui = await requirement_service.create_requirement(
            db,
            RequirementCreate(
                raw_query=raw_query,
                product_category_id=category.id,
                country="India",
                criteria=[],  # exact literal from consult/page.tsx:337
            ),
            created_by=buyer.id,
        )
        req_ui_loaded = await requirement_service.get_requirement_for_user(
            db, req_ui.id, buyer.id
        )
        result_ui = await requirement_matching_service.compute_matches(db, req_ui_loaded)
        print(f"Requirement A (Live Consult UI replica) ID: {req_ui.id}")
        print(f"  criteria sent: {[c.specification_id for c in req_ui_loaded.criteria]} (expect empty list)")
        _report("A. LIVE CONSULT UI PATH (criteria=[])", result_ui, product.id)

        # ---- B. Direct backend Requirement with explicit Flow Rate >= 20 ----
        req_direct = await requirement_service.create_requirement(
            db,
            RequirementCreate(
                raw_query=raw_query,
                product_category_id=category.id,
                country="India",
                criteria=[
                    RequirementSpecificationCriterionInput(
                        specification_id=flow_rate_spec.id,
                        operator=CriterionOperator.GTE,
                        value=20,
                    )
                ],
            ),
            created_by=buyer.id,
        )
        req_direct_loaded = await requirement_service.get_requirement_for_user(
            db, req_direct.id, buyer.id
        )
        result_direct = await requirement_matching_service.compute_matches(db, req_direct_loaded)
        print(f"Requirement B (direct backend, Flow Rate >= 20) ID: {req_direct.id}")
        _report("B. DIRECT BACKEND — Flow Rate >= 20 (hard criterion)", result_direct, product.id)

        cri_in_direct = product.id in {m.product.id for m in result_direct.candidates}
        print("=" * 70)
        if cri_in_direct:
            print("UNEXPECTED: MSP-2E/22 passed the Flow Rate >= 20 hard criterion "
                  "despite having no Flow Rate ProductAttribute. This would be a bug.")
        else:
            print("EXPECTED (correct trust behavior): MSP-2E/22 was excluded from "
                  "Requirement B's results — missing Flow Rate evidence correctly "
                  "blocks the hard criterion. Unsourced data was never treated as "
                  "a match.")
        cri_in_ui = product.id in {m.product.id for m in result_ui.candidates}
        print(f"MSP-2E/22 present when Flow Rate is NOT required (Requirement A): {cri_in_ui}")
        print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
