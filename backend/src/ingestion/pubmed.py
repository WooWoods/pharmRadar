import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import case, desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import ReviewStatus
from src.ingestion import service as ingestion_service
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.http import AsyncRateLimiter, request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc
from src.trials.models import ClinicalTrial, TrialDrug

logger = logging.getLogger(__name__)

SOURCE_CODE = "pubmed_pmc"
ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
PUBMED_ARTICLE_URL = "https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

PREPRINT_SOURCES = ("biorxiv", "medrxiv", "research square", "ssrn", "preprints")

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class PubMedSummary:
    """Outcome summary for a PubMed synchronization run."""

    status: SyncStatus
    run_id: int
    trials_checked: int = 0
    articles_fetched: int = 0
    docs_inserted: int = 0
    links_created: int = 0
    error: str | None = None


def _parse_pubdate(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    for fmt in ("%Y %b %d", "%Y %b", "%Y-%m-%d", "%Y"):
        try:
            parts = cleaned.split()[:3]
            candidate = " ".join(parts) if fmt.startswith("%Y %b") else parts[0]
            return datetime.strptime(candidate, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _is_preprint(summary_item: dict[str, Any]) -> bool:
    pubtypes = [str(x).lower() for x in (summary_item.get("pubtype") or [])]
    if any("preprint" in pt for pt in pubtypes):
        return True
    source = str(summary_item.get("source") or summary_item.get("fulljournalname") or "").lower()
    return any(p in source for p in PREPRINT_SOURCES)


def _with_api_key(params: dict[str, Any]) -> dict[str, Any]:
    if ingestion_settings.NCBI_API_KEY:
        return {**params, "api_key": ingestion_settings.NCBI_API_KEY}
    return params


async def run_pubmed_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int | None = 50,
    retmax_per_trial: int = 5,
    only_with_results: bool = False,
    batch_size: int = 100,
    request_delay: float | None = None,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> PubMedSummary:
    """Fetch PubMed citations matching priority oncology NCT IDs in batches."""
    emit = progress or (lambda _msg: None)
    has_key = bool(ingestion_settings.NCBI_API_KEY)
    semaphore = asyncio.Semaphore(4 if has_key else 2)
    effective_delay = (
        (0.12 if has_key else 0.40) if request_delay is None else request_delay
    )
    rate_limiter = AsyncRateLimiter(effective_delay)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; "
                "run `seed-sources` first."
            )

        checked_set = set((source.extra_meta or {}).get("checked_ncts") or [])

        priority_expr = case((ClinicalTrial.phase.like("%PHASE3%"), 1), else_=0)
        trial_stmt = (
            select(ClinicalTrial)
            .where(ClinicalTrial.nct_id.like("NCT%"))
            .order_by(
                desc(ClinicalTrial.has_results),
                desc(priority_expr),
                desc(ClinicalTrial.last_update_posted_date),
                ClinicalTrial.id,
            )
        )
        if only_with_results:
            trial_stmt = trial_stmt.where(ClinicalTrial.has_results.is_(True))
        trials: list[ClinicalTrial] = []
        for row in (await session.execute(trial_stmt)).scalars():
            if row.nct_id in checked_set:
                continue
            trials.append(row)
            if limit is not None and len(trials) >= limit:
                break

        trial_ids = [t.id for t in trials]
        drugs_by_trial: dict[int, list[int]] = {tid: [] for tid in trial_ids}
        if trial_ids:
            for tid, did in (
                await session.execute(
                    select(TrialDrug.clinical_trial_id, TrialDrug.drug_id).where(
                        TrialDrug.clinical_trial_id.in_(trial_ids)
                    )
                )
            ).all():
                drugs_by_trial[tid].append(did)

        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "limit": limit,
                "only_with_results": only_with_results,
                "retmax": retmax_per_trial,
                "batch_size": batch_size,
                "trials": len(trials),
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not trials:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.SUCCESS
            )
            await session.commit()
        emit("No unchecked trials for PubMed sync.")
        return PubMedSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    effective_batch_size = max(1, batch_size)
    total_batches = (len(trials) + effective_batch_size - 1) // effective_batch_size
    trials_checked = 0
    articles_fetched = 0
    docs_inserted = 0
    links_created = 0

    try:
        for batch_idx, start in enumerate(
            range(0, len(trials), effective_batch_size), start=1
        ):
            batch_trials = trials[start : start + effective_batch_size]
            pmids_by_trial: dict[int, list[str]] = {}
            batch_pmids: list[str] = []
            seen_pmids: set[str] = set()

            async def _search_trial(
                trial: ClinicalTrial,
                pmids_map: dict[int, list[str]] = pmids_by_trial,
                collected: list[str] = batch_pmids,
                seen: set[str] = seen_pmids,
            ) -> None:
                data = await request_json_with_retry(
                    client,
                    ESEARCH_URL,
                    params=_with_api_key(
                        {
                            "db": "pubmed",
                            "term": f"{trial.nct_id}[si]",
                            "retmax": retmax_per_trial,
                            "retmode": "json",
                        }
                    ),
                    semaphore=semaphore,
                    rate_limiter=rate_limiter.acquire,
                    backoff_base=backoff_base,
                )
                id_list = [
                    str(x)
                    for x in (data.get("esearchresult") or {}).get("idlist") or []
                ]
                pmids_map[trial.id] = id_list
                for pmid in id_list:
                    if pmid not in seen:
                        seen.add(pmid)
                        collected.append(pmid)

            # Step 1: esearch per NCT ID (bounded concurrency + rate limit)
            async with asyncio.TaskGroup() as tg:
                for trial in batch_trials:
                    tg.create_task(_search_trial(trial))

            # Step 2: batch esummary (50 PMIDs per call)
            summaries_by_pmid: dict[str, dict[str, Any]] = {}
            for idx in range(0, len(batch_pmids), 50):
                batch_ids = batch_pmids[idx : idx + 50]
                sum_data = await request_json_with_retry(
                    client,
                    ESUMMARY_URL,
                    params=_with_api_key(
                        {
                            "db": "pubmed",
                            "id": ",".join(batch_ids),
                            "retmode": "json",
                        }
                    ),
                    semaphore=semaphore,
                    rate_limiter=rate_limiter.acquire,
                    backoff_base=backoff_base,
                )
                result_block = sum_data.get("result") or {}
                for pmid in batch_ids:
                    if pmid in result_block and isinstance(result_block[pmid], dict):
                        summaries_by_pmid[pmid] = result_block[pmid]

            # Step 3: persist this batch and update checked_ncts checkpoint
            batch_docs_inserted = 0
            batch_links_created = 0
            async with session_factory() as session:
                existing_docs: dict[str, EvidenceDoc] = {}
                if batch_pmids:
                    for doc in (
                        await session.execute(
                            select(EvidenceDoc).where(
                                EvidenceDoc.doc_type.in_(
                                    [DocType.PUBMED, DocType.PREPRINT]
                                ),
                                EvidenceDoc.external_id.in_(batch_pmids),
                            )
                        )
                    ).scalars():
                        existing_docs[doc.external_id] = doc

                for pmid, item in summaries_by_pmid.items():
                    if pmid in existing_docs:
                        continue
                    preprint = _is_preprint(item)
                    doc_type = DocType.PREPRINT if preprint else DocType.PUBMED
                    journal = str(
                        item.get("source")
                        or item.get("fulljournalname")
                        or "PubMed"
                    ).strip()
                    pub_dt = _parse_pubdate(
                        item.get("pubdate") or item.get("epubdate")
                    )
                    title = str(item.get("title") or f"PubMed {pmid}").strip()
                    doc = EvidenceDoc(
                        doc_type=doc_type,
                        source_name=journal[:128],
                        external_id=pmid,
                        title=title,
                        published_at=pub_dt,
                        url=PUBMED_ARTICLE_URL.format(pmid=pmid),
                        evidence_tier=EvidenceTier.L2,
                        is_preprint=preprint,
                        extra_meta={
                            "authors": [
                                a.get("name") for a in (item.get("authors") or [])[:5]
                            ],
                            "pubtype": item.get("pubtype") or [],
                        },
                    )
                    session.add(doc)
                    await session.flush()
                    existing_docs[pmid] = doc
                    batch_docs_inserted += 1

                batch_doc_ids = [d.id for d in existing_docs.values()]
                existing_links: set[tuple[str, int, str, int]] = set()
                if batch_doc_ids:
                    existing_links = set(
                        (
                            await session.execute(
                                select(
                                    DocEntityLink.doc_type,
                                    DocEntityLink.doc_id,
                                    DocEntityLink.entity_type,
                                    DocEntityLink.entity_id,
                                ).where(
                                    DocEntityLink.doc_type.in_(
                                        [DocType.PUBMED, DocType.PREPRINT]
                                    ),
                                    DocEntityLink.doc_id.in_(batch_doc_ids),
                                )
                            )
                        ).all()
                    )

                for trial in batch_trials:
                    for pmid in pmids_by_trial.get(trial.id, []):
                        doc = existing_docs.get(pmid)
                        if doc is None:
                            continue

                        targets_to_link: list[tuple[str, int, str]] = [
                            ("CLINICAL_TRIAL", trial.id, "CITES_TRIAL")
                        ]
                        for did in drugs_by_trial.get(trial.id, []):
                            targets_to_link.append(("DRUG", did, "EVALUATES_DRUG"))

                        for entity_type, entity_id, role in targets_to_link:
                            lkey = (doc.doc_type, doc.id, entity_type, entity_id)
                            if lkey in existing_links:
                                continue
                            session.add(
                                DocEntityLink(
                                    doc_type=doc.doc_type,
                                    doc_id=doc.id,
                                    entity_type=entity_type,
                                    entity_id=entity_id,
                                    relation_role=role,
                                    confidence=1.0,
                                    extracted_by="PUBMED_SI_NCT",
                                    review_status=ReviewStatus.AUTO,
                                )
                            )
                            existing_links.add(lkey)
                            batch_links_created += 1

                checked_set |= {t.nct_id for t in batch_trials}
                source = await session.get(DataSource, source_id)
                meta = dict(source.extra_meta or {})
                meta["checked_ncts"] = sorted(checked_set)
                source.extra_meta = meta
                source.last_synced_at = started_at

                run = await session.get(SyncRun, run_id)
                if run is not None:
                    run.records_fetched = articles_fetched + len(summaries_by_pmid)
                    run.records_inserted = docs_inserted + batch_docs_inserted
                await session.commit()

            trials_checked += len(batch_trials)
            articles_fetched += len(summaries_by_pmid)
            docs_inserted += batch_docs_inserted
            links_created += batch_links_created
            if total_batches > 1:
                emit(
                    f"Batch {batch_idx}/{total_batches}: "
                    f"trials={trials_checked}/{len(trials)} "
                    f"articles={articles_fetched} "
                    f"docs_inserted={docs_inserted} "
                    f"links_created={links_created}"
                )
    except Exception as exc:
        logger.exception("PubMed sync failed")
        final_status = (
            SyncStatus.PARTIAL if trials_checked > 0 else SyncStatus.FAILED
        )
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            if run is not None:
                run.records_fetched = articles_fetched
                run.records_inserted = docs_inserted
                await ingestion_service.finish_sync_run(
                    session,
                    run,
                    status=final_status,
                    error_message=f"{type(exc).__name__}: {exc}",
                )
                await session.commit()
        return PubMedSummary(
            status=final_status,
            run_id=run_id,
            trials_checked=trials_checked,
            articles_fetched=articles_fetched,
            docs_inserted=docs_inserted,
            links_created=links_created,
            error=f"{type(exc).__name__}: {exc}",
        )

    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.records_fetched = articles_fetched
            run.records_inserted = docs_inserted
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.SUCCESS
            )
            await session.commit()

    emit(
        f"PubMed sync complete: trials_checked={trials_checked} "
        f"articles={articles_fetched} docs_inserted={docs_inserted} "
        f"links_created={links_created}"
    )
    return PubMedSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        trials_checked=trials_checked,
        articles_fetched=articles_fetched,
        docs_inserted=docs_inserted,
        links_created=links_created,
    )
