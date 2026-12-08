import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion.importer import sync_rss_feed
from src.intelligence.constants import EvidenceTier

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class RssFeedSpec:
    """Curated authoritative oncology/biopharma RSS or Atom feed."""

    code: str
    name: str
    url: str
    category: str
    evidence_tier: EvidenceTier
    oncology_only: bool = True


AUTHORITATIVE_RSS_FEEDS: tuple[RssFeedSpec, ...] = (
    RssFeedSpec(
        code="fda_press",
        name="FDA Press Releases",
        url=(
            "https://www.fda.gov/about-fda/contact-fda/stay-informed/"
            "rss-feeds/press-releases/rss.xml"
        ),
        category="regulatory",
        evidence_tier=EvidenceTier.L1,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="fda_drugs",
        name="FDA Drugs News",
        url=("https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/drugs/rss.xml"),
        category="regulatory",
        evidence_tier=EvidenceTier.L1,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="ema_news",
        name="EMA News",
        url="https://www.ema.europa.eu/en/news.xml",
        category="regulatory",
        evidence_tier=EvidenceTier.L1,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="nci_cancer_currents",
        name="NCI Cancer Currents",
        url="https://www.cancer.gov/syndication/rss/nci-cancer-currents.xml",
        category="regulatory",
        evidence_tier=EvidenceTier.L1,
        oncology_only=False,
    ),
    RssFeedSpec(
        code="globenewswire_biotech",
        name="GlobeNewswire Biotech",
        url=(
            "https://www.globenewswire.com/RssFeed/industry/"
            "4573-Biotechnology/feedTitle/"
            "GlobeNewswire%20-%20Industry%20News%20on%20Biotechnology"
        ),
        category="newswire",
        evidence_tier=EvidenceTier.L3,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="lancet_oncology",
        name="The Lancet Oncology",
        url="https://www.thelancet.com/rssfeed/lanonc_current.xml",
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=False,
    ),
    RssFeedSpec(
        code="nature_medicine",
        name="Nature Medicine",
        url="https://www.nature.com/nm.rss",
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="nature_machine_intelligence",
        name="Nature Machine Intelligence",
        url="https://www.nature.com/natmachintell.rss",
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="nature_methods",
        name="Nature Methods",
        url="https://www.nature.com/nmeth.rss",
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="nature_biotechnology",
        name="Nature Biotechnology",
        url="https://www.nature.com/nbt.rss",
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="j_cheminformatics",
        name="Journal of Cheminformatics",
        url=(
            "https://link.springer.com/search.rss?"
            "facet-journal-id=13321&channel-name=Journal+of+Cheminformatics"
        ),
        category="journal",
        evidence_tier=EvidenceTier.L2,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="fierce_biotech",
        name="FierceBiotech",
        url="https://www.fiercebiotech.com/rss/xml",
        category="media",
        evidence_tier=EvidenceTier.L4,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="fierce_pharma",
        name="FiercePharma",
        url="https://www.fiercepharma.com/rss/xml",
        category="media",
        evidence_tier=EvidenceTier.L4,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="biospace",
        name="BioSpace",
        url="https://www.biospace.com/rss/news",
        category="media",
        evidence_tier=EvidenceTier.L4,
        oncology_only=True,
    ),
    RssFeedSpec(
        code="stat_news",
        name="STAT News",
        url="https://www.statnews.com/feed/",
        category="media",
        evidence_tier=EvidenceTier.L4,
        oncology_only=True,
    ),
)


@dataclass(slots=True)
class RssFeedRunResult:
    """Outcome for a single feed in a batch RSS sync."""

    code: str
    name: str
    ok: bool
    items_parsed: int = 0
    matched_oncology: int = 0
    created: int = 0
    skipped: int = 0
    error: str | None = None


@dataclass(slots=True)
class RssBatchSummary:
    """Aggregated outcome across all feeds in a batch RSS sync."""

    feeds_attempted: int = 0
    feeds_succeeded: int = 0
    feeds_failed: int = 0
    total_parsed: int = 0
    total_matched: int = 0
    total_created: int = 0
    total_skipped: int = 0
    results: list[RssFeedRunResult] = field(default_factory=list)


def select_rss_feeds(
    *,
    feeds: Sequence[RssFeedSpec] | None = None,
    categories: Sequence[str] | None = None,
    codes: Sequence[str] | None = None,
) -> list[RssFeedSpec]:
    """Filter configured RSS feeds by optional categories and/or codes."""
    pool = list(feeds if feeds is not None else AUTHORITATIVE_RSS_FEEDS)
    cat_set = {c.strip().lower() for c in categories if c.strip()} if categories else None
    code_set = {c.strip().lower() for c in codes if c.strip()} if codes else None

    selected: list[RssFeedSpec] = []
    for spec in pool:
        if cat_set and spec.category.lower() not in cat_set:
            continue
        if code_set and spec.code.lower() not in code_set:
            continue
        selected.append(spec)
    return selected


async def run_rss_batch_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    feeds: Sequence[RssFeedSpec] | None = None,
    categories: Sequence[str] | None = None,
    codes: Sequence[str] | None = None,
    progress: ProgressCallback | None = None,
) -> RssBatchSummary:
    """Sync multiple authoritative RSS/Atom feeds, isolating per-feed failures."""
    emit = progress or (lambda _msg: None)
    selected = select_rss_feeds(feeds=feeds, categories=categories, codes=codes)
    summary = RssBatchSummary(feeds_attempted=len(selected))

    for spec in selected:
        try:
            async with session_factory() as session:
                res = await sync_rss_feed(
                    session,
                    client,
                    feed_url=spec.url,
                    source_name=spec.name,
                    evidence_tier=spec.evidence_tier,
                    oncology_only=spec.oncology_only,
                )
            summary.feeds_succeeded += 1
            summary.total_parsed += res.items_parsed
            summary.total_matched += res.matched_oncology
            summary.total_created += res.created
            summary.total_skipped += res.skipped
            summary.results.append(
                RssFeedRunResult(
                    code=spec.code,
                    name=spec.name,
                    ok=True,
                    items_parsed=res.items_parsed,
                    matched_oncology=res.matched_oncology,
                    created=res.created,
                    skipped=res.skipped,
                )
            )
            emit(
                f"[OK] {spec.name} ({spec.evidence_tier}): "
                f"parsed={res.items_parsed} matched={res.matched_oncology} "
                f"created={res.created} skipped={res.skipped}"
            )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            logger.warning("RSS feed %s (%s) failed: %s", spec.code, spec.url, err)
            summary.feeds_failed += 1
            summary.results.append(
                RssFeedRunResult(
                    code=spec.code,
                    name=spec.name,
                    ok=False,
                    error=err,
                )
            )
            emit(f"[FAIL] {spec.name}: {err}")

    return summary
