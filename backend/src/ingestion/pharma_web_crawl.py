import asyncio
import hashlib
import json
import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import EntityType
from src.drugs.models import EntityAlias
from src.ingestion import service as ingestion_service
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.importer import ONCOLOGY_KEYWORDS, _article_external_id, import_manual_article
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.pharma_watchlist import (
    PharmaWatchlistEntry,
    PharmaWebSource,
    get_web_targets,
    load_pharma_watchlist,
    upsert_watchlist_organizations,
)
from src.intelligence.ai_pharma import classify_ai_pharma_signal
from src.intelligence.constants import DocType
from src.intelligence.models import EvidenceDoc

logger = logging.getLogger(__name__)

SOURCE_CODE = "pharma_web_crawl"
ProgressCallback = Callable[[str], None]
SleepFn = Callable[[float], Awaitable[None]]

_BLOCKED_STATUS_CODES = {403, 412, 429, 503}
_BLOCKED_TEXT_MARKERS: tuple[str, ...] = (
    "verify you are human",
    "access denied",
    "attention required! | cloudflare",
    "just a moment...",
    "captcha",
    "人机验证",
    "安全验证",
    "当前环境异常",
    "完成验证后即可继续访问",
    "访问频率过高",
    "您的访问过于频繁",
)

_CN_MONTHS: dict[str, int] = {
    "一月": 1,
    "二月": 2,
    "三月": 3,
    "四月": 4,
    "五月": 5,
    "六月": 6,
    "七月": 7,
    "八月": 8,
    "九月": 9,
    "十月": 10,
    "十一月": 11,
    "十二月": 12,
}
_EN_MONTHS: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_ISO_DATE_RE = re.compile(r"(20\d{2})[-/.年|\s]+(\d{1,2})[-/.月|\s]+(\d{1,2})日?")
_CN_MONTH_DATE_RE = re.compile(
    r"(十二月|十一月|十月|九月|八月|七月|六月|五月|四月|三月|二月|一月)\s*(\d{1,2}),?\s*(20\d{2})"
)
_EN_MONTH_DATE_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+(\d{1,2}),?\s+(20\d{2})\b",
    re.IGNORECASE,
)
_MD_LINK_RE = re.compile(r"\[([^\]]{1,220})\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")

_XTALPI_EXCLUDED_PATHS: tuple[str, ...] = (
    "/category/",
    "/tag/",
    "/page/",
    "/wp-content/",
    "/contact",
    "/about",
    "/career",
    "/media_library",
    "/technology",
    "/lab_automation",
    "/xmartchem",
    "/chemplus",
    "/patsight",
    "/xfep",
    "/xmolgen",
    "/approach_",
    "/corporate_culture",
    "/experimental-",
)


@dataclass(slots=True)
class CrawledPage:
    """Normalized page fetch result returned by a WebFetcher."""

    url: str
    status_code: int | None
    success: bool
    markdown: str = ""
    html: str = ""
    links: list[dict[str, str]] = field(default_factory=list)
    error_message: str | None = None


class WebFetcher(Protocol):
    """Protocol for fetching rendered pages (Crawl4AI in prod, mocks in tests)."""

    async def fetch(self, url: str, *, exclude_chrome: bool = False) -> CrawledPage:
        """Fetch a single URL and return rendered markdown and extracted links."""


@dataclass(slots=True)
class NewsListItem:
    """Candidate article discovered on a company news list page."""

    title: str
    url: str
    published_at: datetime | None = None
    detail_url: str | None = None
    inline_body: str | None = None


@dataclass(slots=True)
class PharmaWebSummary:
    """Aggregated outcome across all crawled official pharma websites."""

    status: SyncStatus
    run_id: int
    companies_checked: int = 0
    sites_checked: int = 0
    sites_failed: int = 0
    items_discovered: int = 0
    detail_fetches: int = 0
    matched_oncology: int = 0
    created: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


class Crawl4AiFetcher:
    """Polite single-browser Crawl4AI fetcher using local Chrome/Chromium."""

    def __init__(
        self,
        *,
        chrome_channel: str = "chrome",
        page_timeout_ms: int = 35000,
        delay_before_return_html: float = 3.0,
    ) -> None:
        self._chrome_channel = chrome_channel
        self._page_timeout_ms = page_timeout_ms
        self._delay_before_return_html = delay_before_return_html
        self._crawler: Any = None
        self._cache_bypass: Any = None
        self._run_config_cls: Any = None

    async def __aenter__(self) -> "Crawl4AiFetcher":
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
        except ImportError as exc:
            raise RuntimeError(
                "crawl4ai is not installed; install with: uv sync --extra crawl"
            ) from exc

        browser_cfg = BrowserConfig(
            headless=True,
            verbose=False,
            chrome_channel=self._chrome_channel,
            channel=self._chrome_channel,
        )
        self._cache_bypass = CacheMode.BYPASS
        self._run_config_cls = CrawlerRunConfig
        self._crawler = AsyncWebCrawler(config=browser_cfg)
        await self._crawler.__aenter__()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._crawler is not None:
            await self._crawler.__aexit__(exc_type, exc, tb)
            self._crawler = None

    async def fetch(self, url: str, *, exclude_chrome: bool = False) -> CrawledPage:
        """Render and extract markdown + internal links for a single URL."""
        if "cn.innoventbio.com/api/" in url.lower():
            timeout_s = max(10.0, self._page_timeout_ms / 1000.0)
            async with httpx.AsyncClient(
                timeout=timeout_s,
                follow_redirects=True,
                headers={"User-Agent": ingestion_settings.USER_AGENT},
            ) as client:
                resp = await client.get(url)
            return CrawledPage(
                url=str(resp.url),
                status_code=resp.status_code,
                success=resp.status_code == 200,
                markdown=resp.text,
                html="",
            )

        if self._crawler is None or self._run_config_cls is None:
            raise RuntimeError("Crawl4AiFetcher must be used as an async context manager")

        cfg = self._run_config_cls(
            wait_until="domcontentloaded",
            delay_before_return_html=self._delay_before_return_html,
            page_timeout=self._page_timeout_ms,
            cache_mode=self._cache_bypass,
            excluded_tags=["nav", "header", "footer"] if exclude_chrome else None,
        )
        res = await self._crawler.arun(url=url, config=cfg)
        links: list[dict[str, str]] = []
        raw_links = getattr(res, "links", None) or {}
        for item in raw_links.get("internal", []):
            links.append(
                {
                    "href": str(item.get("href") or ""),
                    "text": str(item.get("text") or ""),
                    "title": str(item.get("title") or ""),
                }
            )
        return CrawledPage(
            url=str(getattr(res, "url", None) or url),
            status_code=getattr(res, "status_code", None),
            success=bool(getattr(res, "success", False)),
            markdown=str(getattr(res, "markdown", None) or ""),
            html=str(getattr(res, "html", None) or ""),
            links=links,
            error_message=getattr(res, "error_message", None),
        )


def parse_news_date(text: str | None) -> datetime | None:
    """Parse Chinese, English, or ISO date strings into a UTC midnight datetime."""
    if not text:
        return None

    m = _ISO_DATE_RE.search(text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=UTC)
        except ValueError:
            pass

    m_cn = _CN_MONTH_DATE_RE.search(text)
    if m_cn:
        month = _CN_MONTHS.get(m_cn.group(1))
        if month is not None:
            try:
                return datetime(int(m_cn.group(3)), month, int(m_cn.group(2)), tzinfo=UTC)
            except ValueError:
                pass

    m_en = _EN_MONTH_DATE_RE.search(text)
    if m_en:
        month = _EN_MONTHS.get(m_en.group(1).lower())
        if month is not None:
            try:
                return datetime(int(m_en.group(3)), month, int(m_en.group(2)), tzinfo=UTC)
            except ValueError:
                pass

    return None


def _is_blocked_page(page: CrawledPage) -> str | None:
    """Detect HTTP rate-limit/WAF blocks or CAPTCHA challenge pages."""
    if page.status_code in _BLOCKED_STATUS_CODES:
        return f"HTTP {page.status_code} block/rate-limit"

    haystack = f"{page.error_message or ''}\n{page.markdown[:3000]}".lower()
    for marker in _BLOCKED_TEXT_MARKERS:
        if marker in haystack:
            return f"Blocked by anti-bot/CAPTCHA marker: {marker}"

    if not page.success:
        return page.error_message or "Crawl failed"

    return None


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _iter_candidate_links(page: CrawledPage, base_url: str) -> list[tuple[str, str]]:
    """Yield (full_url, clean_label) pairs from structured links and markdown links."""
    pairs: list[tuple[str, str]] = []
    for item in page.links:
        href = (item.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "mailto:", "#")):
            continue
        label = _clean_whitespace(item.get("text") or item.get("title") or "")
        pairs.append((urljoin(base_url, href), label))

    for match in _MD_LINK_RE.finditer(page.markdown):
        label = _clean_whitespace(match.group(1))
        href = match.group(2).strip()
        link_title = _clean_whitespace(match.group(3) or "")
        if not href or href.startswith(("javascript:", "mailto:", "#")):
            continue
        if label.startswith("!["):
            label = link_title
        pairs.append((urljoin(base_url, href), label or link_title))

    return pairs


def _parse_json_payload(raw_text: str) -> Any:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if text.startswith("<pre"):
        soup = BeautifulSoup(text, "html.parser")
        text = soup.get_text()
    return json.loads(text)


def _extract_innovent_items(page: CrawledPage) -> list[NewsListItem]:
    if not page.markdown.strip():
        return []
    try:
        payload = _parse_json_payload(page.markdown)
    except json.JSONDecodeError:
        logger.warning("Failed to parse Innovent news JSON from %s", page.url)
        return []

    items: list[NewsListItem] = []
    seen_urls: set[str] = set()
    for raw in payload.get("data") or []:
        item_id = raw.get("id")
        title = _clean_whitespace(str(raw.get("title") or ""))
        if not item_id or not title:
            continue
        canonical_url = f"https://cn.innoventbio.com/#/news/{item_id}"
        if canonical_url in seen_urls:
            continue
        seen_urls.add(canonical_url)
        items.append(
            NewsListItem(
                title=title,
                url=canonical_url,
                published_at=parse_news_date(str(raw.get("published_at") or "")),
                detail_url=f"https://cn.innoventbio.com/api/reports/{item_id}",
            )
        )
    return items


def _extract_kelun_items(page: CrawledPage, list_url: str, base_url: str) -> list[NewsListItem]:
    if not page.html.strip():
        return []
    soup = BeautifulSoup(page.html, "html.parser")
    items: list[NewsListItem] = []
    seen_urls: set[str] = set()

    for box in soup.select(".text-box"):
        title_el = box.select_one("h3.title") or box.select_one("h3")
        title = _clean_whitespace(title_el.get_text(" ", strip=True)) if title_el else ""
        if len(title) < 6:
            continue

        time_el = box.select_one("p.time")
        pub_dt = parse_news_date(time_el.get_text(" ", strip=True) if time_el else "")
        ms_el = box.select_one("p.ms")
        summary = _clean_whitespace(ms_el.get_text(" ", strip=True)) if ms_el else ""
        contens_el = box.select_one("div.contens")
        contens_text = contens_el.get_text("\n", strip=True) if contens_el else ""
        link_inp = box.select_one("input.otherlinks")
        raw_link = (link_inp.get("value") or "").strip() if link_inp else ""

        if raw_link:
            canonical_url = (
                raw_link
                if raw_link.startswith(("http://", "https://"))
                else urljoin(base_url, raw_link)
            )
        else:
            digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
            canonical_url = f"{list_url}#kelun-{digest}"

        if canonical_url in seen_urls:
            continue
        seen_urls.add(canonical_url)

        inline_body: str | None = None
        if contens_text:
            inline_body = contens_text
        elif "mp.weixin.qq.com" in canonical_url.lower() or not raw_link:
            parts = [title]
            if summary:
                parts.append(summary)
            if raw_link:
                parts.append(f"原文链接：{canonical_url}")
            inline_body = "\n\n".join(parts)

        items.append(
            NewsListItem(
                title=title,
                url=canonical_url,
                published_at=pub_dt,
                inline_body=inline_body,
            )
        )
    return items


def extract_news_items(parser: str, page: CrawledPage, list_url: str) -> list[NewsListItem]:
    """Deterministically extract article links from a company's news list page."""
    parser_key = parser.strip().lower()
    base_url = page.url or list_url
    if parser_key == "innovent":
        return _extract_innovent_items(page)
    if parser_key == "kelun_biotech":
        return _extract_kelun_items(page, list_url, base_url)

    items: list[NewsListItem] = []
    seen_urls: set[str] = set()

    for full_url, raw_label in _iter_candidate_links(page, base_url):
        if full_url == base_url or full_url in seen_urls:
            continue
        label = raw_label.lstrip("* ").strip()
        if not label or label.startswith("![") or len(label) < 6:
            continue

        if parser_key == "hengrui":
            if not re.search(r"/media/detail-\d+\.html$", full_url, re.IGNORECASE):
                continue
            pub_dt = parse_news_date(label)
            clean_title = _ISO_DATE_RE.sub("", label).strip(" |-")
            if not clean_title:
                continue
            seen_urls.add(full_url)
            items.append(NewsListItem(title=clean_title, url=full_url, published_at=pub_dt))

        elif parser_key == "akeso":
            m_akeso = re.search(r"/cn/media/akeso-news/(\d{8})/?$", full_url, re.IGNORECASE)
            if not m_akeso:
                continue
            ymd = m_akeso.group(1)
            pub_dt = datetime(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]), tzinfo=UTC)
            seen_urls.add(full_url)
            items.append(NewsListItem(title=label, url=full_url, published_at=pub_dt))

        elif parser_key == "xtalpi":
            lower_url = full_url.lower()
            if not lower_url.startswith("https://www.xtalpi.com/"):
                continue
            if any(excl in lower_url for excl in _XTALPI_EXCLUDED_PATHS):
                continue
            if "晶泰资讯" not in label:
                continue
            clean_title = re.sub(r"^(?:晶泰资讯\s*)+", "", label).strip(" |-")
            if len(clean_title) < 6:
                continue
            seen_urls.add(full_url)
            items.append(NewsListItem(title=clean_title, url=full_url, published_at=None))

        elif parser_key == "insilico":
            if not re.search(r"insilico\.com/news/pr[0-9a-f]+", full_url, re.IGNORECASE):
                continue
            pub_dt = parse_news_date(label)
            clean_title = _CN_MONTH_DATE_RE.sub("", label)
            clean_title = _EN_MONTH_DATE_RE.sub("", clean_title).strip(" |-")
            if not clean_title:
                continue
            seen_urls.add(full_url)
            items.append(NewsListItem(title=clean_title, url=full_url, published_at=pub_dt))

        else:
            raise ValueError(f"Unsupported pharma web parser: {parser}")

    return items


def clean_detail_markdown(parser: str, markdown: str, fallback_title: str = "") -> str:
    """Trim navigation header and footer noise from a rendered detail page."""
    text = markdown.strip()
    if not text:
        return ""

    parser_key = parser.strip().lower()

    if parser_key == "hengrui":
        for marker in ("#### 新闻速递", "#### 焦点新闻", ">[新闻与媒体]"):
            idx = text.find(marker)
            if idx != -1:
                text = text[idx:]
                break
        if fallback_title and fallback_title in text:
            t_idx = text.find(fallback_title)
            if t_idx != -1 and t_idx > 200:
                text = text[max(0, t_idx - 30) :]
        for tail_marker in ("苏ICP备", "苏公网安备", "版权所有"):
            t_idx = text.find(tail_marker)
            if t_idx > 20:
                text = text[:t_idx]
                break

    elif parser_key == "xtalpi":
        h1_idx = text.find("\n# ")
        if h1_idx != -1:
            text = text[h1_idx + 1 :]
        for tail_marker in ("\n#####  人工智能 + 机器人", "\n#### 推荐文章"):
            t_idx = text.find(tail_marker)
            if t_idx > 20:
                text = text[:t_idx]
                break

    elif parser_key == "insilico":
        for marker in ("Press Releases", "\n# "):
            idx = text.find(marker)
            if idx != -1:
                text = text[idx:].lstrip()
                break

    elif parser_key == "akeso":
        tail_idx = text.find("\n说明：本文作为康方生物的新闻发布")
        if tail_idx > 20:
            text = text[:tail_idx]

    elif parser_key == "innovent":
        try:
            payload = _parse_json_payload(text)
        except json.JSONDecodeError:
            return text.strip()
        content_html = str((payload.get("data") or {}).get("content") or "")
        if content_html:
            plain = BeautifulSoup(content_html, "html.parser").get_text("\n", strip=True)
            text = re.sub(r"\n{3,}", "\n\n", plain)

    return text.strip()


async def ensure_pharma_web_source(session: AsyncSession) -> DataSource:
    """Idempotently register the pharma_web_crawl DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="国内药企官网新闻爬虫 (Crawl4AI)",
        category="企业公开披露",
        source_kind=SourceKind.DISCLOSURE,
        collection_level=CollectionLevel.L3,
        tier=SourceTier.P0,
        operator="国内重点药企官网",
        url="config/pharma_watchlist.json",
        access_policy="Crawl4AI 礼貌低频采集 (单并发/随机延时/URL预去重)",
        description=(
            "恒瑞医药、信达生物、康方生物、科伦博泰、晶泰科技、英矽智能等国内创新药企官网新闻中心直接抓取"
        ),
        is_enabled=True,
        extra_meta={"origin": "builtin_watchlist_web"},
    )
    session.add(source)
    await session.flush()
    return source


async def _polite_sleep(
    sleep_fn: SleepFn,
    min_delay_s: float,
    max_delay_s: float,
) -> None:
    low = max(0.0, min_delay_s)
    high = max(low, max_delay_s)
    if high <= 0:
        return
    await sleep_fn(random.uniform(low, high))


async def _article_exists(session: AsyncSession, title: str, url: str) -> bool:
    ext_id = _article_external_id(title, "", url)
    existing_id = (
        await session.execute(
            select(EvidenceDoc.id).where(
                EvidenceDoc.doc_type == DocType.WECHAT_NEWS,
                EvidenceDoc.external_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    return existing_id is not None


async def _load_drug_alias_terms(session: AsyncSession) -> list[str]:
    return [
        a.lower()
        for a in (
            await session.execute(
                select(EntityAlias.alias).where(EntityAlias.entity_type == EntityType.DRUG)
            )
        ).scalars()
        if len(a) >= 5
    ][:500]


_ONCOLOGY_DRUG_KEYWORDS: tuple[str, ...] = (
    "佳泰莱",
    "舒泰莱",
    "芦康沙妥珠单抗",
    "sac-tmt",
    "博度曲妥珠单抗",
    "塔戈利单抗",
    "达伯舒",
    "依沃西",
    "开坦尼",
    "卡度尼利",
    "卡瑞利珠单抗",
    "阿得贝利单抗",
    "吡咯替尼",
    "瑞维鲁胺",
)


def _is_relevant_article(
    entry: PharmaWatchlistEntry,
    *,
    title: str,
    body: str,
    alias_terms: list[str],
) -> bool:
    haystack = f"{title}\n{body}".lower()
    if (
        any(kw in haystack for kw in ONCOLOGY_KEYWORDS)
        or any(kw in haystack for kw in _ONCOLOGY_DRUG_KEYWORDS)
        or any(term in haystack for term in alias_terms)
    ):
        return True
    if entry.org_type == "AI_BIOTECH":
        is_ai, _, _ = classify_ai_pharma_signal(title, body, is_ai_org=True)
        return is_ai
    return False


async def _sync_single_web_source(
    session: AsyncSession,
    fetcher: WebFetcher,
    *,
    entry: PharmaWatchlistEntry,
    web_source: PharmaWebSource,
    org_id: int | None,
    alias_terms: list[str],
    effective_oncology_only: bool,
    max_articles: int,
    min_delay_s: float,
    max_delay_s: float,
    use_llm: bool,
    sleep_fn: SleepFn,
    progress: ProgressCallback,
) -> tuple[int, int, int, int, int, str | None]:
    """Crawl one company's news list and new detail articles safely."""
    list_page = await fetcher.fetch(web_source.list_url, exclude_chrome=False)
    block_reason = _is_blocked_page(list_page)
    if block_reason is not None:
        return 0, 0, 0, 0, 0, f"{entry.code} list ({web_source.list_url}): {block_reason}"

    candidates = extract_news_items(web_source.parser, list_page, web_source.list_url)
    cap = min(max_articles, web_source.max_items)
    discovered = len(candidates)
    detail_fetches = 0
    matched = 0
    created = 0
    skipped = 0

    for item in candidates:
        if await _article_exists(session, item.title, item.url):
            skipped += 1
            continue

        if item.inline_body is not None:
            if created >= cap:
                break
            cleaned_body = item.inline_body.strip() or item.title
        else:
            if detail_fetches >= cap:
                break
            await _polite_sleep(sleep_fn, min_delay_s, max_delay_s)
            fetch_url = item.detail_url or item.url
            detail_page = await fetcher.fetch(fetch_url, exclude_chrome=True)
            detail_fetches += 1

            detail_block = _is_blocked_page(detail_page)
            if detail_block is not None:
                err = f"{entry.code} detail ({fetch_url}): {detail_block}"
                progress(f"[BLOCK] {entry.code}: stopping site early ({detail_block})")
                return discovered, detail_fetches, matched, created, skipped, err

            cleaned_body = clean_detail_markdown(
                web_source.parser,
                detail_page.markdown,
                fallback_title=item.title,
            )
            if not cleaned_body:
                cleaned_body = item.title

        pub_dt = item.published_at or parse_news_date(cleaned_body[:1500])

        if effective_oncology_only and not _is_relevant_article(
            entry,
            title=item.title,
            body=cleaned_body,
            alias_terms=alias_terms,
        ):
            skipped += 1
            continue

        matched += 1
        imported = await import_manual_article(
            session,
            title=item.title,
            source_name=f"{entry.name} (official_web)",
            content=cleaned_body,
            url=item.url,
            evidence_tier=web_source.tier,
            published_at=pub_dt,
            use_llm=use_llm,
            organization_id=org_id,
        )
        if imported.created:
            created += 1
        else:
            skipped += 1

    return discovered, detail_fetches, matched, created, skipped, None


async def run_pharma_web_sync(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    fetcher: WebFetcher | None = None,
    watchlist_path: Path | None = None,
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    priorities: list[str] | None = None,
    oncology_only: bool | None = None,
    max_articles_per_site: int | None = None,
    min_delay_s: float | None = None,
    max_delay_s: float | None = None,
    site_cooldown_s: float | None = None,
    chrome_channel: str | None = None,
    use_llm: bool = False,
    sleep_fn: SleepFn = asyncio.sleep,
    progress: ProgressCallback | None = None,
) -> PharmaWebSummary:
    """Sequentially crawl official pharma news pages with polite jitter and circuit-breaking."""
    emit = progress or (lambda _msg: None)
    eff_max_articles = (
        max_articles_per_site
        if max_articles_per_site is not None
        else ingestion_settings.CRAWL_MAX_ARTICLES_PER_SITE
    )
    eff_min_delay = (
        min_delay_s if min_delay_s is not None else ingestion_settings.CRAWL_MIN_DELAY_SECONDS
    )
    eff_max_delay = (
        max_delay_s if max_delay_s is not None else ingestion_settings.CRAWL_MAX_DELAY_SECONDS
    )
    eff_cooldown = (
        site_cooldown_s
        if site_cooldown_s is not None
        else ingestion_settings.CRAWL_SITE_COOLDOWN_SECONDS
    )
    eff_channel = chrome_channel or ingestion_settings.CRAWL_CHROME_CHANNEL

    entries = load_pharma_watchlist(watchlist_path)
    targets = get_web_targets(entries, codes=codes, markets=markets, priorities=priorities)
    targeted_entries = list({entry.code: entry for entry, _ in targets}.values())

    async with session_factory() as session:
        source = await ensure_pharma_web_source(session)
        code_to_org_id = await upsert_watchlist_organizations(session, targeted_entries)
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "companies": [e.code for e in targeted_entries],
                "sites_count": len(targets),
                "max_articles_per_site": eff_max_articles,
                "min_delay_s": eff_min_delay,
                "max_delay_s": eff_max_delay,
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not targets:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No matching pharma web sources configured.")
        return PharmaWebSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    items_discovered = 0
    detail_fetches = 0
    matched_oncology = 0
    created = 0
    skipped = 0
    sites_failed = 0
    errors: list[str] = []

    async def _run_with_fetcher(active_fetcher: WebFetcher) -> None:
        nonlocal items_discovered, detail_fetches, matched_oncology, created, skipped, sites_failed
        for idx, (entry, web_source) in enumerate(targets):
            if idx > 0 and eff_cooldown > 0:
                await sleep_fn(eff_cooldown)

            effective_oncology_only = (
                web_source.oncology_only if oncology_only is None else oncology_only
            )
            org_id = code_to_org_id.get(entry.code)

            async with session_factory() as session:
                try:
                    alias_terms = (
                        await _load_drug_alias_terms(session) if effective_oncology_only else []
                    )
                    disc, fetches, matched, ins, skp, site_err = await _sync_single_web_source(
                        session,
                        active_fetcher,
                        entry=entry,
                        web_source=web_source,
                        org_id=org_id,
                        alias_terms=alias_terms,
                        effective_oncology_only=effective_oncology_only,
                        max_articles=eff_max_articles,
                        min_delay_s=eff_min_delay,
                        max_delay_s=eff_max_delay,
                        use_llm=use_llm,
                        sleep_fn=sleep_fn,
                        progress=emit,
                    )
                    items_discovered += disc
                    detail_fetches += fetches
                    matched_oncology += matched
                    created += ins
                    skipped += skp
                    if site_err is not None:
                        sites_failed += 1
                        errors.append(site_err)
                        logger.warning("Pharma web crawl stopped for %s: %s", entry.code, site_err)
                    emit(
                        f"[{entry.code}] {web_source.name}: discovered={disc} "
                        f"fetched={fetches} matched={matched} created={ins} skipped={skp}"
                    )
                except Exception as exc:
                    await session.rollback()
                    sites_failed += 1
                    err_msg = f"{entry.code} ({web_source.list_url}): {type(exc).__name__}: {exc}"
                    errors.append(err_msg)
                    logger.warning("Pharma web crawl failed for %s: %s", entry.code, exc)

    if fetcher is not None:
        await _run_with_fetcher(fetcher)
    else:
        async with Crawl4AiFetcher(
            chrome_channel=eff_channel,
            page_timeout_ms=ingestion_settings.CRAWL_PAGE_TIMEOUT_MS,
        ) as owned_fetcher:
            await _run_with_fetcher(owned_fetcher)

    if sites_failed == len(targets):
        final_status = SyncStatus.FAILED
    elif sites_failed > 0:
        final_status = SyncStatus.PARTIAL
    else:
        final_status = SyncStatus.SUCCESS

    error_summary = "; ".join(errors[:5]) if errors else None
    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        run.records_fetched = items_discovered
        run.records_inserted = created
        run.events_generated = created
        await ingestion_service.finish_sync_run(
            session, run, status=final_status, error_message=error_summary
        )
        if final_status is not SyncStatus.FAILED:
            source = await session.get(DataSource, source_id)
            source.last_synced_at = started_at
        await session.commit()

    emit(
        f"Pharma web crawl complete ({final_status}): companies={len(targeted_entries)} "
        f"sites={len(targets)} failed={sites_failed} fetched={detail_fetches} "
        f"created={created} skipped={skipped}"
    )
    return PharmaWebSummary(
        status=final_status,
        run_id=run_id,
        companies_checked=len(targeted_entries),
        sites_checked=len(targets),
        sites_failed=sites_failed,
        items_discovered=items_discovered,
        detail_fetches=detail_fetches,
        matched_oncology=matched_oncology,
        created=created,
        skipped=skipped,
        errors=errors,
    )
