import re
import time
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Float, case, cast, desc, exists, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.approvals import models as approval_models
from src.drugs import models as drug_models
from src.drugs import service as drug_service
from src.drugs.constants import (
    DrugModality,
    DrugRole,
    DrugScope,
    DrugSortBy,
    EntityType,
    ReviewStatus,
)
from src.drugs.exceptions import DrugNotFoundException
from src.ingestion import models as ingestion_models
from src.intelligence import models as intelligence_models
from src.intelligence.constants import EventType
from src.trials import models as trial_models
from src.trials.constants import TrialDrugRole

_DASHBOARD_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 60.0


def invalidate_dashboard_cache() -> None:
    """Clear the dashboard TTL cache."""
    _DASHBOARD_CACHE.clear()


def _has_cjk(text_value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text_value))


def _build_fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", raw.strip())
    if not tokens:
        return ""
    return " ".join(f'"{tok}"*' for tok in tokens)


async def _count_subquery(session: AsyncSession, stmt: Any) -> int:
    count_stmt = select(func.count()).select_from(stmt.subquery())
    return int((await session.execute(count_stmt)).scalar_one())


def _ai_org_drug_subquery() -> Any:
    return (
        select(drug_models.DrugOrganization.drug_id)
        .join(
            drug_models.Organization,
            drug_models.Organization.id == drug_models.DrugOrganization.organization_id,
        )
        .where(drug_models.Organization.org_type == "AI_BIOTECH")
    )


def _ai_doc_subquery() -> Any:
    return (
        select(intelligence_models.DocEntityLink.doc_id)
        .join(
            drug_models.Organization,
            drug_models.Organization.id == intelligence_models.DocEntityLink.entity_id,
        )
        .where(
            intelligence_models.DocEntityLink.entity_type == EntityType.ORGANIZATION,
            drug_models.Organization.org_type == "AI_BIOTECH",
        )
    )


def ai_org_drug_subquery() -> Any:
    """Drugs linked to an AI_BIOTECH organization; shared with agent tools."""
    return _ai_org_drug_subquery()


async def count_stmt(session: AsyncSession, stmt: Any) -> int:
    """Row count of a SELECT; shared with agent tools."""
    return await _count_subquery(session, stmt)


async def get_dashboard_stats(session: AsyncSession) -> dict[str, Any]:
    """Compute global oncology dashboard metrics and chart series via SQL aggregation."""
    cache_key = str(session.bind.url) if session.bind is not None else "default"
    now = time.monotonic()
    cached = _DASHBOARD_CACHE.get(cache_key)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    drug_count = int((await session.execute(select(func.count(drug_models.Drug.id)))).scalar_one())
    target_count = int(
        (await session.execute(select(func.count(drug_models.Target.id)))).scalar_one()
    )
    trial_count = int(
        (await session.execute(select(func.count(trial_models.ClinicalTrial.id)))).scalar_one()
    )
    event_count = int(
        (await session.execute(select(func.count(intelligence_models.RdEvent.id)))).scalar_one()
    )
    approval_count = int(
        (
            await session.execute(select(func.count(approval_models.RegulatoryApproval.id)))
        ).scalar_one()
    )
    evidence_count = int(
        (await session.execute(select(func.count(intelligence_models.EvidenceDoc.id)))).scalar_one()
    )
    result_count = int(
        (await session.execute(select(func.count(trial_models.ClinicalResult.id)))).scalar_one()
    )
    pending_review_count = int(
        (
            await session.execute(
                select(func.count(drug_models.Drug.id)).where(
                    drug_models.Drug.review_status == ReviewStatus.PENDING
                )
            )
        ).scalar_one()
    )

    phase_rows = (
        await session.execute(
            select(
                func.coalesce(trial_models.ClinicalTrial.phase, "UNSPECIFIED"),
                func.count(trial_models.ClinicalTrial.id),
            )
            .group_by(trial_models.ClinicalTrial.phase)
            .order_by(desc(func.count(trial_models.ClinicalTrial.id)))
        )
    ).all()
    raw_phase_dist = [{"name": row[0], "value": int(row[1])} for row in phase_rows]
    if len(raw_phase_dist) > 8:
        top_phases = raw_phase_dist[:8]
        tail_sum = sum(item["value"] for item in raw_phase_dist[8:])
        existing_other = next(
            (item for item in top_phases if item["name"].upper() in {"OTHER", "OTHERS"}),
            None,
        )
        if existing_other is not None:
            existing_other["name"] = "OTHER"
            existing_other["value"] += tail_sum
        elif tail_sum > 0:
            top_phases.append({"name": "OTHER", "value": tail_sum})
        phase_dist = top_phases
    else:
        phase_dist = raw_phase_dist

    modality_rows = (
        await session.execute(
            select(drug_models.Drug.modality, func.count(drug_models.Drug.id))
            .group_by(drug_models.Drug.modality)
            .order_by(desc(func.count(drug_models.Drug.id)))
        )
    ).all()
    modality_dist = [{"name": row[0], "value": int(row[1])} for row in modality_rows]

    target_rows = (
        await session.execute(
            select(
                drug_models.Target.hgnc_symbol,
                func.count(drug_models.DrugTarget.drug_id).label("cnt"),
            )
            .join(
                drug_models.DrugTarget,
                drug_models.DrugTarget.target_id == drug_models.Target.id,
            )
            .group_by(drug_models.Target.id, drug_models.Target.hgnc_symbol)
            .order_by(desc("cnt"), drug_models.Target.hgnc_symbol)
            .limit(12)
        )
    ).all()
    top_targets = [{"name": row[0], "value": int(row[1])} for row in target_rows]

    event_type_rows = (
        await session.execute(
            select(
                intelligence_models.RdEvent.event_type,
                func.count(intelligence_models.RdEvent.id),
            )
            .group_by(intelligence_models.RdEvent.event_type)
            .order_by(desc(func.count(intelligence_models.RdEvent.id)))
        )
    ).all()
    event_type_dist = [{"name": row[0], "value": int(row[1])} for row in event_type_rows]

    recent_events = list(
        (
            await session.execute(
                select(intelligence_models.RdEvent)
                .order_by(
                    desc(intelligence_models.RdEvent.event_date),
                    desc(intelligence_models.RdEvent.id),
                )
                .limit(8)
            )
        ).scalars()
    )

    p0_sources = list(
        (
            await session.execute(
                select(ingestion_models.DataSource)
                .where(ingestion_models.DataSource.is_enabled.is_(True))
                .order_by(ingestion_models.DataSource.tier, ingestion_models.DataSource.id)
            )
        ).scalars()
    )
    source_health: list[dict[str, Any]] = []
    for src in p0_sources:
        latest_run = (
            await session.execute(
                select(ingestion_models.SyncRun)
                .where(ingestion_models.SyncRun.data_source_id == src.id)
                .order_by(desc(ingestion_models.SyncRun.id))
                .limit(1)
            )
        ).scalar_one_or_none()
        source_health.append(
            {
                "code": src.code,
                "name": src.name,
                "en_name": src.en_name,
                "tier": src.tier,
                "collection_level": src.collection_level,
                "last_synced_at": src.last_synced_at,
                "latest_status": latest_run.status if latest_run else "NEVER_RUN",
                "latest_fetched": latest_run.records_fetched if latest_run else 0,
            }
        )

    payload = {
        "counts": {
            "drug_count": drug_count,
            "target_count": target_count,
            "trial_count": trial_count,
            "event_count": event_count,
            "approval_count": approval_count,
            "evidence_count": evidence_count,
            "result_count": result_count,
            "pending_review_count": pending_review_count,
        },
        "phase_dist": phase_dist,
        "modality_dist": modality_dist,
        "top_targets": top_targets,
        "event_type_dist": event_type_dist,
        "recent_events": recent_events,
        "source_health": source_health,
    }
    _DASHBOARD_CACHE[cache_key] = (now, payload)
    return payload


async def filtered_drug_stmt(
    session: AsyncSession,
    *,
    q: str | None = None,
    modality: str | None = None,
    phase: str | None = None,
    target_symbol: str | None = None,
    review_status: str | None = None,
    ai_pharma_only: bool = False,
    scope: str | None = None,
    include_noise: bool = False,
) -> Any:
    """Build the drug SELECT with search and facet filters applied.

    Shared by the portal search and by agent tools that aggregate over the same
    filtered population, so both always agree on what a filter means.
    """
    stmt = select(drug_models.Drug)
    if not include_noise:
        stmt = stmt.where(drug_models.Drug.drug_role != DrugRole.NON_DRUG_NOISE)

    if scope == DrugScope.PIPELINE:
        stmt = stmt.where(drug_models.Drug.drug_role == DrugRole.INNOVATIVE)
        if phase not in ("APPROVED", "PHASE4"):
            stmt = stmt.where(
                drug_models.Drug.highest_phase.is_(None)
                | (~drug_models.Drug.highest_phase.in_(["APPROVED", "PHASE4"]))
            )
    elif scope == DrugScope.INNOVATIVE:
        stmt = stmt.where(drug_models.Drug.drug_role == DrugRole.INNOVATIVE)

    if q and q.strip():
        matched_ids: set[int] = set()
        dialect_name = session.bind.dialect.name if session.bind is not None else ""
        fts_query = _build_fts_query(q)
        if dialect_name == "sqlite" and fts_query:
            fts_ids = (
                await session.execute(
                    text("SELECT rowid FROM drug_fts WHERE drug_fts MATCH :q LIMIT 500"),
                    {"q": fts_query},
                )
            ).scalars()
            matched_ids.update(fts_ids)

        norm_q = drug_service.normalize_alias_key(q)
        if norm_q:
            alias_ids = (
                await session.execute(
                    select(drug_models.EntityAlias.entity_id).where(
                        drug_models.EntityAlias.entity_type == EntityType.DRUG,
                        drug_models.EntityAlias.normalized_key.like(f"%{norm_q}%"),
                    )
                )
            ).scalars()
            matched_ids.update(alias_ids)

        if matched_ids:
            stmt = stmt.where(drug_models.Drug.id.in_(matched_ids))
        else:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                drug_models.Drug.canonical_name.ilike(pattern)
                | drug_models.Drug.inn_name.ilike(pattern)
                | drug_models.Drug.zh_name.ilike(pattern)
            )

    if modality:
        stmt = stmt.where(drug_models.Drug.modality == modality)
    if phase:
        stmt = stmt.where(drug_models.Drug.highest_phase == phase)
    if review_status:
        stmt = stmt.where(drug_models.Drug.review_status == review_status)
    ai_org_drug_subq = _ai_org_drug_subquery()
    if ai_pharma_only:
        stmt = stmt.where(
            drug_models.Drug.extra_meta["is_ai_pharma"].as_boolean().is_(True)
            | drug_models.Drug.id.in_(ai_org_drug_subq)
        )
    if target_symbol and target_symbol.strip():
        stmt = (
            stmt.join(
                drug_models.DrugTarget,
                drug_models.DrugTarget.drug_id == drug_models.Drug.id,
            )
            .join(
                drug_models.Target,
                drug_models.Target.id == drug_models.DrugTarget.target_id,
            )
            .where(func.upper(drug_models.Target.hgnc_symbol) == target_symbol.strip().upper())
        )

    return stmt


async def search_drugs_portal(
    session: AsyncSession,
    *,
    q: str | None = None,
    modality: str | None = None,
    phase: str | None = None,
    target_symbol: str | None = None,
    review_status: str | None = None,
    ai_pharma_only: bool = False,
    scope: str | None = None,
    sort_by: str = DrugSortBy.ACTIVITY,
    include_noise: bool = False,
    limit: int = 30,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    """Search drugs combining SQLite FTS5, entity_alias normalized lookup, and target filter."""
    stmt = await filtered_drug_stmt(
        session,
        q=q,
        modality=modality,
        phase=phase,
        target_symbol=target_symbol,
        review_status=review_status,
        ai_pharma_only=ai_pharma_only,
        scope=scope,
        include_noise=include_noise,
    )

    total = await _count_subquery(session, stmt)
    ai_org_drug_subq = _ai_org_drug_subquery()

    today = date.today()
    cutoff_180d = today - timedelta(days=180)
    cutoff_730d = today - timedelta(days=730)

    is_primary_link = (
        (trial_models.TrialDrug.study_role == TrialDrugRole.EXPERIMENTAL)
        | (trial_models.TrialDrug.study_role.is_(None))
    )

    trial_stats_sub = (
        select(
            trial_models.TrialDrug.drug_id.label("drug_id"),
            func.count(trial_models.TrialDrug.id).label("total_trials"),
            func.coalesce(
                func.sum(case((is_primary_link, 1), else_=0)),
                0,
            ).label("primary_trials"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            is_primary_link
                            & (trial_models.ClinicalTrial.start_date >= cutoff_730d),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("recent_trials"),
            func.max(
                case(
                    (is_primary_link, trial_models.ClinicalTrial.last_update_posted_date),
                    else_=None,
                )
            ).label("latest_trial_date"),
        )
        .join(
            trial_models.ClinicalTrial,
            trial_models.ClinicalTrial.id == trial_models.TrialDrug.clinical_trial_id,
        )
        .group_by(trial_models.TrialDrug.drug_id)
        .subquery()
    )

    event_stats_sub = (
        select(
            intelligence_models.RdEvent.drug_id.label("drug_id"),
            func.coalesce(
                func.sum(
                    case((intelligence_models.RdEvent.event_date >= cutoff_180d, 1), else_=0)
                ),
                0,
            ).label("recent_events"),
            func.max(intelligence_models.RdEvent.event_date).label("latest_event_date"),
        )
        .where(intelligence_models.RdEvent.drug_id.is_not(None))
        .group_by(intelligence_models.RdEvent.drug_id)
        .subquery()
    )

    total_trials_col = func.coalesce(trial_stats_sub.c.total_trials, 0)
    primary_trials_col = func.coalesce(trial_stats_sub.c.primary_trials, 0)
    recent_trials_col = func.coalesce(trial_stats_sub.c.recent_trials, 0)
    recent_events_col = func.coalesce(event_stats_sub.c.recent_events, 0)
    latest_trial_col = trial_stats_sub.c.latest_trial_date
    latest_event_col = event_stats_sub.c.latest_event_date

    latest_activity_expr = case(
        (latest_event_col.is_(None), latest_trial_col),
        (latest_trial_col.is_(None), latest_event_col),
        (latest_event_col >= latest_trial_col, latest_event_col),
        else_=latest_trial_col,
    )

    role_weight = case(
        (drug_models.Drug.drug_role == DrugRole.INNOVATIVE, 1.0),
        (drug_models.Drug.drug_role == DrugRole.CHEMO_BACKBONE, 0.05),
        (drug_models.Drug.drug_role == DrugRole.SUPPORTIVE, 0.02),
        else_=0.0,
    )
    capped_primary = case(
        (primary_trials_col > 50, 50.0),
        else_=cast(primary_trials_col, Float),
    )
    phase_bonus = case(
        (drug_models.Drug.highest_phase.in_(["PHASE3", "PHASE2/PHASE3"]), 15.0),
        (drug_models.Drug.highest_phase.in_(["PHASE2", "PHASE1/PHASE2"]), 12.0),
        (drug_models.Drug.highest_phase.in_(["PHASE1", "EARLY_PHASE1"]), 8.0),
        (drug_models.Drug.highest_phase == "PRECLINICAL", 5.0),
        else_=0.0,
    )
    modality_bonus = case(
        (
            drug_models.Drug.modality.in_(
                [
                    DrugModality.ADC,
                    DrugModality.BISPECIFIC,
                    DrugModality.PROTAC,
                    DrugModality.CELL_THERAPY,
                    DrugModality.NUCLEIC_ACID,
                ]
            ),
            8.0,
        ),
        (
            drug_models.Drug.modality.in_(
                [DrugModality.MONOCLONAL_ANTIBODY, DrugModality.VACCINE]
            ),
            3.0,
        ),
        else_=0.0,
    )
    activity_score_expr = role_weight * (
        cast(recent_events_col, Float) * 12.0
        + cast(recent_trials_col, Float) * 4.0
        + capped_primary * 0.5
        + phase_bonus
        + modality_bonus
    )

    if sort_by == DrugSortBy.LATEST_ACTIVITY:
        order_clauses: list[Any] = [
            desc(latest_activity_expr.is_not(None)),
            desc(latest_activity_expr),
            desc(activity_score_expr),
            drug_models.Drug.id,
        ]
    elif sort_by == DrugSortBy.PRIMARY_TRIALS:
        order_clauses = [
            desc(primary_trials_col),
            desc(total_trials_col),
            drug_models.Drug.id,
        ]
    elif sort_by == DrugSortBy.TOTAL_TRIALS:
        order_clauses = [desc(total_trials_col), drug_models.Drug.id]
    elif sort_by == DrugSortBy.PHASE:
        phase_rank_expr = case(
            (drug_models.Drug.highest_phase == "PHASE3", 9),
            (drug_models.Drug.highest_phase == "PHASE2/PHASE3", 8),
            (drug_models.Drug.highest_phase == "PHASE2", 7),
            (drug_models.Drug.highest_phase == "PHASE1/PHASE2", 6),
            (drug_models.Drug.highest_phase == "PHASE1", 5),
            (drug_models.Drug.highest_phase == "EARLY_PHASE1", 4),
            (drug_models.Drug.highest_phase == "PRECLINICAL", 3),
            (drug_models.Drug.highest_phase == "APPROVED", 2),
            (drug_models.Drug.highest_phase == "PHASE4", 1),
            else_=0,
        )
        order_clauses = [
            desc(phase_rank_expr),
            desc(activity_score_expr),
            drug_models.Drug.id,
        ]
    else:
        order_clauses = [
            desc(activity_score_expr),
            desc(recent_events_col),
            desc(primary_trials_col),
            drug_models.Drug.id,
        ]

    filtered_sub = stmt.subquery()
    rows = (
        await session.execute(
            select(
                drug_models.Drug,
                total_trials_col.label("total_trials"),
                primary_trials_col.label("primary_trials"),
                recent_trials_col.label("recent_trials"),
                recent_events_col.label("recent_events"),
                latest_activity_expr.label("latest_activity_date"),
            )
            .join(filtered_sub, drug_models.Drug.id == filtered_sub.c.id)
            .outerjoin(trial_stats_sub, trial_stats_sub.c.drug_id == drug_models.Drug.id)
            .outerjoin(event_stats_sub, event_stats_sub.c.drug_id == drug_models.Drug.id)
            .order_by(*order_clauses)
            .limit(limit)
            .offset(offset)
        )
    ).all()

    page_drug_ids = [row[0].id for row in rows]
    targets_by_drug: dict[int, list[str]] = {did: [] for did in page_drug_ids}
    ai_org_drug_ids: set[int] = set()
    if page_drug_ids:
        t_rows = (
            await session.execute(
                select(drug_models.DrugTarget.drug_id, drug_models.Target.hgnc_symbol)
                .join(
                    drug_models.Target,
                    drug_models.Target.id == drug_models.DrugTarget.target_id,
                )
                .where(drug_models.DrugTarget.drug_id.in_(page_drug_ids))
                .order_by(drug_models.Target.hgnc_symbol)
            )
        ).all()
        for did, symbol in t_rows:
            targets_by_drug[did].append(symbol)

        ai_org_drug_ids = set(
            (
                await session.execute(
                    ai_org_drug_subq.where(drug_models.DrugOrganization.drug_id.in_(page_drug_ids))
                )
            ).scalars()
        )

    items = []
    for drug, total_cnt, primary_cnt, recent_tr_cnt, recent_ev_cnt, latest_act in rows:
        is_ai = drug.is_ai_pharma or (drug.id in ai_org_drug_ids)
        tags = list(drug.ai_tags)
        if is_ai and "ai_pharma" not in tags:
            tags.insert(0, "ai_pharma")
        items.append(
            {
                "drug": drug,
                "trial_count": int(total_cnt),
                "primary_trial_count": int(primary_cnt),
                "recent_trial_count": int(recent_tr_cnt),
                "recent_event_count": int(recent_ev_cnt),
                "latest_activity_date": latest_act,
                "targets": targets_by_drug.get(drug.id, []),
                "is_ai_pharma": is_ai,
                "ai_tags": tags,
            }
        )
    return total, items


async def filtered_trial_stmt(
    session: AsyncSession,
    *,
    q: str | None = None,
    phase: str | None = None,
    overall_status: str | None = None,
    has_results: bool | None = None,
    drug: str | None = None,
    target_symbol: str | None = None,
) -> Any:
    """Build the clinical trial SELECT with search and facet filters applied.

    Shared by the portal search and by agent tools that aggregate over the same
    filtered population. `drug` and `target_symbol` narrow trials through the
    trial_drug / drug_target links and are only used by agent tools.
    """
    stmt = select(trial_models.ClinicalTrial)

    if q and q.strip():
        cleaned = q.strip()
        if cleaned.upper().startswith("NCT"):
            stmt = stmt.where(trial_models.ClinicalTrial.nct_id.ilike(f"{cleaned.upper()}%"))
        else:
            dialect_name = session.bind.dialect.name if session.bind is not None else ""
            fts_query = _build_fts_query(cleaned)
            if dialect_name == "sqlite" and fts_query:
                matched_ids = list(
                    (
                        await session.execute(
                            text(
                                "SELECT rowid FROM clinical_trial_fts "
                                "WHERE clinical_trial_fts MATCH :q LIMIT 500"
                            ),
                            {"q": fts_query},
                        )
                    ).scalars()
                )
                if matched_ids or not _has_cjk(cleaned):
                    stmt = stmt.where(trial_models.ClinicalTrial.id.in_(matched_ids))
                else:
                    pattern = f"%{cleaned}%"
                    stmt = stmt.where(
                        trial_models.ClinicalTrial.brief_title.ilike(pattern)
                        | trial_models.ClinicalTrial.zh_brief_title.ilike(pattern)
                        | trial_models.ClinicalTrial.lead_sponsor_name.ilike(pattern)
                    )
            else:
                pattern = f"%{cleaned}%"
                stmt = stmt.where(
                    trial_models.ClinicalTrial.brief_title.ilike(pattern)
                    | trial_models.ClinicalTrial.zh_brief_title.ilike(pattern)
                    | trial_models.ClinicalTrial.lead_sponsor_name.ilike(pattern)
                )

    if phase:
        stmt = stmt.where(trial_models.ClinicalTrial.phase == phase)
    if overall_status:
        stmt = stmt.where(trial_models.ClinicalTrial.overall_status == overall_status)
    if has_results is not None:
        stmt = stmt.where(trial_models.ClinicalTrial.has_results.is_(has_results))
    if drug and drug.strip():
        stmt = stmt.where(
            exists(
                select(1)
                .select_from(trial_models.TrialDrug)
                .join(
                    drug_models.Drug,
                    drug_models.Drug.id == trial_models.TrialDrug.drug_id,
                )
                .where(
                    trial_models.TrialDrug.clinical_trial_id
                    == trial_models.ClinicalTrial.id,
                    drug_models.Drug.canonical_name.ilike(f"%{drug.strip()}%")
                    | drug_models.Drug.zh_name.ilike(f"%{drug.strip()}%"),
                )
            )
        )
    if target_symbol and target_symbol.strip():
        stmt = stmt.where(
            exists(
                select(1)
                .select_from(trial_models.TrialDrug)
                .join(
                    drug_models.DrugTarget,
                    drug_models.DrugTarget.drug_id == trial_models.TrialDrug.drug_id,
                )
                .join(
                    drug_models.Target,
                    drug_models.Target.id == drug_models.DrugTarget.target_id,
                )
                .where(
                    trial_models.TrialDrug.clinical_trial_id
                    == trial_models.ClinicalTrial.id,
                    func.upper(drug_models.Target.hgnc_symbol)
                    == target_symbol.strip().upper(),
                )
            )
        )

    return stmt


async def search_trials_portal(
    session: AsyncSession,
    *,
    q: str | None = None,
    phase: str | None = None,
    overall_status: str | None = None,
    has_results: bool | None = None,
    limit: int = 30,
    offset: int = 0,
) -> tuple[int, list[trial_models.ClinicalTrial]]:
    """Search clinical trials using NCT prefix or SQLite FTS5 matching."""
    stmt = await filtered_trial_stmt(
        session,
        q=q,
        phase=phase,
        overall_status=overall_status,
        has_results=has_results,
    )

    total = await _count_subquery(session, stmt)
    items = list(
        (
            await session.execute(
                stmt.order_by(
                    desc(trial_models.ClinicalTrial.last_update_posted_date),
                    desc(trial_models.ClinicalTrial.id),
                )
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    return total, items


async def list_radar_events_portal(
    session: AsyncSession,
    *,
    event_type: str | None = None,
    severity: str | None = None,
    evidence_tier: str | None = None,
    risk_only: bool = False,
    ai_pharma_only: bool = False,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 30,
    offset: int = 0,
) -> tuple[int, list[intelligence_models.RdEvent]]:
    """Filter R&D breakthrough and risk radar events."""
    stmt = select(intelligence_models.RdEvent)
    if risk_only:
        stmt = stmt.where(
            intelligence_models.RdEvent.event_type.in_(
                [EventType.TRIAL_TERMINATED, EventType.SAFETY_HOLD]
            )
        )
    elif event_type:
        stmt = stmt.where(intelligence_models.RdEvent.event_type == event_type)

    if ai_pharma_only:
        ai_org_drug_subq = _ai_org_drug_subquery()
        ai_drug_subq = select(drug_models.Drug.id).where(
            drug_models.Drug.extra_meta["is_ai_pharma"].as_boolean().is_(True)
            | drug_models.Drug.id.in_(ai_org_drug_subq)
        )
        ai_doc_subq = _ai_doc_subquery()
        stmt = stmt.where(
            intelligence_models.RdEvent.extra_meta["is_ai_pharma"].as_boolean().is_(True)
            | intelligence_models.RdEvent.drug_id.in_(ai_drug_subq)
            | intelligence_models.RdEvent.evidence_doc_id.in_(ai_doc_subq)
        )

    if severity:
        stmt = stmt.where(intelligence_models.RdEvent.severity == severity)
    if evidence_tier:
        stmt = stmt.where(intelligence_models.RdEvent.evidence_tier == evidence_tier)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            intelligence_models.RdEvent.title.ilike(pattern)
            | intelligence_models.RdEvent.en_title.ilike(pattern)
            | intelligence_models.RdEvent.zh_title.ilike(pattern)
            | intelligence_models.RdEvent.en_summary.ilike(pattern)
            | intelligence_models.RdEvent.zh_summary.ilike(pattern)
        )
    if date_from is not None:
        stmt = stmt.where(intelligence_models.RdEvent.event_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(intelligence_models.RdEvent.event_date <= date_to)

    total = await _count_subquery(session, stmt)
    items = list(
        (
            await session.execute(
                stmt.order_by(
                    desc(intelligence_models.RdEvent.event_date),
                    desc(intelligence_models.RdEvent.id),
                )
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    return total, items


async def get_ai_pharma_event_ids(
    session: AsyncSession,
    events: list[intelligence_models.RdEvent],
) -> set[int]:
    """Identify which events in a page are AI Pharma via meta, linked drug, or AI org doc."""
    matched_ids = {ev.id for ev in events if ev.is_ai_pharma}
    remaining = [ev for ev in events if ev.id not in matched_ids]
    if not remaining:
        return matched_ids

    drug_ids = {ev.drug_id for ev in remaining if ev.drug_id is not None}
    doc_ids = {ev.evidence_doc_id for ev in remaining if ev.evidence_doc_id is not None}

    ai_drug_ids: set[int] = set()
    if drug_ids:
        ai_org_drug_subq = _ai_org_drug_subquery()
        ai_drug_ids = set(
            (
                await session.execute(
                    select(drug_models.Drug.id).where(
                        drug_models.Drug.id.in_(drug_ids),
                        drug_models.Drug.extra_meta["is_ai_pharma"].as_boolean().is_(True)
                        | drug_models.Drug.id.in_(ai_org_drug_subq),
                    )
                )
            ).scalars()
        )

    ai_doc_ids: set[int] = set()
    if doc_ids:
        ai_doc_ids = set(
            (
                await session.execute(
                    _ai_doc_subquery().where(intelligence_models.DocEntityLink.doc_id.in_(doc_ids))
                )
            ).scalars()
        )

    for ev in remaining:
        if (ev.drug_id in ai_drug_ids) or (ev.evidence_doc_id in ai_doc_ids):
            matched_ids.add(ev.id)
    return matched_ids


async def list_evidence_portal(
    session: AsyncSession,
    *,
    q: str | None = None,
    doc_type: str | None = None,
    is_preprint: bool | None = None,
    limit: int = 30,
    offset: int = 0,
) -> tuple[int, list[intelligence_models.EvidenceDoc]]:
    """Search literature & evidence documents via FTS5."""
    stmt = select(intelligence_models.EvidenceDoc)
    if q and q.strip():
        dialect_name = session.bind.dialect.name if session.bind is not None else ""
        fts_query = _build_fts_query(q)
        if dialect_name == "sqlite" and fts_query:
            matched_ids = list(
                (
                    await session.execute(
                        text(
                            "SELECT rowid FROM evidence_doc_fts "
                            "WHERE evidence_doc_fts MATCH :q LIMIT 500"
                        ),
                        {"q": fts_query},
                    )
                ).scalars()
            )
            if matched_ids:
                stmt = stmt.where(intelligence_models.EvidenceDoc.id.in_(matched_ids))
            elif _has_cjk(q):
                pattern = f"%{q.strip()}%"
                stmt = stmt.where(
                    intelligence_models.EvidenceDoc.title.ilike(pattern)
                    | intelligence_models.EvidenceDoc.en_title.ilike(pattern)
                    | intelligence_models.EvidenceDoc.zh_title.ilike(pattern)
                    | intelligence_models.EvidenceDoc.en_summary.ilike(pattern)
                    | intelligence_models.EvidenceDoc.zh_summary.ilike(pattern)
                )
            else:
                return 0, []
        else:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                intelligence_models.EvidenceDoc.title.ilike(pattern)
                | intelligence_models.EvidenceDoc.en_title.ilike(pattern)
                | intelligence_models.EvidenceDoc.zh_title.ilike(pattern)
                | intelligence_models.EvidenceDoc.en_summary.ilike(pattern)
                | intelligence_models.EvidenceDoc.zh_summary.ilike(pattern)
            )

    if doc_type:
        stmt = stmt.where(intelligence_models.EvidenceDoc.doc_type == doc_type)
    if is_preprint is not None:
        stmt = stmt.where(intelligence_models.EvidenceDoc.is_preprint.is_(is_preprint))

    total = await _count_subquery(session, stmt)
    items = list(
        (
            await session.execute(
                stmt.order_by(
                    desc(intelligence_models.EvidenceDoc.published_at),
                    desc(intelligence_models.EvidenceDoc.id),
                )
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    return total, items


async def list_clinical_results_portal(
    session: AsyncSession,
    *,
    limit: int = 20,
) -> list[tuple[trial_models.ClinicalResult, str]]:
    """Fetch recent structured clinical endpoint records alongside their NCT ID."""
    rows = (
        await session.execute(
            select(trial_models.ClinicalResult, trial_models.ClinicalTrial.nct_id)
            .join(
                trial_models.ClinicalTrial,
                trial_models.ClinicalTrial.id == trial_models.ClinicalResult.clinical_trial_id,
            )
            .order_by(desc(trial_models.ClinicalResult.id))
            .limit(limit)
        )
    ).all()
    return [(res, nct_id) for res, nct_id in rows]


async def get_admin_overview(session: AsyncSession) -> dict[str, Any]:
    """Load data sources, recent sync runs, and pending drug reviews for /admin."""
    sources = list(
        (
            await session.execute(
                select(ingestion_models.DataSource).order_by(
                    desc(ingestion_models.DataSource.is_enabled),
                    ingestion_models.DataSource.tier,
                    ingestion_models.DataSource.id,
                )
            )
        ).scalars()
    )
    runs = (
        await session.execute(
            select(ingestion_models.SyncRun, ingestion_models.DataSource.name)
            .join(
                ingestion_models.DataSource,
                ingestion_models.DataSource.id == ingestion_models.SyncRun.data_source_id,
            )
            .order_by(desc(ingestion_models.SyncRun.id))
            .limit(20)
        )
    ).all()
    pending_drugs = list(
        (
            await session.execute(
                select(drug_models.Drug)
                .where(drug_models.Drug.review_status == ReviewStatus.PENDING)
                .order_by(drug_models.Drug.id)
                .limit(50)
            )
        ).scalars()
    )
    return {
        "sources": sources,
        "runs": [{"run": run, "source_name": name} for run, name in runs],
        "pending_drugs": pending_drugs,
    }


async def update_drug_review_status(
    session: AsyncSession,
    drug_id: int,
    new_status: ReviewStatus,
) -> drug_models.Drug:
    """Update a drug's review_status (VERIFIED or REJECTED) and clear cache."""
    drug = await session.get(drug_models.Drug, drug_id)
    if drug is None:
        raise DrugNotFoundException(drug_id)
    drug.review_status = new_status
    await session.commit()
    invalidate_dashboard_cache()
    return drug


async def update_drug_translation(
    session: AsyncSession,
    drug_id: int,
    *,
    zh_name: str | None = None,
    zh_description: str | None = None,
    fields_set: set[str] | None = None,
) -> drug_models.Drug:
    """Manually override and ADMIN-lock localized fields for a drug."""
    from src.intelligence.translator import I18nSource, with_i18n_source

    drug = await session.get(drug_models.Drug, drug_id)
    if drug is None:
        raise DrugNotFoundException(drug_id)
    provided = fields_set if fields_set is not None else {"zh_name", "zh_description"}
    if "zh_name" in provided:
        drug.zh_name = zh_name.strip() if zh_name and zh_name.strip() else None
        drug.extra_meta = with_i18n_source(drug.extra_meta, "zh_name", I18nSource.ADMIN)
    if "zh_description" in provided:
        drug.zh_description = (
            zh_description.strip() if zh_description and zh_description.strip() else None
        )
        drug.extra_meta = with_i18n_source(drug.extra_meta, "zh_description", I18nSource.ADMIN)
    await session.commit()
    await session.refresh(drug)
    invalidate_dashboard_cache()
    return drug


async def update_event_translation(
    session: AsyncSession,
    event_id: int,
    *,
    zh_title: str | None = None,
    zh_summary: str | None = None,
    en_title: str | None = None,
    en_summary: str | None = None,
    fields_set: set[str] | None = None,
) -> intelligence_models.RdEvent:
    """Manually override and ADMIN-lock localized fields for an R&D radar event."""
    from src.exceptions import NotFoundException
    from src.intelligence.translator import I18nSource, with_i18n_source

    event = await session.get(intelligence_models.RdEvent, event_id)
    if event is None:
        raise NotFoundException(f"R&D event {event_id} not found", error_code="EVENT_NOT_FOUND")
    provided = (
        fields_set
        if fields_set is not None
        else {"zh_title", "zh_summary", "en_title", "en_summary"}
    )
    field_values = {
        "zh_title": zh_title,
        "zh_summary": zh_summary,
        "en_title": en_title,
        "en_summary": en_summary,
    }
    for field, val in field_values.items():
        if field in provided:
            setattr(event, field, val.strip() if val and val.strip() else None)
            event.extra_meta = with_i18n_source(event.extra_meta, field, I18nSource.ADMIN)
    await session.commit()
    await session.refresh(event)
    invalidate_dashboard_cache()
    return event
