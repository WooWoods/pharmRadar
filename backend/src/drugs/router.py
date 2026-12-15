from typing import Annotated

from fastapi import APIRouter, Query, status

from src.database import DbDep
from src.drugs import service as drug_service
from src.drugs.constants import DrugScope, DrugSortBy, ReviewStatus
from src.drugs.dependencies import ValidDrugDep
from src.drugs.schemas import DrugDetail, DrugListResponse, DrugSummary, TargetListResponse
from src.exceptions import ErrorResponse
from src.i18n import LocaleDep, pick_required_text
from src.portal import service as portal_service

router = APIRouter(prefix="/api/v1/drugs", tags=["drugs"])
targets_router = APIRouter(prefix="/api/v1/targets", tags=["targets"])


@router.get(
    "",
    summary="List or search oncology drugs",
    description="Search drug master records with FTS5, alias resolution, and faceted filters.",
)
async def list_drugs_endpoint(
    db: DbDep,
    locale: LocaleDep,
    q: Annotated[str | None, Query(max_length=128, description="Full-text search query")] = None,
    modality: Annotated[str | None, Query(max_length=64)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    target: Annotated[str | None, Query(max_length=64)] = None,
    review_status: Annotated[ReviewStatus | None, Query()] = None,
    ai_pharma_only: Annotated[bool, Query()] = False,
    scope: Annotated[DrugScope | None, Query()] = None,
    sort_by: Annotated[DrugSortBy, Query()] = DrugSortBy.ACTIVITY,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DrugListResponse:
    total, rows = await portal_service.search_drugs_portal(
        db,
        q=q,
        modality=modality,
        phase=phase,
        target_symbol=target,
        review_status=review_status.value if review_status else None,
        ai_pharma_only=ai_pharma_only,
        scope=scope.value if scope else None,
        sort_by=sort_by.value,
        limit=limit,
        offset=offset,
    )
    items = [
        DrugSummary.model_validate(row["drug"]).model_copy(
            update={
                "display_name": pick_required_text(
                    locale,
                    zh=row["drug"].zh_name,
                    en=row["drug"].canonical_name,
                    fallback=row["drug"].canonical_name,
                ),
                "trial_count": row["trial_count"],
                "primary_trial_count": row["primary_trial_count"],
                "recent_trial_count": row["recent_trial_count"],
                "recent_event_count": row["recent_event_count"],
                "latest_activity_date": row["latest_activity_date"],
                "targets": row["targets"],
                "is_ai_pharma": row["is_ai_pharma"],
                "ai_tags": row["ai_tags"],
            }
        )
        for row in rows
    ]
    return DrugListResponse(total=total, items=items)


@router.get(
    "/{drug_id}",
    summary="Get full cross-entity drug profile",
    description="Returns drug metadata, targets, aliases, FDA approvals, trials, and literature.",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Drug not found"},
    },
)
async def get_drug_detail_endpoint(
    drug: ValidDrugDep,
    db: DbDep,
    locale: LocaleDep,
) -> DrugDetail:
    return await drug_service.get_drug_profile(db, drug, locale=locale)


@targets_router.get(
    "",
    summary="List targets with Open Targets & TTD context",
    description="Search molecular targets enriched with Open Targets tractability and TTD stages.",
)
async def list_targets_endpoint(
    db: DbDep,
    q: Annotated[
        str | None,
        Query(max_length=128, description="Symbol, name, UniProt, or Ensembl filter"),
    ] = None,
    tractability: Annotated[
        str | None,
        Query(max_length=8, description="Modality filter: SM, AB, PR, OC"),
    ] = None,
    ttd_status: Annotated[
        str | None,
        Query(max_length=64, description="TTD highest development stage filter"),
    ] = None,
    enriched_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TargetListResponse:
    total, items = await drug_service.list_targets_with_context(
        db,
        q=q,
        tractability=tractability,
        ttd_status=ttd_status,
        enriched_only=enriched_only,
        limit=limit,
        offset=offset,
    )
    return TargetListResponse(total=total, items=items)
