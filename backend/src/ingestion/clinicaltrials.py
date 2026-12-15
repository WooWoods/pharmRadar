import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion import service as ingestion_service
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now
from src.trials import service as trial_service

logger = logging.getLogger(__name__)

SOURCE_CODE = "clinicaltrials_gov"
STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"

ONCOLOGY_CONDITION_QUERY = (
    "(cancer OR neoplasm OR tumor OR carcinoma OR lymphoma OR leukemia "
    "OR myeloma OR sarcoma OR melanoma OR glioma OR malignant)"
)

# Only request the pieces we store: ~1.3 KB per study instead of ~50 KB.
RESPONSE_FIELDS = "|".join(
    [
        "NCTId",
        "BriefTitle",
        "OfficialTitle",
        "OverallStatus",
        "Phase",
        "StudyType",
        "EnrollmentCount",
        "StartDate",
        "PrimaryCompletionDate",
        "CompletionDate",
        "LastUpdatePostDate",
        "HasResults",
        "LeadSponsorName",
        "InterventionType",
        "InterventionName",
        "InterventionOtherName",
        "ArmGroupLabel",
        "ArmGroupType",
        "InterventionArmGroupLabel",
        "Condition",
        "PrimaryOutcomeMeasure",
        "LocationCountry",
    ]
)

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class SyncSummary:
    """Outcome of one ClinicalTrials.gov sync invocation."""

    status: SyncStatus
    run_id: int
    window_from: date
    window_to: date | None
    pages: int = 0
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    events: int = 0
    error: str | None = None


def parse_ct_date(value: str | None) -> date | None:
    """Parse ClinicalTrials.gov dates, which may be 'YYYY-MM-DD' or just 'YYYY-MM'."""
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _date_of(status: dict[str, Any], key: str) -> date | None:
    return parse_ct_date((status.get(key) or {}).get("date"))


def parse_study(study: dict[str, Any]) -> trial_service.TrialRecord | None:
    """Map one v2 `studies[]` item to a TrialRecord; returns None if it has no NCT id."""
    protocol = study.get("protocolSection", {})
    ident = protocol.get("identificationModule", {})
    nct_id = ident.get("nctId")
    if not nct_id:
        return None

    status = protocol.get("statusModule", {})
    design = protocol.get("designModule", {})
    phases = [p for p in design.get("phases", []) if p != "NA"]

    arms_module = protocol.get("armsInterventionsModule", {})
    arm_type_by_label: dict[str, str] = {
        str(arm["label"]): str(arm["type"])
        for arm in arms_module.get("armGroups", [])
        if isinstance(arm, dict) and arm.get("label") and arm.get("type")
    }
    interventions = [
        {
            "type": item.get("type"),
            "name": item.get("name"),
            "other_names": item.get("otherNames", []),
            "arm_types": sorted(
                {
                    arm_type_by_label[lbl]
                    for lbl in (item.get("armGroupLabels") or [])
                    if lbl in arm_type_by_label
                }
            ),
            **({"description": item["description"]} if item.get("description") else {}),
        }
        for item in arms_module.get("interventions", [])
    ]
    outcomes = [
        {"measure": item.get("measure")}
        for item in protocol.get("outcomesModule", {}).get("primaryOutcomes", [])
    ]
    countries = sorted(
        {
            loc["country"]
            for loc in protocol.get("contactsLocationsModule", {}).get("locations", [])
            if loc.get("country")
        }
    )

    return trial_service.TrialRecord(
        nct_id=nct_id,
        brief_title=ident.get("briefTitle") or nct_id,
        official_title=ident.get("officialTitle"),
        study_type=design.get("studyType"),
        phase="/".join(phases) if phases else None,
        overall_status=status.get("overallStatus"),
        enrollment_count=(design.get("enrollmentInfo") or {}).get("count"),
        start_date=_date_of(status, "startDateStruct"),
        primary_completion_date=_date_of(status, "primaryCompletionDateStruct"),
        completion_date=_date_of(status, "completionDateStruct"),
        last_update_posted_date=_date_of(status, "lastUpdatePostDateStruct"),
        has_results=bool(study.get("hasResults", False)),
        lead_sponsor_name=(
            protocol.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name")
        ),
        conditions=protocol.get("conditionsModule", {}).get("conditions", []),
        interventions=interventions,
        primary_outcomes=outcomes,
        countries=countries,
    )


def build_query_params(
    *,
    date_from: date,
    date_to: date | None,
    page_size: int,
    page_token: str | None,
) -> dict[str, Any]:
    """Assemble the v2 query: oncology + interventional + LastUpdatePostDate window."""
    upper = date_to.isoformat() if date_to else "MAX"
    params: dict[str, Any] = {
        "query.cond": ONCOLOGY_CONDITION_QUERY,
        "filter.advanced": (
            f"AREA[LastUpdatePostDate]RANGE[{date_from.isoformat()},{upper}] "
            "AND AREA[StudyType]INTERVENTIONAL"
        ),
        "fields": RESPONSE_FIELDS,
        "pageSize": page_size,
    }
    if page_token:
        params["pageToken"] = page_token
    return params


def _cursor(
    date_from: date,
    date_to: date | None,
    *,
    token: str | None,
    pages: int = 0,
    fetched: int = 0,
    inserted: int = 0,
    updated: int = 0,
    unchanged: int = 0,
    events: int = 0,
) -> dict[str, Any]:
    return {
        "window_from": date_from.isoformat(),
        "window_to": date_to.isoformat() if date_to else None,
        "next_page_token": token,
        "pages": pages,
        "fetched": fetched,
        "inserted": inserted,
        "updated": updated,
        "unchanged": unchanged,
        "events": events,
    }


def _summary_from_run(run: SyncRun, state: dict[str, Any]) -> SyncSummary:
    return SyncSummary(
        status=SyncStatus(run.status),
        run_id=run.id,
        window_from=date.fromisoformat(state["window_from"]),
        window_to=date.fromisoformat(state["window_to"]) if state["window_to"] else None,
        pages=state["pages"],
        fetched=state["fetched"],
        inserted=state["inserted"],
        updated=state["updated"],
        unchanged=state["unchanged"],
        events=state["events"],
        error=run.error_message,
    )


async def _checkpoint(
    session: AsyncSession,
    run: SyncRun,
    state: dict[str, Any],
) -> None:
    run.cursor_state = dict(state)  # new dict so the JSON column registers the change
    run.records_fetched = state["fetched"]
    run.records_inserted = state["inserted"]
    run.records_updated = state["updated"]
    run.events_generated = state["events"]
    await session.flush()


async def run_clinical_trials_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    days: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    resume: bool = False,
    page_size: int = 500,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> SyncSummary:
    """Pull oncology interventional trials updated in a window, page by page.

    Each page is written and checkpointed in a single transaction, so an interrupted
    run (network drop, Ctrl+C) resumes from the next unfetched page with ``resume=True``.
    """
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(ingestion_settings.MAX_CONCURRENT_REQUESTS)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        run: SyncRun | None = None
        if resume:
            run = await ingestion_service.find_resumable_run(session, source)
            if run is None:
                emit("No resumable run found; starting a fresh sync.")

        if run is not None:
            state = dict(run.cursor_state or {})
            window_from = date.fromisoformat(state["window_from"])
            window_to = date.fromisoformat(state["window_to"]) if state["window_to"] else None
            run.status = SyncStatus.RUNNING
            run.error_message = None
            run.finished_at = None
            emit(
                f"Resuming run #{run.id} at page {state['pages'] + 1} "
                f"(window {window_from} .. {window_to or 'now'})."
            )
        else:
            window_from, window_to = ingestion_service.resolve_sync_window(
                today=utc_now().date(),
                last_synced_at=source.last_synced_at,
                days=days,
                date_from=date_from,
                date_to=date_to,
            )
            state = _cursor(window_from, window_to, token=None)
            run = await ingestion_service.start_sync_run(session, source, state)
            emit(f"Starting run #{run.id} (window {window_from} .. {window_to or 'now'}).")
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    token: str | None = state["next_page_token"]
    retried_without_token = False

    try:
        while True:
            params = build_query_params(
                date_from=window_from,
                date_to=window_to,
                page_size=page_size,
                page_token=token,
            )
            try:
                data = await request_json_with_retry(
                    client,
                    STUDIES_URL,
                    params=params,
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
            except httpx.HTTPStatusError as exc:
                # A stale page token is rejected with 400: restart the window once.
                # Re-fetching is safe because upserts are idempotent.
                if exc.response.status_code == 400 and token and not retried_without_token:
                    emit("Page token rejected; restarting the window from page 1.")
                    token, retried_without_token = None, True
                    continue
                raise

            records = [r for s in data.get("studies", []) if (r := parse_study(s)) is not None]

            async with session_factory() as session:
                run = await session.get(SyncRun, run_id)
                stats = await trial_service.upsert_trials(session, records, sync_run_id=run_id)
                next_token = data.get("nextPageToken")
                new_state = _cursor(
                    window_from,
                    window_to,
                    token=next_token,
                    pages=state["pages"] + 1,
                    fetched=state["fetched"] + len(records),
                    inserted=state["inserted"] + stats.inserted,
                    updated=state["updated"] + stats.updated,
                    unchanged=state["unchanged"] + stats.unchanged,
                    events=state["events"] + stats.events,
                )
                await _checkpoint(session, run, new_state)
                await session.commit()
            state, token = new_state, next_token  # advance only once the page is durable

            emit(
                f"page {state['pages']}: +{stats.inserted} new, ~{stats.updated} changed, "
                f"={stats.unchanged} unchanged, {stats.events} events "
                f"(total fetched {state['fetched']})"
            )
            if not token:
                break
    except Exception as exc:  # job boundary: record the failure, keep the cursor for --resume
        logger.exception("ClinicalTrials.gov sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=f"{type(exc).__name__}: {exc}"
            )
            await session.commit()
            return _summary_from_run(run, state)

    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        if window_to is None:  # open-ended window reaches "now": advance the watermark
            source = await session.get(DataSource, source_id)
            source.last_synced_at = started_at
        await session.commit()
        return _summary_from_run(run, state)
