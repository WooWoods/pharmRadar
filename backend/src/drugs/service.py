import re
from typing import Any

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.approvals import models as approval_models
from src.drugs.constants import EntityType
from src.drugs.models import Drug, DrugOrganization, DrugTarget, EntityAlias, Organization, Target
from src.drugs.schemas import (
    DrugAliasOut,
    DrugApprovalOut,
    DrugDetail,
    DrugTrialLinkOut,
    LinkedEvidenceOut,
    TargetDrugBriefOut,
    TargetLinkOut,
    TargetOpenTargetsOut,
    TargetSummaryOut,
    TargetTtdOut,
)
from src.i18n import DEFAULT_LOCALE, Locale, pick_localized_text, pick_required_text
from src.intelligence import models as intelligence_models
from src.trials import models as trial_models


def normalize_alias_key(raw: str) -> str:
    """Strip punctuation/whitespace and lowercase for deterministic alias lookup."""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", raw.strip().lower())


def _build_fts_prefix_query(raw: str) -> str:
    """Convert user search text into safe SQLite FTS5 prefix tokens."""
    tokens = re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", raw.strip())
    if not tokens:
        return ""
    return " ".join(f'"{tok}"*' for tok in tokens)


async def list_drugs(
    session: AsyncSession,
    *,
    query: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[int, list[Drug]]:
    """List drugs with optional SQLite FTS5 (or LIKE fallback) search."""
    if query and query.strip():
        dialect_name = session.bind.dialect.name if session.bind is not None else ""
        fts_query = _build_fts_prefix_query(query)
        if dialect_name == "sqlite" and fts_query:
            count_sql = text("SELECT COUNT(*) FROM drug_fts WHERE drug_fts MATCH :q")
            total = int((await session.execute(count_sql, {"q": fts_query})).scalar_one())
            ids_sql = text(
                "SELECT rowid FROM drug_fts WHERE drug_fts MATCH :q "
                "ORDER BY bm25(drug_fts) LIMIT :limit OFFSET :offset"
            )
            matched_ids = list(
                (
                    await session.execute(
                        ids_sql,
                        {"q": fts_query, "limit": limit, "offset": offset},
                    )
                ).scalars()
            )
            if not matched_ids:
                return total, []
            rows = list(
                (await session.execute(select(Drug).where(Drug.id.in_(matched_ids)))).scalars()
            )
            order_map = {drug_id: idx for idx, drug_id in enumerate(matched_ids)}
            rows.sort(key=lambda item: order_map.get(item.id, 0))
            return total, rows

        pattern = f"%{query.strip()}%"
        stmt = select(Drug).where(
            Drug.canonical_name.ilike(pattern)
            | Drug.inn_name.ilike(pattern)
            | Drug.zh_name.ilike(pattern)
            | Drug.description.ilike(pattern)
            | Drug.zh_description.ilike(pattern)
        )
        total_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await session.execute(total_stmt)).scalar_one())
        items = list(
            (
                await session.execute(stmt.order_by(Drug.id.desc()).limit(limit).offset(offset))
            ).scalars()
        )
        return total, items

    total = int((await session.execute(select(func.count(Drug.id)))).scalar_one())
    items = list(
        (
            await session.execute(select(Drug).order_by(Drug.id.desc()).limit(limit).offset(offset))
        ).scalars()
    )
    return total, items


async def get_drug_by_id(session: AsyncSession, drug_id: int) -> Drug | None:
    """Fetch a single drug by primary key."""
    result = await session.execute(select(Drug).where(Drug.id == drug_id))
    return result.scalar_one_or_none()


async def get_drug_profile(
    session: AsyncSession,
    drug: Drug,
    locale: Locale = DEFAULT_LOCALE,
) -> DrugDetail:
    """Build cross-entity drug profile: targets, aliases, approvals, trials, and evidence."""
    target_rows = (
        await session.execute(
            select(Target, DrugTarget)
            .join(DrugTarget, DrugTarget.target_id == Target.id)
            .where(DrugTarget.drug_id == drug.id)
            .order_by(desc(DrugTarget.is_primary), Target.hgnc_symbol)
        )
    ).all()
    targets = [
        TargetLinkOut(
            id=tgt.id,
            hgnc_symbol=tgt.hgnc_symbol,
            name=tgt.name,
            uniprot_accession=tgt.uniprot_accession,
            action_type=dt.action_type,
            mechanism_of_action=dt.mechanism_of_action,
            is_primary=dt.is_primary,
        )
        for tgt, dt in target_rows
    ]

    alias_rows = (
        await session.execute(
            select(EntityAlias)
            .where(EntityAlias.entity_type == EntityType.DRUG, EntityAlias.entity_id == drug.id)
            .order_by(EntityAlias.id)
        )
    ).scalars()
    aliases = [DrugAliasOut.model_validate(a) for a in alias_rows]

    approval_rows = (
        await session.execute(
            select(approval_models.RegulatoryApproval)
            .where(approval_models.RegulatoryApproval.drug_id == drug.id)
            .order_by(desc(approval_models.RegulatoryApproval.approval_date))
        )
    ).scalars()
    approvals = [DrugApprovalOut.model_validate(a) for a in approval_rows]

    trial_rows = (
        await session.execute(
            select(trial_models.ClinicalTrial)
            .join(
                trial_models.TrialDrug,
                trial_models.TrialDrug.clinical_trial_id == trial_models.ClinicalTrial.id,
            )
            .where(trial_models.TrialDrug.drug_id == drug.id)
            .order_by(desc(trial_models.ClinicalTrial.last_update_posted_date))
            .limit(20)
        )
    ).scalars()
    trials = [
        DrugTrialLinkOut.model_validate(t).model_copy(
            update={
                "display_title": pick_required_text(
                    locale,
                    zh=t.zh_brief_title,
                    en=t.brief_title,
                    fallback=t.brief_title,
                )
            }
        )
        for t in trial_rows
    ]

    doc_rows = (
        await session.execute(
            select(intelligence_models.EvidenceDoc)
            .join(
                intelligence_models.DocEntityLink,
                intelligence_models.DocEntityLink.doc_id == intelligence_models.EvidenceDoc.id,
            )
            .where(
                intelligence_models.DocEntityLink.entity_type == EntityType.DRUG,
                intelligence_models.DocEntityLink.entity_id == drug.id,
                intelligence_models.DocEntityLink.doc_type
                == intelligence_models.EvidenceDoc.doc_type,
            )
            .order_by(desc(intelligence_models.EvidenceDoc.published_at))
            .limit(20)
        )
    ).scalars()
    evidence_docs = [
        LinkedEvidenceOut.model_validate(d).model_copy(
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

    has_ai_org = (
        await session.execute(
            select(DrugOrganization.id)
            .join(Organization, Organization.id == DrugOrganization.organization_id)
            .where(DrugOrganization.drug_id == drug.id, Organization.org_type == "AI_BIOTECH")
            .limit(1)
        )
    ).scalar_one_or_none() is not None
    is_ai_pharma = drug.is_ai_pharma or has_ai_org
    ai_tags = list(drug.ai_tags)
    if is_ai_pharma and "ai_pharma" not in ai_tags:
        ai_tags.insert(0, "ai_pharma")

    base_data: dict[str, Any] = {
        "id": drug.id,
        "canonical_name": drug.canonical_name,
        "inn_name": drug.inn_name,
        "zh_name": drug.zh_name,
        "display_name": pick_required_text(
            locale,
            zh=drug.zh_name,
            en=drug.canonical_name,
            fallback=drug.canonical_name,
        ),
        "modality": drug.modality,
        "highest_phase": drug.highest_phase,
        "chembl_id": drug.chembl_id,
        "fda_unii": drug.fda_unii,
        "pubchem_cid": drug.pubchem_cid,
        "review_status": drug.review_status,
        "is_ai_pharma": is_ai_pharma,
        "ai_tags": ai_tags,
        "description": drug.description,
        "zh_description": drug.zh_description,
        "display_description": pick_localized_text(
            locale,
            zh=drug.zh_description,
            en=drug.description,
            fallback=drug.description,
        ),
        "extra_meta": drug.extra_meta,
        "created_at": drug.created_at,
        "updated_at": drug.updated_at,
        "targets": targets,
        "aliases": aliases,
        "approvals": approvals,
        "trials": trials,
        "evidence_docs": evidence_docs,
    }
    return DrugDetail.model_validate(base_data)


async def list_targets_with_context(
    session: AsyncSession,
    *,
    q: str | None = None,
    tractability: str | None = None,
    ttd_status: str | None = None,
    enriched_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[TargetSummaryOut]]:
    """List molecular targets with linked drug count, Open Targets, and TTD context."""
    drug_cnt_expr = func.count(DrugTarget.id)
    stmt = (
        select(Target, drug_cnt_expr.label("drug_count"))
        .outerjoin(DrugTarget, DrugTarget.target_id == Target.id)
        .group_by(Target.id)
        .order_by(desc(drug_cnt_expr), Target.id)
    )
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            Target.hgnc_symbol.ilike(pattern)
            | Target.name.ilike(pattern)
            | Target.uniprot_accession.ilike(pattern)
            | Target.ensembl_id.ilike(pattern)
        )

    raw_rows = (await session.execute(stmt)).all()
    tract_key = tractability.strip().lower() if tractability and tractability.strip() else None
    ttd_filter = ttd_status.strip().lower() if ttd_status and ttd_status.strip() else None

    filtered: list[
        tuple[Target, int, TargetOpenTargetsOut | None, TargetTtdOut | None]
    ] = []
    for tgt, cnt in raw_rows:
        meta = tgt.extra_meta if isinstance(tgt.extra_meta, dict) else {}
        ot_raw = meta.get("opentargets")
        ttd_raw = meta.get("ttd")
        ot_out = (
            TargetOpenTargetsOut.model_validate(ot_raw)
            if isinstance(ot_raw, dict) and ot_raw.get("ensembl_id")
            else None
        )
        ttd_out = (
            TargetTtdOut.model_validate(ttd_raw)
            if isinstance(ttd_raw, dict) and ttd_raw.get("ttd_id")
            else None
        )

        if enriched_only and ot_out is None and ttd_out is None:
            continue
        if tract_key:
            if ot_out is None:
                continue
            tract_val = getattr(ot_out.tractability, tract_key, None)
            if not tract_val:
                continue
        if ttd_filter:
            if ttd_out is None or ttd_filter not in (ttd_out.highest_status or "").lower():
                continue

        filtered.append((tgt, int(cnt or 0), ot_out, ttd_out))

    filtered.sort(
        key=lambda row: (
            1 if (row[2] is not None or row[3] is not None) else 0,
            row[1],
            row[2].max_oncology_score if row[2] and row[2].max_oncology_score is not None else -1.0,
            -row[0].id,
        ),
        reverse=True,
    )

    total = len(filtered)
    page_rows = filtered[offset : offset + limit]
    target_ids = [row[0].id for row in page_rows]

    drugs_by_target: dict[int, list[TargetDrugBriefOut]] = {tid: [] for tid in target_ids}
    if target_ids:
        link_rows = (
            await session.execute(
                select(DrugTarget.target_id, Drug)
                .join(Drug, Drug.id == DrugTarget.drug_id)
                .where(DrugTarget.target_id.in_(target_ids))
                .order_by(Drug.id.desc())
            )
        ).all()
        for tid, drug in link_rows:
            bucket = drugs_by_target[tid]
            if len(bucket) < 5:
                bucket.append(
                    TargetDrugBriefOut(
                        id=drug.id,
                        canonical_name=drug.canonical_name,
                        modality=drug.modality,
                        highest_phase=drug.highest_phase,
                    )
                )

    items = [
        TargetSummaryOut(
            id=tgt.id,
            hgnc_symbol=tgt.hgnc_symbol,
            name=tgt.name,
            uniprot_accession=tgt.uniprot_accession,
            ensembl_id=tgt.ensembl_id,
            gene_family=tgt.gene_family,
            drug_count=cnt,
            drugs=drugs_by_target.get(tgt.id, []),
            opentargets=ot_out,
            ttd=ttd_out,
        )
        for tgt, cnt, ot_out, ttd_out in page_rows
    ]
    return total, items
