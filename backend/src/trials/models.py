from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base
from src.models import TimestampMixin, utc_now


class ClinicalTrial(TimestampMixin, Base):
    """Clinical trial registry master record."""

    __tablename__ = "clinical_trial"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nct_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    registry_name: Mapped[str] = mapped_column(
        String(64),
        default="ClinicalTrials.gov",
        nullable=False,
    )
    brief_title: Mapped[str] = mapped_column(Text, nullable=False)
    zh_brief_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    official_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    study_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    phase: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    overall_status: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    enrollment_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    primary_completion_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    completion_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_update_posted_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    has_results: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    lead_sponsor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL"),
        nullable=True,
    )
    locations_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    interventions_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    conditions_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    primary_outcomes_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    changelogs: Mapped[list["TrialChangelog"]] = relationship(
        back_populates="clinical_trial",
        cascade="all, delete-orphan",
    )
    results: Mapped[list["ClinicalResult"]] = relationship(
        back_populates="clinical_trial",
        cascade="all, delete-orphan",
    )


class TrialDrug(Base):
    """Association between clinical trials and canonical drugs."""

    __tablename__ = "trial_drug"
    __table_args__ = (UniqueConstraint("clinical_trial_id", "drug_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinical_trial_id: Mapped[int] = mapped_column(
        ForeignKey("clinical_trial.id", ondelete="CASCADE"),
        index=True,
    )
    drug_id: Mapped[int] = mapped_column(ForeignKey("drug.id", ondelete="CASCADE"), index=True)
    intervention_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    arm_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    study_role: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class TrialIndication(Base):
    """Association between clinical trials and oncology indications."""

    __tablename__ = "trial_indication"
    __table_args__ = (UniqueConstraint("clinical_trial_id", "indication_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinical_trial_id: Mapped[int] = mapped_column(
        ForeignKey("clinical_trial.id", ondelete="CASCADE"),
        index=True,
    )
    indication_id: Mapped[int] = mapped_column(
        ForeignKey("indication.id", ondelete="CASCADE"),
        index=True,
    )
    raw_condition: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class TrialChangelog(Base):
    """Field-level change audit trail for clinical trials."""

    __tablename__ = "trial_changelog"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinical_trial_id: Mapped[int] = mapped_column(
        ForeignKey("clinical_trial.id", ondelete="CASCADE"),
        index=True,
    )
    sync_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("sync_run.id", ondelete="SET NULL"),
        nullable=True,
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        index=True,
        nullable=False,
    )

    clinical_trial: Mapped["ClinicalTrial"] = relationship(back_populates="changelogs")


class ClinicalResult(Base):
    """Structured clinical efficacy & safety endpoint records."""

    __tablename__ = "clinical_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinical_trial_id: Mapped[int] = mapped_column(
        ForeignKey("clinical_trial.id", ondelete="CASCADE"),
        index=True,
    )
    endpoint_type: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint_title: Mapped[str] = mapped_column(Text, nullable=False)
    arm_group: Mapped[str | None] = mapped_column(String(255), nullable=True)
    population_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric_value: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hazard_ratio: Mapped[str | None] = mapped_column(String(64), nullable=True)
    p_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    time_frame: Mapped[str | None] = mapped_column(String(255), nullable=True)
    evidence_doc_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence_doc.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    clinical_trial: Mapped["ClinicalTrial"] = relationship(back_populates="results")
