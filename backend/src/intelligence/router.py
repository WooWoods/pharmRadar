from collections import Counter
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from src.database import DbDep
from src.i18n import Locale, LocaleDep, pick_localized_text, pick_required_text
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import EvidenceDoc
from src.intelligence.schemas import (
    AiddFacetCount,
    AiddPaperListResponse,
    AiddPaperOut,
    RdEventListResponse,
    RdEventSummary,
)
from src.intelligence.translator import lazy_translation_queue
from src.portal import service as portal_service

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


@router.get(
    "/events",
    summary="List R&D radar events",
    description=(
        "Filter breakthrough and risk events by type, severity, tier, keyword, or date range."
    ),
)
async def list_events_endpoint(
    db: DbDep,
    locale: LocaleDep,
    event_type: Annotated[EventType | None, Query()] = None,
    severity: Annotated[EventSeverity | None, Query()] = None,
    evidence_tier: Annotated[EvidenceTier | None, Query()] = None,
    risk_only: Annotated[bool, Query()] = False,
    ai_pharma_only: Annotated[bool, Query()] = False,
    q: Annotated[str | None, Query(max_length=128)] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RdEventListResponse:
    total, items = await portal_service.list_radar_events_portal(
        db,
        event_type=event_type.value if event_type else None,
        severity=severity.value if severity else None,
        evidence_tier=evidence_tier.value if evidence_tier else None,
        risk_only=risk_only,
        ai_pharma_only=ai_pharma_only,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    ai_event_ids = await portal_service.get_ai_pharma_event_ids(db, items)
    summaries: list[RdEventSummary] = []
    for item in items:
        if locale == "en" and not (item.en_title or "").strip():
            lazy_translation_queue.enqueue("rd_event", item.id, "en")
        elif locale == "zh" and not (item.zh_title or "").strip():
            lazy_translation_queue.enqueue("rd_event", item.id, "zh")
        summary = RdEventSummary.model_validate(item)
        updates: dict[str, object] = {
            "display_title": pick_required_text(
                locale,
                zh=item.zh_title,
                en=item.en_title,
                fallback=item.title,
            ),
            "display_summary": pick_localized_text(
                locale,
                zh=item.zh_summary,
                en=item.en_summary,
                fallback=item.zh_summary,
            ),
        }
        if item.id in ai_event_ids and not summary.is_ai_pharma:
            tags = list(summary.ai_tags)
            if "ai_pharma" not in tags:
                tags.insert(0, "ai_pharma")
            updates["is_ai_pharma"] = True
            updates["ai_tags"] = tags
        summary = summary.model_copy(update=updates)
        summaries.append(summary)
    return RdEventListResponse(total=total, items=summaries)


def _coerce_str_list(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(val) for val in raw if val is not None and str(val).strip()]


def _to_aidd_paper_out(doc: EvidenceDoc, locale: Locale) -> AiddPaperOut | None:
    meta = doc.extra_meta
    if not isinstance(meta, dict) or meta.get("aidd_score") is None:
        return None
    try:
        score = int(meta["aidd_score"])
    except (TypeError, ValueError):
        return None

    return AiddPaperOut(
        id=doc.id,
        external_id=doc.external_id,
        source_name=doc.source_name,
        source_group=str(meta.get("aidd_source_group") or "other"),
        feed_code=str(meta["feed_code"]) if meta.get("feed_code") else None,
        title=doc.title,
        en_title=doc.en_title,
        zh_title=doc.zh_title,
        abstract=doc.abstract,
        en_summary=doc.en_summary,
        zh_summary=doc.zh_summary,
        display_title=pick_required_text(
            locale,
            zh=doc.zh_title,
            en=doc.en_title,
            fallback=doc.title,
        ),
        display_summary=pick_localized_text(
            locale,
            zh=doc.zh_summary,
            en=doc.en_summary,
            fallback=doc.abstract,
        ),
        published_at=doc.published_at,
        url=doc.url,
        evidence_tier=doc.evidence_tier,
        is_preprint=doc.is_preprint,
        aidd_score=score,
        aidd_subtopics=_coerce_str_list(meta.get("aidd_subtopics")),
        ai_tags=_coerce_str_list(meta.get("ai_tags")),
        has_oncology_context=bool(meta.get("has_oncology_context", False)),
        authors=str(meta["authors"]) if meta.get("authors") else None,
        doi=str(meta["doi"]) if meta.get("doi") else None,
    )


def _matches_aidd_query(item: AiddPaperOut, needle: str) -> bool:
    fields = (
        item.title,
        item.en_title,
        item.zh_title,
        item.abstract,
        item.en_summary,
        item.zh_summary,
        item.source_name,
        item.authors,
    )
    return any(needle in val.lower() for val in fields if val)


@router.get(
    "/aidd-papers",
    summary="List AIDD literature and preprint briefings",
    description=(
        "Filter ingested AIDD papers by subtopic, source group, preprint flag, "
        "oncology relevance, and minimum score."
    ),
)
async def list_aidd_papers_endpoint(
    db: DbDep,
    locale: LocaleDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    subtopic: Annotated[str | None, Query(max_length=64)] = None,
    source_group: Annotated[str | None, Query(max_length=32)] = None,
    is_preprint: Annotated[bool | None, Query()] = None,
    oncology_only: Annotated[bool, Query()] = False,
    min_score: Annotated[int, Query(ge=0, le=100)] = 0,
    sort: Annotated[Literal["score", "recent"], Query()] = "score",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AiddPaperListResponse:
    stmt = (
        select(EvidenceDoc)
        .where(EvidenceDoc.extra_meta.is_not(None))
        .order_by(EvidenceDoc.published_at.desc(), EvidenceDoc.id.desc())
    )
    docs = (await db.execute(stmt)).scalars().all()

    all_papers: list[AiddPaperOut] = []
    subtopic_counter: Counter[str] = Counter()
    source_counter: Counter[str] = Counter()
    for doc in docs:
        paper = _to_aidd_paper_out(doc, locale)
        if paper is None:
            continue
        all_papers.append(paper)
        for topic in paper.aidd_subtopics:
            subtopic_counter[topic] += 1
        source_counter[paper.source_group] += 1

    needle = q.strip().lower() if q and q.strip() else None
    filtered: list[AiddPaperOut] = []
    for paper in all_papers:
        if subtopic and subtopic not in paper.aidd_subtopics:
            continue
        if source_group and paper.source_group != source_group:
            continue
        if is_preprint is not None and paper.is_preprint is not is_preprint:
            continue
        if oncology_only and not paper.has_oncology_context:
            continue
        if paper.aidd_score < min_score:
            continue
        if needle and not _matches_aidd_query(paper, needle):
            continue
        filtered.append(paper)

    if sort == "recent":
        filtered.sort(
            key=lambda p: (
                -(p.published_at.timestamp() if p.published_at else 0.0),
                -p.aidd_score,
                -p.id,
            )
        )
    else:
        filtered.sort(
            key=lambda p: (
                -p.aidd_score,
                -(p.published_at.timestamp() if p.published_at else 0.0),
                -p.id,
            )
        )

    subtopic_counts = [
        AiddFacetCount(key=key, count=count)
        for key, count in sorted(subtopic_counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    source_group_counts = [
        AiddFacetCount(key=key, count=count)
        for key, count in sorted(source_counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return AiddPaperListResponse(
        total=len(filtered),
        subtopic_counts=subtopic_counts,
        source_group_counts=source_group_counts,
        items=filtered[offset : offset + limit],
    )
