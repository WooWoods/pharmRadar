from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base
from src.drugs.constants import DrugModality, DrugRole, ReviewStatus
from src.models import TimestampMixin, utc_now


class Drug(TimestampMixin, Base):
    """Canonical drug asset master record."""

    __tablename__ = "drug"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    inn_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    zh_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    modality: Mapped[str] = mapped_column(
        String(64),
        default=DrugModality.OTHER,
        nullable=False,
    )
    highest_phase: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chembl_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    fda_unii: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    pubchem_cid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(32),
        default=ReviewStatus.AUTO,
        nullable=False,
    )
    drug_role: Mapped[str] = mapped_column(
        String(32),
        default=DrugRole.INNOVATIVE,
        server_default=DrugRole.INNOVATIVE,
        index=True,
        nullable=False,
    )
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    target_links: Mapped[list["DrugTarget"]] = relationship(
        back_populates="drug",
        cascade="all, delete-orphan",
    )
    organization_links: Mapped[list["DrugOrganization"]] = relationship(
        back_populates="drug",
        cascade="all, delete-orphan",
    )

    @property
    def is_ai_pharma(self) -> bool:
        """Return whether this drug is tagged as AI Pharma in extra_meta."""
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


class Target(TimestampMixin, Base):
    """Canonical molecular target master record."""

    __tablename__ = "target"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hgnc_symbol: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uniprot_accession: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    ensembl_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gene_family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    drug_links: Mapped[list["DrugTarget"]] = relationship(
        back_populates="target",
        cascade="all, delete-orphan",
    )


class DrugTarget(Base):
    """Many-to-many association between drugs and molecular targets."""

    __tablename__ = "drug_target"
    __table_args__ = (UniqueConstraint("drug_id", "target_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drug_id: Mapped[int] = mapped_column(ForeignKey("drug.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("target.id", ondelete="CASCADE"), index=True)
    action_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mechanism_of_action: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    drug: Mapped["Drug"] = relationship(back_populates="target_links")
    target: Mapped["Target"] = relationship(back_populates="drug_links")


class BioSequence(Base):
    """Biological sequence storage with SHA-256 hash for exact deduplication."""

    __tablename__ = "bio_sequence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    sequence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sequence_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    fasta_seq: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class Indication(Base):
    """Disease / oncology indication taxonomy with materialized path."""

    __tablename__ = "indication"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    zh_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    oncotree_code: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    mesh_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    icd10_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("indication.id", ondelete="SET NULL"),
        nullable=True,
    )
    path: Mapped[str | None] = mapped_column(String(512), index=True, nullable=True)
    is_oncology: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class Organization(TimestampMixin, Base):
    """Pharma company, biotech, or academic sponsor master record."""

    __tablename__ = "organization"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    zh_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    org_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ror_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sec_cik: Mapped[str | None] = mapped_column(String(32), nullable=True)
    hkex_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    drug_links: Mapped[list["DrugOrganization"]] = relationship(
        back_populates="organization",
        cascade="all, delete-orphan",
    )


class DrugOrganization(Base):
    """Association between drugs and R&D/commercial organizations."""

    __tablename__ = "drug_organization"
    __table_args__ = (UniqueConstraint("drug_id", "organization_id", "role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drug_id: Mapped[int] = mapped_column(ForeignKey("drug.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"),
        index=True,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    drug: Mapped["Drug"] = relationship(back_populates="organization_links")
    organization: Mapped["Organization"] = relationship(back_populates="drug_links")


class EntityAlias(Base):
    """Unified synonym & code-name mapping hub across canonical entities."""

    __tablename__ = "entity_alias"
    __table_args__ = (Index("entity_alias_type_norm_idx", "entity_type", "normalized_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    alias: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_key: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    alias_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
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
