"""
Document Scan Status — Malware scanning and quarantine lifecycle for uploaded documents.

This module implements the document scanning lifecycle:
UPLOADED → QUARANTINED → SCANNING → CLEAN / INFECTED / SCAN_FAILED
→ RELEASED / REJECTED

Files enter quarantine immediately upon upload and remain inaccessible
until scanning completes with a CLEAN result.
"""

import enum
import uuid
from datetime import datetime, UTC
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.enum_utils import str_enum_values
from app.db.session import Base

if TYPE_CHECKING:
    from app.models.user import User


class DocumentScanStatusEnum(str, enum.Enum):
    """
    Lifecycle status of a document through the malware scanning pipeline.

    UPLOADED → QUARANTINED → SCANNING → CLEAN / INFECTED / SCAN_FAILED
    → RELEASED / REJECTED

    UPLOADED: File received, not yet quarantined (transient state)
    QUARANTINED: File stored in quarantine, awaiting scan
    SCANNING: Actively being scanned by ClamAV
    CLEAN: No threats found, file released for use
    INFECTED: Malware detected, file quarantined permanently
    SCAN_FAILED: Scanner error/timeout, file remains quarantined
    RELEASED: Clean file released for use
    REJECTED: Infected file explicitly rejected (kept in quarantine)
    """

    UPLOADED = "uploaded"
    QUARANTINED = "quarantined"
    SCANNING = "scanning"
    CLEAN = "clean"
    INFECTED = "infected"
    SCAN_FAILED = "scan_failed"
    RELEASED = "released"
    REJECTED = "rejected"


class DocumentScanStatus(Base):
    """
    Tracks the malware scanning lifecycle of an uploaded document.

    Each uploaded document gets a scan status record that tracks its
    progression through the malware scanning pipeline. Files remain
    in QUARANTINED state until scanning completes with a CLEAN result.
    """

    __tablename__ = "document_scan_status"
    __table_args__ = (
        Index("ix_document_scan_status_scan_status", "scan_status"),
        Index("ix_document_scan_status_storage_key", "storage_key"),
        Index("ix_document_scan_status_created_at", "created_at"),
        Index("ix_document_scan_status_uploaded_by", "uploaded_by"),
        Index("ix_document_scan_status_disposition", "disposition"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Reference to the stored file
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(default=0)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Scan lifecycle
    scan_status: Mapped[DocumentScanStatusEnum] = mapped_column(
        Enum(
            DocumentScanStatusEnum,
            name="doc_scan_status_enum",
            native_enum=True,
            values_callable=str_enum_values,
        ),
        default=DocumentScanStatusEnum.UPLOADED,
        nullable=False,
    )

    # Scan metadata
    scanner_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    signatures_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    threat_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scan_duration_ms: Mapped[int] = mapped_column(default=0)
    scan_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Scan decision
    scanned_by: Mapped[str] = mapped_column(String(100), default="clamav", nullable=False)
    scan_result_details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Ownership and tracking
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Final disposition
    disposition: Mapped[str | None] = mapped_column(String(50), nullable=True)  # released, rejected, pending_review
    disposition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disposition_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    uploaded_by_user: Mapped["User | None"] = relationship("User", foreign_keys=[uploaded_by], lazy="selectin")
    disposition_by_user: Mapped["User | None"] = relationship("User", foreign_keys=[disposition_by], lazy="selectin")

    def __repr__(self) -> str:
        return f"<DocumentScanStatus id={self.id} storage_key={self.storage_key} status={self.scan_status}>"

    def is_quarantined(self) -> bool:
        """True if file is in quarantine (not yet released/rejected)."""
        return self.scan_status in (
            DocumentScanStatusEnum.UPLOADED,
            DocumentScanStatusEnum.QUARANTINED,
            DocumentScanStatusEnum.SCANNING,
            DocumentScanStatusEnum.SCAN_FAILED,
        )

    def is_clean(self) -> bool:
        """True if file passed scanning and is clean (released)."""
        return self.scan_status == DocumentScanStatusEnum.CLEAN

    def is_infected(self) -> bool:
        """True if malware was detected (rejected)."""
        return self.scan_status in (DocumentScanStatusEnum.INFECTED, DocumentScanStatusEnum.REJECTED)

    def is_released(self) -> bool:
        """True if file has been released for use."""
        return self.scan_status == DocumentScanStatusEnum.RELEASED

    def can_release(self) -> bool:
        """True if file has been released (terminal clean state)."""
        return self.scan_status == DocumentScanStatusEnum.RELEASED

    def can_reject(self) -> bool:
        """True if file has been explicitly rejected (terminal infected state)."""
        return self.scan_status == DocumentScanStatusEnum.REJECTED


# Update the __init__.py to export the new model
# (This will be done in the __init__.py file)
