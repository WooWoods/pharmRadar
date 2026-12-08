import asyncio
import hashlib
import html
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import EntityType, ReviewStatus
from src.drugs.models import EntityAlias, Organization
from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.http import RETRYABLE_STATUS_CODES, request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_cninfo_targets,
    load_pharma_watchlist,
    normalize_cn_stock_code,
    upsert_watchlist_organizations,
)
from src.intelligence.ai_pharma import classify_ai_pharma_signal
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "cninfo"
CNINFO_STOCKLIST_URL = "https://www.cninfo.com.cn/new/data/szse_stock.json"
CNINFO_QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_STATIC_BASE_URL = "https://static.cninfo.com.cn"
CNINFO_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.cninfo.com.cn/",
    "Origin": "https://www.cninfo.com.cn",
}

ProgressCallback = Callable[[str], None]

CNINFO_CATEGORY_PRESETS: dict[str, str] = {
    "announcements": "",
    "all": "",
    "annual": "category_ndbg_szsh",
    "interim": "category_bndbg_szsh",
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")

_HARD_RD_KEYWORDS: tuple[str, ...] = (
    "临床试验",
    "药物临床",
    "突破性治疗",
    "批准通知书",
    "获批",
    "批准上市",
    "上市许可",
    "上市申请",
    "受理通知书",
    "许可协议",
    "对外授权",
    "授权许可",
    "nda",
    "bla",
    "ind",
    "fda",
    "nmpa",
    "cde",
    "chmp",
)

_POSITIVE_RD_KEYWORDS: tuple[str, ...] = (
    "临床试验",
    "药物临床",
    "临床",
    "获批",
    "批准通知书",
    "批准",
    "上市许可",
    "上市申请",
    "受理通知书",
    "补充申请",
    "新药",
    "适应症",
    "突破性治疗",
    "优先审评",
    "附条件批准",
    "孤儿药",
    "快速通道",
    "fda",
    "nmpa",
    "ema",
    "cde",
    "chmp",
    "ind",
    "nda",
    "bla",
    "i期",
    "ii期",
    "iii期",
    "1期",
    "2期",
    "3期",
    "医保目录",
    "许可协议",
    "授权许可",
    "对外授权",
    "战略合作",
    "合作开发",
    "里程碑",
    "首付款",
    "收购",
    "管线",
    "肿瘤",
    "抗癌",
    "adc",
    "双抗",
    "单抗",
    "car-t",
    "pd-1",
    "pd-l1",
    "研发进展",
)

_BOILERPLATE_KEYWORDS: tuple[str, ...] = (
    "法律意见书",
    "股东大会",
    "股东会",
    "董事会决议",
    "监事会决议",
    "独立董事",
    "保荐机构",
    "核查意见",
    "持续督导",
    "募集资金",
    "现金管理",
    "理财产品",
    "对外担保",
    "质押",
    "解质",
    "减持",
    "增持",
    "回购",
    "可转债",
    "转股",
    "权益分派",
    "分红",
    "利润分配",
    "关联交易",
    "续聘",
    "会计师",
    "审计报告",
    "内部控制",
    "社会责任",
    "esg",
    "公司章程",
    "投资者关系",
    "业绩说明会",
    "业绩电话会议",
    "经营业绩预测",
    "业绩预告",
    "业绩快报",
    "异常波动",
    "限售股",
    "股权激励",
    "限制性股票",
    "股票期权",
    "辞职",
    "选举",
    "聘任",
)

_APPROVAL_TERMS: tuple[str, ...] = (
    "获批",
    "批准上市",
    "批准",
    "附条件批准",
    "上市许可",
    "注册批件",
    "医保目录",
    "chmp",
)
_TERMINATION_TERMS: tuple[str, ...] = (
    "终止",
    "暂停",
    "撤回",
    "临床搁置",
    "terminat",
    "clinical hold",
    "withdraw",
)
_BD_TERMS: tuple[str, ...] = (
    "许可协议",
    "授权许可",
    "对外授权",
    "战略合作",
    "合作开发",
    "里程碑",
    "首付款",
    "收购",
    "license",
    "collaboration",
)
_READOUT_TERMS: tuple[str, ...] = (
    "临床试验",
    "药物临床",
    "突破性治疗",
    "优先审评",
    "研发进展",
    "i期",
    "ii期",
    "iii期",
    "readout",
    "data",
)


@dataclass(slots=True)
class CninfoSummary:
    """Outcome summary for a CNINFO A-share pharma announcement sync run."""

    status: SyncStatus
    run_id: int
    window_from: date
    window_to: date | None
    companies_checked: int = 0
    companies_failed: int = 0
    filings_fetched: int = 0
    filings_matched: int = 0
    filings_inserted: int = 0
    events_generated: int = 0
    errors: list[str] = field(default_factory=list)


async def ensure_cninfo_source(session: AsyncSession) -> DataSource:
    """Idempotently register the cninfo DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="巨潮资讯 CNINFO (A股药企公告)",
        category="企业公开披露",
        source_kind=SourceKind.DISCLOSURE,
        collection_level=CollectionLevel.L1,
        tier=SourceTier.P0,
        operator="CNINFO / 深交所信息公司",
        url="https://www.cninfo.com.cn/",
        access_policy="公开 JSON 公告检索 (按 watchlist 定向限速采集)",
        description=(
            "覆盖 A 股科创板/主板头部创新药企（恒瑞医药、百济神州、荣昌生物、"
            "君实生物、迪哲医药、百利天恒等）的研发进展、获批上市与 BD 授权公告"
        ),
        is_enabled=True,
        extra_meta={"origin": "builtin_watchlist"},
    )
    session.add(source)
    await session.flush()
    return source


def _cninfo_fingerprint(external_id: str) -> str:
    return hashlib.sha256(f"CNINFO_FILING|{external_id}".encode()).hexdigest()


def _infer_cninfo_column(raw_cn_code: str) -> str:
    upper = raw_cn_code.strip().upper()
    if upper.endswith(".SZ"):
        return "szse"
    if upper.endswith(".SH"):
        return "sse"
    if upper.endswith(".BJ"):
        return "bj"
    digits = normalize_cn_stock_code(upper)
    if digits.startswith(("0", "3")):
        return "szse"
    if digits.startswith("6"):
        return "sse"
    if digits.startswith(("4", "8", "9")):
        return "bj"
    return "szse"


def _resolve_cninfo_category(category: str) -> str:
    key = category.strip().lower()
    if key not in CNINFO_CATEGORY_PRESETS:
        valid = ", ".join(sorted(CNINFO_CATEGORY_PRESETS))
        raise ValueError(f"Unsupported CNINFO category '{category}'. Expected one of: {valid}.")
    return CNINFO_CATEGORY_PRESETS[key]


def _clean_cninfo_text(raw: Any) -> str:
    text = _HTML_TAG_RE.sub("", str(raw or ""))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _parse_cninfo_timestamp(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        ts = float(raw) / 1000.0 if abs(float(raw)) > 1e11 else float(raw)
        return datetime.fromtimestamp(ts, tz=UTC)
    text = str(raw).strip()
    if text.lstrip("-").isdigit():
        num = float(text)
        ts = num / 1000.0 if abs(num) > 1e11 else num
        return datetime.fromtimestamp(ts, tz=UTC)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _build_cninfo_url(adjunct_url: str | None) -> str | None:
    if not adjunct_url:
        return None
    link = adjunct_url.strip()
    if not link:
        return None
    if link.startswith(("http://", "https://")):
        return link
    return f"{CNINFO_STATIC_BASE_URL}/{link.lstrip('/')}"


def _is_relevant_cninfo_announcement(
    title: str,
    *,
    known_drug_aliases: list[tuple[str, int]],
    rd_only: bool = True,
) -> bool:
    """Filter A-share disclosures to R&D, regulatory, BD, or drug-linked notices."""
    if not rd_only:
        return True

    lower = title.lower()
    has_hard_rd = any(kw in lower for kw in _HARD_RD_KEYWORDS)
    is_boilerplate = any(bp in lower for bp in _BOILERPLATE_KEYWORDS)
    if is_boilerplate and not has_hard_rd:
        return False

    has_rd_keyword = any(kw in lower for kw in _POSITIVE_RD_KEYWORDS)
    has_drug_match = any(
        len(alias_text) >= 4 and alias_text.lower() in lower
        for alias_text, _did in known_drug_aliases
    )
    return has_rd_keyword or has_drug_match


def _classify_cninfo_event(title: str) -> tuple[EventType, EventSeverity]:
    lower = title.lower()
    if any(term in lower for term in _APPROVAL_TERMS):
        return EventType.APPROVAL, EventSeverity.P1
    if any(term in lower for term in _TERMINATION_TERMS):
        return EventType.TRIAL_TERMINATED, EventSeverity.P1
    if any(term in lower for term in _BD_TERMS):
        return EventType.BD_DEAL, EventSeverity.P1
    if any(term in lower for term in _READOUT_TERMS):
        return EventType.RESULT_READOUT, EventSeverity.P2
    return EventType.DISCOVERY, EventSeverity.P2


async def _post_cninfo_with_retry(
    client: httpx.AsyncClient,
    data: dict[str, str],
    *,
    headers: dict[str, str] | None = None,
    semaphore: asyncio.Semaphore | None = None,
    max_retries: int = 3,
    backoff_base: float = 1.0,
) -> dict[str, Any]:
    """POST form payload to CNINFO query endpoint with exponential backoff."""
    gate = semaphore or asyncio.Semaphore(1)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            async with gate:
                response = await client.post(
                    CNINFO_QUERY_URL,
                    data=data,
                    headers=headers,
                )
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            payload = response.json()
            return payload if isinstance(payload, dict) else {}
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in RETRYABLE_STATUS_CODES:
                raise
            last_error = exc
        except httpx.TransportError as exc:
            last_error = exc

        if attempt < max_retries:
            delay = backoff_base * (2**attempt)
            logger.warning(
                "CNINFO POST failed (%s); retry %d in %.1fs",
                last_error,
                attempt + 1,
                delay,
            )
            await asyncio.sleep(delay)

    assert last_error is not None
    raise last_error


async def run_cninfo_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    days: int | None = 90,
    date_from: date | None = None,
    date_to: date | None = None,
    codes: list[str] | None = None,
    priorities: list[str] | None = None,
    watchlist_path: Path | None = None,
    category: str = "announcements",
    rd_only: bool = True,
    max_pages: int = 5,
    page_size: int = 30,
    request_delay: float = 0.6,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> CninfoSummary:
    """Sync A-share oncology & R&D announcements from CNINFO for watchlist leaders."""
    category_filter = _resolve_cninfo_category(category)
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(1)
    target_path = watchlist_path or DEFAULT_WATCHLIST_PATH
    entries = load_pharma_watchlist(target_path)
    targets = get_cninfo_targets(entries, codes=codes, priorities=priorities)

    async with session_factory() as session:
        source = await ensure_cninfo_source(session)
        code_to_org_id = await upsert_watchlist_organizations(session, targets)
        window_from, window_to = ingestion_service.resolve_sync_window(
            today=utc_now().date(),
            last_synced_at=source.last_synced_at,
            days=days,
            date_from=date_from,
            date_to=date_to,
        )
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "window_from": window_from.isoformat(),
                "window_to": window_to and window_to.isoformat(),
                "companies": [entry.code for entry in targets],
                "category": category.strip().lower(),
                "rd_only": rd_only,
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not targets:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            if run is not None:
                await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No CNINFO A-share companies matched filters.")
        return CninfoSummary(
            status=SyncStatus.SUCCESS,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
        )

    try:
        stocklist_payload = await request_json_with_retry(
            client,
            CNINFO_STOCKLIST_URL,
            headers=CNINFO_HEADERS,
            semaphore=semaphore,
            backoff_base=backoff_base,
        )
    except Exception as exc:
        err_msg = f"CNINFO stocklist fetch failed: {type(exc).__name__}: {exc}"
        logger.warning("%s", err_msg)
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            if run is not None:
                await ingestion_service.finish_sync_run(
                    session, run, status=SyncStatus.FAILED, error_message=err_msg
                )
            await session.commit()
        return CninfoSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
            companies_checked=len(targets),
            companies_failed=len(targets),
            errors=[err_msg],
        )

    stock_org_map: dict[str, str] = {}
    stock_items = (
        stocklist_payload.get("stockList")
        if isinstance(stocklist_payload, dict)
        else stocklist_payload
    )
    if isinstance(stock_items, list):
        for item in stock_items:
            if not isinstance(item, dict):
                continue
            code_raw = str(item.get("code") or "").strip()
            org_raw = str(item.get("orgId") or "").strip()
            if code_raw and org_raw:
                stock_org_map[code_raw] = org_raw

    end_date = window_to or utc_now().date()
    se_date = f"{window_from.strftime('%Y-%m-%d')}~{end_date.strftime('%Y-%m-%d')}"
    fetched_rows: list[tuple[str, str, str, dict[str, Any]]] = []
    errors: list[str] = []
    companies_failed = 0

    for idx, entry in enumerate(targets):
        if request_delay > 0 and idx > 0:
            await asyncio.sleep(request_delay)
        assert entry.cn_stock_code is not None
        raw_cn_code = entry.cn_stock_code.strip().upper()
        stock_code = normalize_cn_stock_code(raw_cn_code)
        org_id_cninfo = stock_org_map.get(stock_code)
        if not org_id_cninfo:
            companies_failed += 1
            errors.append(f"{entry.code} ({raw_cn_code}): missing CNINFO orgId in stocklist")
            continue

        column = _infer_cninfo_column(raw_cn_code)
        company_rows: list[dict[str, Any]] = []
        try:
            for page_num in range(1, max(1, max_pages) + 1):
                if request_delay > 0 and page_num > 1:
                    await asyncio.sleep(request_delay)
                form_data = {
                    "stock": f"{stock_code},{org_id_cninfo}",
                    "tabName": "fulltext",
                    "pageSize": str(page_size),
                    "pageNum": str(page_num),
                    "column": column,
                    "category": category_filter,
                    "plate": "",
                    "seDate": se_date,
                    "searchkey": "",
                    "secid": "",
                    "sortName": "",
                    "sortType": "",
                    "isHLtitle": "true",
                }
                payload = await _post_cninfo_with_retry(
                    client,
                    form_data,
                    headers=CNINFO_HEADERS,
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
                anns = payload.get("announcements") or []
                if not isinstance(anns, list) or not anns:
                    break
                for row in anns:
                    if isinstance(row, dict):
                        company_rows.append(row)
                if not payload.get("hasMore"):
                    break

            for row in company_rows:
                fetched_rows.append((entry.code, stock_code, raw_cn_code, row))
            emit(f"[{entry.code} / {raw_cn_code}] fetched={len(company_rows)}")
        except Exception as exc:
            companies_failed += 1
            err_msg = f"{entry.code} ({raw_cn_code}): {type(exc).__name__}: {exc}"
            errors.append(err_msg)
            logger.warning("CNINFO search failed for %s: %s", entry.code, exc)

    if companies_failed == len(targets):
        error_summary = "; ".join(errors[:5]) if errors else "All CNINFO queries failed"
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            if run is not None:
                await ingestion_service.finish_sync_run(
                    session, run, status=SyncStatus.FAILED, error_message=error_summary
                )
            await session.commit()
        return CninfoSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
            companies_checked=len(targets),
            companies_failed=companies_failed,
            errors=errors,
        )

    matched_count = 0
    inserted_count = 0
    events_created = 0
    entry_by_code = {entry.code: entry for entry in targets}

    async with session_factory() as session:
        existing_docs: set[str] = set(
            (
                await session.execute(
                    select(EvidenceDoc.external_id).where(
                        EvidenceDoc.doc_type == DocType.CNINFO_FILING
                    )
                )
            ).scalars()
        )
        known_fps: set[str] = set((await session.execute(select(RdEvent.fingerprint))).scalars())
        alias_rows: list[tuple[str, int]] = list(
            (
                await session.execute(
                    select(EntityAlias.alias, EntityAlias.entity_id).where(
                        EntityAlias.entity_type == EntityType.DRUG
                    )
                )
            ).all()
        )
        ai_org_ids: set[int] = set(
            (
                await session.execute(
                    select(Organization.id).where(Organization.org_type == "AI_BIOTECH")
                )
            ).scalars()
        )

        for company_code, stock_code, raw_cn_code, row in fetched_rows:
            title = _clean_cninfo_text(row.get("announcementTitle") or row.get("shortTitle"))
            if not title:
                continue
            if not _is_relevant_cninfo_announcement(
                title,
                known_drug_aliases=alias_rows,
                rd_only=rd_only,
            ):
                continue

            matched_count += 1
            raw_ann_id = str(row.get("announcementId") or "").strip()
            pub_dt = _parse_cninfo_timestamp(row.get("announcementTime"))
            date_token = pub_dt.date().isoformat() if pub_dt else ""
            ext_id = (
                raw_ann_id
                or hashlib.sha256(f"{stock_code}|{date_token}|{title}".encode()).hexdigest()[:32]
            )
            if ext_id in existing_docs:
                continue

            doc_url = _build_cninfo_url(row.get("adjunctUrl"))
            org_id = code_to_org_id.get(company_code)
            is_ai_pharma, ai_tags, suggested_event_type = classify_ai_pharma_signal(
                title,
                "",
                is_ai_org=(org_id in ai_org_ids if org_id is not None else False),
            )
            doc_meta: dict[str, Any] = {
                "cn_stock_code": raw_cn_code,
                "stock_code": stock_code,
                "company_code": company_code,
                "sec_name": _clean_cninfo_text(row.get("secName")) or None,
                "org_id": str(row.get("orgId") or "").strip() or None,
                "adjunct_type": _clean_cninfo_text(row.get("adjunctType")) or None,
                "announcement_type": str(row.get("announcementType") or "").strip() or None,
            }
            if is_ai_pharma:
                doc_meta["is_ai_pharma"] = True
                doc_meta["ai_tags"] = ai_tags

            doc = EvidenceDoc(
                doc_type=DocType.CNINFO_FILING,
                source_name=f"CNINFO ({raw_cn_code})",
                external_id=ext_id,
                title=title,
                zh_title=title,
                published_at=pub_dt,
                url=doc_url[:512] if doc_url else None,
                evidence_tier=EvidenceTier.L3,
                is_preprint=False,
                extra_meta=doc_meta,
            )
            session.add(doc)
            await session.flush()
            existing_docs.add(ext_id)
            inserted_count += 1

            if org_id is not None:
                session.add(
                    DocEntityLink(
                        doc_type=DocType.CNINFO_FILING,
                        doc_id=doc.id,
                        entity_type=EntityType.ORGANIZATION,
                        entity_id=org_id,
                        relation_role="FILER",
                        extracted_by="CNINFO_CODE",
                    )
                )

            title_lower = title.lower()
            matched_drug_id: int | None = None
            seen_drug_ids: set[int] = set()
            for alias_text, did in alias_rows:
                if len(alias_text) >= 4 and alias_text.lower() in title_lower:
                    if matched_drug_id is None:
                        matched_drug_id = did
                    if did not in seen_drug_ids:
                        seen_drug_ids.add(did)
                        session.add(
                            DocEntityLink(
                                doc_type=DocType.CNINFO_FILING,
                                doc_id=doc.id,
                                entity_type=EntityType.DRUG,
                                entity_id=did,
                                relation_role="MENTIONED",
                                extracted_by="CNINFO_TEXT_MATCH",
                            )
                        )

            fp = _cninfo_fingerprint(ext_id)
            if fp not in known_fps:
                event_type, severity = _classify_cninfo_event(title)
                if (
                    event_type == EventType.DISCOVERY
                    and is_ai_pharma
                    and suggested_event_type is not None
                ):
                    event_type = suggested_event_type
                entry = entry_by_code.get(company_code)
                display_name = (entry.zh_name or entry.name) if entry else stock_code
                ev_date = pub_dt.date() if pub_dt is not None else utc_now().date()
                event_meta = {"is_ai_pharma": True, "ai_tags": ai_tags} if is_ai_pharma else None
                session.add(
                    RdEvent(
                        event_type=event_type,
                        severity=severity,
                        title=f"[{raw_cn_code}] {title}",
                        zh_title=f"巨潮公告：{display_name} — {title}",
                        zh_summary=(
                            f"{display_name} ({raw_cn_code}) 于 {ev_date} 发布巨潮公告：{title}。"
                        ),
                        event_date=ev_date,
                        drug_id=matched_drug_id,
                        evidence_doc_id=doc.id,
                        evidence_tier=EvidenceTier.L3,
                        source_url=doc_url[:512] if doc_url else None,
                        fingerprint=fp,
                        review_status=ReviewStatus.AUTO,
                        extra_meta=event_meta,
                    )
                )
                known_fps.add(fp)
                events_created += 1

        final_status = SyncStatus.PARTIAL if companies_failed > 0 else SyncStatus.SUCCESS
        error_note = "; ".join(errors[:5]) if errors else None
        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.records_fetched = len(fetched_rows)
            run.records_inserted = inserted_count
            run.events_generated = events_created
            await ingestion_service.finish_sync_run(
                session, run, status=final_status, error_message=error_note
            )
        if window_to is None and final_status is SyncStatus.SUCCESS:
            source = await session.get(DataSource, source_id)
            if source is not None:
                source.last_synced_at = started_at
        await session.commit()

    emit(
        f"CNINFO sync complete ({final_status}): companies={len(targets)} "
        f"failed={companies_failed} fetched={len(fetched_rows)} matched={matched_count} "
        f"inserted={inserted_count} events={events_created}"
    )
    return CninfoSummary(
        status=final_status,
        run_id=run_id,
        window_from=window_from,
        window_to=window_to,
        companies_checked=len(targets),
        companies_failed=companies_failed,
        filings_fetched=len(fetched_rows),
        filings_matched=matched_count,
        filings_inserted=inserted_count,
        events_generated=events_created,
        errors=errors,
    )
