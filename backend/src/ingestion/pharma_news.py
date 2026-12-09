import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.importer import sync_rss_feed
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.pharma_watchlist import (
    get_rss_targets,
    load_pharma_watchlist,
    upsert_watchlist_organizations,
)

logger = logging.getLogger(__name__)

SOURCE_CODE = "pharma_news_rss"
ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class PharmaNewsSummary:
    """Outcome summary for batch pharma official IR & newswire RSS ingestion."""

    status: SyncStatus
    run_id: int
    companies_checked: int = 0
    feeds_checked: int = 0
    feeds_failed: int = 0
    items_parsed: int = 0
    matched_oncology: int = 0
    created: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


async def ensure_pharma_news_source(session: AsyncSession) -> DataSource:
    """Idempotently register the pharma_news_rss DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="药企官方 IR 与新闻稿 RSS (Pharma Watchlist)",
        category="企业公开披露",
        source_kind=SourceKind.DISCLOSURE,
        collection_level=CollectionLevel.L3,
        tier=SourceTier.P0,
        operator="各大药企 IR / Newswire",
        url="config/pharma_watchlist.json",
        access_policy="公开 RSS / Atom (限速合规采集)",
        description=(
            "礼来、默沙东、罗氏、第一三共、Moderna、恒瑞、信达、康方、科伦博泰等"
            "药企官方 IR 与 Newswire RSS 聚合"
        ),
        is_enabled=True,
        extra_meta={"origin": "builtin_watchlist"},
    )
    session.add(source)
    await session.flush()
    return source


async def run_pharma_news_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    watchlist_path: Path | None = None,
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    priorities: list[str] | None = None,
    oncology_only: bool | None = None,
    use_llm: bool = False,
    progress: ProgressCallback | None = None,
) -> PharmaNewsSummary:
    """Batch-sync oncology press releases from configured pharma IR & newswire RSS feeds."""
    emit = progress or (lambda _msg: None)
    entries = load_pharma_watchlist(watchlist_path)
    targets = get_rss_targets(entries, codes=codes, markets=markets, priorities=priorities)
    targeted_entries = list({entry.code: entry for entry, _ in targets}.values())

    async with session_factory() as session:
        source = await ensure_pharma_news_source(session)
        code_to_org_id = await upsert_watchlist_organizations(session, targeted_entries)
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "companies": [e.code for e in targeted_entries],
                "feeds_count": len(targets),
                "markets": markets,
                "priorities": priorities,
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not targets:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No matching pharma RSS feeds configured.")
        return PharmaNewsSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    items_parsed = 0
    matched_oncology = 0
    created = 0
    skipped = 0
    feeds_failed = 0
    errors: list[str] = []

    for entry, feed in targets:
        effective_oncology_only = feed.oncology_only if oncology_only is None else oncology_only
        org_id = code_to_org_id.get(entry.code)
        async with session_factory() as session:
            try:
                res = await sync_rss_feed(
                    session,
                    client,
                    feed_url=feed.url,
                    source_name=f"{entry.name} ({feed.channel})",
                    evidence_tier=feed.tier,
                    oncology_only=effective_oncology_only,
                    use_llm=use_llm,
                    organization_id=org_id,
                )
                items_parsed += res.items_parsed
                matched_oncology += res.matched_oncology
                created += res.created
                skipped += res.skipped
                emit(
                    f"[{entry.code}] {feed.name}: parsed={res.items_parsed} "
                    f"matched={res.matched_oncology} created={res.created}"
                )
            except Exception as exc:
                await session.rollback()
                feeds_failed += 1
                detail = (
                    f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                )
                err_msg = f"{entry.code} ({feed.url}): {detail}"
                errors.append(err_msg)
                logger.warning(
                    "Pharma RSS sync failed for %s (%s): %s",
                    entry.code,
                    feed.url,
                    detail,
                )

    if feeds_failed == len(targets):
        final_status = SyncStatus.FAILED
    elif feeds_failed > 0:
        final_status = SyncStatus.PARTIAL
    else:
        final_status = SyncStatus.SUCCESS

    error_summary = "; ".join(errors[:5]) if errors else None
    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        run.records_fetched = items_parsed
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
        f"Pharma news RSS sync complete ({final_status}): companies={len(targeted_entries)} "
        f"feeds={len(targets)} failed={feeds_failed} created={created} skipped={skipped}"
    )
    return PharmaNewsSummary(
        status=final_status,
        run_id=run_id,
        companies_checked=len(targeted_entries),
        feeds_checked=len(targets),
        feeds_failed=feeds_failed,
        items_parsed=items_parsed,
        matched_oncology=matched_oncology,
        created=created,
        skipped=skipped,
        errors=errors,
    )
