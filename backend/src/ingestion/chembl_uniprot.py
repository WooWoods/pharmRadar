import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs import service as drug_service
from src.drugs.constants import AliasType, EntityType, ReviewStatus, higher_phase, infer_modality
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.ingestion import service as ingestion_service
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now
from src.trials.models import TrialDrug

logger = logging.getLogger(__name__)

SOURCE_CODE = "chembl"
CHEMBL_BASE = "https://www.ebi.ac.uk/chembl/api/data"
UNIPROT_URL = "https://rest.uniprot.org/uniprotkb/{accession}.json"
OPENTARGETS_GRAPHQL_URL = "https://api.platform.opentargets.org/api/v4/graphql"

_OT_STAGE_MAP: dict[str, str] = {
    "APPROVAL": "APPROVED",
    "PHASE_4": "PHASE4",
    "PHASE_3": "PHASE3",
    "PHASE_2_3": "PHASE2/PHASE3",
    "PHASE_2": "PHASE2",
    "PHASE_1_2": "PHASE1/PHASE2",
    "PHASE_1": "PHASE1",
    "EARLY_PHASE_1": "EARLY_PHASE1",
    "PRECLINICAL": "PRECLINICAL",
}

_OT_DRUG_SEARCH_QUERY = """
query DrugSearch($q: String!) {
  search(queryString: $q, entityNames: ["drug"], page: {index: 0, size: 5}) {
    hits {
      id
      name
      object {
        ... on Drug {
          id
          name
          drugType
          maximumClinicalStage
          synonyms { label }
          mechanismsOfAction {
            rows {
              mechanismOfAction
              actionType
              targets {
                id
                approvedSymbol
                approvedName
                proteinIds { id source }
              }
            }
          }
        }
      }
    }
  }
}
"""

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class TargetMatch:
    """Resolved molecular target info from ChEMBL + UniProt or Open Targets."""

    uniprot_accession: str | None
    hgnc_symbol: str
    name: str | None = None
    gene_family: str | None = None
    action_type: str | None = None
    mechanism_of_action: str | None = None
    ensembl_id: str | None = None


@dataclass(slots=True)
class DrugEnrichmentPayload:
    """HTTP-fetched enrichment result for one drug (detached from DB session)."""

    drug_id: int
    found: bool
    chembl_id: str | None = None
    pref_name: str | None = None
    molecule_type: str | None = None
    max_phase: str | None = None
    synonyms: list[str] = field(default_factory=list)
    targets: list[TargetMatch] = field(default_factory=list)
    error: str | None = None


@dataclass(slots=True)
class EnrichmentSummary:
    """Outcome summary of a ChEMBL/UniProt enrichment run."""

    status: SyncStatus
    run_id: int
    checked: int = 0
    found: int = 0
    not_found: int = 0
    targets_linked: int = 0
    error: str | None = None


def _chembl_phase_to_str(max_phase: Any) -> str | None:
    if max_phase is None:
        return None
    try:
        num = float(max_phase)
    except (TypeError, ValueError):
        return None
    if num >= 4.0:
        return "APPROVED"
    if num >= 3.0:
        return "PHASE3"
    if num >= 2.0:
        return "PHASE2"
    if num >= 1.0:
        return "PHASE1"
    return None


async def _fetch_chembl_molecule(
    client: httpx.AsyncClient,
    name: str,
    semaphore: asyncio.Semaphore,
    *,
    backoff_base: float,
) -> dict[str, Any] | None:
    """Lookup ChEMBL molecule by exact pref_name first, falling back to synonym."""
    data = await request_json_with_retry(
        client,
        f"{CHEMBL_BASE}/molecule.json",
        params={"pref_name__iexact": name, "limit": 1},
        semaphore=semaphore,
        backoff_base=backoff_base,
    )
    molecules = data.get("molecules") or []
    if molecules:
        return molecules[0]

    syn_data = await request_json_with_retry(
        client,
        f"{CHEMBL_BASE}/molecule.json",
        params={"molecule_synonyms__molecule_synonym__iexact": name, "limit": 1},
        semaphore=semaphore,
        backoff_base=backoff_base,
    )
    syn_molecules = syn_data.get("molecules") or []
    return syn_molecules[0] if syn_molecules else None


async def _fetch_uniprot_target(
    client: httpx.AsyncClient,
    accession: str,
    semaphore: asyncio.Semaphore,
    cache: dict[str, tuple[str, str | None, str | None]],
    *,
    backoff_base: float,
) -> tuple[str, str | None, str | None]:
    """Fetch (hgnc_symbol, protein_name, gene_family) from UniProt with in-run cache."""
    if accession in cache:
        return cache[accession]

    try:
        data = await request_json_with_retry(
            client,
            UNIPROT_URL.format(accession=accession),
            semaphore=semaphore,
            backoff_base=backoff_base,
        )
    except httpx.HTTPError:
        result = (accession, None, None)
        cache[accession] = result
        return result

    symbol = accession
    genes = data.get("genes") or []
    if genes and isinstance(genes[0], dict):
        gene_name = (genes[0].get("geneName") or {}).get("value")
        if gene_name:
            symbol = str(gene_name).strip()[:64]

    prot_name: str | None = None
    prot_desc = data.get("proteinDescription") or {}
    rec_name = prot_desc.get("recommendedName") or {}
    full_name = (rec_name.get("fullName") or {}).get("value")
    if full_name:
        prot_name = str(full_name).strip()[:255]

    family: str | None = None
    for comment in data.get("comments") or []:
        if comment.get("commentType") == "SIMILARITY":
            texts = comment.get("texts") or []
            if texts and texts[0].get("value"):
                family = str(texts[0]["value"])[:128]
                break

    result = (symbol, prot_name, family)
    cache[accession] = result
    return result


async def _fetch_drug_enrichment(
    client: httpx.AsyncClient,
    drug_id: int,
    candidate_names: list[str],
    semaphore: asyncio.Semaphore,
    uniprot_cache: dict[str, tuple[str, str | None, str | None]],
    *,
    backoff_base: float,
) -> DrugEnrichmentPayload:
    """Fetch molecule, mechanism, and UniProt targets for a single drug."""
    try:
        molecule: dict[str, Any] | None = None
        for candidate in candidate_names:
            molecule = await _fetch_chembl_molecule(
                client, candidate, semaphore, backoff_base=backoff_base
            )
            if molecule is not None:
                break

        if molecule is None:
            return DrugEnrichmentPayload(drug_id=drug_id, found=False)

        chembl_id = molecule.get("molecule_chembl_id")
        pref_name = molecule.get("pref_name")
        mol_type = molecule.get("molecule_type")
        max_phase = _chembl_phase_to_str(molecule.get("max_phase"))

        synonyms: list[str] = []
        for syn in molecule.get("molecule_synonyms") or []:
            val = (syn.get("molecule_synonym") or "").strip()
            if val and len(val) <= 255 and val not in synonyms:
                synonyms.append(val)
            if len(synonyms) >= 10:
                break

        targets: list[TargetMatch] = []
        if chembl_id:
            mech_data = await request_json_with_retry(
                client,
                f"{CHEMBL_BASE}/mechanism.json",
                params={"molecule_chembl_id": chembl_id, "limit": 10},
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            for mech in mech_data.get("mechanisms") or []:
                target_cid = mech.get("target_chembl_id")
                if not target_cid:
                    continue
                target_data = await request_json_with_retry(
                    client,
                    f"{CHEMBL_BASE}/target/{target_cid}.json",
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
                target_pref_name = target_data.get("pref_name")
                for comp in target_data.get("target_components") or []:
                    acc = comp.get("accession")
                    if not acc:
                        continue
                    symbol, prot_name, family = await _fetch_uniprot_target(
                        client, acc, semaphore, uniprot_cache, backoff_base=backoff_base
                    )
                    targets.append(
                        TargetMatch(
                            uniprot_accession=acc,
                            hgnc_symbol=symbol,
                            name=prot_name or target_pref_name,
                            gene_family=family,
                            action_type=mech.get("action_type"),
                            mechanism_of_action=mech.get("mechanism_of_action"),
                        )
                    )

        return DrugEnrichmentPayload(
            drug_id=drug_id,
            found=True,
            chembl_id=chembl_id,
            pref_name=pref_name,
            molecule_type=mol_type,
            max_phase=max_phase,
            synonyms=synonyms,
            targets=targets,
        )
    except Exception as exc:
        logger.warning("ChEMBL enrichment failed for drug_id=%s: %s", drug_id, exc)
        return DrugEnrichmentPayload(
            drug_id=drug_id,
            found=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def _ot_hit_matches_name(drug_obj: dict[str, Any], candidate_name: str) -> bool:
    """Strictly match an Open Targets Drug hit against a drug name or its synonyms."""
    cand_lower = candidate_name.strip().lower()
    cand_norm = drug_service.normalize_alias_key(candidate_name)
    if not cand_lower:
        return False

    names_to_check: list[str] = []
    if drug_obj.get("name"):
        names_to_check.append(str(drug_obj["name"]))
    for syn in drug_obj.get("synonyms") or []:
        if isinstance(syn, dict) and syn.get("label"):
            names_to_check.append(str(syn["label"]))

    for raw in names_to_check:
        if raw.strip().lower() == cand_lower:
            return True
        if cand_norm and drug_service.normalize_alias_key(raw) == cand_norm:
            return True
    return False


def _pick_uniprot_accession(protein_ids: list[dict[str, Any]] | None) -> str | None:
    if not protein_ids:
        return None
    for item in protein_ids:
        if isinstance(item, dict) and item.get("source") == "uniprot_swissprot" and item.get("id"):
            return str(item["id"])
    for item in protein_ids:
        if isinstance(item, dict) and item.get("source") == "uniprot_trembl" and item.get("id"):
            return str(item["id"])
    return None


async def _post_ot_graphql(
    client: httpx.AsyncClient,
    query_str: str,
    semaphore: asyncio.Semaphore,
    *,
    backoff_base: float,
) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(3):
        async with semaphore:
            try:
                resp = await client.post(
                    OPENTARGETS_GRAPHQL_URL,
                    json={"query": _OT_DRUG_SEARCH_QUERY, "variables": {"q": query_str}},
                    timeout=15.0,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_exc = exc
        await asyncio.sleep(backoff_base * (2**attempt) * 0.5)
    assert last_exc is not None
    raise last_exc


async def enrich_one_drug_via_opentargets(
    client: httpx.AsyncClient,
    drug_id: int,
    names: list[str],
    semaphore: asyncio.Semaphore,
    *,
    backoff_base: float = 1.0,
) -> DrugEnrichmentPayload:
    """Resolve one drug and its targets via Open Targets Platform GraphQL API."""
    try:
        matched_obj: dict[str, Any] | None = None
        for name in names:
            if not name.strip():
                continue
            payload = await _post_ot_graphql(
                client,
                name.strip(),
                semaphore,
                backoff_base=backoff_base,
            )
            hits = (payload.get("data") or {}).get("search", {}).get("hits") or []
            for hit in hits:
                obj = hit.get("object") or {}
                if obj and _ot_hit_matches_name(obj, name):
                    matched_obj = obj
                    break
            if matched_obj is not None:
                break

        if matched_obj is None:
            return DrugEnrichmentPayload(drug_id=drug_id, found=False)

        pref_name = matched_obj.get("name")
        synonyms = [
            str(s["label"]).strip()
            for s in (matched_obj.get("synonyms") or [])
            if isinstance(s, dict) and s.get("label")
        ][:15]
        stage_raw = str(matched_obj.get("maximumClinicalStage") or "").upper()
        max_phase = _OT_STAGE_MAP.get(stage_raw)

        targets: list[TargetMatch] = []
        seen_symbols: set[str] = set()
        moa_rows = (matched_obj.get("mechanismsOfAction") or {}).get("rows") or []
        for row in moa_rows:
            if not isinstance(row, dict):
                continue
            moa_desc = row.get("mechanismOfAction")
            action_type = row.get("actionType")
            for tgt in row.get("targets") or []:
                if not isinstance(tgt, dict):
                    continue
                symbol = (tgt.get("approvedSymbol") or "").strip()
                if not symbol or symbol in seen_symbols:
                    continue
                seen_symbols.add(symbol)
                targets.append(
                    TargetMatch(
                        uniprot_accession=_pick_uniprot_accession(tgt.get("proteinIds")),
                        hgnc_symbol=symbol,
                        name=tgt.get("approvedName"),
                        action_type=action_type,
                        mechanism_of_action=moa_desc,
                        ensembl_id=tgt.get("id"),
                    )
                )

        return DrugEnrichmentPayload(
            drug_id=drug_id,
            found=True,
            chembl_id=matched_obj.get("id"),
            pref_name=pref_name,
            molecule_type=matched_obj.get("drugType"),
            max_phase=max_phase,
            synonyms=synonyms,
            targets=targets,
        )
    except Exception as exc:
        logger.warning("Open Targets drug enrichment failed for drug_id=%s: %s", drug_id, exc)
        return DrugEnrichmentPayload(
            drug_id=drug_id,
            found=False,
            error=f"{type(exc).__name__}: {exc}",
        )


async def run_chembl_uniprot_enrichment(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int = 50,
    force: bool = False,
    provider: str = "chembl",
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> EnrichmentSummary:
    """Enrich top oncology drugs with ChEMBL IDs, mechanisms, and UniProt targets."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(ingestion_settings.MAX_CONCURRENT_REQUESTS)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        # Prioritize drugs appearing in the most clinical trials.
        trial_count_col = func.count(TrialDrug.id).label("trial_cnt")
        drug_stmt = (
            select(Drug)
            .outerjoin(TrialDrug, TrialDrug.drug_id == Drug.id)
            .group_by(Drug.id)
            .order_by(desc(trial_count_col), Drug.id)
        )
        all_drugs = list((await session.execute(drug_stmt)).scalars())
        candidates: list[Drug] = []
        for drug in all_drugs:
            meta = drug.extra_meta or {}
            if not force and meta.get("chembl_checked_at"):
                continue
            candidates.append(drug)
            if len(candidates) >= limit:
                break

        # Gather alias lookup names for each selected drug
        candidate_ids = [d.id for d in candidates]
        aliases_by_drug: dict[int, list[str]] = {d.id: [d.canonical_name] for d in candidates}
        if candidate_ids:
            alias_rows = (
                await session.execute(
                    select(EntityAlias).where(
                        EntityAlias.entity_type == EntityType.DRUG,
                        EntityAlias.entity_id.in_(candidate_ids),
                    )
                )
            ).scalars()
            for row in alias_rows:
                names = aliases_by_drug[row.entity_id]
                if row.alias not in names:
                    names.append(row.alias)

        # Preload known targets into UniProt cache to avoid redundant UniProt HTTP calls.
        uniprot_cache: dict[str, tuple[str, str | None, str | None]] = {}
        for tgt in (await session.execute(select(Target))).scalars():
            if tgt.uniprot_accession:
                uniprot_cache[tgt.uniprot_accession] = (
                    tgt.hgnc_symbol,
                    tgt.name,
                    tgt.gene_family,
                )

        run = await ingestion_service.start_sync_run(
            session,
            source,
            {"limit": limit, "force": force, "candidates": len(candidates)},
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not candidates:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No unenriched drugs remaining.")
        return EnrichmentSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    emit(f"Enriching {len(candidates)} drugs via {provider}...")
    tasks: list[asyncio.Task[DrugEnrichmentPayload]] = []
    async with asyncio.TaskGroup() as tg:
        for drug in candidates:
            if provider == "opentargets":
                coro = enrich_one_drug_via_opentargets(
                    client,
                    drug.id,
                    aliases_by_drug[drug.id][:4],
                    semaphore,
                    backoff_base=backoff_base,
                )
            else:
                coro = _fetch_drug_enrichment(
                    client,
                    drug.id,
                    aliases_by_drug[drug.id][:4],
                    semaphore,
                    uniprot_cache,
                    backoff_base=backoff_base,
                )
            tasks.append(tg.create_task(coro))
    results = [task.result() for task in tasks]

    found_cnt = 0
    not_found_cnt = 0
    targets_linked = 0
    checked_ts = utc_now().isoformat()

    async with session_factory() as session:
        existing_targets_by_symbol: dict[str, Target] = {}
        existing_targets_by_acc: dict[str, Target] = {}
        for tgt in (await session.execute(select(Target))).scalars():
            existing_targets_by_symbol[tgt.hgnc_symbol] = tgt
            if tgt.uniprot_accession:
                existing_targets_by_acc[tgt.uniprot_accession] = tgt

        existing_drug_targets: set[tuple[int, int]] = set(
            (await session.execute(select(DrugTarget.drug_id, DrugTarget.target_id))).all()
        )
        existing_alias_keys: set[str] = set(
            (
                await session.execute(
                    select(EntityAlias.normalized_key).where(
                        EntityAlias.entity_type == EntityType.DRUG
                    )
                )
            ).scalars()
        )

        for payload in results:
            if payload.error is not None:
                continue

            drug = await session.get(Drug, payload.drug_id)
            if drug is None:
                continue

            meta = dict(drug.extra_meta or {})
            meta["chembl_checked_at"] = checked_ts

            if not payload.found:
                meta["chembl_status"] = "NOT_FOUND"
                drug.extra_meta = meta
                if drug.review_status == ReviewStatus.AUTO:
                    drug.review_status = ReviewStatus.PENDING
                not_found_cnt += 1
                continue

            found_cnt += 1
            meta["chembl_status"] = "FOUND"
            drug.extra_meta = meta
            drug.chembl_id = payload.chembl_id
            if payload.pref_name and not drug.inn_name:
                drug.inn_name = payload.pref_name.lower()[:255]
            drug.modality = infer_modality(
                payload.pref_name or drug.canonical_name,
                chembl_type=payload.molecule_type,
            )
            drug.highest_phase = higher_phase(drug.highest_phase, payload.max_phase)
            drug.review_status = ReviewStatus.AUTO

            for syn in payload.synonyms:
                norm_key = drug_service.normalize_alias_key(syn)
                if not norm_key or norm_key in existing_alias_keys:
                    continue
                session.add(
                    EntityAlias(
                        entity_type=EntityType.DRUG,
                        entity_id=drug.id,
                        alias=syn[:255],
                        normalized_key=norm_key,
                        alias_type=AliasType.SYNONYM,
                        source_name="ChEMBL",
                        confidence=1.0,
                        review_status=ReviewStatus.AUTO,
                    )
                )
                existing_alias_keys.add(norm_key)

            for tmatch in payload.targets:
                target = (
                    existing_targets_by_acc.get(tmatch.uniprot_accession)
                    if tmatch.uniprot_accession
                    else None
                ) or existing_targets_by_symbol.get(tmatch.hgnc_symbol)
                if target is None:
                    target = Target(
                        hgnc_symbol=tmatch.hgnc_symbol,
                        name=tmatch.name,
                        uniprot_accession=tmatch.uniprot_accession,
                        ensembl_id=tmatch.ensembl_id,
                        gene_family=tmatch.gene_family,
                    )
                    session.add(target)
                    await session.flush()
                    existing_targets_by_symbol[target.hgnc_symbol] = target
                    if tmatch.uniprot_accession:
                        existing_targets_by_acc[tmatch.uniprot_accession] = target
                else:
                    if not target.ensembl_id and tmatch.ensembl_id:
                        target.ensembl_id = tmatch.ensembl_id
                    if not target.uniprot_accession and tmatch.uniprot_accession:
                        target.uniprot_accession = tmatch.uniprot_accession
                        existing_targets_by_acc[tmatch.uniprot_accession] = target

                dt_key = (drug.id, target.id)
                if dt_key not in existing_drug_targets:
                    session.add(
                        DrugTarget(
                            drug_id=drug.id,
                            target_id=target.id,
                            action_type=tmatch.action_type,
                            mechanism_of_action=tmatch.mechanism_of_action,
                            is_primary=True,
                        )
                    )
                    existing_drug_targets.add(dt_key)
                    targets_linked += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(results)
        run.records_updated = found_cnt + not_found_cnt
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        source = await session.get(DataSource, source_id)
        source.last_synced_at = started_at
        await session.commit()

    emit(
        f"ChEMBL/UniProt enrichment complete: checked={len(results)} "
        f"found={found_cnt} pending={not_found_cnt} targets_linked={targets_linked}"
    )
    return EnrichmentSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        checked=len(results),
        found=found_cnt,
        not_found=not_found_cnt,
        targets_linked=targets_linked,
    )
