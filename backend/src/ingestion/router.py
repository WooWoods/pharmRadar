from typing import Annotated

from fastapi import APIRouter, Query

from src.database import DbDep
from src.i18n import LocaleDep, pick_localized_text, pick_required_text
from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceTier
from src.ingestion.schemas import DataSourceListResponse, DataSourceSummary

router = APIRouter(prefix="/api/v1/sources", tags=["sources"])


@router.get(
    "",
    summary="List registered data sources",
    description="Filter curated oncology data sources by tier, collection level, or status.",
)
async def list_sources_endpoint(
    db: DbDep,
    locale: LocaleDep,
    tier: Annotated[SourceTier | None, Query()] = None,
    collection_level: Annotated[CollectionLevel | None, Query()] = None,
    is_enabled: Annotated[bool | None, Query()] = None,
) -> DataSourceListResponse:
    total, items = await ingestion_service.list_data_sources(
        db,
        tier=tier.value if tier else None,
        collection_level=collection_level.value if collection_level else None,
        is_enabled=is_enabled,
    )
    return DataSourceListResponse(
        total=total,
        items=[
            DataSourceSummary.model_validate(item).model_copy(
                update={
                    "display_name": pick_required_text(
                        locale,
                        zh=item.name,
                        en=item.en_name,
                        fallback=item.name,
                    ),
                    "display_category": pick_localized_text(
                        locale,
                        zh=item.category,
                        en=item.en_category,
                        fallback=item.category,
                    ),
                    "display_description": pick_localized_text(
                        locale,
                        zh=item.description,
                        en=item.en_description,
                        fallback=item.description,
                    ),
                }
            )
            for item in items
        ],
    )
