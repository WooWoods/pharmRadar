import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs import service as drug_service
from src.drugs.models import Organization
from src.intelligence.constants import EvidenceTier

DEFAULT_WATCHLIST_PATH = Path(__file__).resolve().parents[2] / "config" / "pharma_watchlist.json"


class PharmaRssFeed(BaseModel):
    """Single official IR or newswire RSS feed configured for a pharma company."""

    model_config = ConfigDict(extra="ignore")

    name: str
    url: str
    channel: str = "official_ir"
    tier: EvidenceTier = EvidenceTier.L3
    oncology_only: bool = True
    enabled: bool = True


class PharmaWebSource(BaseModel):
    """Official website news list configured for headless Crawl4AI ingestion."""

    model_config = ConfigDict(extra="ignore")

    name: str
    list_url: str
    parser: str
    tier: EvidenceTier = EvidenceTier.L3
    oncology_only: bool = True
    max_items: int = 8
    enabled: bool = True


class PharmaWatchlistEntry(BaseModel):
    """Tracked pharma or oncology biotech company entry."""

    model_config = ConfigDict(extra="ignore")

    code: str
    name: str
    zh_name: str | None = None
    market: str
    country: str
    ticker: str | None = None
    priority: str = "P0"
    org_type: str = "PHARMA"
    tags: list[str] = Field(default_factory=list)
    sec_cik: str | None = None
    hkex_code: str | None = None
    cn_stock_code: str | None = None
    aliases: list[str] = Field(default_factory=list)
    rss_feeds: list[PharmaRssFeed] = Field(default_factory=list)
    web_sources: list[PharmaWebSource] = Field(default_factory=list)
    enabled: bool = True


class PharmaWatchlistFile(BaseModel):
    """Root schema for backend/config/pharma_watchlist.json."""

    model_config = ConfigDict(extra="ignore")

    version: int = 1
    companies: list[PharmaWatchlistEntry]


def load_pharma_watchlist(
    path: Path | None = None,
    *,
    enabled_only: bool = True,
) -> list[PharmaWatchlistEntry]:
    """Load and validate tracked pharma companies from JSON configuration."""
    target_path = path or DEFAULT_WATCHLIST_PATH
    if not target_path.exists():
        raise FileNotFoundError(f"Pharma watchlist config not found: {target_path}")

    raw_data = json.loads(target_path.read_text(encoding="utf-8"))
    parsed = PharmaWatchlistFile.model_validate(raw_data)
    if enabled_only:
        return [entry for entry in parsed.companies if entry.enabled]
    return list(parsed.companies)


def _matches_filters(
    entry: PharmaWatchlistEntry,
    *,
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> bool:
    if codes:
        code_set = {c.strip().lower() for c in codes if c.strip()}
        if entry.code.lower() not in code_set:
            return False

    if priorities:
        prio_set = {p.strip().upper() for p in priorities if p.strip()}
        if entry.priority.upper() not in prio_set:
            return False

    if tags:
        tag_set = {t.strip().lower() for t in tags if t.strip()}
        entry_tags = {t.strip().lower() for t in entry.tags if t.strip()}
        if not (entry_tags & tag_set):
            return False

    if markets:
        market_set = {m.strip().upper() for m in markets if m.strip()}
        matched_market = entry.market.upper() in market_set
        if "HKEX" in market_set and entry.hkex_code:
            matched_market = True
        if "CN" in market_set and entry.cn_stock_code:
            matched_market = True
        if not matched_market:
            return False

    return True


def get_sec_targets(
    entries: list[PharmaWatchlistEntry],
    *,
    codes: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Return deduplicated (padded_cik, company_name) pairs for SEC EDGAR tracking."""
    targets: list[tuple[str, str]] = []
    seen_ciks: set[str] = set()
    for entry in entries:
        if not entry.sec_cik:
            continue
        if not _matches_filters(entry, codes=codes, priorities=priorities, tags=tags):
            continue
        cik_padded = entry.sec_cik.strip().zfill(10)
        if cik_padded in seen_ciks:
            continue
        seen_ciks.add(cik_padded)
        targets.append((cik_padded, entry.name))
    return targets


def get_rss_targets(
    entries: list[PharmaWatchlistEntry],
    *,
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[tuple[PharmaWatchlistEntry, PharmaRssFeed]]:
    """Return (company, feed) tuples matching filters with enabled RSS feeds."""
    targets: list[tuple[PharmaWatchlistEntry, PharmaRssFeed]] = []
    for entry in entries:
        if not _matches_filters(
            entry, codes=codes, markets=markets, priorities=priorities, tags=tags
        ):
            continue
        for feed in entry.rss_feeds:
            if feed.enabled and feed.url.strip():
                targets.append((entry, feed))
    return targets


def get_web_targets(
    entries: list[PharmaWatchlistEntry],
    *,
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[tuple[PharmaWatchlistEntry, PharmaWebSource]]:
    """Return (company, web_source) tuples matching filters with enabled web sources."""
    targets: list[tuple[PharmaWatchlistEntry, PharmaWebSource]] = []
    for entry in entries:
        if not _matches_filters(
            entry, codes=codes, markets=markets, priorities=priorities, tags=tags
        ):
            continue
        for web_source in entry.web_sources:
            if web_source.enabled and web_source.list_url.strip():
                targets.append((entry, web_source))
    return targets


def get_hkex_targets(
    entries: list[PharmaWatchlistEntry],
    *,
    codes: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[PharmaWatchlistEntry]:
    """Return deduplicated watchlist entries carrying a valid 5-digit HKEX stock code."""
    targets: list[PharmaWatchlistEntry] = []
    seen_codes: set[str] = set()
    for entry in entries:
        if not entry.hkex_code or not entry.hkex_code.strip():
            continue
        if not _matches_filters(entry, codes=codes, priorities=priorities, tags=tags):
            continue
        stock_code = entry.hkex_code.strip().zfill(5)
        if stock_code in seen_codes:
            continue
        seen_codes.add(stock_code)
        targets.append(entry)
    return targets


def normalize_cn_stock_code(raw: str) -> str:
    """Strip exchange suffix (.SH/.SZ/.BJ) and whitespace to return the 6-digit code."""
    cleaned = raw.strip().upper()
    for suffix in (".SH", ".SZ", ".BJ"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    return cleaned.strip()


def get_cninfo_targets(
    entries: list[PharmaWatchlistEntry],
    *,
    codes: list[str] | None = None,
    priorities: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[PharmaWatchlistEntry]:
    """Return deduplicated watchlist entries carrying a valid 6-digit A-share stock code."""
    targets: list[PharmaWatchlistEntry] = []
    seen_codes: set[str] = set()
    for entry in entries:
        if not entry.cn_stock_code or not entry.cn_stock_code.strip():
            continue
        if not _matches_filters(entry, codes=codes, priorities=priorities, tags=tags):
            continue
        stock_code = normalize_cn_stock_code(entry.cn_stock_code)
        if not stock_code or stock_code in seen_codes:
            continue
        seen_codes.add(stock_code)
        targets.append(entry)
    return targets


async def upsert_watchlist_organizations(
    session: AsyncSession,
    entries: list[PharmaWatchlistEntry],
) -> dict[str, int]:
    """Ensure tracked pharma companies exist in Organization and return {code: org_id}."""
    existing_rows = list((await session.execute(select(Organization))).scalars())
    by_cik: dict[str, Organization] = {}
    by_hkex: dict[str, Organization] = {}
    by_norm: dict[str, Organization] = {}

    for org in existing_rows:
        if org.sec_cik:
            by_cik[org.sec_cik.strip().zfill(10)] = org
        if org.hkex_code:
            by_hkex[org.hkex_code.strip()] = org
        by_norm[drug_service.normalize_alias_key(org.name)] = org

    code_to_org_id: dict[str, int] = {}
    for entry in entries:
        cik_padded = entry.sec_cik.strip().zfill(10) if entry.sec_cik else None
        org: Organization | None = None
        if cik_padded and cik_padded in by_cik:
            org = by_cik[cik_padded]
        elif entry.hkex_code and entry.hkex_code.strip() in by_hkex:
            org = by_hkex[entry.hkex_code.strip()]
        else:
            candidate_names = [entry.name, *entry.aliases]
            for name in candidate_names:
                norm_key = drug_service.normalize_alias_key(name)
                if norm_key and norm_key in by_norm:
                    org = by_norm[norm_key]
                    break

        if org is None:
            org = Organization(
                name=entry.name,
                zh_name=entry.zh_name,
                org_type=entry.org_type,
                country=entry.country,
                sec_cik=cik_padded,
                hkex_code=entry.hkex_code,
            )
            session.add(org)
            await session.flush()
        else:
            if not org.zh_name and entry.zh_name:
                org.zh_name = entry.zh_name
            if not org.country and entry.country:
                org.country = entry.country
            if not org.org_type or entry.org_type == "AI_BIOTECH":
                org.org_type = entry.org_type
            if not org.sec_cik and cik_padded:
                org.sec_cik = cik_padded
            if not org.hkex_code and entry.hkex_code:
                org.hkex_code = entry.hkex_code

        if org.sec_cik:
            by_cik[org.sec_cik.strip().zfill(10)] = org
        if org.hkex_code:
            by_hkex[org.hkex_code.strip()] = org
        by_norm[drug_service.normalize_alias_key(org.name)] = org
        code_to_org_id[entry.code] = org.id

    return code_to_org_id
