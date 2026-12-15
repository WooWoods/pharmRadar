from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, DrugRole
from src.drugs.models import Drug, DrugTarget
from src.trials.models import ClinicalTrial, TrialDrug

logger = logging.getLogger(__name__)

CTGOV_STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"
CTGOV_DESC_FIELDS = (
    "NCTId,BriefSummary,InterventionName,InterventionDescription,InterventionOtherName"
)
DEFAULT_PRIORITY_MODALITIES = (
    DrugModality.MONOCLONAL_ANTIBODY,
    DrugModality.BISPECIFIC,
    DrugModality.ADC,
    DrugModality.CELL_THERAPY,
)


@dataclass(slots=True)
class CtgovDescriptionSummary:
    """Summary metrics from batch CT.gov description enrichment."""

    trials_checked: int = 0
    trials_updated: int = 0
    interventions_enriched: int = 0
    failed_batches: int = 0
    aborted_network: bool = False


async def fetch_ctgov_study_descriptions(
    client: httpx.AsyncClient,
    nct_ids: list[str],
    *,
    request_timeout: float = 20.0,
    backoff_base: float = 1.0,
) -> dict[str, dict[str, Any]]:
    """Fetch BriefSummary and Intervention descriptions from ClinicalTrials.gov v2 API."""
    if not nct_ids:
        return {}

    params = {
        "filter.ids": ",".join(nct_ids[:50]),
        "fields": CTGOV_DESC_FIELDS,
        "pageSize": min(len(nct_ids), 50),
    }

    last_exc: Exception | None = None
    payload: dict[str, Any] | None = None
    for attempt in range(3):
        try:
            resp = await client.get(CTGOV_STUDIES_URL, params=params, timeout=request_timeout)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
            resp.raise_for_status()
            payload = resp.json()
            break
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                await asyncio.sleep(backoff_base * (2**attempt) * 0.5)

    if payload is None:
        assert last_exc is not None
        raise last_exc

    out: dict[str, dict[str, Any]] = {}
    for study in payload.get("studies") or []:
        proto = study.get("protocolSection") or {}
        nct_id = (proto.get("identificationModule") or {}).get("nctId")
        if not nct_id:
            continue
        brief_summary = (proto.get("descriptionModule") or {}).get("briefSummary")
        arms = proto.get("armsInterventionsModule") or {}
        interv_map: dict[str, dict[str, Any]] = {}
        for item in arms.get("interventions") or []:
            iname = (item.get("name") or "").strip()
            if not iname:
                continue
            interv_map[iname.lower()] = {
                "description": (item.get("description") or "").strip() or None,
                "other_names": [
                    str(o).strip() for o in (item.get("otherNames") or []) if str(o).strip()
                ],
            }
        out[nct_id] = {
            "brief_summary": str(brief_summary).strip() if brief_summary else None,
            "interventions": interv_map,
        }
    return out


async def run_ctgov_description_backfill(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    modalities: list[str] | None = None,
    limit: int = 200,
    batch_size: int = 25,
    delay: float = 0.3,
    progress: Callable[[str], None] | None = None,
) -> CtgovDescriptionSummary:
    """Batch-fetch CT.gov BriefSummary & intervention descriptions for missing-target trials."""
    emit = progress or (lambda msg: logger.info("%s", msg))
    summary = CtgovDescriptionSummary()
    target_modalities = modalities or list(DEFAULT_PRIORITY_MODALITIES)

    async with session_factory() as session:
        has_target_subq = select(DrugTarget.id).where(DrugTarget.drug_id == Drug.id).exists()
        stmt = (
            select(ClinicalTrial)
            .join(TrialDrug, TrialDrug.clinical_trial_id == ClinicalTrial.id)
            .join(Drug, Drug.id == TrialDrug.drug_id)
            .where(
                Drug.drug_role == DrugRole.INNOVATIVE,
                Drug.modality.in_(target_modalities),
                ~has_target_subq,
                ClinicalTrial.nct_id.like("NCT%"),
            )
            .distinct()
            .order_by(ClinicalTrial.last_update_posted_date.desc().nullslast())
        )
        all_trials = list((await session.execute(stmt)).scalars())

    pending_trials = [
        t
        for t in all_trials
        if not (t.extra_meta or {}).get("ctgov_desc_checked_at")
    ][:limit]

    if not pending_trials:
        emit("CT.gov description backfill: 0 pending trials.")
        return summary

    consecutive_failures = 0
    step = max(1, min(batch_size, 50))
    for idx in range(0, len(pending_trials), step):
        batch = pending_trials[idx : idx + step]
        nct_ids = [t.nct_id for t in batch]
        try:
            fetched = await fetch_ctgov_study_descriptions(client, nct_ids)
            consecutive_failures = 0
        except Exception as exc:
            summary.failed_batches += 1
            consecutive_failures += 1
            emit(f"Warning: CT.gov batch failed ({type(exc).__name__}: {exc})")
            if consecutive_failures >= 3:
                summary.aborted_network = True
                emit(
                    "Stopping CT.gov description backfill after 3 consecutive connection failures."
                )
                break
            continue

        now_iso = datetime.now(UTC).isoformat()
        async with session_factory() as session:
            db_trials = list(
                (
                    await session.execute(
                        select(ClinicalTrial).where(
                            ClinicalTrial.id.in_([t.id for t in batch])
                        )
                    )
                ).scalars()
            )
            for trial in db_trials:
                summary.trials_checked += 1
                info = fetched.get(trial.nct_id)
                meta = dict(trial.extra_meta or {})
                meta["ctgov_desc_checked_at"] = now_iso

                changed = False
                if info:
                    if info.get("brief_summary") and not meta.get("brief_summary"):
                        meta["brief_summary"] = info["brief_summary"]
                        changed = True

                    interv_map: dict[str, dict[str, Any]] = info.get("interventions") or {}
                    updated_interventions: list[dict[str, Any]] = []
                    for orig in trial.interventions_json or []:
                        if not isinstance(orig, dict):
                            continue
                        item = dict(orig)
                        iname = str(item.get("name") or "").strip().lower()
                        match = interv_map.get(iname)
                        if match:
                            if match.get("description") and not item.get("description"):
                                item["description"] = match["description"]
                                summary.interventions_enriched += 1
                                changed = True
                            existing_others = [
                                str(o) for o in (item.get("other_names") or []) if o
                            ]
                            existing_lower = {o.lower() for o in existing_others}
                            for new_o in match.get("other_names") or []:
                                if new_o.lower() not in existing_lower:
                                    existing_others.append(new_o)
                                    existing_lower.add(new_o.lower())
                                    changed = True
                            item["other_names"] = existing_others
                        updated_interventions.append(item)
                    if updated_interventions:
                        trial.interventions_json = updated_interventions

                trial.extra_meta = meta
                if changed:
                    summary.trials_updated += 1
            await session.commit()

        if delay > 0 and idx + step < len(pending_trials):
            await asyncio.sleep(delay)

    emit(
        f"CT.gov description backfill complete: checked={summary.trials_checked}, "
        f"updated={summary.trials_updated}, "
        f"interventions_enriched={summary.interventions_enriched}, "
        f"failed_batches={summary.failed_batches}"
    )
    return summary
