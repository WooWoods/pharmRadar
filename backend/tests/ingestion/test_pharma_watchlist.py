import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import EntityType
from src.drugs.models import Organization
from src.ingestion.constants import SyncStatus
from src.ingestion.importer import sync_rss_feed
from src.ingestion.pharma_news import run_pharma_news_sync
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_rss_targets,
    get_sec_targets,
    load_pharma_watchlist,
    upsert_watchlist_organizations,
)
from src.ingestion.sec_edgar import run_sec_edgar_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent


def test_default_watchlist_contains_global_and_asian_leaders() -> None:
    entries = load_pharma_watchlist(DEFAULT_WATCHLIST_PATH)
    by_code = {entry.code: entry for entry in entries}

    expected_codes = {
        "eli_lilly",
        "moderna",
        "roche",
        "daiichi_sankyo",
        "hengrui",
        "innovent",
        "akeso",
        "kelun_biotech",
    }
    assert expected_codes.issubset(by_code.keys())

    assert by_code["eli_lilly"].sec_cik == "0000059478"
    assert by_code["moderna"].sec_cik == "0001682852"
    assert by_code["roche"].market == "SIX"
    assert by_code["roche"].priority == "P0"
    assert by_code["daiichi_sankyo"].market == "TSE"
    assert by_code["hengrui"].cn_stock_code == "600276.SH"
    assert by_code["hengrui"].hkex_code == "01276"
    assert by_code["innovent"].hkex_code == "01801"
    assert by_code["akeso"].hkex_code == "09926"
    assert by_code["kelun_biotech"].hkex_code == "06990"

    sec_targets = dict(get_sec_targets(entries))
    assert "0000059478" in sec_targets
    assert "0001682852" in sec_targets

    hkex_codes = {entry.code for entry, _ in get_rss_targets(entries, markets=["HKEX"])}
    assert hkex_codes == {"innovent", "akeso", "kelun_biotech", "beigene", "hengrui", "xtalpi"}

    p1_codes = {entry.code for entry, _ in get_rss_targets(entries, priorities=["P1"])}
    assert p1_codes == {"revolution_medicines", "legend_biotech", "summit_therapeutics"}

    ai_codes = {entry.code for entry, _ in get_rss_targets(entries, tags=["ai_pharma"])}
    expected_ai_codes = {
        "recursion",
        "relay_therapeutics",
        "schrodinger",
        "absci",
        "abcellera",
        "insilico_medicine",
        "xtalpi",
    }
    assert ai_codes == expected_ai_codes
    for code in expected_ai_codes:
        assert by_code[code].org_type == "AI_BIOTECH"
        assert "ai_pharma" in by_code[code].tags

    selected = get_rss_targets(entries, codes=["roche", "daiichi_sankyo"])
    assert {entry.code for entry, _ in selected} == {"roche", "daiichi_sankyo"}

    all_rss = get_rss_targets(entries)
    assert all_rss
    assert all("news.google.com" not in feed.url for _, feed in all_rss)


async def test_upsert_watchlist_organizations_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    entries = load_pharma_watchlist(DEFAULT_WATCHLIST_PATH)
    subset = [e for e in entries if e.code in {"eli_lilly", "roche", "innovent", "recursion"}]

    async with session_factory() as session:
        session.add(Organization(name="Roche", org_type="PHARMA"))
        await session.commit()

    async with session_factory() as session:
        mapping1 = await upsert_watchlist_organizations(session, subset)
        await session.commit()
        assert set(mapping1.keys()) == {"eli_lilly", "roche", "innovent", "recursion"}

        mapping2 = await upsert_watchlist_organizations(session, subset)
        await session.commit()
        assert mapping1 == mapping2

        total_orgs = (
            await session.execute(select(func.count()).select_from(Organization))
        ).scalar()
        assert total_orgs == 4
        roche = await session.get(Organization, mapping1["roche"])
        assert roche is not None
        assert roche.zh_name == "罗氏"
        assert roche.country == "CH"
        recursion = await session.get(Organization, mapping1["recursion"])
        assert recursion is not None
        assert recursion.org_type == "AI_BIOTECH"


async def test_sec_edgar_watchlist_with_annual_forms(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))

    watchlist_file = tmp_path / "watchlist.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "eli_lilly",
                        "name": "Eli Lilly and Company",
                        "zh_name": "礼来",
                        "market": "US",
                        "country": "US",
                        "priority": "P0",
                        "sec_cik": "0000059478",
                        "enabled": True,
                    },
                    {
                        "code": "beigene",
                        "name": "BeiGene / BeOne Medicines",
                        "zh_name": "百济神州",
                        "market": "US",
                        "country": "CN",
                        "priority": "P0",
                        "sec_cik": "0001651308",
                        "enabled": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    def sec_handler(request: httpx.Request) -> httpx.Response:
        if "CIK0000059478" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "name": "ELI LILLY & Co",
                    "filings": {
                        "recent": {
                            "form": ["10-K", "4"],
                            "filingDate": ["2026-11-28", "2026-11-29"],
                            "accessionNumber": ["0000059478-26-000001", "0000059478-26-000002"],
                            "primaryDocument": ["lly10k.htm", "form4.xml"],
                            "primaryDocDescription": ["Annual Oncology Pipeline 10-K", "Form 4"],
                        }
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "name": "BeOne Medicines Ltd.",
                "filings": {
                    "recent": {
                        "form": ["20-F"],
                        "filingDate": ["2026-11-27"],
                        "accessionNumber": ["0001651308-26-000009"],
                        "primaryDocument": ["beone20f.htm"],
                        "primaryDocDescription": ["Annual Report 20-F"],
                    }
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(sec_handler)) as client:
        summary1 = await run_sec_edgar_sync(
            session_factory,
            client,
            days=30,
            include_annual=True,
            watchlist_path=watchlist_file,
            backoff_base=0,
        )
        assert summary1.status is SyncStatus.SUCCESS
        assert summary1.ciks_checked == 2
        assert summary1.filings_inserted == 2
        assert summary1.events_generated == 2

        summary2 = await run_sec_edgar_sync(
            session_factory,
            client,
            days=30,
            include_annual=True,
            watchlist_path=watchlist_file,
            backoff_base=0,
        )
        assert summary2.filings_inserted == 0
        assert summary2.events_generated == 0

    async with session_factory() as session:
        filer_links = (
            (
                await session.execute(
                    select(DocEntityLink).where(
                        DocEntityLink.doc_type == DocType.SEC_FILING,
                        DocEntityLink.entity_type == EntityType.ORGANIZATION,
                        DocEntityLink.relation_role == "FILER",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(filer_links) == 2

        event_titles = (await session.execute(select(RdEvent.zh_title))).scalars().all()
        assert any("10-K" in (t or "") for t in event_titles)
        assert any("20-F" in (t or "") for t in event_titles)


@pytest.mark.asyncio
async def test_pharma_news_sync_partial_filtering_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    watchlist_file = tmp_path / "pharma_rss.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "roche",
                        "name": "Roche",
                        "zh_name": "罗氏",
                        "market": "SIX",
                        "country": "CH",
                        "priority": "P0",
                        "rss_feeds": [
                            {
                                "name": "Roche Media Releases",
                                "url": "https://mock.local/roche.xml",
                                "channel": "official_ir",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    },
                    {
                        "code": "innovent",
                        "name": "Innovent Biologics",
                        "zh_name": "信达生物",
                        "market": "HKEX",
                        "country": "CN",
                        "hkex_code": "01801",
                        "priority": "P0",
                        "rss_feeds": [
                            {
                                "name": "Innovent Newswire",
                                "url": "https://mock.local/innovent.xml",
                                "channel": "newswire_rss",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    },
                    {
                        "code": "broken_pharma",
                        "name": "Broken Pharma",
                        "market": "US",
                        "country": "US",
                        "priority": "P0",
                        "rss_feeds": [
                            {
                                "name": "Broken Feed",
                                "url": "https://mock.local/fail.xml",
                                "channel": "official_ir",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    roche_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Roche</title>
      <item>
        <title>Roche announces positive Phase 3 breast cancer results</title>
        <link>https://mock.local/roche-breast-cancer</link>
        <description>Significant PFS improvement in HER2-positive breast cancer.</description>
        <pubDate>Thu, 03 Dec 2026 08:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Roche publishes annual sustainability report</title>
        <link>https://mock.local/roche-esg</link>
        <description>Corporate environmental goals for 2030.</description>
        <pubDate>Wed, 02 Dec 2026 08:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""

    innovent_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Innovent</title>
      <entry>
        <title>信达生物公布 PD-1 双抗肺癌 III 期积极结果</title>
        <link href="https://mock.local/innovent-lung" />
        <summary>非小细胞肺癌患者 ORR 与 PFS 显著改善。</summary>
        <published>2026-12-03T09:00:00Z</published>
      </entry>
    </feed>"""

    def rss_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/roche.xml"):
            return httpx.Response(200, text=roche_rss)
        if url.endswith("/innovent.xml"):
            return httpx.Response(200, text=innovent_atom)
        return httpx.Response(500, text="Internal Server Error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(rss_handler)) as client:
        summary1 = await run_pharma_news_sync(
            session_factory,
            client,
            watchlist_path=watchlist_file,
        )
        assert summary1.status is SyncStatus.PARTIAL
        assert summary1.companies_checked == 3
        assert summary1.feeds_checked == 3
        assert summary1.feeds_failed == 1
        assert summary1.items_parsed == 3
        assert summary1.matched_oncology == 2
        assert summary1.created == 2
        assert summary1.skipped == 0

        summary2 = await run_pharma_news_sync(
            session_factory,
            client,
            watchlist_path=watchlist_file,
        )
        assert summary2.status is SyncStatus.PARTIAL
        assert summary2.created == 0
        assert summary2.skipped == 2

    async with session_factory() as session:
        docs = (
            (
                await session.execute(
                    select(EvidenceDoc).where(EvidenceDoc.doc_type == DocType.WECHAT_NEWS)
                )
            )
            .scalars()
            .all()
        )
        assert len(docs) == 2
        assert all(doc.evidence_tier == EvidenceTier.L3 for doc in docs)

        pub_links = (
            (
                await session.execute(
                    select(DocEntityLink).where(
                        DocEntityLink.doc_type == DocType.WECHAT_NEWS,
                        DocEntityLink.entity_type == EntityType.ORGANIZATION,
                        DocEntityLink.relation_role == "PUBLISHER",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(pub_links) == 2


@pytest.mark.asyncio
async def test_sync_rss_feed_retries_429_and_succeeds(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    rss_xml = """\ufeff  <?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>RetryTest</title>
      <item>
        <title>Positive Phase 3 oncology ADC study results</title>
        <link>https://mock.local/retry-adc</link>
        <description>Durable response in solid tumor patients.</description>
        <pubDate>Thu, 03 Dec 2026 08:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""

    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert "application/rss+xml" in request.headers.get("accept", "")
        if attempts == 1:
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(200, text=rss_xml)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        async with session_factory() as session:
            res = await sync_rss_feed(
                session,
                client,
                feed_url="https://mock.local/retry.xml",
                source_name="RetryFeed",
                evidence_tier=EvidenceTier.L3,
                oncology_only=True,
                backoff_base=0.0,
            )

    assert attempts == 2
    assert res.items_parsed == 1
    assert res.matched_oncology == 1
    assert res.created == 1


@pytest.mark.asyncio
async def test_pharma_news_sync_logs_exception_class_on_empty_error_message(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    watchlist_file = tmp_path / "timeout_rss.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "hengrui",
                        "name": "Jiangsu Hengrui Pharmaceuticals",
                        "market": "CN",
                        "country": "CN",
                        "priority": "P0",
                        "rss_feeds": [
                            {
                                "name": "Hengrui Feed",
                                "url": "https://mock.local/hengrui.xml",
                                "channel": "newswire_rss",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        summary = await run_pharma_news_sync(
            session_factory,
            client,
            watchlist_path=watchlist_file,
        )

    assert summary.status is SyncStatus.FAILED
    assert summary.feeds_failed == 1
    assert len(summary.errors) == 1
    assert "ConnectTimeout" in summary.errors[0]
    assert not summary.errors[0].endswith(": ")
