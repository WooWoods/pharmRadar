from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Annotated, Any
from urllib.parse import quote_plus

import httpx
from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from src.config import settings
from src.database import DbDep
from src.drugs import service as drug_service
from src.drugs.constants import ReviewStatus
from src.drugs.dependencies import ValidDrugDep
from src.exceptions import BadRequestException
from src.i18n import DEFAULT_LOCALE, LocaleDep, parse_locale
from src.ingestion import importer as ingestion_importer
from src.ingestion.config import ingestion_settings
from src.intelligence import reporter as intelligence_reporter
from src.intelligence.constants import EvidenceTier
from src.models import utc_now
from src.portal import exporters as portal_exporters
from src.portal import service as portal_service
from src.security.auth import get_optional_admin, require_admin
from src.trials import service as trial_service
from src.trials.dependencies import ValidTrialDep

router = APIRouter(tags=["portal"])
templates = Jinja2Templates(directory="templates")

EXPORT_ROW_LIMIT = 2000


class ExportFormat(StrEnum):
    """Supported tabular export formats."""

    CSV = "csv"
    XLSX = "xlsx"


def _parse_optional_bool(raw: str | None) -> bool | None:
    if raw is None or raw == "":
        return None
    lower = raw.strip().lower()
    if lower in ("true", "1", "yes"):
        return True
    if lower in ("false", "0", "no"):
        return False
    return None


def _base_context(request: Request, active_nav: str, **extra: Any) -> dict[str, Any]:
    is_admin = get_optional_admin(request, request.headers.get("x-admin-token")) is not None
    return {
        "request": request,
        "app_name": settings.APP_NAME,
        "app_version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "active_nav": active_nav,
        "is_admin": is_admin,
        **extra,
    }


def _file_response(
    content: bytes,
    *,
    filename: str,
    media_type: str,
) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def dashboard_page(request: Request, db: DbDep) -> HTMLResponse:
    """Global oncology intelligence dashboard."""
    stats = await portal_service.get_dashboard_stats(db)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context=_base_context(request, "dashboard", stats=stats),
    )


@router.get("/radar", response_class=HTMLResponse, include_in_schema=False)
async def radar_page(
    request: Request,
    db: DbDep,
    event_type: Annotated[str | None, Query(max_length=32)] = None,
    severity: Annotated[str | None, Query(max_length=16)] = None,
    evidence_tier: Annotated[str | None, Query(max_length=16)] = None,
    risk_only: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    """Breakthrough & safety/termination risk radar."""
    risk_flag = bool(_parse_optional_bool(risk_only))
    total, items = await portal_service.list_radar_events_portal(
        db,
        event_type=event_type or None,
        severity=severity or None,
        evidence_tier=evidence_tier or None,
        risk_only=risk_flag,
        limit=limit,
        offset=offset,
    )
    return templates.TemplateResponse(
        request=request,
        name="radar.html",
        context=_base_context(
            request,
            "radar",
            total=total,
            items=items,
            event_type=event_type or "",
            severity=severity or "",
            evidence_tier=evidence_tier or "",
            risk_only=risk_flag,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/drugs", response_class=HTMLResponse, include_in_schema=False)
async def drugs_page(
    request: Request,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    modality: Annotated[str | None, Query(max_length=64)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    target: Annotated[str | None, Query(max_length=64)] = None,
    scope: Annotated[str | None, Query(max_length=32)] = None,
    sort_by: Annotated[str, Query(max_length=32)] = "activity",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    """Oncology drug & pipeline database view."""
    total, items = await portal_service.search_drugs_portal(
        db,
        q=q or None,
        modality=modality or None,
        phase=phase or None,
        target_symbol=target or None,
        scope=scope or None,
        sort_by=sort_by or "activity",
        limit=limit,
        offset=offset,
    )
    return templates.TemplateResponse(
        request=request,
        name="drugs.html",
        context=_base_context(
            request,
            "drugs",
            total=total,
            items=items,
            q=q or "",
            modality=modality or "",
            phase=phase or "",
            target=target or "",
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/drugs/{drug_id}", response_class=HTMLResponse, include_in_schema=False)
async def drug_detail_page(request: Request, drug: ValidDrugDep, db: DbDep) -> HTMLResponse:
    """Single-drug cross-entity dossier page."""
    detail = await drug_service.get_drug_profile(db, drug)
    return templates.TemplateResponse(
        request=request,
        name="drug_detail.html",
        context=_base_context(request, "drugs", detail=detail),
    )


@router.get("/drugs/{drug_id}/export.md", include_in_schema=False)
async def export_drug_markdown(drug: ValidDrugDep, db: DbDep) -> Response:
    """Download a single drug's research dossier as Markdown."""
    detail = await drug_service.get_drug_profile(db, drug)
    md_text = portal_exporters.render_drug_markdown(detail)
    safe_name = f"drug_{detail.id}.md"
    return _file_response(
        md_text.encode("utf-8"),
        filename=safe_name,
        media_type="text/markdown; charset=utf-8",
    )


@router.get("/trials", response_class=HTMLResponse, include_in_schema=False)
async def trials_page(
    request: Request,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    overall_status: Annotated[str | None, Query(max_length=64)] = None,
    has_results: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    """Clinical trial registry tracker view."""
    total, items = await portal_service.search_trials_portal(
        db,
        q=q or None,
        phase=phase or None,
        overall_status=overall_status or None,
        has_results=_parse_optional_bool(has_results),
        limit=limit,
        offset=offset,
    )
    return templates.TemplateResponse(
        request=request,
        name="trials.html",
        context=_base_context(
            request,
            "trials",
            total=total,
            items=items,
            q=q or "",
            phase=phase or "",
            overall_status=overall_status or "",
            has_results=has_results or "",
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/trials/{nct_id}", response_class=HTMLResponse, include_in_schema=False)
async def trial_detail_page(request: Request, trial: ValidTrialDep, db: DbDep) -> HTMLResponse:
    """Clinical trial detail with field diff changelog timeline."""
    detail = await trial_service.get_trial_detail(db, trial)
    return templates.TemplateResponse(
        request=request,
        name="trial_detail.html",
        context=_base_context(request, "trials", detail=detail),
    )


@router.get("/evidence", response_class=HTMLResponse, include_in_schema=False)
async def evidence_page(
    request: Request,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    is_preprint: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    """Medical literature & clinical endpoints view."""
    total, docs = await portal_service.list_evidence_portal(
        db,
        q=q or None,
        is_preprint=_parse_optional_bool(is_preprint),
        limit=limit,
        offset=offset,
    )
    results = await portal_service.list_clinical_results_portal(db, limit=20)
    return templates.TemplateResponse(
        request=request,
        name="evidence.html",
        context=_base_context(
            request,
            "evidence",
            total=total,
            docs=docs,
            results=results,
            q=q or "",
            is_preprint=is_preprint or "",
            limit=limit,
            offset=offset,
        ),
    )


async def get_http_client(request: Request) -> AsyncIterator[httpx.AsyncClient]:
    """Yield lifespan-shared AsyncClient when running under Uvicorn, or a scoped fallback."""
    app_state = getattr(request.state, "app_state", None)
    if app_state is not None:
        yield app_state.http_client
        return
    async with httpx.AsyncClient(
        timeout=ingestion_settings.HTTP_TIMEOUT_SECONDS,
        headers={"User-Agent": ingestion_settings.USER_AGENT},
    ) as client:
        yield client


HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]


@router.get(
    "/admin",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
)
async def admin_page(
    request: Request,
    db: DbDep,
    notice: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    """Ingestion sync log and human-in-the-loop review console."""
    overview = await portal_service.get_admin_overview(db)
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context=_base_context(request, "admin", overview=overview, notice=notice or ""),
    )


@router.post(
    "/admin/reviews/drugs/{drug_id}",
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
)
async def review_drug_action(
    drug_id: int,
    db: DbDep,
    review_status: Annotated[str, Form()],
) -> RedirectResponse:
    """Approve or reject a pending drug entity in the HITL queue."""
    if review_status not in (ReviewStatus.VERIFIED, ReviewStatus.REJECTED):
        raise BadRequestException("review_status must be VERIFIED or REJECTED")
    await portal_service.update_drug_review_status(db, drug_id, ReviewStatus(review_status))
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)


@router.post(
    "/admin/import/article",
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
)
async def import_article_action(
    db: DbDep,
    http_client: HttpClientDep,
    title: Annotated[str, Form(min_length=2, max_length=500)],
    source_name: Annotated[str, Form(min_length=1, max_length=128)] = "公众号人工导入",
    url: Annotated[str | None, Form()] = None,
    evidence_tier: Annotated[EvidenceTier, Form()] = EvidenceTier.L4,
    content: Annotated[str, Form(min_length=5)] = "",
    use_llm: Annotated[str | None, Form()] = None,
) -> RedirectResponse:
    """Manually ingest a WeChat / CDE / conference news snippet via HITL console."""
    res = await ingestion_importer.import_manual_article(
        db,
        title=title,
        source_name=source_name,
        content=content,
        url=url,
        evidence_tier=evidence_tier,
        use_llm=bool(_parse_optional_bool(use_llm)),
        client=http_client,
    )
    portal_service.invalidate_dashboard_cache()
    msg = (
        f"导入成功：doc #{res.doc_id}，匹配药物 {res.matched_drugs} 个"
        if res.created
        else f"已跳过重复文章（doc #{res.doc_id}）"
    )
    return RedirectResponse(
        url=f"/admin?notice={quote_plus(msg)}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/admin/import/rss",
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
)
async def import_rss_action(
    db: DbDep,
    http_client: HttpClientDep,
    feed_url: Annotated[str, Form(min_length=8, max_length=512)],
    source_name: Annotated[str, Form(min_length=1, max_length=128)] = "RSS 订阅源",
    evidence_tier: Annotated[EvidenceTier, Form()] = EvidenceTier.L4,
    oncology_only: Annotated[str | None, Form()] = "true",
) -> RedirectResponse:
    """Ingest oncology-relevant articles from a standard RSS/Atom XML feed."""
    res = await ingestion_importer.sync_rss_feed(
        db,
        http_client,
        feed_url=feed_url.strip(),
        source_name=source_name.strip(),
        evidence_tier=evidence_tier,
        oncology_only=bool(_parse_optional_bool(oncology_only)),
    )
    portal_service.invalidate_dashboard_cache()
    msg = (
        f"RSS 导入完成：解析 {res.items_parsed} 条，肿瘤命中 {res.matched_oncology} 条，"
        f"新增 {res.created} 条，跳过重复 {res.skipped} 条"
    )
    return RedirectResponse(
        url=f"/admin?notice={quote_plus(msg)}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/reports/weekly.md", include_in_schema=False)
async def download_weekly_report(
    db: DbDep,
    days: Annotated[int, Query(ge=1, le=365)] = 7,
    locale: LocaleDep | str = DEFAULT_LOCALE,
) -> Response:
    """Download an automated bilingual Markdown weekly oncology intelligence report."""
    resolved_locale = parse_locale(lang=str(locale))
    report_dt = utc_now().date()
    md_text, _counts = await intelligence_reporter.generate_weekly_report(
        db,
        days=days,
        report_date=report_dt,
        locale=resolved_locale,
    )
    return _file_response(
        md_text.encode("utf-8"),
        filename=f"oncology_weekly_{resolved_locale}_{report_dt.isoformat()}.md",
        media_type="text/markdown; charset=utf-8",
    )


@router.get("/export/drugs", include_in_schema=False)
async def export_drugs(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    q: Annotated[str | None, Query(max_length=128)] = None,
    modality: Annotated[str | None, Query(max_length=64)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    target: Annotated[str | None, Query(max_length=64)] = None,
    ai_pharma_only: Annotated[str | None, Query()] = None,
    scope: Annotated[str | None, Query(max_length=32)] = None,
    sort_by: Annotated[str, Query(max_length=32)] = "activity",
) -> Response:
    """Export filtered drugs list as CSV or Excel (.xlsx)."""
    _total, items = await portal_service.search_drugs_portal(
        db,
        q=q or None,
        modality=modality or None,
        phase=phase or None,
        target_symbol=target or None,
        ai_pharma_only=bool(_parse_optional_bool(ai_pharma_only)),
        scope=scope or None,
        sort_by=sort_by or "activity",
        limit=EXPORT_ROW_LIMIT,
        offset=0,
    )
    headers = [
        "ID",
        "标准名称",
        "通用名(INN)",
        "药物角色",
        "模态",
        "最高阶段",
        "靶点",
        "ChEMBL ID",
        "主研试验数",
        "试验数",
        "复核状态",
    ]
    rows = [
        [
            row["drug"].id,
            row["drug"].canonical_name,
            row["drug"].inn_name,
            row["drug"].drug_role,
            row["drug"].modality,
            row["drug"].highest_phase,
            ", ".join(row["targets"]),
            row["drug"].chembl_id,
            row["primary_trial_count"],
            row["trial_count"],
            row["drug"].review_status,
        ]
        for row in items
    ]
    if format is ExportFormat.XLSX:
        content = await run_in_threadpool(portal_exporters.build_xlsx_bytes, "Drugs", headers, rows)
        return _file_response(
            content,
            filename="oncology_drugs.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    content = portal_exporters.build_csv_bytes(headers, rows)
    return _file_response(
        content, filename="oncology_drugs.csv", media_type="text/csv; charset=utf-8"
    )


@router.get("/export/trials", include_in_schema=False)
async def export_trials(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    q: Annotated[str | None, Query(max_length=128)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    overall_status: Annotated[str | None, Query(max_length=64)] = None,
    has_results: Annotated[str | None, Query()] = None,
) -> Response:
    """Export filtered clinical trials as CSV or Excel (.xlsx)."""
    _total, items = await portal_service.search_trials_portal(
        db,
        q=q or None,
        phase=phase or None,
        overall_status=overall_status or None,
        has_results=_parse_optional_bool(has_results),
        limit=EXPORT_ROW_LIMIT,
        offset=0,
    )
    headers = [
        "NCT编号",
        "试验标题",
        "阶段",
        "招募状态",
        "入组人数",
        "主申办方",
        "已公布结果",
        "最近更新",
    ]
    rows = [
        [
            tr.nct_id,
            tr.brief_title,
            tr.phase,
            tr.overall_status,
            tr.enrollment_count,
            tr.lead_sponsor_name,
            "是" if tr.has_results else "否",
            tr.last_update_posted_date.isoformat() if tr.last_update_posted_date else "",
        ]
        for tr in items
    ]
    if format is ExportFormat.XLSX:
        content = await run_in_threadpool(
            portal_exporters.build_xlsx_bytes, "Trials", headers, rows
        )
        return _file_response(
            content,
            filename="oncology_trials.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    content = portal_exporters.build_csv_bytes(headers, rows)
    return _file_response(
        content, filename="oncology_trials.csv", media_type="text/csv; charset=utf-8"
    )


@router.get("/export/events", include_in_schema=False)
async def export_events(
    db: DbDep,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
    event_type: Annotated[str | None, Query(max_length=32)] = None,
    severity: Annotated[str | None, Query(max_length=16)] = None,
    evidence_tier: Annotated[str | None, Query(max_length=16)] = None,
    risk_only: Annotated[str | None, Query()] = None,
    ai_pharma_only: Annotated[str | None, Query()] = None,
) -> Response:
    """Export filtered R&D radar events as CSV or Excel (.xlsx)."""
    _total, items = await portal_service.list_radar_events_portal(
        db,
        event_type=event_type or None,
        severity=severity or None,
        evidence_tier=evidence_tier or None,
        risk_only=bool(_parse_optional_bool(risk_only)),
        ai_pharma_only=bool(_parse_optional_bool(ai_pharma_only)),
        limit=EXPORT_ROW_LIMIT,
        offset=0,
    )
    headers = [
        "ID",
        "事件日期",
        "重要度",
        "事件类型",
        "证据等级",
        "中文标题",
        "英文标题",
        "出处链接",
    ]
    rows = [
        [
            ev.id,
            ev.event_date.isoformat() if ev.event_date else "",
            ev.severity,
            ev.event_type,
            ev.evidence_tier,
            ev.zh_title or "",
            ev.title,
            ev.source_url or "",
        ]
        for ev in items
    ]
    if format is ExportFormat.XLSX:
        content = await run_in_threadpool(
            portal_exporters.build_xlsx_bytes, "RadarEvents", headers, rows
        )
        return _file_response(
            content,
            filename="oncology_radar_events.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    content = portal_exporters.build_csv_bytes(headers, rows)
    return _file_response(
        content, filename="oncology_radar_events.csv", media_type="text/csv; charset=utf-8"
    )
