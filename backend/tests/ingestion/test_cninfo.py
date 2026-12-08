import json
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import AliasType, DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug, EntityAlias
from src.ingestion.cninfo import (
    CNINFO_QUERY_URL,
    CNINFO_STOCKLIST_URL,
    run_cninfo_sync,
)
from src.ingestion.constants import SyncStatus
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_cninfo_targets,
    load_pharma_watchlist,
)
from src.intelligence.constants import DocType, EventType
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent


def test_get_cninfo_targets_from_default_watchlist() -> None:
    entries = load_pharma_watchlist(DEFAULT_WATCHLIST_PATH)
    targets = get_cninfo_targets(entries)
    codes = {entry.code for entry in targets}
    expected_codes = {
        "beigene",
        "hengrui",
        "remegen",
        "junshi",
        "dizal",
        "baili_tianheng",
        "allist",
        "betta_pharma",
        "zelgen",
        "mabwell",
        "kelun_pharma",
        "fosun_pharma",
    }
    assert codes == expected_codes

    p0_targets = get_cninfo_targets(entries, priorities=["P0"])
    assert {e.code for e in p0_targets} == {
        "beigene",
        "hengrui",
        "remegen",
        "junshi",
        "dizal",
        "baili_tianheng",
    }


async def test_cninfo_sync_filtering_partial_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    watchlist_file = tmp_path / "watchlist.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "hengrui",
                        "name": "Jiangsu Hengrui Pharmaceuticals",
                        "zh_name": "恒瑞医药",
                        "market": "CN",
                        "country": "CN",
                        "priority": "P0",
                        "cn_stock_code": "600276.SH",
                        "aliases": ["Hengrui", "恒瑞医药"],
                        "rss_feeds": [],
                        "enabled": True,
                    },
                    {
                        "code": "missing_cn",
                        "name": "Missing Pharma",
                        "zh_name": "缺失药企",
                        "market": "CN",
                        "country": "CN",
                        "priority": "P1",
                        "cn_stock_code": "688999.SH",
                        "aliases": [],
                        "rss_feeds": [],
                        "enabled": True,
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    async with session_factory() as session:
        drug = Drug(
            canonical_name="Camrelizumab",
            modality=DrugModality.MONOCLONAL_ANTIBODY,
            highest_phase="APPROVED",
            review_status=ReviewStatus.VERIFIED,
        )
        session.add(drug)
        await session.flush()
        session.add(
            EntityAlias(
                entity_type=EntityType.DRUG,
                entity_id=drug.id,
                alias="SHR-1210",
                normalized_key="shr1210",
                alias_type=AliasType.CODE_NAME,
            )
        )
        await session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == CNINFO_STOCKLIST_URL:
            return httpx.Response(
                200,
                json={
                    "stockList": [
                        {"code": "600276", "orgId": "gssh0600276", "zwjc": "恒瑞医药"},
                    ]
                },
            )
        if url == CNINFO_QUERY_URL:
            return httpx.Response(
                200,
                json={
                    "totalAnnouncement": 5,
                    "hasMore": False,
                    "announcements": [
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112898",
                            "announcementTitle": (
                                "恒瑞医药关于<em>SHR-1210</em>纳入突破性治疗品种名单的公告"
                            ),
                            "announcementTime": 1776355200000,
                            "adjunctUrl": "finalpage/2026-04-17/1225112898.PDF",
                            "adjunctType": "PDF",
                            "announcementType": "01010501",
                        },
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112900",
                            "announcementTitle": (
                                "恒瑞医药关于签署抗肿瘤新药对外授权许可协议的公告"
                            ),
                            "announcementTime": 1776268800000,
                            "adjunctUrl": "finalpage/2026-04-16/1225112900.PDF",
                            "adjunctType": "PDF",
                            "announcementType": "01010501",
                        },
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112893",
                            "announcementTitle": "恒瑞医药2025年年度股东会法律意见书",
                            "announcementTime": 1776355200000,
                            "adjunctUrl": "finalpage/2026-04-17/1225112893.PDF",
                            "adjunctType": "PDF",
                        },
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112894",
                            "announcementTitle": (
                                "恒瑞医药关于使用部分闲置募集资金进行现金管理的公告"
                            ),
                            "announcementTime": 1776355200000,
                            "adjunctUrl": "finalpage/2026-04-17/1225112894.PDF",
                            "adjunctType": "PDF",
                        },
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112895",
                            "announcementTitle": "恒瑞医药关于以集中竞价交易方式回购股份的进展公告",
                            "announcementTime": 1776355200000,
                            "adjunctUrl": "finalpage/2026-04-17/1225112895.PDF",
                            "adjunctType": "PDF",
                        },
                        {
                            "secCode": "600276",
                            "secName": "恒瑞医药",
                            "orgId": "gssh0600276",
                            "announcementId": "1225112896",
                            "announcementTitle": (
                                "恒瑞医药自愿披露关于公司举行业绩电话会议的公告"
                            ),
                            "announcementTime": 1776355200000,
                            "adjunctUrl": "finalpage/2026-04-17/1225112896.PDF",
                            "adjunctType": "PDF",
                        },
                    ],
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await run_cninfo_sync(
            session_factory,
            client,
            days=90,
            watchlist_path=watchlist_file,
            request_delay=0.0,
        )
        assert summary.status == SyncStatus.PARTIAL
        assert summary.companies_checked == 2
        assert summary.companies_failed == 1
        assert summary.filings_fetched == 6
        assert summary.filings_matched == 2
        assert summary.filings_inserted == 2
        assert summary.events_generated == 2

        # Re-running must be idempotent (0 new inserts/events)
        second = await run_cninfo_sync(
            session_factory,
            client,
            days=90,
            watchlist_path=watchlist_file,
            request_delay=0.0,
        )
        assert second.filings_inserted == 0
        assert second.events_generated == 0

    async with session_factory() as session:
        docs = (
            await session.execute(
                select(EvidenceDoc).where(EvidenceDoc.doc_type == DocType.CNINFO_FILING)
            )
        ).scalars().all()
        assert len(docs) == 2
        by_ext = {d.external_id: d for d in docs}
        assert by_ext["1225112898"].title == "恒瑞医药关于SHR-1210纳入突破性治疗品种名单的公告"
        assert (
            by_ext["1225112898"].url
            == "https://static.cninfo.com.cn/finalpage/2026-04-17/1225112898.PDF"
        )

        drug_links = (
            await session.execute(
                select(func.count())
                .select_from(DocEntityLink)
                .where(
                    DocEntityLink.doc_type == DocType.CNINFO_FILING,
                    DocEntityLink.entity_type == EntityType.DRUG,
                )
            )
        ).scalar()
        assert drug_links == 1

        events = (await session.execute(select(RdEvent))).scalars().all()
        assert len(events) == 2
        event_types = {ev.event_type for ev in events}
        assert event_types == {EventType.RESULT_READOUT, EventType.BD_DEAL}
