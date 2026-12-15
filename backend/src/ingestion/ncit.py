from __future__ import annotations

import asyncio
import csv
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs import service as drug_service
from src.drugs.constants import AliasType, DrugRole, EntityType, ReviewStatus
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.ingestion.target_backfill import (
    CANONICAL_TARGET_NAMES,
    ONCOLOGY_TARGET_ALIASES,
    ExtractedTarget,
    _norm_target_key,
    _resolve_target_phrase,
    strip_drug_formulation_suffix,
)
from src.trials.models import TrialDrug

logger = logging.getLogger(__name__)

NCIT_SEARCH_URL = "https://api-evsrest.nci.nih.gov/api/v1/concept/ncit/search"

_NCIT_ALLOWED_SEMANTIC_TYPES = (
    "Pharmacologic Substance",
    "Immunologic Factor",
    "Amino Acid, Peptide, or Protein",
    "Organic Chemical",
    "Nucleic Acid",
)

# Full protein names frequently used in NCIt drug definitions
_NCIT_FULL_NAME_ALIASES: list[tuple[list[str], str, str]] = [
    (
        ["programmed cell death protein 1", "programmed cell death 1", "programmed death-1"],
        "PDCD1",
        "Programmed cell death protein 1",
    ),
    (
        [
            "programmed cell death-1 ligand 1",
            "programmed cell death 1 ligand 1",
            "programmed death-ligand 1",
            "programmed death ligand 1",
        ],
        "CD274",
        "Programmed cell death 1 ligand 1",
    ),
    (
        ["cytotoxic t-lymphocyte-associated antigen 4", "cytotoxic t lymphocyte antigen 4"],
        "CTLA4",
        "Cytotoxic T-lymphocyte protein 4",
    ),
    (
        ["vascular endothelial growth factor a", "vascular endothelial growth factor"],
        "VEGFA",
        "Vascular endothelial growth factor A",
    ),
    (
        ["human epidermal growth factor receptor 2", "epidermal growth factor receptor 2"],
        "ERBB2",
        "Receptor tyrosine-protein kinase erbB-2",
    ),
    (
        ["human epidermal growth factor receptor 3", "epidermal growth factor receptor 3"],
        "ERBB3",
        "Receptor tyrosine-protein kinase erbB-3",
    ),
    (
        ["epidermal growth factor receptor"],
        "EGFR",
        "Epidermal growth factor receptor",
    ),
    (
        ["b-cell maturation antigen"],
        "TNFRSF17",
        "Tumor necrosis factor receptor superfamily member 17",
    ),
    (["delta-like ligand 3", "delta-like protein 3"], "DLL3", "Delta-like protein 3"),
    (["claudin 18.2", "claudin-18.2"], "CLDN18", "Claudin-18"),
    (
        ["trophoblast cell surface antigen 2", "trophoblast cell-surface antigen 2"],
        "TACSTD2",
        "Tumor-associated calcium signal transducer 2",
    ),
    (["folate receptor alpha"], "FOLR1", "Folate receptor alpha"),
    (["prostate-specific membrane antigen"], "FOLH1", "Glutamate carboxypeptidase 2"),
    (["hepatocyte growth factor receptor"], "MET", "Hepatocyte growth factor receptor"),
    (["lymphocyte activation gene 3", "lymphocyte-activation gene 3"], "LAG3", "LAG3"),
    (["t-cell immunoreceptor with ig and itim domains"], "TIGIT", "TIGIT"),
    (["stimulator of interferon genes"], "STING1", "Stimulator of interferon genes protein"),
]

_NCIT_FULL_MAP: dict[str, tuple[str, str]] = {}
for _names, _sym, _pname in _NCIT_FULL_NAME_ALIASES:
    for _n in _names:
        _NCIT_FULL_MAP[_norm_target_key(_n)] = (_sym, _pname)

_NCIT_STOP_RE = re.compile(
    r"(?:with\s+potential\s+antineoplastic|upon\s+administration|used\s+to\s+treat|"
    r"in\s+patients\s+with|for\s+the\s+treatment\s+of)",
    re.IGNORECASE,
)

_NCIT_ACTION_CLAUSE_RE = re.compile(
    r"(?:targeting|directed\s+against|directed\s+to|binding\s+to|binds?\s+to|"
    r"inhibitor\s+of|inhibits?|antagonist\s+of|agonist\s+of|degrader\s+of|"
    r"specific\s+for)\s+(.+?)(?=\.\s|\.$|;|$)",
    re.IGNORECASE,
)

_NCIT_MODIFIER_RE = re.compile(
    r"(?:([A-Za-z0-9αβ.-]+)[-\s]+(?:targeting|directed|specific)|"
    r"\banti[-\s]+([A-Za-z0-9αβ.-]+))",
    re.IGNORECASE,
)

_NCIT_FULL_NAME_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(
        re.escape(n).replace(r"\-", r"[-\s]?").replace(r"\ ", r"\s+")
        for names, _, _ in _NCIT_FULL_NAME_ALIASES
        for n in sorted(names, key=len, reverse=True)
    )
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


@dataclass(slots=True)
class NcitConcept:
    """Normalized NCI Thesaurus drug concept."""

    code: str
    name: str
    definition: str | None = None
    synonyms: list[str] = field(default_factory=list)
    semantic_type: str | None = None


@dataclass(slots=True)
class NcitEnrichmentSummary:
    """Summary metrics from NCI Thesaurus enrichment."""

    drugs_checked: int = 0
    concepts_matched: int = 0
    drugs_linked: int = 0
    links_created: int = 0
    targets_created: int = 0
    aliases_added: int = 0
    aborted_network: bool = False
    dry_run: bool = False


def extract_targets_from_ncit_definition(
    definition: str,
    *,
    concept_code: str | None = None,
) -> list[ExtractedTarget]:
    """Extract canonical HGNC targets from an NCIt drug definition or intervention description."""
    if not definition or not definition.strip():
        return []

    # Truncate at mechanism/indication clauses to avoid picking up tumor types or biomarkers
    head = _NCIT_STOP_RE.split(definition.strip(), maxsplit=1)[0]
    first_sentence = head.split(". ")[0]

    found: dict[str, ExtractedTarget] = {}
    tag = f"ncit:{concept_code}" if concept_code else "ncit-def"

    def _add(symbol: str, pname: str, evidence: str) -> None:
        if symbol not in found:
            found[symbol] = ExtractedTarget(
                hgnc_symbol=symbol,
                protein_name=CANONICAL_TARGET_NAMES.get(symbol, pname),
                action_type="TARGETED_AGENT",
                mechanism_of_action=f"{first_sentence[:180]} [{tag}]",
                source_stage="ncit",
                evidence=evidence[:180],
            )

    def _scan_clause(clause: str) -> None:
        for full_m in _NCIT_FULL_NAME_RE.finditer(clause):
            info = _NCIT_FULL_MAP.get(_norm_target_key(full_m.group(1)))
            if info:
                _add(info[0], info[1], clause)
        for sym, pname in _resolve_target_phrase(clause):
            _add(sym, pname, clause)

    # 1. Explicit action clauses ("targeting ...", "directed against ...")
    for m in _NCIT_ACTION_CLAUSE_RE.finditer(first_sentence):
        _scan_clause(m.group(1))

    # 2. Target-prefixed modifiers ("Nectin-4-targeting", "anti-PD-1") in first sentence
    for m in _NCIT_MODIFIER_RE.finditer(first_sentence):
        tok = m.group(1) or m.group(2)
        if not tok:
            continue
        info = ONCOLOGY_TARGET_ALIASES.get(_norm_target_key(tok))
        if info:
            _add(info[0], info[1], m.group(0))

    return list(found.values())


def load_ncit_flat_file(file_path: Path) -> dict[str, NcitConcept]:
    """Load official NCI Thesaurus Thesaurus.txt flat file indexed by normalized drug names."""
    index: dict[str, NcitConcept] = {}
    with file_path.open("r", encoding="utf-8", errors="replace") as handle:
        reader = csv.reader(handle, delimiter="\t")
        for row in reader:
            if len(row) < 8:
                continue
            code = row[0].strip()
            if not code or code.lower() == "code":
                continue
            synonyms_raw = row[3].strip()
            definition = row[4].strip() or None
            display_name = row[5].strip()
            semantic_type = row[7].strip()

            if semantic_type and not any(
                allowed in semantic_type for allowed in _NCIT_ALLOWED_SEMANTIC_TYPES
            ):
                continue

            synonyms = [s.strip() for s in synonyms_raw.split("|") if s.strip()]
            name = display_name or (synonyms[0] if synonyms else code)
            concept = NcitConcept(
                code=code,
                name=name,
                definition=definition,
                synonyms=synonyms[:20],
                semantic_type=semantic_type,
            )
            for cand in [name, *synonyms]:
                key = drug_service.normalize_alias_key(cand)
                if key and key not in index:
                    index[key] = concept
    return index


async def fetch_ncit_concept_api(
    client: httpx.AsyncClient,
    term: str,
    *,
    request_timeout: float = 12.0,
) -> NcitConcept | None:
    """Query NCI EVS REST API for an exact normalized match to a drug term."""
    if not term.strip():
        return None
    resp = await client.get(
        NCIT_SEARCH_URL,
        params={
            "term": term.strip(),
            "type": "match",
            "pageSize": 3,
            "include": "minimal,definitions,synonyms",
        },
        timeout=request_timeout,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    target_key = drug_service.normalize_alias_key(term)
    if not target_key:
        return None

    for c in data.get("concepts") or []:
        cname = str(c.get("name") or "").strip()
        syns = [
            str(s.get("name") or "").strip()
            for s in (c.get("synonyms") or [])
            if isinstance(s, dict) and s.get("name")
        ]
        all_names = [n for n in [cname, *syns] if n]
        if not any(drug_service.normalize_alias_key(n) == target_key for n in all_names):
            continue

        defs = c.get("definitions") or []
        nci_defs = [
            str(d.get("definition") or "").strip()
            for d in defs
            if isinstance(d, dict) and d.get("source") == "NCI" and d.get("definition")
        ]
        any_defs = [
            str(d.get("definition") or "").strip()
            for d in defs
            if isinstance(d, dict) and d.get("definition")
        ]
        definition = (nci_defs or any_defs or [None])[0]
        return NcitConcept(
            code=str(c.get("code") or ""),
            name=cname or term,
            definition=definition,
            synonyms=list(dict.fromkeys(syns))[:15],
        )
    return None


async def run_ncit_enrichment(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient | None = None,
    *,
    file_path: Path | None = None,
    modalities: list[str] | None = None,
    limit: int | None = None,
    delay: float = 0.25,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
) -> NcitEnrichmentSummary:
    """Enrich missing-target INNOVATIVE drugs using NCI Thesaurus flat file or EVS REST API."""
    emit = progress or (lambda msg: logger.info("%s", msg))
    summary = NcitEnrichmentSummary(dry_run=dry_run)

    flat_index: dict[str, NcitConcept] | None = None
    if file_path is not None:
        emit(f"Loading NCIt flat file from {file_path}...")
        flat_index = load_ncit_flat_file(file_path)
        emit(f"Loaded {len(flat_index)} NCIt drug name keys.")
    elif client is None:
        raise ValueError("Either file_path or client must be provided for NCIt enrichment.")

    async with session_factory() as session:
        existing_targets: dict[str, Target] = {
            t.hgnc_symbol: t for t in (await session.execute(select(Target))).scalars()
        }
        existing_dt_pairs: set[tuple[int, int]] = set(
            (await session.execute(select(DrugTarget.drug_id, DrugTarget.target_id))).all()
        )
        existing_aliases: set[tuple[int, str]] = set(
            (
                await session.execute(
                    select(EntityAlias.entity_id, EntityAlias.normalized_key).where(
                        EntityAlias.entity_type == EntityType.DRUG
                    )
                )
            ).all()
        )

        has_target_subq = select(DrugTarget.id).where(DrugTarget.drug_id == Drug.id).exists()
        stmt = (
            select(Drug)
            .outerjoin(TrialDrug, TrialDrug.drug_id == Drug.id)
            .where(Drug.drug_role == DrugRole.INNOVATIVE, ~has_target_subq)
            .group_by(Drug.id)
            .order_by(func.count(TrialDrug.clinical_trial_id).desc(), Drug.id.asc())
        )
        if modalities:
            stmt = stmt.where(Drug.modality.in_(modalities))
        if limit is not None:
            stmt = stmt.limit(limit)

        drugs = list((await session.execute(stmt)).scalars())
        consecutive_failures = 0

        for drug in drugs:
            summary.drugs_checked += 1
            candidates = [
                c
                for c in dict.fromkeys(
                    [
                        drug.canonical_name,
                        strip_drug_formulation_suffix(drug.canonical_name),
                        drug.inn_name or "",
                    ]
                )
                if c.strip()
            ]

            concept: NcitConcept | None = None
            if flat_index is not None:
                for cand in candidates:
                    k = drug_service.normalize_alias_key(cand)
                    if k in flat_index:
                        concept = flat_index[k]
                        break
            else:
                assert client is not None
                for cand in candidates:
                    try:
                        concept = await fetch_ncit_concept_api(client, cand)
                        consecutive_failures = 0
                        if concept is not None:
                            break
                    except Exception as exc:
                        consecutive_failures += 1
                        emit(f"Warning: NCIt API error for '{cand}': {type(exc).__name__}: {exc}")
                        if consecutive_failures >= 3:
                            summary.aborted_network = True
                            emit(
                                "Stopping NCIt API enrichment after 3 consecutive network errors. "
                                "Download Thesaurus.txt and rerun with --file if behind a proxy."
                            )
                            break
                if summary.aborted_network:
                    break
                if delay > 0:
                    await asyncio.sleep(delay)

            if concept is None:
                continue
            summary.concepts_matched += 1

            extracted = (
                extract_targets_from_ncit_definition(
                    concept.definition, concept_code=concept.code
                )
                if concept.definition
                else []
            )
            if extracted:
                summary.drugs_linked += 1
                if dry_run:
                    summary.links_created += len(extracted)
                    continue

                if not drug.description and concept.definition:
                    drug.description = concept.definition

                meta = dict(drug.extra_meta or {})
                meta["ncit_enrichment"] = {
                    "code": concept.code,
                    "targets": [e.hgnc_symbol for e in extracted],
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                drug.extra_meta = meta

                for syn in concept.synonyms:
                    nk = drug_service.normalize_alias_key(syn)
                    if nk and (drug.id, nk) not in existing_aliases:
                        session.add(
                            EntityAlias(
                                entity_type=EntityType.DRUG,
                                entity_id=drug.id,
                                alias=syn[:255],
                                normalized_key=nk,
                                alias_type=AliasType.SYNONYM,
                                source_name="NCIt",
                                confidence=1.0,
                                review_status=ReviewStatus.AUTO,
                            )
                        )
                        existing_aliases.add((drug.id, nk))
                        summary.aliases_added += 1

                for item in extracted:
                    tgt = existing_targets.get(item.hgnc_symbol)
                    if tgt is None:
                        tgt = Target(hgnc_symbol=item.hgnc_symbol, name=item.protein_name)
                        session.add(tgt)
                        await session.flush()
                        existing_targets[item.hgnc_symbol] = tgt
                        summary.targets_created += 1
                    pair = (drug.id, tgt.id)
                    if pair not in existing_dt_pairs:
                        session.add(
                            DrugTarget(
                                drug_id=drug.id,
                                target_id=tgt.id,
                                action_type=item.action_type,
                                mechanism_of_action=(item.mechanism_of_action or "")[:255] or None,
                                is_primary=True,
                            )
                        )
                        existing_dt_pairs.add(pair)
                        summary.links_created += 1

        if not dry_run:
            await session.commit()

    emit(
        f"NCIt enrichment complete (dry_run={dry_run}): checked={summary.drugs_checked}, "
        f"matched={summary.concepts_matched}, linked={summary.drugs_linked}, "
        f"links_created={summary.links_created}, aliases_added={summary.aliases_added}"
    )
    return summary
