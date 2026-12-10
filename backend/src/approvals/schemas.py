from datetime import date, datetime

from src.models import CustomModel


class ApprovalSummary(CustomModel):
    """Concise regulatory approval representation."""

    id: int
    drug_id: int | None = None
    agency: str
    application_number: str
    submission_number: str | None = None
    brand_name: str | None = None
    generic_name: str | None = None
    approval_type: str | None = None
    indication_summary: str | None = None
    zh_indication_summary: str | None = None
    display_indication_summary: str | None = None
    approval_date: date | None = None
    source_url: str | None = None
    updated_at: datetime


class ApprovalListResponse(CustomModel):
    """Paginated list response for regulatory approvals."""

    total: int
    items: list[ApprovalSummary]
