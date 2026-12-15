from datetime import date
from typing import Any

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.approvals.constants import RegulatoryAgency
from src.database import Base
from src.models import TimestampMixin


class RegulatoryApproval(TimestampMixin, Base):
    """Regulatory drug approval and indication expansion record."""

    __tablename__ = "regulatory_approval"
    __table_args__ = (UniqueConstraint("agency", "application_number", "submission_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drug_id: Mapped[int | None] = mapped_column(
        ForeignKey("drug.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    agency: Mapped[str] = mapped_column(
        String(32),
        default=RegulatoryAgency.FDA,
        nullable=False,
    )
    application_number: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    submission_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generic_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approval_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    indication_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    zh_indication_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    is_oncology: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    extra_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
