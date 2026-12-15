import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs import models as drug_models
from src.drugs.constants import ReviewStatus
from src.i18n import DEFAULT_LOCALE, Locale, pick_required_text
from src.intelligence import models as intelligence_models
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.trials.models import ClinicalTrial, TrialChangelog, TrialDrug
from src.trials.schemas import (
    TrialChangelogOut,
    TrialDetail,
    TrialDrugOut,
    TrialEvidenceOut,
)

REGISTRY_URL = "https://clinicaltrials.gov/study/{nct_id}"

# Fields whose changes are audited in trial_changelog.
TRACKED_FIELDS: tuple[str, ...] = (
    "overall_status",
    "phase",
    "enrollment_count",
    "start_date",
    "primary_completion_date",
    "completion_date",
    "has_results",
)

PHASE_RANK: dict[str, int] = {
    "EARLY_PHASE1": 1,
    "PHASE1": 2,
    "PHASE1/PHASE2": 3,
    "PHASE2": 4,
    "PHASE2/PHASE3": 5,
    "PHASE3": 6,
    "PHASE4": 7,
}

STATUS_ZH: dict[str, str] = {
    "TERMINATED": "终止",
    "WITHDRAWN": "撤回",
    "SUSPENDED": "暂停",
}


@dataclass(slots=True)
class TrialRecord:
    """Normalized trial snapshot parsed from a registry payload."""

    nct_id: str
    brief_title: str
    official_title: str | None = None
    study_type: str | None = None
    phase: str | None = None
    overall_status: str | None = None
    enrollment_count: int | None = None
    start_date: date | None = None
    primary_completion_date: date | None = None
    completion_date: date | None = None
    last_update_posted_date: date | None = None
    has_results: bool = False
    lead_sponsor_name: str | None = None
    conditions: list[str] = field(default_factory=list)
    interventions: list[dict[str, Any]] = field(default_factory=list)
    primary_outcomes: list[dict[str, Any]] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    registry_name: str = "ClinicalTrials.gov"
    source_url: str | None = None

    def snapshot_hash(self) -> str:
        """Stable SHA-256 over every stored field; equal hash means nothing to write."""
        payload = json.dumps(asdict(self), sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class UpsertStats:
    """Counters for one upsert batch."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    events: int = 0


def _apply_record(trial: ClinicalTrial, record: TrialRecord) -> None:
    trial.registry_name = record.registry_name
    trial.brief_title = record.brief_title
    trial.official_title = record.official_title
    trial.study_type = record.study_type
    trial.phase = record.phase
    trial.overall_status = record.overall_status
    trial.enrollment_count = record.enrollment_count
    trial.start_date = record.start_date
    trial.primary_completion_date = record.primary_completion_date
    trial.completion_date = record.completion_date
    trial.last_update_posted_date = record.last_update_posted_date
    trial.has_results = record.has_results
    trial.lead_sponsor_name = record.lead_sponsor_name
    trial.conditions_json = record.conditions
    trial.interventions_json = record.interventions
    trial.primary_outcomes_json = record.primary_outcomes
    trial.locations_json = [{"country": country} for country in record.countries]
    trial.snapshot_hash = record.snapshot_hash()


def _event_fingerprint(event_type: str, nct_id: str, field_name: str, new_value: Any) -> str:
    raw = f"{event_type}|{nct_id}|{field_name}|{new_value}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_phase3(phase: str | None) -> bool:
    return bool(phase) and "PHASE3" in phase


def build_events_for_changes(
    record: TrialRecord,
    trial_id: int,
    changes: list[tuple[str, Any, Any]],
) -> list[RdEvent]:
    """Translate field changes into radar events (no DB access, no dedup)."""
    events: list[RdEvent] = []
    url = record.source_url or REGISTRY_URL.format(nct_id=record.nct_id)
    phase3 = _is_phase3(record.phase)

    def make(
        event_type: EventType,
        severity: EventSeverity,
        field_name: str,
        new_value: Any,
        title: str,
        zh_title: str,
        zh_summary: str,
    ) -> RdEvent:
        return RdEvent(
            event_type=event_type,
            severity=severity,
            title=title,
            zh_title=zh_title,
            zh_summary=zh_summary,
            event_date=record.last_update_posted_date,
            clinical_trial_id=trial_id,
            evidence_tier=EvidenceTier.L2,
            source_url=url,
            fingerprint=_event_fingerprint(event_type, record.nct_id, field_name, new_value),
            review_status=ReviewStatus.AUTO,
            extra_meta={"nct_id": record.nct_id, "field": field_name, "new_value": str(new_value)},
        )

    for field_name, old, new in changes:
        if field_name == "overall_status" and new in ("TERMINATED", "WITHDRAWN"):
            events.append(
                make(
                    EventType.TRIAL_TERMINATED,
                    EventSeverity.P1 if phase3 else EventSeverity.P2,
                    field_name,
                    new,
                    f"{record.nct_id} {new}: {record.brief_title}",
                    f"{record.nct_id} 试验{STATUS_ZH[new]}",
                    f"{record.brief_title}（{record.lead_sponsor_name or '未知申办方'}）"
                    f"状态由 {old} 变更为 {new}。",
                )
            )
        elif field_name == "overall_status" and new == "SUSPENDED":
            events.append(
                make(
                    EventType.SAFETY_HOLD,
                    EventSeverity.P1 if phase3 else EventSeverity.P2,
                    field_name,
                    new,
                    f"{record.nct_id} SUSPENDED: {record.brief_title}",
                    f"{record.nct_id} 试验{STATUS_ZH['SUSPENDED']}",
                    f"{record.brief_title}（{record.lead_sponsor_name or '未知申办方'}）"
                    f"状态由 {old} 变更为 SUSPENDED。",
                )
            )
        elif field_name == "phase" and old and new:
            if PHASE_RANK.get(new, 0) > PHASE_RANK.get(old, 0):
                events.append(
                    make(
                        EventType.PHASE_ADVANCE,
                        EventSeverity.P1 if phase3 else EventSeverity.P2,
                        field_name,
                        new,
                        f"{record.nct_id} advanced {old} -> {new}: {record.brief_title}",
                        f"{record.nct_id} 研发阶段推进至 {new}",
                        f"{record.brief_title} 阶段由 {old} 推进为 {new}。",
                    )
                )
        elif field_name == "has_results" and new is True and not old:
            events.append(
                make(
                    EventType.RESULT_READOUT,
                    EventSeverity.P1,
                    field_name,
                    new,
                    f"{record.nct_id} results posted: {record.brief_title}",
                    f"{record.nct_id} 首次登记试验结果",
                    f"{record.brief_title} 在注册库中首次公布结果。",
                )
            )
    return events


def _diff_tracked(trial: ClinicalTrial, record: TrialRecord) -> list[tuple[str, Any, Any]]:
    changes: list[tuple[str, Any, Any]] = []
    for name in TRACKED_FIELDS:
        old = getattr(trial, name)
        new = getattr(record, name)
        if old != new:
            changes.append((name, old, new))
    return changes


async def upsert_trials(
    session: AsyncSession,
    records: list[TrialRecord],
    *,
    sync_run_id: int | None = None,
) -> UpsertStats:
    """Idempotently write a batch of trials; the caller owns the commit.

    - unseen nct_id          -> insert (no events: backfilled history is not news)
    - same snapshot hash     -> skip entirely (no write, no diff)
    - changed snapshot hash  -> update, audit tracked-field changes, emit deduped events
    """
    stats = UpsertStats()
    if not records:
        return stats

    unique: dict[str, TrialRecord] = {record.nct_id: record for record in records}
    existing_rows = (
        await session.execute(select(ClinicalTrial).where(ClinicalTrial.nct_id.in_(unique)))
    ).scalars()
    existing = {row.nct_id: row for row in existing_rows}

    pending_events: list[RdEvent] = []

    for nct_id, record in unique.items():
        trial = existing.get(nct_id)
        if trial is None:
            trial = ClinicalTrial(nct_id=nct_id)
            _apply_record(trial, record)
            session.add(trial)
            stats.inserted += 1
            continue

        if trial.snapshot_hash == record.snapshot_hash():
            stats.unchanged += 1
            continue

        changes = _diff_tracked(trial, record)
        _apply_record(trial, record)
        stats.updated += 1

        if changes:
            await session.flush()  # ensure trial.id is available for changelog/event FKs
            for name, old, new in changes:
                session.add(
                    TrialChangelog(
                        clinical_trial_id=trial.id,
                        sync_run_id=sync_run_id,
                        field_name=name,
                        old_value=None if old is None else str(old),
                        new_value=None if new is None else str(new),
                    )
                )
            pending_events.extend(build_events_for_changes(record, trial.id, changes))

    if pending_events:
        fingerprints = {event.fingerprint for event in pending_events if event.fingerprint}
        known = set(
            (
                await session.execute(
                    select(RdEvent.fingerprint).where(RdEvent.fingerprint.in_(fingerprints))
                )
            ).scalars()
        )
        for event in pending_events:
            if event.fingerprint in known:
                continue
            known.add(event.fingerprint)
            session.add(event)
            stats.events += 1

    await session.flush()
    return stats


async def get_trial_by_nct_id(session: AsyncSession, nct_id: str) -> ClinicalTrial | None:
    """Fetch a single clinical trial by NCT identifier."""
    result = await session.execute(select(ClinicalTrial).where(ClinicalTrial.nct_id == nct_id))
    return result.scalar_one_or_none()


async def get_trial_detail(
    session: AsyncSession,
    trial: ClinicalTrial,
    locale: Locale = DEFAULT_LOCALE,
) -> TrialDetail:
    """Build cross-entity trial detail with drugs, field changelogs, and linked evidence."""
    drug_rows = (
        await session.execute(
            select(drug_models.Drug, TrialDrug)
            .join(TrialDrug, TrialDrug.drug_id == drug_models.Drug.id)
            .where(TrialDrug.clinical_trial_id == trial.id)
            .order_by(drug_models.Drug.canonical_name)
        )
    ).all()
    drugs = [
        TrialDrugOut(
            drug_id=d.id,
            canonical_name=d.canonical_name,
            zh_name=d.zh_name,
            display_name=pick_required_text(
                locale,
                zh=d.zh_name,
                en=d.canonical_name,
                fallback=d.canonical_name,
            ),
            modality=d.modality,
            intervention_name=td.intervention_name,
            arm_role=td.arm_role,
            study_role=td.study_role,
        )
        for d, td in drug_rows
    ]

    changelog_rows = (
        await session.execute(
            select(TrialChangelog)
            .where(TrialChangelog.clinical_trial_id == trial.id)
            .order_by(desc(TrialChangelog.detected_at), desc(TrialChangelog.id))
        )
    ).scalars()
    changelogs = [TrialChangelogOut.model_validate(c) for c in changelog_rows]

    doc_rows = (
        await session.execute(
            select(intelligence_models.EvidenceDoc)
            .join(
                intelligence_models.DocEntityLink,
                intelligence_models.DocEntityLink.doc_id == intelligence_models.EvidenceDoc.id,
            )
            .where(
                intelligence_models.DocEntityLink.entity_type == "CLINICAL_TRIAL",
                intelligence_models.DocEntityLink.entity_id == trial.id,
                intelligence_models.DocEntityLink.doc_type
                == intelligence_models.EvidenceDoc.doc_type,
            )
            .order_by(desc(intelligence_models.EvidenceDoc.published_at))
        )
    ).scalars()
    evidence_docs = [
        TrialEvidenceOut.model_validate(d).model_copy(
            update={
                "display_title": pick_required_text(
                    locale,
                    zh=d.zh_title,
                    en=d.en_title,
                    fallback=d.title,
                )
            }
        )
        for d in doc_rows
    ]

    payload: dict[str, Any] = {
        "id": trial.id,
        "nct_id": trial.nct_id,
        "registry_name": trial.registry_name,
        "brief_title": trial.brief_title,
        "zh_brief_title": trial.zh_brief_title,
        "display_title": pick_required_text(
            locale,
            zh=trial.zh_brief_title,
            en=trial.brief_title,
            fallback=trial.brief_title,
        ),
        "official_title": trial.official_title,
        "study_type": trial.study_type,
        "phase": trial.phase,
        "overall_status": trial.overall_status,
        "enrollment_count": trial.enrollment_count,
        "start_date": trial.start_date,
        "primary_completion_date": trial.primary_completion_date,
        "completion_date": trial.completion_date,
        "last_update_posted_date": trial.last_update_posted_date,
        "has_results": trial.has_results,
        "lead_sponsor_name": trial.lead_sponsor_name,
        "organization_id": trial.organization_id,
        "conditions_json": trial.conditions_json,
        "interventions_json": trial.interventions_json,
        "primary_outcomes_json": trial.primary_outcomes_json,
        "locations_json": trial.locations_json,
        "created_at": trial.created_at,
        "updated_at": trial.updated_at,
        "drugs": drugs,
        "changelogs": changelogs,
        "evidence_docs": evidence_docs,
    }
    return TrialDetail.model_validate(payload)
