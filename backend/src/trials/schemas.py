from datetime import date, datetime
from typing import Any

from src.models import CustomModel


class TrialDrugOut(CustomModel):
    """Linked drug summary inside a trial detail response."""

    drug_id: int
    canonical_name: str
    zh_name: str | None = None
    display_name: str | None = None
    modality: str
    intervention_name: str | None = None
    arm_role: str | None = None
    study_role: str | None = None


class TrialChangelogOut(CustomModel):
    """Audit log entry for a tracked clinical trial field change."""

    id: int
    field_name: str
    old_value: str | None = None
    new_value: str | None = None
    detected_at: datetime


class TrialEvidenceOut(CustomModel):
    """Linked literature / disclosure evidence inside a trial detail response."""

    id: int
    doc_type: str
    source_name: str
    external_id: str
    title: str
    en_title: str | None = None
    zh_title: str | None = None
    display_title: str | None = None
    published_at: datetime | None = None
    url: str | None = None
    evidence_tier: str
    is_preprint: bool


class TrialSummary(CustomModel):
    """Concise clinical trial representation for listing endpoints."""

    id: int
    nct_id: str
    registry_name: str
    brief_title: str
    zh_brief_title: str | None = None
    display_title: str | None = None
    phase: str | None = None
    overall_status: str | None = None
    enrollment_count: int | None = None
    last_update_posted_date: date | None = None
    has_results: bool
    lead_sponsor_name: str | None = None
    updated_at: datetime


class TrialDetail(TrialSummary):
    """Full clinical trial detail with linked drugs, changelogs, and evidence."""

    official_title: str | None = None
    study_type: str | None = None
    start_date: date | None = None
    primary_completion_date: date | None = None
    completion_date: date | None = None
    organization_id: int | None = None
    conditions_json: list[str] | None = None
    interventions_json: list[dict[str, Any]] | None = None
    primary_outcomes_json: list[dict[str, Any]] | None = None
    locations_json: list[dict[str, Any]] | None = None
    created_at: datetime
    drugs: list[TrialDrugOut] = []
    changelogs: list[TrialChangelogOut] = []
    evidence_docs: list[TrialEvidenceOut] = []


class TrialListResponse(CustomModel):
    """Paginated list response for clinical trials."""

    total: int
    items: list[TrialSummary]
