import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.models import DrugTarget, Target
from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.http import RETRYABLE_STATUS_CODES
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "opentargets"
OPENTARGETS_GRAPHQL_URL = "https://api.platform.opentargets.org/api/v4/graphql"
ProgressCallback = Callable[[str], None]

_ONCOLOGY_AREA_TERMS: tuple[str, ...] = (
    "cancer",
    "tumor",
    "tumour",
    "neoplasm",
    "leukemia",
    "lymphoma",
    "carcinoma",
    "sarcoma",
    "myeloma",
)

_TARGET_LOOKUP_QUERY = """
query targetLookup($q: String!) {
  search(queryString: $q, entityNames: ["target"], page: {index: 0, size: 3}) {
    hits {
      id
      name
      object {
        ... on Target {
          id
          approvedSymbol
          approvedName
          biotype
          tractability {
            label
            modality
            value
          }
          safetyLiabilities {
            event
            effects {
              direction
              dosing
            }
          }
          associatedDiseases(page: {index: 0, size: 15}) {
            count
            rows {
              score
              disease {
                id
                name
                therapeuticAreas {
                  id
                  name
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(slots=True)
class OpenTargetsSummary:
    """Outcome summary for an Open Targets GraphQL enrichment run."""

    status: SyncStatus
    run_id: int
    targets_checked: int = 0
    targets_updated: int = 0
    targets_not_found: int = 0
    targets_failed: int = 0
    errors: list[str] = field(default_factory=list)


async def ensure_opentargets_source(session: AsyncSession) -> DataSource:
    """Idempotently register the opentargets DataSource row for SyncRun tracking."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="Open Targets Platform",
        category="靶点生物学与成药性数据库",
        source_kind=SourceKind.PUBLIC_DB,
        collection_level=CollectionLevel.L1,
        tier=SourceTier.P0,
        operator="EMBL-EBI / Open Targets",
        url="https://platform.opentargets.org/",
        access_policy="完全公开 (GraphQL v4 API)",
        description="靶点-肿瘤疾病证据评分、小分子/抗体/PROTAC 可成药性与安全风险数据库",
        is_enabled=True,
        extra_meta={"origin": "builtin_opentargets"},
    )
    session.add(source)
    await session.flush()
    return source


def _tractability_rank(label: str) -> tuple[int, str]:
    lowered = label.strip().lower()
    if "approved drug" in lowered:
        return 3, "Approved Drug"
    if "clinical" in lowered:
        return 2, "Clinical"
    return 1, "Druggable"


def _summarize_tractability(raw_items: list[dict[str, Any]]) -> dict[str, Any]:
    best_rank: dict[str, int] = {}
    modality_tier: dict[str, str | None] = {
        "sm": None,
        "ab": None,
        "pr": None,
        "oc": None,
    }
    positive_labels: list[str] = []

    for item in raw_items:
        if not item.get("value"):
            continue
        modality = str(item.get("modality") or "").strip().upper()
        label = str(item.get("label") or "").strip()
        if not modality or not label:
            continue
        tag = f"{modality}:{label}"
        if tag not in positive_labels and len(positive_labels) < 12:
            positive_labels.append(tag)

        key = modality.lower()
        if key in modality_tier:
            rank, tier_name = _tractability_rank(label)
            if rank > best_rank.get(key, 0):
                best_rank[key] = rank
                modality_tier[key] = tier_name

    return {
        "sm": modality_tier["sm"],
        "ab": modality_tier["ab"],
        "pr": modality_tier["pr"],
        "oc": modality_tier["oc"],
        "positive_labels": positive_labels,
    }


def normalize_opentargets_payload(raw_target: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw Open Targets GraphQL Target payload into compact Target.extra_meta JSON."""
    ensembl_id = str(raw_target.get("id") or "").strip()
    approved_symbol = raw_target.get("approvedSymbol")
    approved_name = raw_target.get("approvedName")
    biotype = raw_target.get("biotype")

    raw_tractability = [
        x for x in (raw_target.get("tractability") or []) if isinstance(x, dict)
    ]
    tractability = _summarize_tractability(raw_tractability)

    raw_safety = [
        x for x in (raw_target.get("safetyLiabilities") or []) if isinstance(x, dict)
    ]
    safety_events: list[str] = []
    for item in raw_safety:
        event_text = str(item.get("event") or "").strip()
        if event_text and event_text not in safety_events:
            safety_events.append(event_text)
        if len(safety_events) >= 8:
            break

    assoc_block = raw_target.get("associatedDiseases") or {}
    total_associated = int(assoc_block.get("count") or 0)
    oncology_rows: list[dict[str, Any]] = []
    for row in assoc_block.get("rows") or []:
        if not isinstance(row, dict):
            continue
        disease = row.get("disease") or {}
        if not isinstance(disease, dict):
            continue
        areas = disease.get("therapeuticAreas") or []
        area_names = [
            str(a.get("name") or "").lower() for a in areas if isinstance(a, dict)
        ]
        if not any(term in area for area in area_names for term in _ONCOLOGY_AREA_TERMS):
            continue
        score_val = float(row.get("score") or 0.0)
        oncology_rows.append(
            {
                "disease_id": str(disease.get("id") or ""),
                "disease_name": str(disease.get("name") or ""),
                "score": round(score_val, 4),
            }
        )

    oncology_rows.sort(key=lambda item: item["score"], reverse=True)
    top_oncology = oncology_rows[:5]
    max_oncology_score = top_oncology[0]["score"] if top_oncology else None

    return {
        "ensembl_id": ensembl_id,
        "approved_symbol": approved_symbol,
        "approved_name": approved_name,
        "biotype": biotype,
        "url": f"https://platform.opentargets.org/target/{ensembl_id}" if ensembl_id else None,
        "tractability": tractability,
        "safety_liability_count": len(raw_safety),
        "safety_events": safety_events,
        "total_associated_diseases": total_associated,
        "max_oncology_score": max_oncology_score,
        "top_oncology_diseases": top_oncology,
        "synced_at": utc_now().isoformat(),
    }


async def _post_graphql_with_retry(
    client: httpx.AsyncClient,
    *,
    query: str,
    variables: dict[str, Any],
    semaphore: asyncio.Semaphore,
    max_retries: int = 3,
    backoff_base: float = 0.5,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            async with semaphore:
                response = await client.post(
                    OPENTARGETS_GRAPHQL_URL,
                    json={"query": query, "variables": variables},
                    timeout=25.0,
                )
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in RETRYABLE_STATUS_CODES:
                raise
            last_error = exc
        except httpx.TransportError as exc:
            last_error = exc

        if attempt < max_retries:
            await asyncio.sleep(backoff_base * (2**attempt))

    assert last_error is not None
    raise last_error


async def fetch_opentargets_target(
    client: httpx.AsyncClient,
    query_term: str,
    *,
    expected_symbol: str | None = None,
    semaphore: asyncio.Semaphore | None = None,
    backoff_base: float = 0.5,
) -> dict[str, Any] | None:
    """Query Open Targets GraphQL v4 target search and pick the matching Target object."""
    if not query_term or not query_term.strip():
        return None
    sem = semaphore or asyncio.Semaphore(4)
    data = await _post_graphql_with_retry(
        client,
        query=_TARGET_LOOKUP_QUERY,
        variables={"q": query_term.strip()},
        semaphore=sem,
        backoff_base=backoff_base,
    )
    if data.get("errors"):
        msg = "; ".join(str(err.get("message") or err) for err in data["errors"])
        raise RuntimeError(f"Open Targets GraphQL error: {msg}")

    hits = ((data.get("data") or {}).get("search") or {}).get("hits") or []
    candidates = [
        hit.get("object")
        for hit in hits
        if isinstance(hit, dict) and isinstance(hit.get("object"), dict)
    ]
    if not candidates:
        return None

    if expected_symbol:
        target_sym = expected_symbol.strip().upper()
        for obj in candidates:
            if str(obj.get("approvedSymbol") or "").strip().upper() == target_sym:
                return obj
        return None

    return candidates[0]


async def run_opentargets_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int = 30,
    force: bool = False,
    symbols: Sequence[str] | None = None,
    request_delay: float = 0.25,
    backoff_base: float = 0.5,
    progress: ProgressCallback | None = None,
) -> OpenTargetsSummary:
    """Enrich Target rows with Open Targets GraphQL disease score, tractability, and safety."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(4)
    normalized_symbols = (
        {s.strip().upper() for s in symbols if s.strip()} if symbols else None
    )

    async with session_factory() as session:
        source = await ensure_opentargets_source(session)

        link_count_expr = func.count(DrugTarget.id)
        stmt = (
            select(Target)
            .outerjoin(DrugTarget, DrugTarget.target_id == Target.id)
            .group_by(Target.id)
            .order_by(desc(link_count_expr), Target.id)
        )
        if normalized_symbols:
            stmt = stmt.where(func.upper(Target.hgnc_symbol).in_(normalized_symbols))

        all_targets = list((await session.execute(stmt)).scalars())
        selected: list[Target] = []
        for tgt in all_targets:
            if not force and isinstance(tgt.extra_meta, dict) and "opentargets" in tgt.extra_meta:
                continue
            selected.append(tgt)
            if len(selected) >= limit:
                break

        run = await ingestion_service.start_sync_run(
            session,
            source,
            {"limit": limit, "force": force, "targets": len(selected)},
        )
        await session.commit()
        run_id, source_id = run.id, source.id

    summary = OpenTargetsSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        targets_checked=len(selected),
    )

    if not selected:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            if run is not None:
                await ingestion_service.finish_sync_run(
                    session, run, status=SyncStatus.SUCCESS
                )
            await session.commit()
        emit("No targets queued for Open Targets enrichment.")
        return summary

    target_payloads: dict[int, dict[str, Any]] = {}
    for idx, tgt in enumerate(selected):
        if idx > 0 and request_delay > 0:
            await asyncio.sleep(request_delay)
        try:
            raw = await fetch_opentargets_target(
                client,
                tgt.hgnc_symbol,
                expected_symbol=tgt.hgnc_symbol,
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            if raw is None and tgt.uniprot_accession:
                raw = await fetch_opentargets_target(
                    client,
                    tgt.uniprot_accession,
                    expected_symbol=None,
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
            if raw is None:
                summary.targets_not_found += 1
                emit(f"[MISS] {tgt.hgnc_symbol}: not found in Open Targets")
                continue

            payload = normalize_opentargets_payload(raw)
            target_payloads[tgt.id] = payload
            summary.targets_updated += 1
            emit(
                f"[OK] {tgt.hgnc_symbol} ({payload.get('ensembl_id')}): "
                f"oncology_score={payload.get('max_oncology_score')} "
                f"safety={payload.get('safety_liability_count')}"
            )
        except Exception as exc:
            err = f"{tgt.hgnc_symbol}: {type(exc).__name__}: {exc}"
            logger.warning("Open Targets sync error for %s: %s", tgt.hgnc_symbol, err)
            summary.targets_failed += 1
            summary.errors.append(err)
            emit(f"[FAIL] {err}")

    if summary.targets_checked > 0 and summary.targets_failed == summary.targets_checked:
        final_status = SyncStatus.FAILED
    elif summary.targets_failed > 0:
        final_status = SyncStatus.PARTIAL
    else:
        final_status = SyncStatus.SUCCESS
    summary.status = final_status

    async with session_factory() as session:
        if target_payloads:
            db_targets = list(
                (
                    await session.execute(
                        select(Target).where(Target.id.in_(list(target_payloads.keys())))
                    )
                ).scalars()
            )
            for db_tgt in db_targets:
                payload = target_payloads[db_tgt.id]
                if payload.get("ensembl_id"):
                    db_tgt.ensembl_id = str(payload["ensembl_id"])[:64]
                if not db_tgt.name and payload.get("approved_name"):
                    db_tgt.name = str(payload["approved_name"])[:255]
                existing_meta = (
                    dict(db_tgt.extra_meta) if isinstance(db_tgt.extra_meta, dict) else {}
                )
                existing_meta["opentargets"] = payload
                db_tgt.extra_meta = existing_meta

        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.records_fetched = summary.targets_checked
            run.records_updated = summary.targets_updated
            await ingestion_service.finish_sync_run(
                session,
                run,
                status=final_status,
                error_message="; ".join(summary.errors[:5]) if summary.errors else None,
            )
            if final_status is SyncStatus.SUCCESS:
                source = await session.get(DataSource, source_id)
                if source is not None:
                    source.last_synced_at = run.started_at
        await session.commit()

    return summary
