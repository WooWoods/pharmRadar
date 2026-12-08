import asyncio
import hashlib
import html
import json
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
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_hkex_targets,
    load_pharma_watchlist,
    upsert_watchlist_organizations,
)
from src.intelligence.ai_pharma import classify_ai_pharma_signal
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "hkexnews"
HKEX_BASE_URL = "https://www1.hkexnews.hk"
HKEX_STOCKLIST_URL = "https://www1.hkexnews.hk/ncms/script/eds/activestock_sehk_e.json"
HKEX_SEARCH_URL = "https://www1.hkexnews.hk/search/titleSearchServlet.do"
HKEX_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; PharmIntelligence/0.1)",
    "Referer": "https://www1.hkexnews.hk/search/titlesearch.xhtml",
}

ProgressCallback = Callable[[str], None]

HKEX_CATEGORY_PRESETS: dict[str, tuple[int, int, int, int]] = {
    "all": (0, -2, -2, -2),
    "announcements": (1, 10000, -2, -2),
    "annual": (1, 40000, -2, 40100),
    "interim": (1, 40000, -2, 40200),
}

_HARD_RD_KEYWORDS: tuple[str, ...] = (
    "临床",
    "臨床",
    "clinical",
    "获批",
    "獲批",
    "批准",
    "approval",
    "新药",
    "新藥",
    "上市申请",
    "上市申請",
    "nda",
    "bla",
    "ind",
    "chmp",
    "fda",
    "nmpa",
    "cde",
)

_POSITIVE_RD_KEYWORDS: tuple[str, ...] = (
    "自愿",
    "自願",
    "voluntary",
    "内幕消息",
    "內幕消息",
    "临床",
    "臨床",
    "clinical",
    "试验",
    "試驗",
    "trial",
    "i期",
    "ii期",
    "iii期",
    "1期",
    "2期",
    "3期",
    "i/ii期",
    "ii/iii期",
    "phase 1",
    "phase 2",
    "phase 3",
    "phase i",
    "phase ii",
    "phase iii",
    "获批",
    "獲批",
    "批准",
    "approval",
    "nda",
    "bla",
    "ind",
    "nmpa",
    "fda",
    "ema",
    "cde",
    "chmp",
    "药监局",
    "藥監局",
    "突破性",
    "breakthrough",
    "优先审评",
    "優先審評",
    "fast track",
    "快速通道",
    "孤儿药",
    "孤兒藥",
    "医保",
    "醫保",
    "nrdl",
    "新药",
    "新藥",
    "上市申请",
    "上市申請",
    "适应症",
    "適應症",
    "adc",
    "pd-1",
    "pd-l1",
    "bispecific",
    "双抗",
    "雙抗",
    "肿瘤",
    "腫瘤",
    "癌",
    "oncology",
    "cancer",
    "许可",
    "許可",
    "授权",
    "授權",
    "license",
    "collaboration",
    "合作",
    "合作伙伴",
    "合作夥伴",
    "独家",
    "獨家",
    "业务发展",
    "業務發展",
    "business update",
    "收购",
    "收購",
    "acquisition",
    "管线",
    "管線",
    "pipeline",
    "研发",
    "研發",
    "中期业绩",
    "中期業績",
    "全年业绩",
    "全年業績",
    "年度业绩",
    "年度業績",
    "annual results",
    "interim results",
    "年报",
    "年報",
    "中报",
    "中報",
)

_BOILERPLATE_KEYWORDS: tuple[str, ...] = (
    "月报表",
    "月報表",
    "翌日披露报表",
    "翌日披露報表",
    "董事会召开日期",
    "董事會召開日期",
    "date of board meeting",
    "暂停办理股份过户",
    "暫停辦理股份過戶",
    "股份期权",
    "股份期權",
    "股息",
    "dividend",
    "更换核数师",
    "更換核數師",
    "委任董事",
    "辞任",
    "辭任",
    "委任代表表格",
    "股东周年大会",
    "股東週年大會",
    "董事名单",
    "董事名單",
    "股权激励",
    "購股權",
    "monthly return",
    "next day disclosure return",
    "proxy form",
    "购买股份",
    "購買股份",
    "购回股份",
    "購回股份",
    "回购股份",
    "回購股份",
    "增持股份",
    "减持股份",
    "減持股份",
    "配售新股",
    "配售股份",
    "发行股份",
    "發行股份",
    "股份配售",
    "share purchase",
    "share repurchase",
    "share buyback",
    "purchase of shares",
    "placing of new shares",
    "shareholding increase",
)

_APPROVAL_TERMS: tuple[str, ...] = (
    "获批",
    "獲批",
    "批准",
    "approval",
    "approved",
    "上市许可",
    "上市許可",
    "chmp",
    "医保",
    "醫保",
    "nrdl",
)
_TERMINATION_TERMS: tuple[str, ...] = (
    "终止",
    "終止",
    "暂停",
    "暫停",
    "撤回",
    "discontinu",
    "terminat",
    "clinical hold",
    "withdraw",
)
_BD_TERMS: tuple[str, ...] = (
    "许可",
    "許可",
    "授权",
    "授權",
    "合作",
    "license",
    "collaboration",
    "收购",
    "收購",
    "acquisition",
)
_READOUT_TERMS: tuple[str, ...] = (
    "临床",
    "臨床",
    "试验",
    "試驗",
    "phase",
    "突破性",
    "breakthrough",
    "结果",
    "結果",
    "readout",
    "data",
)


@dataclass(slots=True)
class HkexNewsSummary:
    """Outcome summary for an HKEXnews 18A biotech announcement synchronization run."""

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


async def ensure_hkexnews_source(session: AsyncSession) -> DataSource:
    """Idempotently register the hkexnews DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="港交所披露易 HKEXnews (18A 药企公告)",
        category="企业公开披露",
        source_kind=SourceKind.DISCLOSURE,
        collection_level=CollectionLevel.L1,
        tier=SourceTier.P0,
        operator="HKEX",
        url="https://www1.hkexnews.hk/",
        access_policy="公开 JSON 公告检索 (限速合规采集)",
        description=(
            "覆盖港交所 18A 及两地上市抗癌药企（百济神州、恒瑞医药、信达生物、"
            "康方生物、科伦博泰等）的自愿性研发公告、审批进展与 BD 披露"
        ),
        is_enabled=True,
        extra_meta={"origin": "builtin_watchlist"},
    )
    session.add(source)
    await session.flush()
    return source


def _hkex_fingerprint(external_id: str) -> str:
    return hashlib.sha256(f"HKEX_FILING|{external_id}".encode()).hexdigest()


def _parse_hkex_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    for fmt in ("%d/%m/%Y %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(cleaned, fmt)
            return parsed.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _parse_hkex_result_rows(payload: Any) -> list[dict[str, Any]]:
    """Unwrap HKEXnews `titleSearchServlet.do` payload handling JSON-string `result`."""
    if payload is None:
        return []
    raw_result = payload.get("result") if isinstance(payload, dict) else payload
    if raw_result is None:
        return []
    if isinstance(raw_result, str):
        text = raw_result.strip()
        if not text or text.lower() == "null":
            return []
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError:
            return []
        return [r for r in decoded if isinstance(r, dict)] if isinstance(decoded, list) else []
    if isinstance(raw_result, list):
        return [r for r in raw_result if isinstance(r, dict)]
    return []


def _normalize_hkex_lang(lang: str) -> str:
    """Normalize HKEXnews language flag (`zh` for Chinese, `EN` for English)."""
    key = lang.strip().lower()
    if key in {"zh", "zh-cn", "zh-hk", "zh-tw", "c"}:
        return "zh"
    if key in {"en", "e"}:
        return "EN"
    raise ValueError(f"Unsupported HKEXnews lang '{lang}'. Expected 'zh' or 'EN'.")


def _resolve_category_params(category: str) -> tuple[int, int, int, int]:
    """Resolve HKEXnews category preset into `(searchType, t1code, t2Gcode, t2code)`."""
    key = category.strip().lower()
    if key not in HKEX_CATEGORY_PRESETS:
        valid = ", ".join(sorted(HKEX_CATEGORY_PRESETS))
        raise ValueError(f"Unsupported HKEXnews category '{category}'. Expected one of: {valid}.")
    return HKEX_CATEGORY_PRESETS[key]


def _clean_hkex_text(raw: Any) -> str:
    """Unescape HTML entities and collapse embedded whitespace in HKEXnews text fields."""
    return re.sub(r"\s+", " ", html.unescape(str(raw or ""))).strip()


def _is_multifile_filing(file_info: str) -> bool:
    """Return True when HKEXnews `FILE_INFO` marks a multi-part PDF bundle."""
    lower = file_info.lower()
    return "多檔案" in file_info or "多档案" in file_info or "multi-file" in lower


def _is_relevant_hkex_announcement(
    title: str,
    *,
    category_text: str = "",
    known_drug_aliases: list[tuple[str, int]],
    rd_only: bool = True,
) -> bool:
    """Filter HKEXnews filings to R&D, regulatory, BD, or drug-linked disclosures."""
    if not rd_only:
        return True
    category_lower = category_text.lower()
    if any(
        marker in category_lower
        for marker in (
            "月報表",
            "月报表",
            "monthly return",
            "翌日披露報表",
            "翌日披露报表",
            "next day disclosure",
        )
    ):
        return False

    lower = title.lower()
    has_hard_rd = any(kw in lower for kw in _HARD_RD_KEYWORDS)
    has_capital_category = any(
        marker in category_lower
        for marker in (
            "配售",
            "根據一般性授權發行股份",
            "根据一般性授权发行股份",
            "股權出現變動",
            "股权出现变动",
            "placing",
        )
    )
    is_boilerplate = has_capital_category or any(bp in lower for bp in _BOILERPLATE_KEYWORDS)
    if is_boilerplate and not has_hard_rd:
        return False

    has_rd_keyword = any(kw in lower for kw in _POSITIVE_RD_KEYWORDS)
    has_drug_match = any(
        len(alias_text) >= 4 and alias_text.lower() in lower
        for alias_text, _did in known_drug_aliases
    )
    has_high_signal_category = any(
        marker in category_lower
        for marker in ("業務發展最新情況", "business update", "內幕消息", "inside information")
    )
    return has_rd_keyword or has_drug_match or has_high_signal_category


def _classify_hkex_event(title: str) -> tuple[EventType, EventSeverity]:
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


def _build_hkex_url(file_link: str | None) -> str | None:
    if not file_link:
        return None
    link = file_link.strip()
    if not link:
        return None
    if link.startswith(("http://", "https://")):
        return link
    if link.startswith("/"):
        return f"{HKEX_BASE_URL}{link}"
    return f"{HKEX_BASE_URL}/{link}"


async def run_hkexnews_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    days: int | None = 90,
    date_from: date | None = None,
    date_to: date | None = None,
    codes: list[str] | None = None,
    priorities: list[str] | None = None,
    watchlist_path: Path | None = None,
    lang: str = "zh",
    category: str = "all",
    rd_only: bool = True,
    request_delay: float = 0.5,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> HkexNewsSummary:
    """Sync voluntary R&D and regulatory announcements from HKEXnews for 18A pharma."""
    api_lang = _normalize_hkex_lang(lang)
    search_type, t1code, t2gcode, t2code = _resolve_category_params(category)
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(2)
    target_path = watchlist_path or DEFAULT_WATCHLIST_PATH
    entries = load_pharma_watchlist(target_path)
    targets = get_hkex_targets(entries, codes=codes, priorities=priorities)

    async with session_factory() as session:
        source = await ensure_hkexnews_source(session)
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
                "lang": api_lang,
                "category": category.strip().lower(),
                "rd_only": rd_only,
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not targets:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No HKEX-listed companies matched filters.")
        return HkexNewsSummary(
            status=SyncStatus.SUCCESS,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
        )

    try:
        stocklist_payload = await request_json_with_retry(
            client,
            HKEX_STOCKLIST_URL,
            headers=HKEX_HEADERS,
            semaphore=semaphore,
            backoff_base=backoff_base,
        )
    except Exception as exc:
        err_msg = f"HKEX stocklist fetch failed: {type(exc).__name__}: {exc}"
        logger.warning("%s", err_msg)
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=err_msg
            )
            await session.commit()
        return HkexNewsSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
            companies_checked=len(targets),
            companies_failed=len(targets),
            errors=[err_msg],
        )

    stock_id_map: dict[str, str] = {}
    if isinstance(stocklist_payload, list):
        for item in stocklist_payload:
            if not isinstance(item, dict):
                continue
            code_raw = str(item.get("c") or "").strip()
            id_raw = item.get("i")
            if code_raw and id_raw is not None:
                stock_id_map[code_raw.zfill(5)] = str(id_raw).strip()

    end_date = window_to or utc_now().date()
    fetched_rows: list[tuple[str, str, dict[str, Any]]] = []
    errors: list[str] = []
    companies_failed = 0

    for idx, entry in enumerate(targets):
        if request_delay > 0 and idx > 0:
            await asyncio.sleep(request_delay)
        assert entry.hkex_code is not None
        stock_code = entry.hkex_code.strip().zfill(5)
        stock_id = stock_id_map.get(stock_code)
        if not stock_id:
            companies_failed += 1
            errors.append(f"{entry.code} ({stock_code}): missing HKEX stockId in stocklist")
            continue

        params = {
            "sortDir": 0,
            "sortByOptions": "DateTime",
            "category": 0,
            "market": "SEHK",
            "stockId": stock_id,
            "documentType": -1,
            "fromDate": window_from.strftime("%Y%m%d"),
            "toDate": end_date.strftime("%Y%m%d"),
            "title": "",
            "searchType": search_type,
            "t1code": t1code,
            "t2Gcode": t2gcode,
            "t2code": t2code,
            "rowRange": 100,
            "lang": api_lang,
        }
        try:
            search_payload = await request_json_with_retry(
                client,
                HKEX_SEARCH_URL,
                params=params,
                headers=HKEX_HEADERS,
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            rows = _parse_hkex_result_rows(search_payload)
            for row in rows:
                fetched_rows.append((entry.code, stock_code, row))
            emit(f"[{entry.code} / {stock_code}] fetched={len(rows)}")
        except Exception as exc:
            companies_failed += 1
            err_msg = f"{entry.code} ({stock_code}): {type(exc).__name__}: {exc}"
            errors.append(err_msg)
            logger.warning("HKEXnews search failed for %s: %s", entry.code, exc)

    if companies_failed == len(targets):
        error_summary = "; ".join(errors[:5]) if errors else "All HKEX queries failed"
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=error_summary
            )
            await session.commit()
        return HkexNewsSummary(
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
                        EvidenceDoc.doc_type == DocType.HKEX_FILING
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

        for company_code, stock_code, row in fetched_rows:
            title = _clean_hkex_text(row.get("TITLE"))
            if not title:
                continue
            category_text = _clean_hkex_text(row.get("LONG_TEXT"))
            if not _is_relevant_hkex_announcement(
                title,
                category_text=category_text,
                known_drug_aliases=alias_rows,
                rd_only=rd_only,
            ):
                continue

            matched_count += 1
            date_str = str(row.get("DATE_TIME") or "").strip()
            raw_news_id = str(row.get("NEWS_ID") or "").strip()
            ext_id = (
                raw_news_id
                or hashlib.sha256(f"{stock_code}|{date_str}|{title}".encode()).hexdigest()[:32]
            )
            if ext_id in existing_docs:
                continue

            pub_dt = _parse_hkex_datetime(date_str)
            doc_url = _build_hkex_url(row.get("FILE_LINK"))
            file_info = _clean_hkex_text(row.get("FILE_INFO"))
            file_type = _clean_hkex_text(row.get("FILE_TYPE"))
            is_multifile = _is_multifile_filing(file_info)
            org_id = code_to_org_id.get(company_code)
            is_ai_pharma, ai_tags, suggested_event_type = classify_ai_pharma_signal(
                title,
                category_text,
                is_ai_org=(org_id in ai_org_ids if org_id is not None else False),
            )
            doc_meta: dict[str, Any] = {
                "hkex_code": stock_code,
                "company_code": company_code,
                "stock_name": _clean_hkex_text(row.get("STOCK_NAME")) or None,
                "category_text": category_text or None,
                "file_info": file_info or None,
                "file_type": file_type or None,
                "is_multifile": is_multifile,
            }
            if is_ai_pharma:
                doc_meta["is_ai_pharma"] = True
                doc_meta["ai_tags"] = ai_tags

            doc = EvidenceDoc(
                doc_type=DocType.HKEX_FILING,
                source_name=f"HKEXnews ({stock_code})",
                external_id=ext_id,
                title=title,
                zh_title=title if api_lang == "zh" else None,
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
                        doc_type=DocType.HKEX_FILING,
                        doc_id=doc.id,
                        entity_type=EntityType.ORGANIZATION,
                        entity_id=org_id,
                        relation_role="FILER",
                        extracted_by="HKEX_CODE",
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
                                doc_type=DocType.HKEX_FILING,
                                doc_id=doc.id,
                                entity_type=EntityType.DRUG,
                                entity_id=did,
                                relation_role="MENTIONED",
                                extracted_by="HKEX_TEXT_MATCH",
                            )
                        )

            fp = _hkex_fingerprint(ext_id)
            if fp not in known_fps:
                event_type, severity = _classify_hkex_event(title)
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
                        title=f"[{stock_code}] {title}",
                        zh_title=f"港交所公告：{display_name} — {title}",
                        zh_summary=(
                            f"{display_name} ({stock_code}.HK) 于 {ev_date} "
                            f"发布港交所公告：{title}。"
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
        run.records_fetched = len(fetched_rows)
        run.records_inserted = inserted_count
        run.events_generated = events_created
        await ingestion_service.finish_sync_run(
            session, run, status=final_status, error_message=error_note
        )
        if window_to is None and final_status is SyncStatus.SUCCESS:
            source = await session.get(DataSource, source_id)
            source.last_synced_at = started_at
        await session.commit()

    emit(
        f"HKEXnews sync complete ({final_status}): companies={len(targets)} "
        f"failed={companies_failed} fetched={len(fetched_rows)} matched={matched_count} "
        f"inserted={inserted_count} events={events_created}"
    )
    return HkexNewsSummary(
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
