from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.database import Base
from src.drugs.constants import ReviewStatus
from src.intelligence.constants import EventSeverity
from src.models import TimestampMixin, utc_now


class EvidenceDoc(Base):
    """Unified storage for literature, SEC filings, conference abstracts, and news."""

    __tablename__ = "evidence_doc"
    __table_args__ = (UniqueConstraint("doc_type", "external_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    en_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    en_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True,
    )
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    evidence_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    is_preprint: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class DocEntityLink(Base):
    """Polymorphic link connecting documents/patents to canonical entities."""

    __tablename__ = "doc_entity_link"
    __table_args__ = (
        Index("doc_entity_link_doc_idx", "doc_type", "doc_id"),
        Index("doc_entity_link_entity_idx", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    doc_id: Mapped[int] = mapped_column(Integer, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    relation_role: Mapped[str] = mapped_column(String(64), default="MENTIONED", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    extracted_by: Mapped[str] = mapped_column(String(64), default="RULE", nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32),
        default=ReviewStatus.AUTO,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class RdEvent(TimestampMixin, Base):
    """Structured R&D breakthrough and risk radar event."""

    __tablename__ = "rd_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(
        String(16),
        default=EventSeverity.P2,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    en_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    en_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    drug_id: Mapped[int | None] = mapped_column(
        ForeignKey("drug.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    clinical_trial_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinical_trial.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    evidence_doc_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence_doc.id", ondelete="SET NULL"),
        nullable=True,
    )
    evidence_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(32),
        default=ReviewStatus.AUTO,
        nullable=False,
    )
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    @property
    def is_ai_pharma(self) -> bool:
        """Return whether this event is tagged as AI Pharma in extra_meta."""
        meta = self.extra_meta or {}
        return bool(meta.get("is_ai_pharma"))

    @property
    def ai_tags(self) -> list[str]:
        """Return deduplicated AI Pharma tags from extra_meta."""
        meta = self.extra_meta or {}
        raw_tags = meta.get("ai_tags")
        if not isinstance(raw_tags, list):
            return ["ai_pharma"] if self.is_ai_pharma else []
        return [str(tag) for tag in raw_tags if tag]
