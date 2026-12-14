import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

import httpx
import typer

from src import orm  # noqa: F401  (registers every ORM table for the CLI process)
from src.config import settings
from src.database import SessionFactory, engine
from src.drugs.normalizer import backfill_drug_and_trial_roles, extract_entities_from_trials
from src.ingestion.aidd_papers import run_aidd_papers_sync
from src.ingestion.chembl_uniprot import run_chembl_uniprot_enrichment
from src.ingestion.clinicaltrials import run_clinical_trials_sync
from src.ingestion.cninfo import run_cninfo_sync
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.ctgov_descriptions import run_ctgov_description_backfill
from src.ingestion.ema import run_ema_sync
from src.ingestion.hkexnews import run_hkexnews_sync
from src.ingestion.importer import sync_rss_feed
from src.ingestion.ncit import run_ncit_enrichment
from src.ingestion.openfda import run_openfda_sync
from src.ingestion.opentargets import run_opentargets_sync
from src.ingestion.orange_book import run_orange_book_sync
from src.ingestion.pharma_news import run_pharma_news_sync
from src.ingestion.pharma_web_crawl import run_pharma_web_sync
from src.ingestion.pipeline_reconcile import (
    load_pipeline_snapshot,
    reconcile_pipeline_snapshot,
    save_pipeline_reconcile_report,
)
from src.ingestion.pubchem import run_pubchem_enrichment
from src.ingestion.pubmed import run_pubmed_sync
from src.ingestion.rss_feeds import (
    run_rss_batch_sync,
    select_rss_feeds,
)
from src.ingestion.sec_edgar import run_sec_edgar_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.ingestion.target_backfill import run_target_backfill
from src.ingestion.ttd import run_ttd_import
from src.ingestion.who_ictrp import (
    DEFAULT_CHUNK_DAYS,
    DEFAULT_CONDITION_QUERY,
    DEFAULT_DELAY_SECONDS,
    DEFAULT_HTTP_TIMEOUT,
    run_who_ictrp_sync,
)
from src.intelligence.constants import EvidenceTier
from src.intelligence.extractor import run_llm_event_enrichment
from src.intelligence.reporter import generate_weekly_report, save_weekly_report
from src.models import utc_now

app = typer.Typer(
    name="pharm-intelligence",
    help="PharmRadar async CLI for seeding, ingestion, and reporting.",
    no_args_is_help=True,
)
sync_app = typer.Typer(help="Data source synchronization commands.")
report_app = typer.Typer(help="Automated R&D intelligence report commands.")
translate_app = typer.Typer(help="Bilingual translation backfill commands.")

app.add_typer(sync_app, name="sync")
app.add_typer(report_app, name="report")
app.add_typer(translate_app, name="translate")

DATE_FORMATS = ["%Y-%m-%d"]


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=ingestion_settings.HTTP_TIMEOUT_SECONDS,
        headers={"User-Agent": ingestion_settings.USER_AGENT},
    )


async def _run_seed_sources(excel_path: Path) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with SessionFactory() as session:
        report = await seed_sources_from_excel(session, excel_path)
    await engine.dispose()
    typer.echo(
        f"Seeded sources from {excel_path}: "
        f"inserted={report.inserted}, updated={report.updated}, "
        f"total={report.total}, tiers={report.by_tier}"
    )


@app.command("seed-sources")
def seed_sources(
    file: Annotated[
        Path,
        typer.Option(
            "--file",
            "-f",
            help="Path to the curated Excel workbook.",
        ),
    ] = Path("数据信息源汇总.xlsx"),
) -> None:
    """Import whitelisted oncology data sources into data_source."""
    asyncio.run(_run_seed_sources(file))


async def _run_sync_clinical_trials(
    *,
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    resume: bool,
    page_size: int,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_clinical_trials_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                resume=resume,
                page_size=page_size,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()

    typer.echo(
        f"[{summary.status}] run #{summary.run_id} window {summary.window_from}.."
        f"{summary.window_to or 'now'}: pages={summary.pages} fetched={summary.fetched} "
        f"inserted={summary.inserted} updated={summary.updated} "
        f"unchanged={summary.unchanged} events={summary.events}"
    )
    if summary.status is SyncStatus.FAILED:
        typer.echo(f"Error: {summary.error}\nFix the cause, then re-run with --resume.", err=True)
        return 1
    return 0


@sync_app.command("clinical-trials")
def sync_clinical_trials(
    days: Annotated[
        int | None,
        typer.Option("--days", min=1, help="Look back N days from today."),
    ] = None,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    resume: Annotated[
        bool,
        typer.Option("--resume", help="Continue the last interrupted run from its page token."),
    ] = False,
    page_size: Annotated[
        int,
        typer.Option("--page-size", min=10, max=1000, help="Studies per API request."),
    ] = 500,
) -> None:
    """Sync oncology interventional trials from ClinicalTrials.gov v2 (idempotent)."""
    exit_code = asyncio.run(
        _run_sync_clinical_trials(
            days=days,
            date_from=date_from,
            date_to=date_to,
            resume=resume,
            page_size=page_size,
        )
    )
    raise typer.Exit(exit_code)


async def _run_extract_drugs(limit: int | None) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        async with SessionFactory() as session:
            stats = await extract_entities_from_trials(session, limit=limit)
    finally:
        await engine.dispose()
    typer.echo(
        f"Extracted entities: trials={stats.trials_processed} drugs_created={stats.drugs_created} "
        f"aliases_created={stats.aliases_created} orgs_created={stats.orgs_created} "
        f"links_created={stats.links_created}"
    )


@sync_app.command("extract-drugs")
def sync_extract_drugs(
    limit: Annotated[int | None, typer.Option("--limit", min=1)] = None,
) -> None:
    """Extract normalized drugs, aliases, and sponsor organizations from synced trials."""
    asyncio.run(_run_extract_drugs(limit))


async def _run_chembl_uniprot(limit: int, force: bool, provider: str) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_chembl_uniprot_enrichment(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                provider=provider,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("chembl-uniprot")
def sync_chembl_uniprot(
    limit: Annotated[int, typer.Option("--limit", min=1, max=2000)] = 50,
    force: Annotated[
        bool, typer.Option("--force", help="Re-check already enriched drugs.")
    ] = False,
    provider: Annotated[
        str,
        typer.Option("--provider", help="Enrichment provider: chembl | opentargets"),
    ] = "chembl",
) -> None:
    """Enrich top oncology drugs with ChEMBL IDs, MoAs, and UniProt targets."""
    raise typer.Exit(asyncio.run(_run_chembl_uniprot(limit, force, provider)))


async def _run_openfda(
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_openfda_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("openfda")
def sync_openfda(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 365,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
) -> None:
    """Sync FDA NDA/BLA oncology approvals from openFDA Drugs@FDA."""
    raise typer.Exit(asyncio.run(_run_openfda(days, date_from, date_to)))


async def _run_pubmed(
    limit: int | None,
    retmax: int,
    only_with_results: bool,
    batch_size: int,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_pubmed_sync(
                SessionFactory,
                client,
                limit=limit,
                retmax_per_trial=retmax,
                only_with_results=only_with_results,
                batch_size=batch_size,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("pubmed")
def sync_pubmed(
    limit: Annotated[
        int,
        typer.Option(
            "--limit",
            min=1,
            help="Max unchecked NCT trials to query (ignored with --all).",
        ),
    ] = 50,
    scan_all: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Scan all matching unchecked NCT trials in batches.",
        ),
    ] = False,
    only_with_results: Annotated[
        bool,
        typer.Option(
            "--only-with-results",
            help="Only query trials with posted results on ClinicalTrials.gov.",
        ),
    ] = False,
    retmax: Annotated[
        int,
        typer.Option(
            "--retmax",
            min=1,
            max=50,
            help="Max PubMed articles fetched per trial.",
        ),
    ] = 5,
    batch_size: Annotated[
        int,
        typer.Option(
            "--batch-size",
            min=10,
            max=500,
            help="Trials committed per batch for resumable progress.",
        ),
    ] = 100,
) -> None:
    """Fetch PubMed citations linked to priority oncology trials."""
    effective_limit = None if scan_all else limit
    raise typer.Exit(
        asyncio.run(
            _run_pubmed(effective_limit, retmax, only_with_results, batch_size)
        )
    )


async def _run_sec_edgar(
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    include_annual: bool,
    watchlist: Path | None,
    priority: str | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_sec_edgar_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                include_annual=include_annual,
                watchlist_path=watchlist,
                priorities=[priority] if priority else None,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("sec-edgar")
def sync_sec_edgar(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 90,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    include_annual: Annotated[
        bool,
        typer.Option("--include-annual", help="Include 10-K and 20-F annual filings."),
    ] = False,
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    priority: Annotated[
        str | None,
        typer.Option("--priority", "-p", help="Filter watchlist priority (e.g. P0, P1)."),
    ] = None,
) -> None:
    """Sync SEC filings for tracked oncology biopharma companies."""
    raise typer.Exit(
        asyncio.run(_run_sec_edgar(days, date_from, date_to, include_annual, watchlist, priority))
    )


async def _run_orange_book(local_file: Path | None) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_orange_book_sync(
                SessionFactory,
                client,
                local_file=local_file,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("orange-book")
def sync_orange_book(
    file: Annotated[
        Path | None,
        typer.Option("--file", "-f", help="Optional local Orange Book JSON/ZIP archive."),
    ] = None,
) -> None:
    """Sync FDA Orange Book patent and exclusivity expiry dates onto approved drugs."""
    raise typer.Exit(asyncio.run(_run_orange_book(file)))


async def _run_ema(local_file: Path | None) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_ema_sync(
                SessionFactory,
                client,
                local_file=local_file,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("ema")
def sync_ema(
    file: Annotated[
        Path | None,
        typer.Option("--file", "-f", help="Optional local EMA Medicines Data JSON report."),
    ] = None,
) -> None:
    """Sync EU oncology drug authorisations from EMA Medicines Data."""
    raise typer.Exit(asyncio.run(_run_ema(file)))


async def _run_pubchem(limit: int, force: bool) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_pubchem_enrichment(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("pubchem")
def sync_pubchem(
    limit: Annotated[int, typer.Option("--limit", min=1, max=1000)] = 50,
    force: Annotated[
        bool, typer.Option("--force", help="Re-check drugs already checked on PubChem.")
    ] = False,
) -> None:
    """Enrich small-molecule oncology drugs with PubChem CIDs, SMILES, and synonyms."""
    raise typer.Exit(asyncio.run(_run_pubchem(limit, force)))


async def _run_rss(url: str, source: str, oncology_only: bool) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            async with SessionFactory() as session:
                res = await sync_rss_feed(
                    session,
                    client,
                    feed_url=url,
                    source_name=source,
                    evidence_tier=EvidenceTier.L4,
                    oncology_only=oncology_only,
                )
        finally:
            await engine.dispose()
    typer.echo(
        f"RSS sync complete: parsed={res.items_parsed} matched={res.matched_oncology} "
        f"created={res.created} skipped={res.skipped}"
    )


@sync_app.command("rss")
def sync_rss(
    url: Annotated[str, typer.Option("--url", help="RSS or Atom XML feed URL.")],
    source: Annotated[str, typer.Option("--source", help="Display source name.")] = "RSS Feed",
    oncology_only: Annotated[
        bool,
        typer.Option("--oncology-only/--all", help="Filter to oncology keywords or known drugs."),
    ] = True,
) -> None:
    """Ingest oncology news from a standard RSS/Atom XML feed."""
    asyncio.run(_run_rss(url, source, oncology_only))


async def _run_rss_all(
    categories: list[str] | None,
    codes: list[str] | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_rss_batch_sync(
                SessionFactory,
                client,
                categories=categories,
                codes=codes,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    typer.echo(
        f"RSS batch complete: attempted={summary.feeds_attempted} "
        f"ok={summary.feeds_succeeded} failed={summary.feeds_failed} "
        f"parsed={summary.total_parsed} matched={summary.total_matched} "
        f"created={summary.total_created} skipped={summary.total_skipped}"
    )
    if summary.feeds_attempted > 0 and summary.feeds_succeeded == 0:
        return 1
    return 0


@sync_app.command("rss-all")
def sync_rss_all(
    category: Annotated[
        list[str] | None,
        typer.Option(
            "--category",
            "-c",
            help="Filter by category: regulatory, newswire, journal, media.",
        ),
    ] = None,
    code: Annotated[
        list[str] | None,
        typer.Option("--code", help="Specific feed code(s) to sync."),
    ] = None,
    list_feeds: Annotated[
        bool,
        typer.Option("--list", help="List configured authoritative RSS feeds and exit."),
    ] = False,
) -> None:
    """Batch-sync oncology news from curated authoritative RSS/Atom feeds."""
    if list_feeds:
        for feed in select_rss_feeds(categories=category, codes=code):
            typer.echo(
                f"{feed.code:<22} [{feed.category:<10}] ({feed.evidence_tier}) "
                f"{feed.name} -> {feed.url}"
            )
        return
    raise typer.Exit(asyncio.run(_run_rss_all(category, code)))


async def _run_pharma_news(
    *,
    company: list[str] | None,
    market: str | None,
    priority: str | None,
    watchlist: Path | None,
    oncology_only: bool | None,
    use_llm: bool,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_pharma_news_sync(
                SessionFactory,
                client,
                watchlist_path=watchlist,
                codes=company,
                markets=[market] if market else None,
                priorities=[priority] if priority else None,
                oncology_only=oncology_only,
                use_llm=use_llm,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("pharma-news")
def sync_pharma_news(
    company: Annotated[
        list[str] | None,
        typer.Option("--company", "-c", help="Filter watchlist company code(s), repeatable."),
    ] = None,
    market: Annotated[
        str | None,
        typer.Option("--market", "-m", help="Filter listing market (US, HKEX, CN, SIX, TSE)."),
    ] = None,
    priority: Annotated[
        str | None,
        typer.Option("--priority", "-p", help="Filter priority tier (P0, P1)."),
    ] = None,
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    oncology_only: Annotated[
        bool | None,
        typer.Option("--oncology-only/--all", help="Override per-feed oncology keyword filter."),
    ] = None,
    use_llm: Annotated[
        bool,
        typer.Option("--use-llm", help="Run LLM extraction on newly imported articles."),
    ] = False,
) -> None:
    """Batch-sync oncology press releases from configured pharma IR & newswire RSS feeds."""
    raise typer.Exit(
        asyncio.run(
            _run_pharma_news(
                company=company,
                market=market,
                priority=priority,
                watchlist=watchlist,
                oncology_only=oncology_only,
                use_llm=use_llm,
            )
        )
    )


async def _run_pharma_web(
    *,
    company: list[str] | None,
    priority: str | None,
    watchlist: Path | None,
    max_articles: int,
    min_delay: float,
    max_delay: float,
    oncology_only: bool | None,
    use_llm: bool,
    chrome_channel: str,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        summary = await run_pharma_web_sync(
            SessionFactory,
            watchlist_path=watchlist,
            codes=company,
            priorities=[priority] if priority else None,
            oncology_only=oncology_only,
            max_articles_per_site=max_articles,
            min_delay_s=min_delay,
            max_delay_s=max_delay,
            chrome_channel=chrome_channel,
            use_llm=use_llm,
            progress=typer.echo,
        )
    finally:
        await engine.dispose()
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("pharma-web")
def sync_pharma_web(
    company: Annotated[
        list[str] | None,
        typer.Option("--company", "-c", help="Filter watchlist company code(s), repeatable."),
    ] = None,
    priority: Annotated[
        str | None,
        typer.Option("--priority", "-p", help="Filter priority tier (P0, P1, P2)."),
    ] = None,
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    max_articles: Annotated[
        int,
        typer.Option("--max-articles", min=1, max=20, help="Max new detail articles per site."),
    ] = ingestion_settings.CRAWL_MAX_ARTICLES_PER_SITE,
    min_delay: Annotated[
        float,
        typer.Option("--min-delay", min=1.0, help="Min seconds between detail requests."),
    ] = ingestion_settings.CRAWL_MIN_DELAY_SECONDS,
    max_delay: Annotated[
        float,
        typer.Option("--max-delay", min=1.0, help="Max seconds between detail requests."),
    ] = ingestion_settings.CRAWL_MAX_DELAY_SECONDS,
    oncology_only: Annotated[
        bool | None,
        typer.Option("--oncology-only/--all", help="Override per-site oncology/AI filter."),
    ] = None,
    use_llm: Annotated[
        bool,
        typer.Option("--use-llm", help="Run LLM extraction on newly imported articles."),
    ] = False,
    chrome_channel: Annotated[
        str,
        typer.Option(
            "--chrome-channel",
            help="Playwright browser channel (chrome/msedge/chromium).",
        ),
    ] = ingestion_settings.CRAWL_CHROME_CHANNEL,
) -> None:
    """Polite Crawl4AI sync for official Chinese pharma news pages (Batch 1)."""
    raise typer.Exit(
        asyncio.run(
            _run_pharma_web(
                company=company,
                priority=priority,
                watchlist=watchlist,
                max_articles=max_articles,
                min_delay=min_delay,
                max_delay=max_delay,
                oncology_only=oncology_only,
                use_llm=use_llm,
                chrome_channel=chrome_channel,
            )
        )
    )


async def _run_hkexnews(
    *,
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    company: list[str] | None,
    priority: str | None,
    lang: str,
    category: str,
    watchlist: Path | None,
    rd_only: bool,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_hkexnews_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                codes=company,
                priorities=[priority] if priority else None,
                watchlist_path=watchlist,
                lang=lang,
                category=category,
                rd_only=rd_only,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("hkexnews")
def sync_hkexnews(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 90,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    company: Annotated[
        list[str] | None,
        typer.Option("--company", "-c", help="Filter watchlist company code(s), repeatable."),
    ] = None,
    priority: Annotated[
        str | None,
        typer.Option("--priority", "-p", help="Filter priority tier (P0, P1)."),
    ] = None,
    lang: Annotated[
        str,
        typer.Option(
            "--lang",
            help="HKEXnews language: 'zh' or 'EN' (also accepts legacy 'C'/'E').",
        ),
    ] = "zh",
    category: Annotated[
        str,
        typer.Option(
            "--category",
            help="HKEXnews category preset: announcements, all, annual, interim.",
        ),
    ] = "announcements",
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    rd_only: Annotated[
        bool,
        typer.Option("--rd-only/--all", help="Filter out routine governance filings."),
    ] = True,
) -> None:
    """Sync 18A pharma voluntary & R&D announcements from HKEXnews."""
    raise typer.Exit(
        asyncio.run(
            _run_hkexnews(
                days=days,
                date_from=date_from,
                date_to=date_to,
                company=company,
                priority=priority,
                lang=lang,
                category=category,
                watchlist=watchlist,
                rd_only=rd_only,
            )
        )
    )


async def _run_cninfo(
    *,
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    company: list[str] | None,
    priority: str | None,
    category: str,
    watchlist: Path | None,
    rd_only: bool,
    delay: float,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_cninfo_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                codes=company,
                priorities=[priority] if priority else None,
                watchlist_path=watchlist,
                category=category,
                rd_only=rd_only,
                request_delay=delay,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("cninfo")
def sync_cninfo(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 90,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    company: Annotated[
        list[str] | None,
        typer.Option("--company", "-c", help="Filter watchlist company code(s), repeatable."),
    ] = None,
    priority: Annotated[
        str | None,
        typer.Option("--priority", "-p", help="Filter priority tier (P0, P1)."),
    ] = None,
    category: Annotated[
        str,
        typer.Option(
            "--category",
            help="CNINFO category preset: announcements, all, annual, interim.",
        ),
    ] = "announcements",
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    rd_only: Annotated[
        bool,
        typer.Option("--rd-only/--all", help="Filter out routine governance filings."),
    ] = True,
    delay: Annotated[
        float,
        typer.Option("--delay", min=0.0, help="Seconds to sleep between CNINFO requests."),
    ] = 0.6,
) -> None:
    """Sync A-share pharma R&D, approval & BD announcements from CNINFO (巨潮资讯)."""
    raise typer.Exit(
        asyncio.run(
            _run_cninfo(
                days=days,
                date_from=date_from,
                date_to=date_to,
                company=company,
                priority=priority,
                category=category,
                watchlist=watchlist,
                rd_only=rd_only,
                delay=delay,
            )
        )
    )


async def _run_who_ictrp(
    *,
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    condition: str,
    registry: str | None,
    country: str | None,
    exclude_nct: bool,
    interventional_only: bool,
    file: Path | None,
    chunk_days: int,
    delay: float,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(
        timeout=DEFAULT_HTTP_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0"},
    ) as client:
        try:
            summary = await run_who_ictrp_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                condition=condition,
                registry=registry,
                country=country,
                exclude_nct=exclude_nct,
                interventional_only=interventional_only,
                file_path=file,
                chunk_days=chunk_days,
                delay_seconds=delay,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()

    typer.echo(
        f"Done: run_id={summary.run_id} status={summary.status} mode={summary.mode} "
        f"fetched={summary.fetched} filtered={summary.filtered_out} "
        f"inserted={summary.inserted} updated={summary.updated} "
        f"unchanged={summary.unchanged} events={summary.events}"
    )
    if summary.status is SyncStatus.FAILED:
        typer.echo(f"Error: {summary.error}", err=True)
        return 1
    return 0


@sync_app.command("who-ictrp")
def sync_who_ictrp(
    days: Annotated[
        int | None,
        typer.Option("--days", min=1, help="Look back N days (defaults to 7 on fresh sync)."),
    ] = None,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    condition: Annotated[
        str,
        typer.Option("--condition", help="ICTRP condition search expression."),
    ] = DEFAULT_CONDITION_QUERY,
    registry: Annotated[
        str | None,
        typer.Option(
            "--registry",
            help="Filter primary registry substring (e.g. ChiCTR, JPRN).",
        ),
    ] = None,
    country: Annotated[
        str | None,
        typer.Option("--country", help="Filter country substring (e.g. China)."),
    ] = None,
    exclude_nct: Annotated[
        bool,
        typer.Option(
            "--exclude-nct/--include-nct",
            help="Exclude ClinicalTrials.gov NCT records already covered natively.",
        ),
    ] = True,
    interventional_only: Annotated[
        bool,
        typer.Option(
            "--interventional-only/--all",
            help="Skip observational/retrospective studies.",
        ),
    ] = True,
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Import from a local WHO ICTRP XML or CSV export file."),
    ] = None,
    chunk_days: Annotated[
        int,
        typer.Option(
            "--chunk-days",
            min=1,
            help="Days per WHO ICTRP search chunk (auto-splits on timeout).",
        ),
    ] = DEFAULT_CHUNK_DAYS,
    delay: Annotated[
        float,
        typer.Option("--delay", min=0.0, help="Seconds to wait between date chunks."),
    ] = DEFAULT_DELAY_SECONDS,
) -> None:
    """Sync multi-registry trials (including ChiCTR) via WHO ICTRP XML export or file."""
    raise typer.Exit(
        asyncio.run(
            _run_who_ictrp(
                days=days,
                date_from=date_from,
                date_to=date_to,
                condition=condition,
                registry=registry,
                country=country,
                exclude_nct=exclude_nct,
                interventional_only=interventional_only,
                file=file,
                chunk_days=chunk_days,
                delay=delay,
            )
        )
    )


async def _run_aidd_papers(
    *,
    source: list[str] | None,
    feed: list[str] | None,
    min_score: int,
    delay: float,
    use_llm: bool,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_aidd_papers_sync(
                SessionFactory,
                client,
                source_groups=source,
                feed_codes=feed,
                min_score=min_score,
                request_delay=delay,
                use_llm=use_llm,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()

    typer.echo(
        f"AIDD papers sync ({summary.status}): run_id={summary.run_id} "
        f"feeds={summary.feeds_succeeded}/{summary.feeds_attempted} "
        f"parsed={summary.total_parsed} matched={summary.total_matched} "
        f"excluded={summary.total_excluded} inserted={summary.total_inserted} "
        f"skipped={summary.total_skipped} events={summary.events_created}"
    )
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("aidd-papers")
def sync_aidd_papers(
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            "-s",
            help="Filter source group (arxiv, biorxiv, medrxiv, journal), repeatable.",
        ),
    ] = None,
    feed: Annotated[
        list[str] | None,
        typer.Option("--feed", "-f", help="Filter specific feed code, repeatable."),
    ] = None,
    min_score: Annotated[
        int,
        typer.Option("--min-score", min=0, max=100, help="Minimum AIDD relevance score (0-100)."),
    ] = 35,
    delay: Annotated[
        float,
        typer.Option("--delay", min=0.0, help="Polite delay in seconds between RSS feed fetches."),
    ] = 1.5,
    use_llm: Annotated[
        bool,
        typer.Option("--llm", help="Enrich matched papers with configured LLM Chinese summary."),
    ] = False,
) -> None:
    """Sync AIDD preprints and papers via arXiv/bioRxiv/medRxiv/journal RSS feeds."""
    raise typer.Exit(
        asyncio.run(
            _run_aidd_papers(
                source=source,
                feed=feed,
                min_score=min_score,
                delay=delay,
                use_llm=use_llm,
            )
        )
    )


async def _run_opentargets(
    *,
    limit: int,
    force: bool,
    delay: float,
    symbol: list[str] | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_opentargets_sync(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                symbols=symbol,
                request_delay=delay,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()

    typer.echo(
        f"Open Targets sync ({summary.status}): run_id={summary.run_id} "
        f"checked={summary.targets_checked} updated={summary.targets_updated} "
        f"not_found={summary.targets_not_found} failed={summary.targets_failed}"
    )
    return 0 if summary.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


@sync_app.command("opentargets")
def sync_opentargets(
    limit: Annotated[int, typer.Option("--limit", min=1, max=500)] = 30,
    force: Annotated[
        bool,
        typer.Option("--force", help="Re-enrich targets that already have Open Targets data."),
    ] = False,
    delay: Annotated[
        float,
        typer.Option("--delay", min=0.0, help="Polite delay in seconds between GraphQL queries."),
    ] = 0.25,
    symbol: Annotated[
        list[str] | None,
        typer.Option("--symbol", "-s", help="Filter HGNC symbol(s), repeatable."),
    ] = None,
) -> None:
    """Enrich molecular targets with Open Targets GraphQL disease scores & tractability."""
    raise typer.Exit(
        asyncio.run(
            _run_opentargets(
                limit=limit,
                force=force,
                delay=delay,
                symbol=symbol,
            )
        )
    )


async def _run_ttd(file: Path, create_missing: bool) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        summary = await run_ttd_import(
            SessionFactory,
            file_path=file,
            create_missing=create_missing,
            progress=typer.echo,
        )
    finally:
        await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("ttd")
def sync_ttd(
    file: Annotated[
        Path,
        typer.Option(
            "--file",
            "-f",
            help="Path to TTD P1-01-TTD_target_download.txt or TSV/CSV export.",
        ),
    ],
    create_missing: Annotated[
        bool,
        typer.Option("--create-missing", help="Insert unmatched TTD targets into target table."),
    ] = False,
) -> None:
    """Import TTD target development stages, drug counts, and indications from flat file."""
    raise typer.Exit(asyncio.run(_run_ttd(file, create_missing)))


DAILY_SYNC_STEPS: tuple[str, ...] = (
    "clinical-trials",
    "extract-drugs",
    "openfda",
    "sec-edgar",
    "hkexnews",
    "cninfo",
    "pharma-news",
    "rss-all",
    "aidd-papers",
    "opentargets",
)

DailyStepRunner = Callable[[httpx.AsyncClient], Awaitable[tuple[str, str]]]


@dataclass(slots=True)
class DailyStepResult:
    """Execution outcome for a single step in `sync daily`."""

    name: str
    status: str
    elapsed_s: float
    detail: str


def resolve_daily_steps(
    *,
    only: list[str] | None = None,
    skip: list[str] | None = None,
) -> list[str]:
    """Validate and resolve ordered `sync daily` step names."""
    valid = set(DAILY_SYNC_STEPS)
    if only:
        unknown = [s for s in only if s not in valid]
        if unknown:
            raise typer.BadParameter(
                f"Unknown step(s) in --only: {', '.join(unknown)}. "
                f"Valid: {', '.join(DAILY_SYNC_STEPS)}"
            )
    if skip:
        unknown = [s for s in skip if s not in valid]
        if unknown:
            raise typer.BadParameter(
                f"Unknown step(s) in --skip: {', '.join(unknown)}. "
                f"Valid: {', '.join(DAILY_SYNC_STEPS)}"
            )

    only_set = set(only) if only else valid
    skip_set = set(skip) if skip else set()
    return [step for step in DAILY_SYNC_STEPS if step in only_set and step not in skip_set]


def _status_label(status: SyncStatus | str) -> str:
    if status == SyncStatus.SUCCESS or str(status) == "OK":
        return "OK"
    if status == SyncStatus.PARTIAL:
        return "PARTIAL"
    return "FAILED"


def _build_default_daily_runners(
    *,
    days: int | None,
    aidd_min_score: int,
    opentargets_limit: int,
) -> dict[str, DailyStepRunner]:
    async def _step_clinical_trials(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_clinical_trials_sync(
            SessionFactory, client, days=days, progress=typer.echo
        )
        return _status_label(s.status), (
            f"fetched={s.fetched} inserted={s.inserted} updated={s.updated} events={s.events}"
        )

    async def _step_extract_drugs(_client: httpx.AsyncClient) -> tuple[str, str]:
        async with SessionFactory() as session:
            stats = await extract_entities_from_trials(session)
        return "OK", (
            f"trials={stats.trials_processed} drugs_created={stats.drugs_created} "
            f"aliases={stats.aliases_created}"
        )

    async def _step_openfda(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_openfda_sync(
            SessionFactory, client, days=days, progress=typer.echo
        )
        return _status_label(s.status), (
            f"fetched={s.fetched} inserted={s.inserted} events={s.events}"
        )

    async def _step_sec_edgar(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_sec_edgar_sync(
            SessionFactory, client, days=days, progress=typer.echo
        )
        return _status_label(s.status), (
            f"ciks={s.ciks_checked} inserted={s.filings_inserted} events={s.events_generated}"
        )

    async def _step_hkexnews(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_hkexnews_sync(
            SessionFactory, client, days=days, progress=typer.echo
        )
        return _status_label(s.status), (
            f"companies={s.companies_checked} inserted={s.filings_inserted} "
            f"events={s.events_generated}"
        )

    async def _step_cninfo(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_cninfo_sync(
            SessionFactory, client, days=days, progress=typer.echo
        )
        return _status_label(s.status), (
            f"companies={s.companies_checked} inserted={s.filings_inserted} "
            f"events={s.events_generated}"
        )

    async def _step_pharma_news(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_pharma_news_sync(SessionFactory, client, progress=typer.echo)
        return _status_label(s.status), (
            f"companies={s.companies_checked} created={s.created} skipped={s.skipped}"
        )

    async def _step_rss_all(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_rss_batch_sync(SessionFactory, client, progress=typer.echo)
        if s.feeds_attempted > 0 and s.feeds_succeeded == 0:
            st = "FAILED"
        elif s.feeds_failed > 0:
            st = "PARTIAL"
        else:
            st = "OK"
        return st, (
            f"feeds={s.feeds_succeeded}/{s.feeds_attempted} "
            f"created={s.total_created} skipped={s.total_skipped}"
        )

    async def _step_aidd_papers(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_aidd_papers_sync(
            SessionFactory,
            client,
            min_score=aidd_min_score,
            progress=typer.echo,
        )
        return _status_label(s.status), (
            f"feeds={s.feeds_succeeded}/{s.feeds_attempted} "
            f"inserted={s.total_inserted} events={s.events_created}"
        )

    async def _step_opentargets(client: httpx.AsyncClient) -> tuple[str, str]:
        s = await run_opentargets_sync(
            SessionFactory,
            client,
            limit=opentargets_limit,
            progress=typer.echo,
        )
        return _status_label(s.status), (
            f"checked={s.targets_checked} updated={s.targets_updated} failed={s.targets_failed}"
        )

    return {
        "clinical-trials": _step_clinical_trials,
        "extract-drugs": _step_extract_drugs,
        "openfda": _step_openfda,
        "sec-edgar": _step_sec_edgar,
        "hkexnews": _step_hkexnews,
        "cninfo": _step_cninfo,
        "pharma-news": _step_pharma_news,
        "rss-all": _step_rss_all,
        "aidd-papers": _step_aidd_papers,
        "opentargets": _step_opentargets,
    }


async def run_daily_sync(
    *,
    days: int | None = 14,
    only: list[str] | None = None,
    skip: list[str] | None = None,
    aidd_min_score: int = 35,
    opentargets_limit: int = 20,
    step_runners: dict[str, DailyStepRunner] | None = None,
    client: httpx.AsyncClient | None = None,
    dispose_engine: bool = True,
) -> tuple[int, list[DailyStepResult]]:
    """Execute daily online ingestion steps with fault isolation and print summary."""
    selected = resolve_daily_steps(only=only, skip=skip)
    if not selected:
        typer.echo("No daily sync steps selected.")
        return 0, []

    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    runners = step_runners or _build_default_daily_runners(
        days=days,
        aidd_min_score=aidd_min_score,
        opentargets_limit=opentargets_limit,
    )
    results: list[DailyStepResult] = []

    async def _execute_with(http_client: httpx.AsyncClient) -> None:
        for idx, step_name in enumerate(selected, start=1):
            typer.echo(f"\n==> [{idx}/{len(selected)}] sync {step_name}")
            t0 = time.monotonic()
            runner = runners[step_name]
            try:
                status, detail = await runner(http_client)
            except Exception as exc:
                status = "FAILED"
                detail = f"{type(exc).__name__}: {exc}"
                typer.echo(f"[ERROR] {step_name}: {detail}", err=True)
            elapsed = time.monotonic() - t0
            results.append(
                DailyStepResult(
                    name=step_name,
                    status=status,
                    elapsed_s=elapsed,
                    detail=detail,
                )
            )

    try:
        if client is not None:
            await _execute_with(client)
        else:
            async with _make_client() as owned_client:
                await _execute_with(owned_client)
    finally:
        if dispose_engine:
            await engine.dispose()

    typer.echo("\n=== Daily Sync Summary ===")
    typer.echo(f"{'step':<18} {'status':<8} {'elapsed':>7}  detail")
    for res in results:
        typer.echo(f"{res.name:<18} {res.status:<8} {res.elapsed_s:>6.1f}s  {res.detail}")

    all_failed = bool(results) and all(res.status == "FAILED" for res in results)
    return (1 if all_failed else 0), results


@sync_app.command("daily")
def sync_daily(
    days: Annotated[
        int | None,
        typer.Option("--days", min=1, help="Lookback window days for windowed sources."),
    ] = 14,
    only: Annotated[
        list[str] | None,
        typer.Option("--only", help="Run only specified step(s), repeatable."),
    ] = None,
    skip: Annotated[
        list[str] | None,
        typer.Option("--skip", help="Skip specified step(s), repeatable."),
    ] = None,
    aidd_min_score: Annotated[
        int,
        typer.Option("--aidd-min-score", min=0, max=100, help="Min AIDD relevance score."),
    ] = 35,
    opentargets_limit: Annotated[
        int,
        typer.Option("--opentargets-limit", min=1, max=500, help="Max Open Targets batch size."),
    ] = 20,
    list_steps: Annotated[
        bool,
        typer.Option("--list-steps", help="Print ordered daily sync steps and exit."),
    ] = False,
) -> None:
    """Run all daily online ingestion steps in sequence with fault isolation."""
    selected = resolve_daily_steps(only=only, skip=skip)
    if list_steps:
        for idx, step_name in enumerate(selected, start=1):
            typer.echo(f"{idx:>2}. {step_name}")
        return

    exit_code, _ = asyncio.run(
        run_daily_sync(
            days=days,
            only=only,
            skip=skip,
            aidd_min_score=aidd_min_score,
            opentargets_limit=opentargets_limit,
        )
    )
    raise typer.Exit(exit_code)


async def _run_enrich_llm(limit: int, force: bool) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_llm_event_enrichment(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    typer.echo(
        f"LLM summary: processed={summary.processed} skipped={summary.skipped} "
        f"endpoints={summary.endpoints_inserted} failed={summary.failed}"
    )


@report_app.command("enrich-llm")
def report_enrich_llm(
    limit: Annotated[int, typer.Option("--limit", min=1, max=200)] = 20,
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Enrich pending R&D radar events with LLM Chinese summaries and endpoints."""
    asyncio.run(_run_enrich_llm(limit, force))


async def _run_weekly_report(days: int, output_dir: Path, lang: str = "zh") -> None:
    from src.i18n import parse_locale

    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    report_dt = utc_now().date()
    resolved_locale = parse_locale(lang=lang)
    try:
        async with SessionFactory() as session:
            md_text, counts = await generate_weekly_report(
                session,
                days=days,
                report_date=report_dt,
                locale=resolved_locale,
            )
    finally:
        await engine.dispose()
    out_path = save_weekly_report(md_text, report_dt, output_dir=output_dir)
    typer.echo(f"Weekly report ({resolved_locale}) saved to {out_path} (counts={counts})")


@report_app.command("weekly")
def report_weekly(
    days: Annotated[int, typer.Option("--days", min=1, max=365)] = 7,
    lang: Annotated[str, typer.Option("--lang", help="Report language: zh or en.")] = "zh",
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="Directory to write the Markdown report.")
    ] = Path("data/reports"),
) -> None:
    """Generate and save a bilingual Markdown oncology R&D weekly intelligence report."""
    asyncio.run(_run_weekly_report(days, output_dir, lang))


async def _run_reconcile_pipeline(
    file: Path,
    previous: Path | None,
    watchlist: Path | None,
    output_dir: Path,
) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = load_pipeline_snapshot(file)
    prev_snapshot = load_pipeline_snapshot(previous) if previous is not None else None
    try:
        async with SessionFactory() as session:
            summary = await reconcile_pipeline_snapshot(
                session,
                snapshot,
                previous_snapshot=prev_snapshot,
                watchlist_path=watchlist,
            )
            await session.commit()
    finally:
        await engine.dispose()
    out_path = save_pipeline_reconcile_report(summary, output_dir)
    typer.echo(
        f"Pipeline reconciliation complete: company={summary.company_code} period={summary.period} "
        f"assets={summary.assets_checked} matched={summary.matched_drugs} "
        f"findings={len(summary.findings)} events={summary.events_generated} report={out_path}"
    )


@report_app.command("reconcile-pipeline")
def report_reconcile_pipeline(
    file: Annotated[
        Path,
        typer.Option("--file", "-f", help="Path to current quarterly pipeline snapshot JSON."),
    ],
    previous: Annotated[
        Path | None,
        typer.Option("--previous", help="Optional path to previous snapshot JSON."),
    ] = None,
    watchlist: Annotated[
        Path | None,
        typer.Option("--watchlist", help="Optional path to pharma_watchlist.json."),
    ] = None,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="Directory to write the reconciliation Markdown.")
    ] = Path("data/reports"),
) -> None:
    """Reconcile a company pipeline snapshot against prior period and clinical trials DB."""
    asyncio.run(_run_reconcile_pipeline(file, previous, watchlist, output_dir))


async def _run_translate_backfill(
    *,
    scope: str,
    limit: int,
    concurrency: int,
    rate_limit: float,
    dry_run: bool,
) -> None:
    from sqlalchemy import desc, select

    from src.approvals.models import RegulatoryApproval
    from src.drugs.models import Organization
    from src.intelligence.config import translation_settings
    from src.intelligence.models import EvidenceDoc, RdEvent
    from src.intelligence.translator import (
        MiniMaxTranslator,
        TranslationJob,
        has_cjk,
        process_translation_job,
    )
    from src.trials.models import ClinicalTrial

    if not dry_run and not translation_settings.is_ready:
        typer.echo(
            "Translation engine is not enabled/configured "
            "(set TRANSLATION_ENABLED=true and TRANSLATION_API_KEY in .env)."
        )
        raise typer.Exit(code=1)

    jobs: list[TranslationJob] = []
    async with SessionFactory() as session:
        if scope in ("all", "events"):
            events = list(
                (
                    await session.execute(
                        select(RdEvent)
                        .where(
                            (RdEvent.en_title.is_(None))
                            | (RdEvent.en_title == "")
                            | (RdEvent.zh_title.is_(None))
                            | (RdEvent.zh_title == "")
                        )
                        .order_by(RdEvent.severity, desc(RdEvent.id))
                        .limit(limit)
                    )
                ).scalars()
            )
            for ev in events:
                if not (ev.en_title or "").strip():
                    jobs.append(TranslationJob("rd_event", ev.id, "en"))
                elif not (ev.zh_title or "").strip():
                    jobs.append(TranslationJob("rd_event", ev.id, "zh"))
        if scope in ("all", "evidence") and len(jobs) < limit:
            docs = list(
                (
                    await session.execute(
                        select(EvidenceDoc)
                        .where(
                            (EvidenceDoc.zh_title.is_(None))
                            | (EvidenceDoc.zh_title == "")
                            | (EvidenceDoc.en_title.is_(None))
                            | (EvidenceDoc.en_title == "")
                        )
                        .order_by(desc(EvidenceDoc.published_at), desc(EvidenceDoc.id))
                        .limit(limit - len(jobs))
                    )
                ).scalars()
            )
            for doc in docs:
                target = "en" if has_cjk(doc.title) else "zh"
                jobs.append(TranslationJob("evidence_doc", doc.id, target))
        if scope in ("all", "trials") and len(jobs) < limit:
            trials = list(
                (
                    await session.execute(
                        select(ClinicalTrial)
                        .where(
                            (ClinicalTrial.zh_brief_title.is_(None))
                            | (ClinicalTrial.zh_brief_title == "")
                        )
                        .order_by(
                            desc(ClinicalTrial.phase == "PHASE3"),
                            desc(ClinicalTrial.last_update_posted_date),
                        )
                        .limit(limit - len(jobs))
                    )
                ).scalars()
            )
            for tr in trials:
                jobs.append(TranslationJob("clinical_trial", tr.id, "zh"))
        if scope in ("all", "approvals") and len(jobs) < limit:
            apps = list(
                (
                    await session.execute(
                        select(RegulatoryApproval)
                        .where(
                            RegulatoryApproval.indication_summary.is_not(None),
                            (RegulatoryApproval.zh_indication_summary.is_(None))
                            | (RegulatoryApproval.zh_indication_summary == ""),
                        )
                        .limit(limit - len(jobs))
                    )
                ).scalars()
            )
            for app_row in apps:
                jobs.append(TranslationJob("regulatory_approval", app_row.id, "zh"))
        if scope in ("all", "orgs") and len(jobs) < limit:
            orgs = list(
                (
                    await session.execute(
                        select(Organization)
                        .where((Organization.zh_name.is_(None)) | (Organization.zh_name == ""))
                        .limit(limit - len(jobs))
                    )
                ).scalars()
            )
            for org in orgs:
                jobs.append(TranslationJob("organization", org.id, "zh"))

    if dry_run:
        typer.echo(f"Dry run: {len(jobs)} pending translation jobs for scope={scope}")
        await engine.dispose()
        return

    sem = asyncio.Semaphore(max(1, concurrency))
    translator = MiniMaxTranslator()
    completed = 0
    delay = 1.0 / max(rate_limit, 0.1)

    async with _make_client() as client:
        async def _worker(job: TranslationJob) -> None:
            nonlocal completed
            async with sem:
                async with SessionFactory() as session:
                    ok = await process_translation_job(session, client, translator, job)
                    if ok:
                        completed += 1
                await asyncio.sleep(delay)

        await asyncio.gather(*(_worker(job) for job in jobs))
    await engine.dispose()
    typer.echo(f"Translation backfill complete: {completed}/{len(jobs)} updated.")


@translate_app.command("backfill")
def translate_backfill(
    scope: Annotated[
        str,
        typer.Option("--scope", help="all|events|evidence|trials|approvals|orgs"),
    ] = "all",
    limit: Annotated[int, typer.Option("--limit", min=1, max=10000)] = 100,
    concurrency: Annotated[int, typer.Option("--concurrency", min=1, max=16)] = 4,
    rate_limit: Annotated[float, typer.Option("--rate-limit", min=0.2, max=50.0)] = 4.0,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
) -> None:
    """Resumable, rate-limited bilingual backfill using MiniMax."""
    asyncio.run(
        _run_translate_backfill(
            scope=scope,
            limit=limit,
            concurrency=concurrency,
            rate_limit=rate_limit,
            dry_run=dry_run,
        )
    )


async def _run_backfill_drug_roles() -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with SessionFactory() as session:
        stats = await backfill_drug_and_trial_roles(session)
    await engine.dispose()
    typer.echo(
        f"Role backfill complete: drugs_updated={stats.drugs_updated}, "
        f"trial_drugs_updated={stats.trial_drugs_updated}, "
        f"drug_roles={stats.drug_role_counts}, study_roles={stats.study_role_counts}"
    )


@app.command("backfill-drug-roles")
def backfill_drug_roles() -> None:
    """Classify Drug.drug_role and TrialDrug.study_role across existing records."""
    asyncio.run(_run_backfill_drug_roles())


async def _run_backfill_targets(
    *,
    modalities: list[str] | None,
    limit: int | None,
    use_llm: bool,
    dry_run: bool,
) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        await run_target_backfill(
            SessionFactory,
            modalities=modalities,
            limit=limit,
            use_llm=use_llm,
            dry_run=dry_run,
            progress=typer.echo,
        )
    finally:
        await engine.dispose()


@app.command("backfill-targets")
def backfill_targets(
    modalities: Annotated[
        str | None,
        typer.Option(
            "--modalities",
            help=(
                "Comma-separated modalities filter, e.g. "
                "MONOCLONAL_ANTIBODY,BISPECIFIC,ADC,CELL_THERAPY"
            ),
        ),
    ] = None,
    limit: Annotated[int | None, typer.Option("--limit", min=1)] = None,
    use_llm: Annotated[
        bool,
        typer.Option(
            "--use-llm",
            help="Use configured OpenAI-compatible LLM for unresolved drugs.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview target matches without writing to the database."),
    ] = False,
) -> None:
    """Backfill missing molecular targets from name norms, curated biologics, and trial titles."""
    parsed_modalities = (
        [m.strip().upper() for m in modalities.split(",") if m.strip()]
        if modalities
        else None
    )
    asyncio.run(
        _run_backfill_targets(
            modalities=parsed_modalities,
            limit=limit,
            use_llm=use_llm,
            dry_run=dry_run,
        )
    )


async def _run_sync_ctgov_descriptions(
    *,
    modalities: list[str] | None,
    limit: int,
    batch_size: int,
    delay: float,
    run_backfill: bool,
) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            await run_ctgov_description_backfill(
                SessionFactory,
                client,
                modalities=modalities,
                limit=limit,
                batch_size=batch_size,
                delay=delay,
                progress=typer.echo,
            )
            if run_backfill:
                await run_target_backfill(
                    SessionFactory,
                    modalities=modalities,
                    progress=typer.echo,
                )
        finally:
            await engine.dispose()


@sync_app.command("ctgov-descriptions")
def sync_ctgov_descriptions(
    modalities: Annotated[
        str | None,
        typer.Option("--modalities", help="Comma-separated modality filter."),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, max=5000)] = 200,
    batch_size: Annotated[int, typer.Option("--batch-size", min=1, max=50)] = 25,
    delay: Annotated[float, typer.Option("--delay", min=0.0)] = 0.3,
    run_backfill: Annotated[
        bool,
        typer.Option("--run-backfill", help="Run backfill-targets right after fetching."),
    ] = False,
) -> None:
    """Batch-fetch BriefSummary and intervention descriptions from ClinicalTrials.gov v2."""
    parsed_modalities = (
        [m.strip().upper() for m in modalities.split(",") if m.strip()]
        if modalities
        else None
    )
    asyncio.run(
        _run_sync_ctgov_descriptions(
            modalities=parsed_modalities,
            limit=limit,
            batch_size=batch_size,
            delay=delay,
            run_backfill=run_backfill,
        )
    )


async def _run_sync_ncit(
    *,
    file: Path | None,
    modalities: list[str] | None,
    limit: int | None,
    delay: float,
    dry_run: bool,
) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if file is not None:
        try:
            await run_ncit_enrichment(
                SessionFactory,
                file_path=file,
                modalities=modalities,
                limit=limit,
                dry_run=dry_run,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
        return

    async with _make_client() as client:
        try:
            await run_ncit_enrichment(
                SessionFactory,
                client,
                modalities=modalities,
                limit=limit,
                delay=delay,
                dry_run=dry_run,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()


@sync_app.command("ncit")
def sync_ncit(
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Path to offline NCI Thesaurus Thesaurus.txt flat file."),
    ] = None,
    modalities: Annotated[
        str | None,
        typer.Option("--modalities", help="Comma-separated modality filter."),
    ] = None,
    limit: Annotated[int | None, typer.Option("--limit", min=1)] = None,
    delay: Annotated[float, typer.Option("--delay", min=0.0)] = 0.25,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
) -> None:
    """Enrich missing-target drugs from NCI Thesaurus (offline Thesaurus.txt or EVS API)."""
    parsed_modalities = (
        [m.strip().upper() for m in modalities.split(",") if m.strip()]
        if modalities
        else None
    )
    asyncio.run(
        _run_sync_ncit(
            file=file,
            modalities=parsed_modalities,
            limit=limit,
            delay=delay,
            dry_run=dry_run,
        )
    )


if __name__ == "__main__":
    app()
