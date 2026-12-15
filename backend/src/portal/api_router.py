from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response

from src.database import DbDep
from src.drugs.constants import DrugScope, DrugSortBy, ReviewStatus
from src.drugs.dependencies import ValidDrugDep
from src.drugs.schemas import DrugSummary
from src.exceptions import ErrorResponse
from src.i18n import LocaleDep, pick_localized_text, pick_required_text
from src.ingestion import importer as ingestion_importer
from src.ingestion.schemas import DataSourceSummary
from src.intelligence.schemas import RdEventSummary
from src.intelligence.translator import lazy_translation_queue
from src.portal import router as portal_router
from src.portal import service as portal_service
from src.portal.router import ExportFormat, HttpClientDep
from src.portal.schemas import (
    AdminOverviewResponse,
    ClinicalResultListResponse,
    ClinicalResultOut,
    DashboardOverviewResponse,
    DrugReviewUpdateRequest,
    DrugTranslationUpdateRequest,
    EvidenceDocOut,
    EvidenceListResponse,
    ManualArticleImportRequest,
    ManualArticleImportResponse,
    RdEventTranslationUpdateRequest,
    RssImportRequest,
    RssImportResponse,
    SyncRunOut,
)
from src.security.auth import require_admin

router = APIRouter(prefix="/api/v1")


@router.get(
    "/dashboard/overview",
    tags=["dashboard"],
    summary="Get global oncology dashboard overview",
    description="Aggregated KPI counters, modality/phase/target distributions, and source health.",
)
async def get_dashboard_overview_endpoint(
    db: DbDep,
    locale: LocaleDep,
) -> DashboardOverviewResponse:
    stats = await portal_service.get_dashboard_stats(db)
    resp = DashboardOverviewResponse.model_validate(stats)
    localized_events = [
        ev.model_copy(
            update={
                "display_title": pick_required_text(
                    locale,
                    zh=ev.zh_title,
                    en=ev.en_title,
                    fallback=ev.title,
                ),
                "display_summary": pick_localized_text(
                    locale,
                    zh=ev.zh_summary,
                    en=ev.en_summary,
                    fallback=ev.zh_summary,
                ),
            }
        )
        for ev in resp.recent_events
    ]
    localized_sources = [
        src.model_copy(
            update={
                "display_name": pick_required_text(
                    locale,
                    zh=src.name,
                    en=src.en_name,
                    fallback=src.name,
                )
            }
        )
        for src in resp.source_health
    ]
    return resp.model_copy(
        update={
            "recent_events": localized_events,
            "source_health": localized_sources,
        }
    )


@router.get(
    "/evidence",
    tags=["evidence"],
    summary="List or search evidence documents",
    description="Search PubMed, preprint, regulatory, and imported disclosure docs via FTS5.",
)
async def list_evidence_endpoint(
    db: DbDep,
    locale: LocaleDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    doc_type: Annotated[str | None, Query(max_length=32)] = None,
    is_preprint: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EvidenceListResponse:
    total, docs = await portal_service.list_evidence_portal(
        db,
        q=q,
        doc_type=doc_type,
        is_preprint=is_preprint,
        limit=limit,
        offset=offset,
    )
    for doc in docs:
        if locale == "en" and not (doc.en_title or "").strip():
            lazy_translation_queue.enqueue("evidence_doc", doc.id, "en")
        elif locale == "zh" and not (doc.zh_title or "").strip():
            lazy_translation_queue.enqueue("evidence_doc", doc.id, "zh")
    return EvidenceListResponse(
        total=total,
        items=[
            EvidenceDocOut.model_validate(doc).model_copy(
                update={
                    "display_title": pick_required_text(
                        locale,
                        zh=doc.zh_title,
                        en=doc.en_title,
                        fallback=doc.title,
                    ),
                    "display_summary": pick_localized_text(
                        locale,
                        zh=doc.zh_summary,
                        en=doc.en_summary,
                        fallback=doc.abstract,
                    ),
                }
            )
            for doc in docs
        ],
    )


@router.get(
    "/evidence/clinical-results",
    tags=["evidence"],
    summary="List recent structured clinical endpoint readouts",
    description="Return recent structured efficacy/safety endpoint records paired with NCT IDs.",
)
async def list_clinical_results_endpoint(
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ClinicalResultListResponse:
    rows = await portal_service.list_clinical_results_portal(db, limit=limit)
    items = [
        ClinicalResultOut(
            id=res.id,
            clinical_trial_id=res.clinical_trial_id,
            nct_id=nct_id,
            endpoint_type=res.endpoint_type,
            endpoint_title=res.endpoint_title,
            arm_group=res.arm_group,
            population_desc=res.population_desc,
            metric_value=res.metric_value,
            unit=res.unit,
            hazard_ratio=res.hazard_ratio,
            p_value=res.p_value,
            time_frame=res.time_frame,
            evidence_doc_id=res.evidence_doc_id,
            raw_excerpt=res.raw_excerpt,
            created_at=res.created_at,
        )
        for res, nct_id in rows
    ]
    return ClinicalResultListResponse(items=items)


@router.get(
    "/admin/overview",
    tags=["admin"],
    summary="Get admin ingestion and review overview",
    description="Return registered sources, recent sync runs, and pending drug review queue.",
    dependencies=[Depends(require_admin)],
)
async def get_admin_overview_endpoint(
    db: DbDep,
    locale: LocaleDep,
) -> AdminOverviewResponse:
    overview = await portal_service.get_admin_overview(db)
    runs_out = [
        SyncRunOut(
            id=entry["run"].id,
            data_source_id=entry["run"].data_source_id,
            source_name=entry["source_name"],
            status=entry["run"].status,
            started_at=entry["run"].started_at,
            finished_at=entry["run"].finished_at,
            records_fetched=entry["run"].records_fetched,
            records_inserted=entry["run"].records_inserted,
            records_updated=entry["run"].records_updated,
            events_generated=entry["run"].events_generated,
            error_message=entry["run"].error_message,
        )
        for entry in overview["runs"]
    ]
    return AdminOverviewResponse(
        sources=[
            DataSourceSummary.model_validate(src).model_copy(
                update={
                    "display_name": pick_required_text(
                        locale,
                        zh=src.name,
                        en=src.en_name,
                        fallback=src.name,
                    ),
                    "display_category": pick_localized_text(
                        locale,
                        zh=src.category,
                        en=src.en_category,
                        fallback=src.category,
                    ),
                    "display_description": pick_localized_text(
                        locale,
                        zh=src.description,
                        en=src.en_description,
                        fallback=src.description,
                    ),
                }
            )
            for src in overview["sources"]
        ],
        runs=runs_out,
        pending_drugs=[
            DrugSummary.model_validate(drug).model_copy(
                update={
                    "display_name": pick_required_text(
                        locale,
                        zh=drug.zh_name,
                        en=drug.canonical_name,
                        fallback=drug.canonical_name,
                    )
                }
            )
            for drug in overview["pending_drugs"]
        ],
    )


@router.patch(
    "/admin/reviews/drugs/{drug_id}",
    tags=["admin"],
    summary="Update drug HITL review status",
    description="Approve (VERIFIED) or reject (REJECTED) a pending drug entity.",
    dependencies=[Depends(require_admin)],
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Drug not found"},
    },
)
async def update_drug_review_endpoint(
    drug_id: int,
    payload: DrugReviewUpdateRequest,
    db: DbDep,
) -> DrugSummary:
    drug = await portal_service.update_drug_review_status(
        db,
        drug_id,
        ReviewStatus(payload.review_status),
    )
    return DrugSummary.model_validate(drug)


@router.patch(
    "/admin/translations/drugs/{drug_id}",
    tags=["admin"],
    summary="Override and lock drug translation (ADMIN)",
    dependencies=[Depends(require_admin)],
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Drug not found"},
    },
)
async def update_drug_translation_endpoint(
    drug_id: int,
    payload: DrugTranslationUpdateRequest,
    db: DbDep,
    locale: LocaleDep,
) -> DrugSummary:
    drug = await portal_service.update_drug_translation(
        db,
        drug_id,
        zh_name=payload.zh_name,
        zh_description=payload.zh_description,
        fields_set=set(payload.model_fields_set),
    )
    return DrugSummary.model_validate(drug).model_copy(
        update={
            "display_name": pick_required_text(
                locale,
                zh=drug.zh_name,
                en=drug.canonical_name,
                fallback=drug.canonical_name,
            )
        }
    )


@router.patch(
    "/admin/translations/events/{event_id}",
    tags=["admin"],
    summary="Override and lock radar event translation (ADMIN)",
    dependencies=[Depends(require_admin)],
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Event not found"},
    },
)
async def update_event_translation_endpoint(
    event_id: int,
    payload: RdEventTranslationUpdateRequest,
    db: DbDep,
    locale: LocaleDep,
) -> RdEventSummary:
    event = await portal_service.update_event_translation(
        db,
        event_id,
        zh_title=payload.zh_title,
        zh_summary=payload.zh_summary,
        en_title=payload.en_title,
        en_summary=payload.en_summary,
        fields_set=set(payload.model_fields_set),
    )
    return RdEventSummary.model_validate(event).model_copy(
        update={
            "display_title": pick_required_text(
                locale,
                zh=event.zh_title,
                en=event.en_title,
                fallback=event.title,
            ),
            "display_summary": pick_localized_text(
                locale,
                zh=event.zh_summary,
                en=event.en_summary,
                fallback=event.zh_summary,
            ),
        }
    )


@router.post(
    "/admin/import/article",
    tags=["admin"],
    summary="Import a manual intelligence article",
    description="Manually ingest a WeChat / CDE / conference snippet with drug matching.",
    dependencies=[Depends(require_admin)],
)
async def import_article_endpoint(
    payload: ManualArticleImportRequest,
    db: DbDep,
    http_client: HttpClientDep,
) -> ManualArticleImportResponse:
    res = await ingestion_importer.import_manual_article(
        db,
        title=payload.title,
        source_name=payload.source_name,
        content=payload.content,
        url=payload.url,
        evidence_tier=payload.evidence_tier,
        use_llm=payload.use_llm,
        client=http_client,
    )
    portal_service.invalidate_dashboard_cache()
    return ManualArticleImportResponse(
        created=res.created,
        doc_id=res.doc_id,
        event_created=res.event_created,
        matched_drugs=res.matched_drugs,
        endpoints_inserted=res.endpoints_inserted,
    )


@router.post(
    "/admin/import/rss",
    tags=["admin"],
    summary="Synchronize an RSS/Atom XML feed",
    description="Fetch and ingest oncology articles from a standard RSS or Atom feed URL.",
    dependencies=[Depends(require_admin)],
)
async def import_rss_endpoint(
    payload: RssImportRequest,
    db: DbDep,
    http_client: HttpClientDep,
) -> RssImportResponse:
    res = await ingestion_importer.sync_rss_feed(
        db,
        http_client,
        feed_url=payload.feed_url.strip(),
        source_name=payload.source_name.strip(),
        evidence_tier=payload.evidence_tier,
        oncology_only=payload.oncology_only,
    )
    portal_service.invalidate_dashboard_cache()
    return RssImportResponse(
        items_parsed=res.items_parsed,
        matched_oncology=res.matched_oncology,
        created=res.created,
        skipped=res.skipped,
    )


@router.get(
    "/exports/drugs",
    tags=["exports"],
    summary="Export filtered drugs as CSV or XLSX",
)
async def export_drugs_api(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    q: Annotated[str | None, Query(max_length=128)] = None,
    modality: Annotated[str | None, Query(max_length=64)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    target: Annotated[str | None, Query(max_length=64)] = None,
    ai_pharma_only: Annotated[bool, Query()] = False,
    scope: Annotated[DrugScope | None, Query()] = None,
    sort_by: Annotated[DrugSortBy, Query()] = DrugSortBy.ACTIVITY,
) -> Response:
    return await portal_router.export_drugs(
        db=db,
        format=format,
        q=q,
        modality=modality,
        phase=phase,
        target=target,
        ai_pharma_only="true" if ai_pharma_only else None,
        scope=scope.value if scope else None,
        sort_by=sort_by.value,
    )


@router.get(
    "/exports/trials",
    tags=["exports"],
    summary="Export filtered clinical trials as CSV or XLSX",
)
async def export_trials_api(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    q: Annotated[str | None, Query(max_length=128)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    overall_status: Annotated[str | None, Query(max_length=64)] = None,
    has_results: Annotated[bool | None, Query()] = None,
) -> Response:
    has_results_raw = "true" if has_results is True else ("false" if has_results is False else None)
    return await portal_router.export_trials(
        db=db,
        format=format,
        q=q,
        phase=phase,
        overall_status=overall_status,
        has_results=has_results_raw,
    )


@router.get(
    "/exports/events",
    tags=["exports"],
    summary="Export filtered R&D radar events as CSV or XLSX",
)
async def export_events_api(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    event_type: Annotated[str | None, Query(max_length=32)] = None,
    severity: Annotated[str | None, Query(max_length=16)] = None,
    evidence_tier: Annotated[str | None, Query(max_length=16)] = None,
    risk_only: Annotated[bool, Query()] = False,
    ai_pharma_only: Annotated[bool, Query()] = False,
) -> Response:
    return await portal_router.export_events(
        db=db,
        format=format,
        event_type=event_type,
        severity=severity,
        evidence_tier=evidence_tier,
        risk_only="true" if risk_only else None,
        ai_pharma_only="true" if ai_pharma_only else None,
    )


@router.get(
    "/drugs/{drug_id}/export.md",
    tags=["exports"],
    summary="Export single drug research dossier as Markdown",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Drug not found"},
    },
)
async def export_drug_markdown_api(drug: ValidDrugDep, db: DbDep) -> Response:
    return await portal_router.export_drug_markdown(drug=drug, db=db)


@router.get(
    "/reports/weekly.md",
    tags=["exports"],
    summary="Download automated bilingual weekly oncology intelligence report",
)
async def download_weekly_report_api(
    db: DbDep,
    locale: LocaleDep,
    days: Annotated[int, Query(ge=1, le=365)] = 7,
) -> Response:
    return await portal_router.download_weekly_report(db=db, days=days, locale=locale)
