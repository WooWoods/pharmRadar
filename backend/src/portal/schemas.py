from datetime import datetime
from typing import Literal

from pydantic import Field

from src.drugs.schemas import DrugSummary
from src.ingestion.schemas import DataSourceSummary
from src.intelligence.constants import EvidenceTier
from src.intelligence.schemas import RdEventSummary
from src.models import CustomModel


class ChartItem(CustomModel):
    """Name-value pair for frontend ECharts distributions."""

    name: str
    value: int


class DashboardCounts(CustomModel):
    """Top-level KPI summary counters."""

    drug_count: int
    target_count: int
    trial_count: int
    event_count: int
    approval_count: int
    evidence_count: int
    result_count: int
    pending_review_count: int


class SourceHealthItem(CustomModel):
    """Operational sync status summary for an active data source."""

    code: str
    name: str
    en_name: str | None = None
    display_name: str | None = None
    tier: str
    collection_level: str
    last_synced_at: datetime | None = None
    latest_status: str
    latest_fetched: int


class DashboardOverviewResponse(CustomModel):
    """Aggregated overview metrics, distributions, recent events, and source health."""

    counts: DashboardCounts
    phase_dist: list[ChartItem]
    modality_dist: list[ChartItem]
    top_targets: list[ChartItem]
    event_type_dist: list[ChartItem]
    recent_events: list[RdEventSummary]
    source_health: list[SourceHealthItem]


class EvidenceDocOut(CustomModel):
    """Literature, preprint, or regulatory/news evidence document."""

    id: int
    doc_type: str
    source_name: str
    external_id: str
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
    created_at: datetime


class EvidenceListResponse(CustomModel):
    """Paginated evidence document search response."""

    total: int
    items: list[EvidenceDocOut]


class ClinicalResultOut(CustomModel):
    """Structured clinical efficacy or safety endpoint record."""

    id: int
    clinical_trial_id: int
    nct_id: str
    endpoint_type: str
    endpoint_title: str
    arm_group: str | None = None
    population_desc: str | None = None
    metric_value: str | None = None
    unit: str | None = None
    hazard_ratio: str | None = None
    p_value: str | None = None
    time_frame: str | None = None
    evidence_doc_id: int | None = None
    raw_excerpt: str | None = None
    created_at: datetime


class ClinicalResultListResponse(CustomModel):
    """Recent clinical endpoint readouts."""

    items: list[ClinicalResultOut]


class SyncRunOut(CustomModel):
    """Execution log for a data source synchronization job."""

    id: int
    data_source_id: int
    source_name: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    records_fetched: int
    records_inserted: int
    records_updated: int
    events_generated: int
    error_message: str | None = None


class AdminOverviewResponse(CustomModel):
    """Admin console overview: sources, recent sync runs, and HITL pending drugs."""

    sources: list[DataSourceSummary]
    runs: list[SyncRunOut]
    pending_drugs: list[DrugSummary]


class DrugReviewUpdateRequest(CustomModel):
    """Payload for human-in-the-loop drug review verification."""

    review_status: Literal["VERIFIED", "REJECTED"]


class DrugTranslationUpdateRequest(CustomModel):
    """Payload for admin manual translation lock on a drug entity."""

    zh_name: str | None = Field(default=None, max_length=255)
    zh_description: str | None = Field(default=None, max_length=4000)


class RdEventTranslationUpdateRequest(CustomModel):
    """Payload for admin manual translation lock on an R&D radar event."""

    zh_title: str | None = Field(default=None, max_length=500)
    zh_summary: str | None = Field(default=None, max_length=4000)
    en_title: str | None = Field(default=None, max_length=500)
    en_summary: str | None = Field(default=None, max_length=4000)


class ManualArticleImportRequest(CustomModel):
    """Payload for manually importing a WeChat/CDE/conference article."""

    title: str = Field(min_length=2, max_length=500)
    source_name: str = Field(default="公众号人工导入", min_length=1, max_length=128)
    url: str | None = Field(default=None, max_length=512)
    evidence_tier: EvidenceTier = EvidenceTier.L4
    content: str = Field(min_length=5)
    use_llm: bool = False


class ManualArticleImportResponse(CustomModel):
    """Result summary for manual article ingestion."""

    created: bool
    doc_id: int
    event_created: bool
    matched_drugs: int
    endpoints_inserted: int


class RssImportRequest(CustomModel):
    """Payload for syncing an RSS/Atom XML feed."""

    feed_url: str = Field(min_length=8, max_length=512)
    source_name: str = Field(default="RSS 订阅源", min_length=1, max_length=128)
    evidence_tier: EvidenceTier = EvidenceTier.L4
    oncology_only: bool = True


class RssImportResponse(CustomModel):
    """Result summary for RSS/Atom feed synchronization."""

    items_parsed: int
    matched_oncology: int
    created: int
    skipped: int
