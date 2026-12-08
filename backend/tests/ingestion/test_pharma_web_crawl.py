import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import EntityType
from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_web_targets,
    load_pharma_watchlist,
)
from src.ingestion.pharma_web_crawl import (
    SOURCE_CODE,
    CrawledPage,
    _is_blocked_page,
    clean_detail_markdown,
    extract_news_items,
    parse_news_date,
    run_pharma_web_sync,
)
from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent


class _FakeWebFetcher:
    """In-memory mock WebFetcher recording request order and serving fixture pages."""

    def __init__(self, pages: dict[str, CrawledPage]) -> None:
        self._pages = pages
        self.requested_urls: list[str] = []
        self.detail_urls: list[str] = []

    async def fetch(self, url: str, *, exclude_chrome: bool = False) -> CrawledPage:
        self.requested_urls.append(url)
        if exclude_chrome:
            self.detail_urls.append(url)
        return self._pages[url]


def test_default_watchlist_web_targets() -> None:
    entries = load_pharma_watchlist(DEFAULT_WATCHLIST_PATH)
    targets = get_web_targets(entries)
    codes = {entry.code for entry, _ in targets}
    assert codes == {
        "hengrui",
        "akeso",
        "xtalpi",
        "insilico_medicine",
        "innovent",
        "kelun_biotech",
    }
    for _, src in targets:
        assert src.tier == EvidenceTier.L3
        assert src.enabled is True


def test_parse_news_date_variants() -> None:
    assert parse_news_date("2026-12-03") == datetime(2026, 12, 3, tzinfo=UTC)
    assert parse_news_date("2026年11月24日") == datetime(2026, 11, 24, tzinfo=UTC)
    assert parse_news_date("十二月 03, 2026") == datetime(2026, 12, 3, tzinfo=UTC)
    assert parse_news_date("December 3, 2026") == datetime(2026, 12, 3, tzinfo=UTC)
    assert parse_news_date("no date here") is None


def test_extract_news_items_for_all_four_sites() -> None:
    hengrui_page = CrawledPage(
        url="https://www.hengrui.com/media/NewsType-0.html",
        status_code=200,
        success=True,
        links=[
            {
                "href": "/media/detail-1081.html",
                "text": "恒瑞创新药甲苯磺酸瑞马唑仑新适应症上市申报获受理 2026-12-03",
                "title": "",
            },
            {"href": "/RD/pipeline.html", "text": "研发管线", "title": ""},
        ],
    )
    hengrui_items = extract_news_items(
        "hengrui", hengrui_page, "https://www.hengrui.com/media/NewsType-0.html"
    )
    assert len(hengrui_items) == 1
    assert hengrui_items[0].url == "https://www.hengrui.com/media/detail-1081.html"
    assert hengrui_items[0].title == "恒瑞创新药甲苯磺酸瑞马唑仑新适应症上市申报获受理"
    assert hengrui_items[0].published_at == datetime(2026, 12, 3, tzinfo=UTC)

    akeso_page = CrawledPage(
        url="https://www.akesobio.com/cn/media/akeso-news/",
        status_code=200,
        success=True,
        links=[
            {
                "href": "https://www.akesobio.com/cn/media/akeso-news/20261201/",
                "text": "",
                "title": "依沃西全球III期HARMONi-3研究取得PFS显著阳性结果",
            }
        ],
    )
    akeso_items = extract_news_items(
        "akeso", akeso_page, "https://www.akesobio.com/cn/media/akeso-news/"
    )
    assert len(akeso_items) == 1
    assert akeso_items[0].published_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert "HARMONi-3" in akeso_items[0].title

    xtalpi_page = CrawledPage(
        url="https://www.xtalpi.com/category/news/",
        status_code=200,
        success=True,
        links=[
            {"href": "https://www.xtalpi.com/xmartchem", "text": "XmartChem 工作站", "title": ""},
            {
                "href": "https://www.xtalpi.com/kqtd-126/",
                "text": "晶泰资讯 晶泰科技自研创新药KQTD-126提交中国IND申请",
                "title": "",
            },
        ],
    )
    xtalpi_items = extract_news_items("xtalpi", xtalpi_page, "https://www.xtalpi.com/category/news/")
    assert len(xtalpi_items) == 1
    assert xtalpi_items[0].title == "晶泰科技自研创新药KQTD-126提交中国IND申请"

    insilico_page = CrawledPage(
        url="https://insilico.com/news",
        status_code=200,
        success=True,
        links=[
            {
                "href": "https://insilico.com/news/pr8951ba20602e-ism6331-esmo-2026",
                "text": "十月 26, 2026  Insilico Medicine Reports 40% ORR for ISM6331 in Cancer",
                "title": "",
            }
        ],
    )
    insilico_items = extract_news_items("insilico", insilico_page, "https://insilico.com/news")
    assert len(insilico_items) == 1
    assert insilico_items[0].published_at == datetime(2026, 10, 26, tzinfo=UTC)
    assert insilico_items[0].title.startswith("Insilico Medicine Reports")


def test_clean_detail_markdown_strips_nav_and_recommendations() -> None:
    raw_xtalpi = (
        "[Skip](https://www.xtalpi.com/#content)\n"
        "# 晶泰科技自研创新药KQTD-126提交中国IND申请\n"
        "发布于 2026-12-03\n\n正文内容。\n"
        "#### 推荐文章\n推荐链接"
    )
    cleaned = clean_detail_markdown("xtalpi", raw_xtalpi)
    assert cleaned.startswith("# 晶泰科技自研创新药KQTD-126")
    assert "推荐文章" not in cleaned
    assert "Skip" not in cleaned


async def test_pharma_web_sync_persists_dedups_and_respects_delays(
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
                        "code": "akeso",
                        "name": "Akeso, Inc.",
                        "zh_name": "康方生物",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "hkex_code": "09926",
                        "web_sources": [
                            {
                                "name": "康方生物官网公司新闻",
                                "list_url": "https://www.akesobio.com/cn/media/akeso-news/",
                                "parser": "akeso",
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

    pages = {
        "https://www.akesobio.com/cn/media/akeso-news/": CrawledPage(
            url="https://www.akesobio.com/cn/media/akeso-news/",
            status_code=200,
            success=True,
            links=[
                {
                    "href": "https://www.akesobio.com/cn/media/akeso-news/20261201/",
                    "text": "",
                    "title": "依沃西全球III期HARMONi-3研究肺癌PFS阳性结果",
                },
                {
                    "href": "https://www.akesobio.com/cn/media/akeso-news/20261124/",
                    "text": "",
                    "title": "康方生物双抗肺癌二线临床最新进展",
                },
                {
                    "href": "https://www.akesobio.com/cn/media/akeso-news/20261119/",
                    "text": "",
                    "title": "依沃西非小细胞肺癌全球III期研究启动",
                },
            ],
        ),
        "https://www.akesobio.com/cn/media/akeso-news/20261201/": CrawledPage(
            url="https://www.akesobio.com/cn/media/akeso-news/20261201/",
            status_code=200,
            success=True,
            markdown="2026-12-01\n依沃西联合化疗一线治疗鳞状非小细胞肺癌（NSCLC）III期取得PFS阳性结果。",
        ),
        "https://www.akesobio.com/cn/media/akeso-news/20261124/": CrawledPage(
            url="https://www.akesobio.com/cn/media/akeso-news/20261124/",
            status_code=200,
            success=True,
            markdown="2026-11-24\n康方生物双特异性抗体在肺癌二线临床研究中取得积极结果。",
        ),
    }

    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    fetcher1 = _FakeWebFetcher(pages)
    summary1 = await run_pharma_web_sync(
        session_factory,
        fetcher=fetcher1,
        watchlist_path=watchlist_file,
        max_articles_per_site=2,
        min_delay_s=3.0,
        max_delay_s=5.0,
        site_cooldown_s=5.0,
        sleep_fn=fake_sleep,
    )

    assert summary1.status == SyncStatus.SUCCESS
    assert summary1.items_discovered == 3
    assert summary1.detail_fetches == 2  # Capped at max_articles_per_site=2
    assert summary1.created == 2
    assert len(fetcher1.detail_urls) == 2
    assert len(sleep_calls) == 2
    assert all(3.0 <= delay <= 5.0 for delay in sleep_calls)

    async with session_factory() as session:
        src = (
            await session.execute(select(DataSource).where(DataSource.code == SOURCE_CODE))
        ).scalar_one()
        assert src.last_synced_at is not None

        run = await session.get(SyncRun, summary1.run_id)
        assert run is not None
        assert run.status == SyncStatus.SUCCESS
        assert run.records_inserted == 2

        docs = list((await session.execute(select(EvidenceDoc))).scalars())
        assert len(docs) == 2
        assert all(doc.doc_type == DocType.WECHAT_NEWS for doc in docs)
        assert all(doc.evidence_tier == EvidenceTier.L3 for doc in docs)

        events = list((await session.execute(select(RdEvent))).scalars())
        assert len(events) == 2

        org_links = (
            await session.execute(
                select(func.count())
                .select_from(DocEntityLink)
                .where(DocEntityLink.entity_type == EntityType.ORGANIZATION)
            )
        ).scalar()
        assert org_links == 2

    # Second run: first two articles must be skipped BEFORE fetching detail pages!
    pages["https://www.akesobio.com/cn/media/akeso-news/20261119/"] = CrawledPage(
        url="https://www.akesobio.com/cn/media/akeso-news/20261119/",
        status_code=200,
        success=True,
        markdown="2026-11-19\n依沃西启动非小细胞肺癌全球III期研究。",
    )
    fetcher2 = _FakeWebFetcher(pages)
    summary2 = await run_pharma_web_sync(
        session_factory,
        fetcher=fetcher2,
        watchlist_path=watchlist_file,
        max_articles_per_site=2,
        min_delay_s=3.0,
        max_delay_s=5.0,
        sleep_fn=fake_sleep,
    )
    assert summary2.status == SyncStatus.SUCCESS
    assert summary2.detail_fetches == 1
    assert summary2.created == 1
    assert summary2.skipped == 2
    assert fetcher2.detail_urls == ["https://www.akesobio.com/cn/media/akeso-news/20261119/"]


async def test_pharma_web_sync_circuit_breaks_on_rate_limit(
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
                        "web_sources": [
                            {
                                "name": "恒瑞新闻速递",
                                "list_url": "https://www.hengrui.com/media/NewsType-0.html",
                                "parser": "hengrui",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    },
                    {
                        "code": "akeso",
                        "name": "Akeso, Inc.",
                        "zh_name": "康方生物",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "web_sources": [
                            {
                                "name": "康方公司新闻",
                                "list_url": "https://www.akesobio.com/cn/media/akeso-news/",
                                "parser": "akeso",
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

    pages = {
        "https://www.hengrui.com/media/NewsType-0.html": CrawledPage(
            url="https://www.hengrui.com/media/NewsType-0.html",
            status_code=429,
            success=False,
            markdown="Too Many Requests",
        ),
        "https://www.akesobio.com/cn/media/akeso-news/": CrawledPage(
            url="https://www.akesobio.com/cn/media/akeso-news/",
            status_code=200,
            success=True,
            links=[
                {
                    "href": "https://www.akesobio.com/cn/media/akeso-news/20261201/",
                    "text": "依沃西实体瘤III期阳性结果",
                    "title": "",
                }
            ],
        ),
        "https://www.akesobio.com/cn/media/akeso-news/20261201/": CrawledPage(
            url="https://www.akesobio.com/cn/media/akeso-news/20261201/",
            status_code=200,
            success=True,
            markdown="依沃西非小细胞肺癌III期研究达到终点。",
        ),
    }

    async def noop_sleep(_seconds: float) -> None:
        return None

    fetcher = _FakeWebFetcher(pages)
    summary = await run_pharma_web_sync(
        session_factory,
        fetcher=fetcher,
        watchlist_path=watchlist_file,
        sleep_fn=noop_sleep,
    )

    assert summary.status == SyncStatus.PARTIAL
    assert summary.sites_failed == 1
    assert summary.created == 1
    assert len(summary.errors) == 1
    assert "HTTP 429" in summary.errors[0]


def test_extract_innovent_and_kelun_and_wechat_block_detection() -> None:
    innovent_list = CrawledPage(
        url="https://cn.innoventbio.com/api/reports?limit=20&offset=0",
        status_code=200,
        success=True,
        markdown=json.dumps(
            {
                "success": True,
                "data": [
                    {
                        "id": 722,
                        "title": "信达生物宣布坦康阿妥塔单抗（CLDN18.2 ADC）获SAKIGAKE认定",
                        "published_at": "2026-11-17 00:00:00",
                    }
                ],
            },
            ensure_ascii=False,
        ),
    )
    innovent_items = extract_news_items(
        "innovent",
        innovent_list,
        "https://cn.innoventbio.com/api/reports?limit=20&offset=0",
    )
    assert len(innovent_items) == 1
    assert innovent_items[0].url == "https://cn.innoventbio.com/#/news/722"
    assert innovent_items[0].detail_url == "https://cn.innoventbio.com/api/reports/722"
    assert innovent_items[0].published_at == datetime(2026, 11, 17, tzinfo=UTC)

    detail_json = json.dumps(
        {
            "success": True,
            "data": {
                "title": "信达生物宣布",
                "content": "<p>用于胃癌及胰腺癌等恶性肿瘤。</p><p>二期临床数据积极。</p>",
            },
        },
        ensure_ascii=False,
    )
    cleaned = clean_detail_markdown("innovent", detail_json)
    assert "胃癌及胰腺癌" in cleaned
    assert "<p>" not in cleaned

    kelun_html = """
    <html><body>
      <div class="text-box">
        <p class="time">2026年12月03日</p>
        <h3 class="title h-text">科伦博泰入选“2026中国医药上市公司ESG竞争力TOP20”</h3>
        <p class="ms h-text"></p>
        <div class="contens" style="display:none;"></div>
        <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/esg123">
      </div>
      <div class="text-box">
        <p class="time">2026年11月16日</p>
        <h3 class="title h-text">科伦博泰芦康沙妥珠单抗用于肺癌III期研究达到主要终点</h3>
        <p class="ms h-text">非小细胞肺癌TROP2 ADC取得突破</p>
        <div class="contens" style="display:none;"></div>
        <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/adc456">
      </div>
      <div class="text-box">
        <p class="time">2026年10月01日</p>
        <h3 class="title h-text">科伦博泰发布实体瘤管线最新进展</h3>
        <div class="contens" style="display:none;"><p>站内全文：晚期实体瘤临床积极结果。</p></div>
        <input type="hidden" class="otherlinks" value="">
      </div>
    </body></html>
    """
    kelun_page = CrawledPage(
        url="https://www.kelun-biotech.com/newsCenter.aspx?mid=18",
        status_code=200,
        success=True,
        html=kelun_html,
    )
    kelun_items = extract_news_items(
        "kelun_biotech",
        kelun_page,
        "https://www.kelun-biotech.com/newsCenter.aspx?mid=18",
    )
    assert len(kelun_items) == 3
    assert kelun_items[1].url == "https://mp.weixin.qq.com/s/adc456"
    assert kelun_items[1].inline_body is not None
    assert "原文链接：https://mp.weixin.qq.com/s/adc456" in kelun_items[1].inline_body
    assert kelun_items[2].inline_body == "站内全文：晚期实体瘤临床积极结果。"

    wx_blocked = CrawledPage(
        url="https://mp.weixin.qq.com/s/abc",
        status_code=302,
        success=True,
        markdown="## 环境异常 当前环境异常，完成验证后即可继续访问。",
    )
    assert _is_blocked_page(wx_blocked) is not None


async def test_pharma_web_sync_batch2_innovent_and_kelun(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    watchlist_file = tmp_path / "watchlist_b2.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "innovent",
                        "name": "Innovent Biologics",
                        "zh_name": "信达生物",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "hkex_code": "01801",
                        "web_sources": [
                            {
                                "name": "信达生物官网新闻中心",
                                "list_url": "https://cn.innoventbio.com/api/reports?limit=20&offset=0",
                                "parser": "innovent",
                                "tier": "L3",
                                "oncology_only": True,
                                "enabled": True,
                            }
                        ],
                        "enabled": True,
                    },
                    {
                        "code": "kelun_biotech",
                        "name": "Sichuan Kelun-Biotech",
                        "zh_name": "科伦博泰",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "hkex_code": "06990",
                        "web_sources": [
                            {
                                "name": "科伦博泰官网新闻中心",
                                "list_url": "https://www.kelun-biotech.com/newsCenter.aspx?mid=18",
                                "parser": "kelun_biotech",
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

    pages = {
        "https://cn.innoventbio.com/api/reports?limit=20&offset=0": CrawledPage(
            url="https://cn.innoventbio.com/api/reports?limit=20&offset=0",
            status_code=200,
            success=True,
            markdown=json.dumps(
                {
                    "success": True,
                    "data": [
                        {
                            "id": 722,
                            "title": "信达生物CLDN18.2 ADC获突破认定用于胃癌",
                            "published_at": "2026-11-17 00:00:00",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
        ),
        "https://cn.innoventbio.com/api/reports/722": CrawledPage(
            url="https://cn.innoventbio.com/api/reports/722",
            status_code=200,
            success=True,
            markdown=json.dumps(
                {
                    "success": True,
                    "data": {"content": "<p>晚期胃癌III期临床研究结果公布。</p>"},
                },
                ensure_ascii=False,
            ),
        ),
        "https://www.kelun-biotech.com/newsCenter.aspx?mid=18": CrawledPage(
            url="https://www.kelun-biotech.com/newsCenter.aspx?mid=18",
            status_code=200,
            success=True,
            html="""
            <div class="text-box">
              <p class="time">2026年12月03日</p>
              <h3 class="title h-text">科伦博泰入选ESG竞争力TOP20</h3>
              <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/esg1">
            </div>
            <div class="text-box">
              <p class="time">2026年11月30日</p>
              <h3 class="title h-text">科伦博泰获双奖认可</h3>
              <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/awd2">
            </div>
            <div class="text-box">
              <p class="time">2026年11月29日</p>
              <h3 class="title h-text">科伦博泰入选科技创新案例</h3>
              <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/awd3">
            </div>
            <div class="text-box">
              <p class="time">2026年11月16日</p>
              <h3 class="title h-text">科伦博泰佳泰莱®新增适应症纳入医保目录</h3>
              <input type="hidden" class="otherlinks" value="https://mp.weixin.qq.com/s/onco1">
            </div>
            """,
        ),
    }

    async def noop_sleep(_seconds: float) -> None:
        return None

    fetcher = _FakeWebFetcher(pages)
    first = await run_pharma_web_sync(
        session_factory,
        fetcher=fetcher,
        watchlist_path=watchlist_file,
        max_articles_per_site=2,
        sleep_fn=noop_sleep,
    )
    assert first.status == SyncStatus.SUCCESS
    assert first.created == 2
    assert first.skipped == 3
    assert first.detail_fetches == 1
    assert fetcher.detail_urls == ["https://cn.innoventbio.com/api/reports/722"]

    async with session_factory() as session:
        urls = set((await session.execute(select(EvidenceDoc.url))).scalars())
        assert urls == {
            "https://cn.innoventbio.com/#/news/722",
            "https://mp.weixin.qq.com/s/onco1",
        }

    # Re-run must be idempotent for already persisted docs
    fetcher2 = _FakeWebFetcher(pages)
    second = await run_pharma_web_sync(
        session_factory,
        fetcher=fetcher2,
        watchlist_path=watchlist_file,
        sleep_fn=noop_sleep,
    )
    assert second.status == SyncStatus.SUCCESS
    assert second.created == 0
