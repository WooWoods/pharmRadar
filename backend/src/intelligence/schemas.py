from datetime import date, datetime

from pydantic import Field

from src.models import CustomModel


class RdEventSummary(CustomModel):
    """R&D breakthrough and risk radar event representation."""

    id: int
    event_type: str
    severity: str
    title: str
    en_title: str | None = None
    zh_title: str | None = None
    en_summary: str | None = None
    zh_summary: str | None = None
    display_title: str | None = None
    display_summary: str | None = None
    event_date: date | None = None
    drug_id: int | None = None
    clinical_trial_id: int | None = None
    evidence_doc_id: int | None = None
    evidence_tier: str
    source_url: str | None = None
    review_status: str
    is_ai_pharma: bool = False
    ai_tags: list[str] = Field(default_factory=list)
    updated_at: datetime


class RdEventListResponse(CustomModel):
    """Paginated list response for R&D radar events."""

    total: int
    items: list[RdEventSummary]


class AiddFacetCount(CustomModel):
    """Facet count item for AIDD subtopics or source groups."""

    key: str
    count: int


class AiddPaperOut(CustomModel):
    """Normalized AIDD literature or preprint briefing representation."""

    id: int
    external_id: str
    source_name: str
    source_group: str
    feed_code: str | None = None
    title: str
    en_title: str | None = None
    zh_title: str | None = None
    abstract: str | None = None
    en_summary: str | None = None
    zh_summary: str | None = None
    display_title: str | None = None
    display_summary: str | None = None
    published_at: datetime | None = None
    url: str | None = None
    evidence_tier: str
    is_preprint: bool
    aidd_score: int
    aidd_subtopics: list[str] = Field(default_factory=list)
    ai_tags: list[str] = Field(default_factory=list)
    has_oncology_context: bool = False
    authors: str | None = None
    doi: str | None = None


class AiddPaperListResponse(CustomModel):
    """Paginated AIDD paper list response with corpus facet counts."""

    total: int
    subtopic_counts: list[AiddFacetCount] = Field(default_factory=list)
    source_group_counts: list[AiddFacetCount] = Field(default_factory=list)
    items: list[AiddPaperOut]
