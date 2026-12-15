import json
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality, EntityType
from src.drugs.models import Drug, EntityAlias
from src.ingestion.constants import SyncStatus
from src.ingestion.orange_book import run_orange_book_sync
from src.ingestion.sec_edgar import run_sec_edgar_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.portal.router import get_http_client
from src.trials.models import ClinicalTrial


class FakeSecEndpoint:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert "PharmIntelligence" in request.headers.get("user-agent", "")
        return httpx.Response(
            200,
            json={
                "name": "Revolution Medicines, Inc.",
                "filings": {
                    "recent": {
                        "form": ["8-K", "4"],
                        "filingDate": ["2026-11-28", "2026-11-29"],
                        "accessionNumber": ["0001628171-26-000123", "0001628171-26-000124"],
                        "primaryDocument": ["revmed8k.htm", "form4.xml"],
                        "primaryDocDescription": [
                            "Daraxonrasib Phase 3 Clinical Update",
                            "Insider Trade",
                        ],
                    }
                },
            },
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


class FakeRssEndpoint:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        rss_xml = """<?xml version="1.0" encoding="UTF-8" ?>
        <rss version="2.0">
          <channel>
            <title>Biopharma Feed</title>
            <item>
              <title>Daraxonrasib shows promising ORR in pancreatic cancer</title>
              <link>https://news.example.com/daraxonrasib-update</link>
              <description>Phase 2 oncology data readout for Daraxonrasib.</description>
              <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
            </item>
            <item>
              <title>Consumer toothpaste launch announced</title>
              <link>https://news.example.com/toothpaste</link>
              <description>Unrelated consumer health news.</description>
              <pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate>
            </item>
          </channel>
        </rss>"""
        return httpx.Response(200, text=rss_xml)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded_m4(session_factory: async_sessionmaker[AsyncSession]) -> tuple[int, str]:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        drug = Drug(
            canonical_name="Daraxonrasib",
            modality=DrugModality.SMALL_MOLECULE,
            highest_phase="PHASE3",
        )
        trial = ClinicalTrial(
            nct_id="NCT07793253",
            brief_title="Daraxonrasib KRAS Study",
            phase="PHASE2",
            overall_status="RECRUITING",
        )
        session.add_all([drug, trial])
        await session.flush()
        session.add(
            EntityAlias(
                entity_type=EntityType.DRUG,
                entity_id=drug.id,
                alias="Daraxonrasib",
                normalized_key="daraxonrasib",
                alias_type="INN",
            )
        )
        session.add(
            RegulatoryApproval(
                drug_id=drug.id,
                agency="FDA",
                application_number="NDA219001",
                submission_number="1",
                brand_name="REVONCO",
            )
        )
        await session.commit()
        return drug.id, trial.nct_id


async def test_sec_edgar_and_orange_book(
    session_factory: async_sessionmaker[AsyncSession],
    seeded_m4: tuple[int, str],
    tmp_path: Path,
) -> None:
    drug_id, _ = seeded_m4
    sec_fake = FakeSecEndpoint()
    async with sec_fake.client() as sec_client:
        summary1 = await run_sec_edgar_sync(
            session_factory,
            sec_client,
            ciks=["0001628171"],
            days=30,
            backoff_base=0,
        )
        assert summary1.status is SyncStatus.SUCCESS
        assert summary1.filings_inserted == 1
        assert summary1.events_generated == 1

        summary2 = await run_sec_edgar_sync(
            session_factory,
            sec_client,
            ciks=["0001628171"],
            days=30,
            backoff_base=0,
        )
        assert summary2.filings_inserted == 0
        assert summary2.events_generated == 0

    # Test Orange Book local zip parsing & patent attachment
    ob_payload = {
        "results": [
            {
                "application_number": "N219001",
                "patents": [
                    {
                        "patent_number": "11999888",
                        "patent_expire_date": "2041-05-12",
                        "drug_substance_flag": "Y",
                    }
                ],
                "exclusivity": [{"exclusivity_code": "NCE", "exclusivity_date": "2031-08-01"}],
            }
        ]
    }
    ob_zip = tmp_path / "orangebook.zip"
    with zipfile.ZipFile(ob_zip, "w") as zf:
        zf.writestr("orangebook.json", json.dumps(ob_payload))

    async with httpx.AsyncClient() as dummy_client:
        ob_summary = await run_orange_book_sync(session_factory, dummy_client, local_file=ob_zip)
    assert ob_summary.status is SyncStatus.SUCCESS
    assert ob_summary.drugs_updated == 1

    async with session_factory() as session:
        drug = await session.get(Drug, drug_id)
        assert drug.extra_meta["orange_book_patents"][0]["patent_number"] == "11999888"
        assert drug.extra_meta["orange_book_exclusivity"][0]["exclusivity_code"] == "NCE"


async def test_manual_import_and_rss_via_admin_routes(
    admin_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    seeded_m4: tuple[int, str],
) -> None:
    _drug_id, nct_id = seeded_m4

    # 1. Manual HITL article import
    resp = await admin_client.post(
        "/admin/import/article",
        data={
            "title": f"医药魔方快讯：Daraxonrasib ({nct_id}) 公布突破性数据",
            "source_name": "医药魔方",
            "url": "https://mp.weixin.qq.com/s/test-123",
            "evidence_tier": "L4",
            "content": "Daraxonrasib 在胰腺癌 II 期试验中展现显著客观缓解率。",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    # Duplicate manual import is skipped cleanly
    resp_dup = await admin_client.post(
        "/admin/import/article",
        data={
            "title": f"医药魔方快讯：Daraxonrasib ({nct_id}) 公布突破性数据",
            "source_name": "医药魔方",
            "url": "https://mp.weixin.qq.com/s/test-123",
            "evidence_tier": "L4",
            "content": "重复投喂的正文内容，用于验证按 URL 去重逻辑。",
        },
        follow_redirects=False,
    )
    assert resp_dup.status_code == 303

    # 2. RSS feed import using FastAPI dependency_overrides
    rss_fake = FakeRssEndpoint()
    async with rss_fake.client() as rss_client:
        from src.main import app

        async def _override_client():
            yield rss_client

        app.dependency_overrides[get_http_client] = _override_client
        try:
            rss_resp = await admin_client.post(
                "/admin/import/rss",
                data={
                    "feed_url": "https://news.example.com/feed.xml",
                    "source_name": "FierceBiotech",
                    "evidence_tier": "L4",
                    "oncology_only": "true",
                },
                follow_redirects=False,
            )
            assert rss_resp.status_code == 303
        finally:
            app.dependency_overrides.pop(get_http_client, None)

    async with session_factory() as session:
        news_cnt = int(
            (
                await session.execute(
                    select(func.count(EvidenceDoc.id)).where(
                        EvidenceDoc.doc_type == DocType.WECHAT_NEWS
                    )
                )
            ).scalar_one()
        )
        # 1 manual article + 1 oncology RSS item (toothpaste filtered out)
        assert news_cnt == 2
        link_cnt = int(
            (
                await session.execute(
                    select(func.count(DocEntityLink.id)).where(
                        DocEntityLink.doc_type == DocType.WECHAT_NEWS
                    )
                )
            ).scalar_one()
        )
        # Manual links Daraxonrasib + NCT07793253 (2) + RSS links Daraxonrasib (1) = 3
        assert link_cnt == 3
        ev_cnt = int(
            (
                await session.execute(
                    select(func.count(RdEvent.id)).where(RdEvent.evidence_tier == EvidenceTier.L4)
                )
            ).scalar_one()
        )
        assert ev_cnt == 2
