import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs import service as drug_service
from src.drugs.constants import (
    DRUG_INTERVENTION_TYPES,
    EXCLUDED_INTERVENTION_TERMS,
    AliasType,
    DrugRole,
    EntityType,
    OrgRole,
    ReviewStatus,
    classify_drug_role,
    higher_phase,
    infer_modality,
)
from src.drugs.models import Drug, DrugOrganization, EntityAlias, Organization
from src.trials.constants import TrialDrugRole
from src.trials.models import ClinicalTrial, TrialDrug

_PREFIX_RE = re.compile(r"^(?:drug|biological|combination product)\s*:\s*", re.IGNORECASE)
_PAREN_ALIAS_RE = re.compile(r"^(.{3,}?)\s*\(([A-Za-z0-9][A-Za-z0-9._-]{1,24})\)$")
_CODE_NAME_RE = re.compile(r"^[A-Za-z]{1,6}[- ]?\d{2,}[A-Za-z0-9-]*$")


@dataclass(slots=True)
class ExtractStats:
    """Summary counters for trial entity extraction."""

    trials_processed: int = 0
    drugs_created: int = 0
    aliases_created: int = 0
    orgs_created: int = 0
    links_created: int = 0


def clean_intervention_name(raw_name: str) -> tuple[str, str | None]:
    """Strip common prefixes and extract an optional short parenthetical code/alias."""
    cleaned = _PREFIX_RE.sub("", raw_name.strip()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    match = _PAREN_ALIAS_RE.match(cleaned)
    if match:
        base_name = match.group(1).strip()
        paren_alias = match.group(2).strip()
        if len(base_name) >= 3:
            return base_name, paren_alias
    return cleaned, None


def is_excluded_intervention(name: str) -> bool:
    """Return True if the intervention term is placebo, SOC, or non-drug boilerplate."""
    lower = name.strip().lower()
    if not lower or len(lower) < 2 or len(lower) > 220:
        return True
    if lower in EXCLUDED_INTERVENTION_TERMS:
        return True
    if lower.startswith(
        ("placebo", "matching placebo", "no intervention", "standard of care", "rescue medication")
    ):
        return True
    if "therapeutic procedure" in lower:
        return True
    if "investigator" in lower and "choice" in lower:
        return True
    return False


def infer_study_role(
    drug_role: str,
    arm_types: list[str] | None,
    trial_has_innovative: bool,
) -> str:
    """Infer a drug's study role (EXPERIMENTAL / COMPARATOR / BACKBONE / UNKNOWN) in a trial."""
    if drug_role == DrugRole.NON_DRUG_NOISE:
        return TrialDrugRole.UNKNOWN
    if arm_types:
        if "EXPERIMENTAL" in arm_types:
            if (
                drug_role in (DrugRole.CHEMO_BACKBONE, DrugRole.SUPPORTIVE)
                and trial_has_innovative
            ):
                return TrialDrugRole.BACKBONE
            return TrialDrugRole.EXPERIMENTAL
        if any(
            t in arm_types
            for t in ("ACTIVE_COMPARATOR", "PLACEBO_COMPARATOR", "SHAM_COMPARATOR")
        ):
            return TrialDrugRole.COMPARATOR
        return TrialDrugRole.UNKNOWN
    if drug_role == DrugRole.INNOVATIVE:
        return TrialDrugRole.EXPERIMENTAL
    if drug_role in (DrugRole.CHEMO_BACKBONE, DrugRole.SUPPORTIVE):
        return TrialDrugRole.BACKBONE if trial_has_innovative else TrialDrugRole.COMPARATOR
    return TrialDrugRole.UNKNOWN


def _guess_alias_type(value: str) -> AliasType:
    if _CODE_NAME_RE.match(value.strip()):
        return AliasType.CODE_NAME
    return AliasType.SYNONYM


async def extract_entities_from_trials(
    session: AsyncSession,
    *,
    limit: int | None = None,
) -> ExtractStats:
    """Extract normalized drugs, aliases, organizations, and trial_drug links from clinical_trial.

    Designed for fast in-memory deduplication across 10k+ trials and strict idempotency.
    """
    stats = ExtractStats()

    # Preload existing entities to avoid N+1 queries across 10,000+ trials.
    org_by_norm: dict[str, Organization] = {}
    for org in (await session.execute(select(Organization))).scalars():
        org_by_norm[drug_service.normalize_alias_key(org.name)] = org

    drug_by_id: dict[int, Drug] = {}
    drug_by_norm: dict[str, Drug] = {}
    for drug in (await session.execute(select(Drug))).scalars():
        drug_by_id[drug.id] = drug
        drug_by_norm[drug_service.normalize_alias_key(drug.canonical_name)] = drug

    alias_drug_map: dict[str, int] = {}
    for alias_row in (
        await session.execute(select(EntityAlias).where(EntityAlias.entity_type == EntityType.DRUG))
    ).scalars():
        alias_drug_map[alias_row.normalized_key] = alias_row.entity_id

    existing_trial_drugs: set[tuple[int, int]] = set(
        (await session.execute(select(TrialDrug.clinical_trial_id, TrialDrug.drug_id))).all()
    )
    existing_drug_orgs: set[tuple[int, int, str]] = set(
        (
            await session.execute(
                select(
                    DrugOrganization.drug_id,
                    DrugOrganization.organization_id,
                    DrugOrganization.role,
                )
            )
        ).all()
    )

    trial_stmt = select(ClinicalTrial).order_by(ClinicalTrial.id)
    if limit is not None:
        trial_stmt = trial_stmt.limit(limit)
    trials = list((await session.execute(trial_stmt)).scalars())

    for trial in trials:
        stats.trials_processed += 1

        # 1. Sponsor organization normalization
        sponsor_org: Organization | None = None
        sponsor_name = (trial.lead_sponsor_name or "").strip()
        if sponsor_name:
            org_norm = drug_service.normalize_alias_key(sponsor_name)
            if org_norm:
                sponsor_org = org_by_norm.get(org_norm)
                if sponsor_org is None:
                    sponsor_org = Organization(name=sponsor_name[:255])
                    session.add(sponsor_org)
                    await session.flush()
                    org_by_norm[org_norm] = sponsor_org
                    stats.orgs_created += 1
                if trial.organization_id != sponsor_org.id:
                    trial.organization_id = sponsor_org.id

        # 2. Drug & alias extraction from interventions
        interventions = trial.interventions_json or []
        resolved_links: list[tuple[Drug, str, list[str]]] = []
        for item in interventions:
            if not isinstance(item, dict):
                continue
            int_type = item.get("type")
            if int_type not in DRUG_INTERVENTION_TYPES:
                continue

            raw_name = (item.get("name") or "").strip()
            if not raw_name:
                continue
            base_name, paren_alias = clean_intervention_name(raw_name)
            if is_excluded_intervention(base_name):
                continue

            base_name = base_name[:255]
            norm_key = drug_service.normalize_alias_key(base_name)
            if not norm_key:
                continue

            drug_id = alias_drug_map.get(norm_key)
            drug: Drug | None = drug_by_id.get(drug_id) if drug_id is not None else None
            if drug is None:
                drug = drug_by_norm.get(norm_key)

            # Also check other_names to see if any already maps to a known drug
            other_names_raw = [
                str(x).strip()[:255]
                for x in (item.get("other_names") or [])
                if x and not is_excluded_intervention(str(x))
            ]
            if paren_alias and not is_excluded_intervention(paren_alias):
                other_names_raw.insert(0, paren_alias)

            if drug is None:
                for alt in other_names_raw:
                    alt_norm = drug_service.normalize_alias_key(alt)
                    if alt_norm and alt_norm in alias_drug_map:
                        drug = drug_by_id.get(alias_drug_map[alt_norm])
                        if drug is not None:
                            break

            if drug is None:
                modality = infer_modality(base_name, intervention_type=int_type)
                drug = Drug(
                    canonical_name=base_name[:255],
                    modality=modality,
                    highest_phase=trial.phase,
                    review_status=ReviewStatus.AUTO,
                    drug_role=classify_drug_role(base_name, None),
                )
                session.add(drug)
                await session.flush()
                drug_by_id[drug.id] = drug
                drug_by_norm[norm_key] = drug
                stats.drugs_created += 1
            else:
                promoted = higher_phase(drug.highest_phase, trial.phase)
                if promoted != drug.highest_phase:
                    drug.highest_phase = promoted

            # Register primary name and other_names in entity_alias
            alias_candidates = [base_name[:255], *other_names_raw]
            for idx, alias_str in enumerate(alias_candidates):
                a_norm = drug_service.normalize_alias_key(alias_str)
                if not a_norm or a_norm in alias_drug_map:
                    continue
                alias_type = AliasType.INN if idx == 0 else _guess_alias_type(alias_str)
                session.add(
                    EntityAlias(
                        entity_type=EntityType.DRUG,
                        entity_id=drug.id,
                        alias=alias_str[:255],
                        normalized_key=a_norm,
                        alias_type=alias_type,
                        source_name="ClinicalTrials.gov",
                        confidence=1.0,
                        review_status=ReviewStatus.AUTO,
                    )
                )
                alias_drug_map[a_norm] = drug.id
                stats.aliases_created += 1

            raw_arm_types = item.get("arm_types")
            arm_types = [str(t) for t in raw_arm_types] if isinstance(raw_arm_types, list) else []
            resolved_links.append((drug, int_type, raw_name, arm_types))

            # Link drug <-> sponsor organization
            if sponsor_org is not None:
                do_key = (drug.id, sponsor_org.id, OrgRole.SPONSOR)
                if do_key not in existing_drug_orgs:
                    session.add(
                        DrugOrganization(
                            drug_id=drug.id,
                            organization_id=sponsor_org.id,
                            role=OrgRole.SPONSOR,
                        )
                    )
                    existing_drug_orgs.add(do_key)

        trial_has_innovative = any(
            d.drug_role == DrugRole.INNOVATIVE for d, _, _, _ in resolved_links
        )
        for drug, int_type, raw_name, arm_types in resolved_links:
            td_key = (trial.id, drug.id)
            if td_key not in existing_trial_drugs:
                session.add(
                    TrialDrug(
                        clinical_trial_id=trial.id,
                        drug_id=drug.id,
                        intervention_name=raw_name[:255],
                        arm_role=int_type,
                        study_role=infer_study_role(
                            drug.drug_role,
                            arm_types,
                            trial_has_innovative,
                        ),
                    )
                )
                existing_trial_drugs.add(td_key)
                stats.links_created += 1

    await session.commit()
    return stats


@dataclass(slots=True)
class RoleBackfillStats:
    """Summary counters for backfilling Drug.drug_role and TrialDrug.study_role."""

    drugs_updated: int = 0
    trial_drugs_updated: int = 0
    drug_role_counts: dict[str, int] = field(default_factory=dict)
    study_role_counts: dict[str, int] = field(default_factory=dict)


async def backfill_drug_and_trial_roles(session: AsyncSession) -> RoleBackfillStats:
    """Idempotently classify Drug.drug_role and TrialDrug.study_role across existing records."""
    stats = RoleBackfillStats()
    drug_roles: dict[int, str] = {}

    drugs = list((await session.execute(select(Drug))).scalars())
    for drug in drugs:
        new_role = classify_drug_role(drug.canonical_name, drug.inn_name)
        if drug.drug_role != new_role:
            drug.drug_role = new_role
            stats.drugs_updated += 1
        drug_roles[drug.id] = new_role
        stats.drug_role_counts[new_role] = stats.drug_role_counts.get(new_role, 0) + 1

    trial_drugs = list((await session.execute(select(TrialDrug))).scalars())
    innovative_trial_ids: set[int] = {
        td.clinical_trial_id
        for td in trial_drugs
        if drug_roles.get(td.drug_id) == DrugRole.INNOVATIVE
    }

    # Build (trial_id, intervention_name_lower) -> arm_types when interventions_json has arm_types.
    arm_types_by_trial: dict[int, dict[str, list[str]]] = {}
    trial_ids_in_links = {td.clinical_trial_id for td in trial_drugs}
    if trial_ids_in_links:
        for tid, interventions in (
            await session.execute(
                select(ClinicalTrial.id, ClinicalTrial.interventions_json).where(
                    ClinicalTrial.interventions_json.is_not(None)
                )
            )
        ).all():
            if tid not in trial_ids_in_links or not isinstance(interventions, list):
                continue
            per_name: dict[str, list[str]] = {}
            for item in interventions:
                if not isinstance(item, dict):
                    continue
                raw_arm_types = item.get("arm_types")
                name = (item.get("name") or "").strip().lower()
                if name and isinstance(raw_arm_types, list) and raw_arm_types:
                    per_name[name] = [str(t) for t in raw_arm_types]
            if per_name:
                arm_types_by_trial[tid] = per_name

    for td in trial_drugs:
        d_role = drug_roles.get(td.drug_id, DrugRole.INNOVATIVE)
        trial_arm_map = arm_types_by_trial.get(td.clinical_trial_id)
        arm_types: list[str] | None = None
        if trial_arm_map and td.intervention_name:
            arm_types = trial_arm_map.get(td.intervention_name.strip().lower())
        new_study_role = infer_study_role(
            d_role,
            arm_types,
            td.clinical_trial_id in innovative_trial_ids,
        )
        if td.study_role != new_study_role:
            td.study_role = new_study_role
            stats.trial_drugs_updated += 1
        stats.study_role_counts[new_study_role] = (
            stats.study_role_counts.get(new_study_role, 0) + 1
        )

    await session.commit()
    return stats
