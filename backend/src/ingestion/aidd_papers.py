import asyncio
import hashlib
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import ReviewStatus
from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.importer import _parse_rss_datetime, parse_feed_xml
from src.ingestion.models import DataSource, SyncRun
from src.intelligence import extractor as llm_extractor
from src.intelligence.ai_pharma import score_aidd_paper
from src.intelligence.config import IntelligenceSettings, intelligence_settings
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import EvidenceDoc, RdEvent
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "aidd_papers"
ProgressCallback = Callable[[str], None]

_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)
_ARXIV_PREFIX_RE = re.compile(
    r"^arXiv:\S+\s+Announce Type:\s*\S+\s+Abstract:\s*",
    re.IGNORECASE,
)
_DOI_IN_URL_RE = re.compile(r"(10\.\d{4,9}/[^\s?#]+)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class AiddFeedSpec:
    """RSS/RDF feed specification for AIDD scientific literature and preprints."""

    code: str
    name: str
    url: str
    source_group: str
    doc_type: DocType
    evidence_tier: EvidenceTier
    is_preprint: bool
    is_peer_reviewed: bool = False


AIDD_PAPER_FEEDS: tuple[AiddFeedSpec, ...] = (
    # arXiv RSS 2.0 (never uses REST API to avoid IP blocks)
    AiddFeedSpec(
        code="arxiv_qbio_bm",
        name="arXiv q-bio.BM (Biomolecules)",
        url="https://rss.arxiv.org/rss/q-bio.BM",
        source_group="arxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="arxiv_qbio_qm",
        name="arXiv q-bio.QM (Quantitative Methods)",
        url="https://rss.arxiv.org/rss/q-bio.QM",
        source_group="arxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="arxiv_cs_lg",
        name="arXiv cs.LG (Machine Learning)",
        url="https://rss.arxiv.org/rss/cs.LG",
        source_group="arxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="arxiv_chem_ph",
        name="arXiv physics.chem-ph (Chemical Physics)",
        url="https://rss.arxiv.org/rss/physics.chem-ph",
        source_group="arxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    # bioRxiv RDF 1.0 feeds
    AiddFeedSpec(
        code="biorxiv_bioinformatics",
        name="bioRxiv Bioinformatics",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Bioinformatics",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="biorxiv_biochemistry",
        name="bioRxiv Biochemistry",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Biochemistry",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="biorxiv_biophysics",
        name="bioRxiv Biophysics",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Biophysics",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="biorxiv_cancer_biology",
        name="bioRxiv Cancer Biology",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Cancer_Biology",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="biorxiv_pharmacology",
        name="bioRxiv Pharmacology & Toxicology",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Pharmacology_and_Toxicology",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="biorxiv_systems_biology",
        name="bioRxiv Systems Biology",
        url="https://connect.biorxiv.org/biorxiv_xml.php?subject=Systems_Biology",
        source_group="biorxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    # medRxiv RDF 1.0 feeds
    AiddFeedSpec(
        code="medrxiv_oncology",
        name="medRxiv Oncology",
        url="https://connect.medrxiv.org/medrxiv_xml.php?subject=oncology",
        source_group="medrxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="medrxiv_health_informatics",
        name="medRxiv Health Informatics",
        url="https://connect.medrxiv.org/medrxiv_xml.php?subject=health_informatics",
        source_group="medrxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    AiddFeedSpec(
        code="medrxiv_genomic_medicine",
        name="medRxiv Genetic & Genomic Medicine",
        url="https://connect.medrxiv.org/medrxiv_xml.php?subject=genetic_and_genomic_medicine",
        source_group="medrxiv",
        doc_type=DocType.PREPRINT,
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
    ),
    # Peer-reviewed AIDD journals (Nature RDF + Springer RSS)
    AiddFeedSpec(
        code="nature_machine_intelligence",
        name="Nature Machine Intelligence",
        url="https://www.nature.com/natmachintell.rss",
        source_group="journal",
        doc_type=DocType.PUBMED,
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        is_peer_reviewed=True,
    ),
    AiddFeedSpec(
        code="nature_methods",
        name="Nature Methods",
        url="https://www.nature.com/nmeth.rss",
        source_group="journal",
        doc_type=DocType.PUBMED,
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        is_peer_reviewed=True,
    ),
    AiddFeedSpec(
        code="nature_biotechnology",
        name="Nature Biotechnology",
        url="https://www.nature.com/nbt.rss",
        source_group="journal",
        doc_type=DocType.PUBMED,
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        is_peer_reviewed=True,
    ),
    AiddFeedSpec(
        code="j_cheminformatics",
        name="Journal of Cheminformatics",
        url=(
            "https://link.springer.com/search.rss?"
            "facet-journal-id=13321&channel-name=Journal+of+Cheminformatics"
        ),
        source_group="journal",
        doc_type=DocType.PUBMED,
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        is_peer_reviewed=True,
    ),
)


@dataclass(slots=True)
class AiddFeedRunResult:
    """Outcome for one AIDD literature RSS feed."""

    code: str
    name: str
    source_group: str
    ok: bool
    items_parsed: int = 0
    matched: int = 0
    excluded: int = 0
    inserted: int = 0
    skipped: int = 0
    error: str | None = None


@dataclass(slots=True)
class AiddPapersSummary:
    """Aggregated outcome across all AIDD literature RSS feeds in one sync run."""

    status: SyncStatus
    run_id: int
    feeds_attempted: int = 0
    feeds_succeeded: int = 0
    feeds_failed: int = 0
    total_parsed: int = 0
    total_matched: int = 0
    total_excluded: int = 0
    total_inserted: int = 0
    total_skipped: int = 0
    events_created: int = 0
    results: list[AiddFeedRunResult] = field(default_factory=list)


async def ensure_aidd_papers_source(session: AsyncSession) -> DataSource:
    """Idempotently register the aidd_papers DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="AIDD 前沿文献与预印本 RSS",
        category="前沿文献与预印本",
        source_kind=SourceKind.PUBLIC_DB,
        collection_level=CollectionLevel.L1,
        tier=SourceTier.P1,
        operator="arXiv / bioRxiv / medRxiv / Nature / Springer",
        url="https://rss.arxiv.org/",
        access_policy="完全公开 (官方 RSS / RDF 订阅)",
        description="基于官方 RSS/RDF 订阅的 AI 药物发现（AIDD）预印本与期刊文献引擎",
        is_enabled=True,
        extra_meta={"origin": "builtin_aidd"},
    )
    session.add(source)
    await session.flush()
    return source


def select_aidd_feeds(
    *,
    feeds: Sequence[AiddFeedSpec] | None = None,
    source_groups: Sequence[str] | None = None,
    codes: Sequence[str] | None = None,
) -> list[AiddFeedSpec]:
    """Filter configured AIDD paper RSS feeds by optional source_groups and/or codes."""
    pool = list(feeds if feeds is not None else AIDD_PAPER_FEEDS)
    group_set = {g.strip().lower() for g in source_groups if g.strip()} if source_groups else None
    code_set = {c.strip().lower() for c in codes if c.strip()} if codes else None

    selected: list[AiddFeedSpec] = []
    for spec in pool:
        if group_set and spec.source_group.lower() not in group_set:
            continue
        if code_set and spec.code.lower() not in code_set:
            continue
        selected.append(spec)
    return selected


def clean_aidd_description(spec: AiddFeedSpec, content: str) -> str:
    """Clean feed-specific description prefixes such as arXiv RSS headers."""
    text = " ".join((content or "").split())
    if spec.source_group == "arxiv":
        text = _ARXIV_PREFIX_RE.sub("", text, count=1).strip()
    return text


def _strip_arxiv_version(raw_id: str) -> str:
    return re.sub(r"v\d+$", "", raw_id.strip(), flags=re.IGNORECASE)


def extract_paper_external_id(spec: AiddFeedSpec, entry: dict[str, str]) -> str:
    """Derive a stable deduplicating external ID for a paper across subject RSS feeds."""
    url = (entry.get("url") or "").strip()
    raw_content = (entry.get("content") or "").strip()
    doi = (entry.get("doi") or "").strip()

    if spec.source_group == "arxiv":
        for candidate in (url, raw_content):
            match = _ARXIV_ID_RE.search(candidate)
            if match:
                return f"arxiv:{_strip_arxiv_version(match.group(1))}"

    if doi:
        return f"doi:{doi.lower()}"[:128]

    if url:
        doi_match = _DOI_IN_URL_RE.search(url)
        if doi_match:
            cleaned_doi = doi_match.group(1).rstrip("./")
            cleaned_doi = re.sub(r"v\d+$", "", cleaned_doi)
            return f"doi:{cleaned_doi.lower()}"[:128]
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return f"url:{digest}"

    title_digest = hashlib.sha256((entry.get("title") or "").strip().encode("utf-8")).hexdigest()
    return f"title:{title_digest[:32]}"


def _paper_fingerprint(doc_type: DocType, external_id: str) -> str:
    return hashlib.sha256(f"AIDD_PAPER|{doc_type}|{external_id}".encode()).hexdigest()


async def run_aidd_papers_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    feeds: Sequence[AiddFeedSpec] | None = None,
    source_groups: Sequence[str] | None = None,
    feed_codes: Sequence[str] | None = None,
    min_score: int = 35,
    request_delay: float = 1.5,
    use_llm: bool = False,
    llm_settings: IntelligenceSettings | None = None,
    progress: ProgressCallback | None = None,
) -> AiddPapersSummary:
    """Fetch AIDD preprints and papers via RSS/RDF feeds, score, deduplicate, and store."""
    emit = progress or (lambda _msg: None)
    selected = select_aidd_feeds(feeds=feeds, source_groups=source_groups, codes=feed_codes)
    cfg = llm_settings or intelligence_settings

    async with session_factory() as session:
        source = await ensure_aidd_papers_source(session)
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "feeds": [spec.code for spec in selected],
                "min_score": min_score,
                "use_llm": use_llm,
            },
        )
        await session.commit()
        run_id = run.id
        source_id = source.id

    summary = AiddPapersSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        feeds_attempted=len(selected),
    )

    if not selected:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No AIDD paper RSS feeds selected.")
        return summary

    seen_in_run: set[tuple[str, str]] = set()
    feed_errors: list[str] = []

    for idx, spec in enumerate(selected):
        if idx > 0 and request_delay > 0:
            await asyncio.sleep(request_delay)

        try:
            resp = await client.get(spec.url, follow_redirects=True, timeout=30.0)
            resp.raise_for_status()
            entries = parse_feed_xml(resp.text)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            logger.warning("AIDD feed %s (%s) failed: %s", spec.code, spec.url, err)
            summary.feeds_failed += 1
            feed_errors.append(f"{spec.code}: {err}")
            summary.results.append(
                AiddFeedRunResult(
                    code=spec.code,
                    name=spec.name,
                    source_group=spec.source_group,
                    ok=False,
                    error=err,
                )
            )
            emit(f"[FAIL] {spec.name}: {err}")
            continue

        feed_res = AiddFeedRunResult(
            code=spec.code,
            name=spec.name,
            source_group=spec.source_group,
            ok=True,
            items_parsed=len(entries),
        )
        summary.feeds_succeeded += 1
        summary.total_parsed += len(entries)

        if not entries:
            summary.results.append(feed_res)
            emit(f"[OK] {spec.name}: parsed=0 (no entries)")
            continue

        candidates: list[dict[str, Any]] = []
        for entry in entries:
            title = " ".join((entry.get("title") or "").split())
            if not title:
                continue
            abstract = clean_aidd_description(spec, entry.get("content") or "")
            assessment = score_aidd_paper(
                title,
                abstract,
                is_peer_reviewed=spec.is_peer_reviewed,
            )
            if assessment.is_excluded:
                feed_res.excluded += 1
                summary.total_excluded += 1
                continue
            if not assessment.is_relevant or assessment.score < min_score:
                continue

            feed_res.matched += 1
            summary.total_matched += 1

            ext_id = extract_paper_external_id(spec, entry)
            dedup_key = (str(spec.doc_type), ext_id)
            if dedup_key in seen_in_run:
                feed_res.skipped += 1
                summary.total_skipped += 1
                continue
            seen_in_run.add(dedup_key)

            candidates.append(
                {
                    "entry": entry,
                    "title": title,
                    "abstract": abstract,
                    "assessment": assessment,
                    "external_id": ext_id,
                }
            )

        if candidates:
            candidate_ids = [c["external_id"] for c in candidates]
            async with session_factory() as session:
                existing_ids = set(
                    (
                        await session.execute(
                            select(EvidenceDoc.external_id).where(
                                EvidenceDoc.doc_type == spec.doc_type,
                                EvidenceDoc.external_id.in_(candidate_ids),
                            )
                        )
                    ).scalars()
                )
                fingerprints = [
                    _paper_fingerprint(spec.doc_type, c["external_id"]) for c in candidates
                ]
                existing_fps = set(
                    (
                        await session.execute(
                            select(RdEvent.fingerprint).where(
                                RdEvent.fingerprint.in_(fingerprints)
                            )
                        )
                    ).scalars()
                )

                for cand in candidates:
                    ext_id = cand["external_id"]
                    if ext_id in existing_ids:
                        feed_res.skipped += 1
                        summary.total_skipped += 1
                        continue
                    existing_ids.add(ext_id)

                    entry = cand["entry"]
                    title = cand["title"]
                    abstract = cand["abstract"]
                    assessment = cand["assessment"]

                    zh_title = title
                    zh_summary = abstract[:240]
                    ai_tags = list(assessment.ai_tags)
                    severity = (
                        EventSeverity.P1 if assessment.score >= 70 else EventSeverity.P2
                    )

                    if use_llm and cfg.is_configured:
                        try:
                            analysis = await llm_extractor.analyze_text_with_llm(
                                client,
                                title=title,
                                text=abstract,
                                settings_override=cfg,
                            )
                            zh_title = analysis.zh_title
                            zh_summary = analysis.zh_summary
                            severity = analysis.severity
                            for tag in analysis.ai_tags:
                                if tag not in ai_tags:
                                    ai_tags.append(tag)
                        except Exception as llm_exc:
                            logger.warning(
                                "LLM enrichment failed for %s (%s): %s",
                                ext_id,
                                spec.code,
                                llm_exc,
                            )

                    pub_dt = _parse_rss_datetime(entry.get("published")) or utc_now()
                    url = (entry.get("url") or "").strip()[:512] or None
                    doi = (entry.get("doi") or "").strip()
                    authors = (entry.get("authors") or "").strip()

                    doc_meta: dict[str, Any] = {
                        "is_ai_pharma": True,
                        "ai_tags": ai_tags,
                        "aidd_subtopics": assessment.subtopics,
                        "aidd_score": assessment.score,
                        "aidd_source_group": spec.source_group,
                        "feed_code": spec.code,
                        "has_oncology_context": assessment.has_oncology_context,
                    }
                    if authors:
                        doc_meta["authors"] = authors[:500]
                    if doi:
                        doc_meta["doi"] = doi[:128]

                    doc = EvidenceDoc(
                        doc_type=spec.doc_type,
                        source_name=spec.name[:128],
                        external_id=ext_id,
                        title=title,
                        zh_title=zh_title,
                        abstract=abstract[:4000] if abstract else None,
                        zh_summary=zh_summary,
                        published_at=pub_dt,
                        url=url,
                        evidence_tier=spec.evidence_tier,
                        is_preprint=spec.is_preprint,
                        extra_meta=doc_meta,
                    )
                    session.add(doc)
                    await session.flush()
                    feed_res.inserted += 1
                    summary.total_inserted += 1

                    fp = _paper_fingerprint(spec.doc_type, ext_id)
                    if fp not in existing_fps:
                        existing_fps.add(fp)
                        event_meta = {
                            "is_ai_pharma": True,
                            "ai_tags": ai_tags,
                            "aidd_subtopics": assessment.subtopics,
                            "aidd_score": assessment.score,
                        }
                        session.add(
                            RdEvent(
                                event_type=EventType.DISCOVERY,
                                severity=severity,
                                title=title,
                                zh_title=zh_title,
                                zh_summary=zh_summary,
                                event_date=pub_dt.date(),
                                evidence_doc_id=doc.id,
                                evidence_tier=spec.evidence_tier,
                                source_url=url,
                                fingerprint=fp,
                                review_status=ReviewStatus.AUTO,
                                extra_meta=event_meta,
                            )
                        )
                        summary.events_created += 1

                await session.commit()

        summary.results.append(feed_res)
        emit(
            f"[OK] {spec.name}: parsed={feed_res.items_parsed} "
            f"matched={feed_res.matched} excluded={feed_res.excluded} "
            f"inserted={feed_res.inserted} skipped={feed_res.skipped}"
        )

    if summary.feeds_attempted > 0 and summary.feeds_succeeded == 0:
        final_status = SyncStatus.FAILED
    elif summary.feeds_failed > 0:
        final_status = SyncStatus.PARTIAL
    else:
        final_status = SyncStatus.SUCCESS

    summary.status = final_status
    error_message = "; ".join(feed_errors[:5]) if feed_errors else None

    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.records_fetched = summary.total_parsed
            run.records_inserted = summary.total_inserted
            run.events_generated = summary.events_created
            await ingestion_service.finish_sync_run(
                session,
                run,
                status=final_status,
                error_message=error_message,
            )
            if final_status is SyncStatus.SUCCESS:
                source = await session.get(DataSource, source_id)
                if source is not None:
                    source.last_synced_at = run.started_at
        await session.commit()

    return summary
