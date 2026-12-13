from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import desc, func, select

from src.approvals.constants import RegulatoryAgency
from src.approvals.models import RegulatoryApproval
from src.approvals.schemas import ApprovalListResponse, ApprovalSummary
from src.database import DbDep
from src.i18n import LocaleDep, pick_localized_text
from src.intelligence.translator import lazy_translation_queue

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


@router.get(
    "",
    summary="List regulatory drug approvals",
    description="Filter FDA/EMA/NMPA oncology drug approvals by agency or drug_id.",
)
async def list_approvals_endpoint(
    db: DbDep,
    locale: LocaleDep,
    agency: Annotated[RegulatoryAgency | None, Query()] = None,
    drug_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApprovalListResponse:
    stmt = select(RegulatoryApproval)
    if agency is not None:
        stmt = stmt.where(RegulatoryApproval.agency == agency.value)
    if drug_id is not None:
        stmt = stmt.where(RegulatoryApproval.drug_id == drug_id)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(count_stmt)).scalar_one())
    items = list(
        (
            await db.execute(
                stmt.order_by(
                    desc(RegulatoryApproval.approval_date),
                    desc(RegulatoryApproval.id),
                )
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    for item in items:
        if (
            locale == "zh"
            and item.indication_summary
            and not (item.zh_indication_summary or "").strip()
        ):
            lazy_translation_queue.enqueue("regulatory_approval", item.id, "zh")
    return ApprovalListResponse(
        total=total,
        items=[
            ApprovalSummary.model_validate(item).model_copy(
                update={
                    "display_indication_summary": pick_localized_text(
                        locale,
                        zh=item.zh_indication_summary,
                        en=item.indication_summary,
                        fallback=item.indication_summary,
                    )
                }
            )
            for item in items
        ],
    )
