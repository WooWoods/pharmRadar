from datetime import datetime

from src.models import CustomModel


class DataSourceSummary(CustomModel):
    """Registered data source representation."""

    id: int
    code: str
    name: str
    en_name: str | None = None
    display_name: str | None = None
    category: str | None = None
    en_category: str | None = None
    display_category: str | None = None
    source_kind: str
    collection_level: str
    tier: str
    operator: str | None = None
    url: str | None = None
    access_policy: str | None = None
    description: str | None = None
    en_description: str | None = None
    display_description: str | None = None
    is_enabled: bool
    last_synced_at: datetime | None = None


class DataSourceListResponse(CustomModel):
    """Filtered list of registered data sources."""

    total: int
    items: list[DataSourceSummary]
