from typing import Annotated

from fastapi import APIRouter, Query, status

from src.database import DbDep
from src.exceptions import ErrorResponse
from src.i18n import LocaleDep, pick_required_text
from src.intelligence.translator import lazy_translation_queue
from src.portal import service as portal_service
from src.trials import service as trial_service
from src.trials.dependencies import ValidTrialDep
from src.trials.schemas import TrialDetail, TrialListResponse, TrialSummary

router = APIRouter(prefix="/api/v1/trials", tags=["trials"])


@router.get(
    "",
    summary="List clinical trials",
    description="Search and filter oncology clinical trials stored in the registry database.",
)
async def list_trials_endpoint(
    db: DbDep,
    locale: LocaleDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    overall_status: Annotated[str | None, Query(max_length=64)] = None,
    has_results: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TrialListResponse:
    total, items = await portal_service.search_trials_portal(
        db,
        q=q,
        phase=phase,
        overall_status=overall_status,
        has_results=has_results,
        limit=limit,
        offset=offset,
    )
    for item in items:
        if locale == "zh" and not (item.zh_brief_title or "").strip():
            lazy_translation_queue.enqueue("clinical_trial", item.id, "zh")
    return TrialListResponse(
        total=total,
        items=[
            TrialSummary.model_validate(item).model_copy(
                update={
                    "display_title": pick_required_text(
                        locale,
                        zh=item.zh_brief_title,
                        en=item.brief_title,
                        fallback=item.brief_title,
                    )
                }
            )
            for item in items
        ],
    )


@router.get(
    "/{nct_id}",
    summary="Get clinical trial detail by NCT ID",
    description="Returns trial metadata, linked drugs, field changelogs, and linked literature.",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Trial not found"},
    },
)
async def get_trial_detail_endpoint(
    trial: ValidTrialDep,
    db: DbDep,
    locale: LocaleDep,
) -> TrialDetail:
    return await trial_service.get_trial_detail(db, trial, locale=locale)
