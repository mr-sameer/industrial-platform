"""
VerificationScoreService — Module 3B. Computes a Company's verification
percentage, level, and missing requirements **live, from current data**
— never stored/cached as a mutable field a client could edit. This is
what "Verification must be calculated automatically. No manual editing."
(the module brief) means in practice: there is no `PATCH
.../verification` endpoint anywhere, and there never should be — see
docs/adr/0029-module-3b-verification-and-identity.md.

All weights/thresholds come from app.core.verification_rules — nothing
here is a bare number.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.verification_rules import (
    LEVEL_ORDER,
    LEVEL_THRESHOLDS,
    VERIFICATION_REQUIREMENTS,
    VerificationLevel,
)
from app.models.company import Company, VerificationStatus
from app.models.company_member import CompanyMember, CompanyRole
from app.models.company_social_link import CompanySocialLink
from app.models.user import User
from app.models.verification_document import DocumentStatus, DocumentType, VerificationDocument


@dataclass(frozen=True)
class MissingRequirement:
    key: str
    label: str
    weight: int
    level: VerificationLevel


@dataclass(frozen=True)
class VerificationScore:
    percentage: int
    level: VerificationLevel
    readiness_score: int  # alias of percentage today — see docstring below
    missing_requirements: list[MissingRequirement]
    satisfied_requirement_keys: list[str]

    @property
    def next_level(self) -> VerificationLevel | None:
        idx = LEVEL_ORDER.index(self.level)
        return LEVEL_ORDER[idx + 1] if idx + 1 < len(LEVEL_ORDER) else None


_BUSINESS_REG_TYPES = {DocumentType.BUSINESS_REGISTRATION}
_FACTORY_LICENSE_TYPES = {DocumentType.FACTORY_LICENSE}
_QUALITY_CERT_TYPES = {DocumentType.ISO, DocumentType.CE, DocumentType.BIS}


async def _company_documents(db: AsyncSession, company_id: uuid.UUID) -> list[VerificationDocument]:
    result = await db.execute(
        select(VerificationDocument).where(
            VerificationDocument.company_id == company_id,
            VerificationDocument.is_deleted.is_(False),
        )
    )
    return list(result.scalars().all())


def _has_verified_document_of_type(
    documents: list[VerificationDocument], types: set[DocumentType]
) -> bool:
    """
    A document counts toward readiness only when explicitly VERIFIED by an
    admin and not expired. PENDING, REJECTED, EXPIRED, and past-expiry-date
    documents never contribute to verification readiness.
    """
    return any(
        d.document_type in types
        and d.status == DocumentStatus.VERIFIED
        and not d.is_expired
        for d in documents
    )


async def _owner_email_verified(db: AsyncSession, company_id: uuid.UUID) -> bool:
    result = await db.execute(
        select(User.is_email_verified)
        .join(CompanyMember, CompanyMember.user_id == User.id)
        .where(CompanyMember.company_id == company_id, CompanyMember.role == CompanyRole.OWNER)
    )
    return bool(result.scalar_one_or_none())


async def _has_social_link(db: AsyncSession, company_id: uuid.UUID) -> bool:
    result = await db.execute(
        select(func.count())
        .select_from(CompanySocialLink)
        .where(CompanySocialLink.company_id == company_id)
    )
    return int(result.scalar_one()) > 0


def _level_for_percentage(percentage: int) -> VerificationLevel:
    level = VerificationLevel.UNVERIFIED
    for candidate in LEVEL_ORDER:
        if percentage >= LEVEL_THRESHOLDS[candidate]:
            level = candidate
    return level


def _evaluate_company_score(
    *,
    company: Company,
    documents: list[VerificationDocument],
    owner_email_verified: bool,
    has_social_link: bool,
) -> VerificationScore:
    """Compute VerificationScore synchronously from pre-fetched company inputs."""
    satisfied: list[str] = []
    missing: list[MissingRequirement] = []
    percentage = 0

    for requirement in VERIFICATION_REQUIREMENTS:
        match requirement.key:
            case "owner_email_verified":
                ok = owner_email_verified
            case "legal_entity_type_set":
                ok = company.legal_entity_type is not None
            case "government_id_set":
                ok = bool(company.gst_number or company.pan or company.cin)
            case "business_registration_date_set":
                ok = company.business_registration_date is not None
            case "business_registration_document_uploaded":
                ok = _has_verified_document_of_type(documents, _BUSINESS_REG_TYPES)
            case "business_type_set":
                ok = company.business_type is not None
            case "factory_license_document_uploaded":
                ok = _has_verified_document_of_type(documents, _FACTORY_LICENSE_TYPES)
            case "manufacturing_categories_set":
                ok = bool(company.manufacturing_categories)
            case "logo_uploaded":
                ok = company.logo_url is not None
            case "cover_image_uploaded":
                ok = company.cover_image_url is not None
            case "descriptions_complete":
                ok = bool(company.short_description and company.mission and company.vision)
            case "social_link_added":
                ok = has_social_link
            case "quality_certificate_uploaded":
                ok = _has_verified_document_of_type(documents, _QUALITY_CERT_TYPES)
            case "export_categories_set":
                ok = bool(company.export_capable and company.export_categories)
            case _:  # pragma: no cover
                raise AssertionError(
                    f"No check implemented for requirement key: {requirement.key}"
                )

        if ok:
            percentage += requirement.weight
            satisfied.append(requirement.key)
        else:
            missing.append(
                MissingRequirement(
                    key=requirement.key,
                    label=requirement.label,
                    weight=requirement.weight,
                    level=requirement.level,
                )
            )

    level = _level_for_percentage(percentage)
    return VerificationScore(
        percentage=percentage,
        level=level,
        readiness_score=percentage,
        missing_requirements=missing,
        satisfied_requirement_keys=satisfied,
    )


async def calculate(db: AsyncSession, company: Company) -> VerificationScore:
    documents = await _company_documents(db, company.id)
    owner_email_verified = await _owner_email_verified(db, company.id)
    has_social_link = await _has_social_link(db, company.id)

    return _evaluate_company_score(
        company=company,
        documents=documents,
        owner_email_verified=owner_email_verified,
        has_social_link=has_social_link,
    )


async def calculate_batch(
    db: AsyncSession, companies: list[Company]
) -> dict[uuid.UUID, VerificationScore]:
    """
    Batch-compute VerificationScore for multiple companies in 3 constant SQL
    queries (documents, owner email verification, social links) instead of
    3*N queries — avoiding N+1 overhead on Discovery pages while running the
    exact same scoring logic as `calculate()`.
    """
    if not companies:
        return {}
    if len(companies) == 1:
        single = companies[0]
        return {single.id: await calculate(db, single)}

    unique_companies: dict[uuid.UUID, Company] = {c.id: c for c in companies}
    company_ids = list(unique_companies.keys())

    # 1. Batch-fetch all non-deleted documents for these companies
    docs_result = await db.execute(
        select(VerificationDocument).where(
            VerificationDocument.company_id.in_(company_ids),
            VerificationDocument.is_deleted.is_(False),
        )
    )
    docs_by_company: dict[uuid.UUID, list[VerificationDocument]] = {
        cid: [] for cid in company_ids
    }
    for doc in docs_result.scalars().all():
        docs_by_company.setdefault(doc.company_id, []).append(doc)

    # 2. Batch-fetch owner email verification status
    owners_result = await db.execute(
        select(CompanyMember.company_id, User.is_email_verified)
        .join(User, CompanyMember.user_id == User.id)
        .where(
            CompanyMember.company_id.in_(company_ids),
            CompanyMember.role == CompanyRole.OWNER,
        )
    )
    owner_verified_by_company: dict[uuid.UUID, bool] = {}
    for cid, is_verified in owners_result.all():
        owner_verified_by_company[cid] = bool(is_verified)

    # 3. Batch-fetch social link existence
    social_result = await db.execute(
        select(CompanySocialLink.company_id)
        .where(CompanySocialLink.company_id.in_(company_ids))
        .distinct()
    )
    companies_with_social = set(social_result.scalars().all())

    return {
        cid: _evaluate_company_score(
            company=comp,
            documents=docs_by_company.get(cid, []),
            owner_email_verified=owner_verified_by_company.get(cid, False),
            has_social_link=cid in companies_with_social,
        )
        for cid, comp in unique_companies.items()
    }


async def sync_legacy_verification_status(
    db: AsyncSession, company: Company, score: VerificationScore
) -> None:
    """
    Best-effort compatibility shim: keeps Module 3A's `Company.verification_status`
    (a coarse unverified/verified boolean-ish field, unmodified schema —
    see docs/adr/0029) meaningfully in sync with the new 5-level score,
    entirely automatically — never manually settable, same as everything
    else this service computes. Called opportunistically wherever a
    company's verification is computed; failing to call it anywhere
    simply means that field lags until the next computation, never that
    it can be set incorrectly.
    """
    target = (
        VerificationStatus.VERIFIED
        if LEVEL_ORDER.index(score.level) >= LEVEL_ORDER.index(VerificationLevel.BUSINESS_VERIFIED)
        else VerificationStatus.UNVERIFIED
    )
    if company.verification_status != target:
        company.verification_status = target
        await db.commit()


def _now() -> (
    datetime
):  # pragma: no cover — trivial, exists only to keep imports tidy for tests to patch
    return datetime.now(UTC)
