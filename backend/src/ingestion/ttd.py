import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.models import Target
from src.ingestion import service as ingestion_service
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier, SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now

SOURCE_CODE = "ttd"
ProgressCallback = Callable[[str], None]

_TTD_ID_RE = re.compile(r"^T\d{3,}$", re.IGNORECASE)
_ICD_SUFFIX_RE = re.compile(r"\s*\[[^\]]+\]\s*$")
_P1_KNOWN_FIELDS = frozenset(
    {
        "TARGETID",
        "FORMERID",
        "UNIPROID",
        "TARGNAME",
        "GENENAME",
        "TARGTYPE",
        "SYNONYMS",
        "FUNCTION",
        "PDBSTRUC",
        "BIOCLASS",
        "ECNUMBER",
        "SEQUENCE",
        "DRUGINFO",
        "INDICATI",
    }
)


@dataclass(frozen=True, slots=True)
class TtdTargetRecord:
    """Normalized record parsed from a TTD target download or delimited export."""

    ttd_id: str
    target_name: str | None = None
    gene_names: tuple[str, ...] = ()
    uniprot_ids: tuple[str, ...] = ()
    target_type: str | None = None
    highest_status: str | None = None
    biochemical_class: str | None = None
    drug_count: int = 0
    indications: tuple[str, ...] = ()


@dataclass(slots=True)
class TtdImportSummary:
    """Outcome summary for importing a local TTD target file."""

    status: SyncStatus
    run_id: int
    records_parsed: int = 0
    targets_matched: int = 0
    targets_updated: int = 0
    targets_created: int = 0
    targets_unmatched: int = 0
    errors: list[str] = field(default_factory=list)


async def ensure_ttd_source(session: AsyncSession) -> DataSource:
    """Return seeded `ttd` DataSource row or create a default one if not yet seeded."""
    existing = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
    if existing is not None:
        return existing

    source = DataSource(
        code=SOURCE_CODE,
        name="TTD (Therapeutic Target Database)",
        category="靶点与药物研发历史库",
        source_kind=SourceKind.PUBLIC_DB,
        collection_level=CollectionLevel.L3,
        tier=SourceTier.P0,
        operator="浙江大学 IDRBLAB",
        url="https://db.idrblab.net/ttd/",
        access_policy="官方免费平文件下载 (离线导入)",
        description="治疗靶点数据库：靶点研发阶段（已上市/临床/专利/文献）、适应症与关联药物历史",
        is_enabled=True,
        extra_meta={"origin": "builtin_ttd"},
    )
    session.add(source)
    await session.flush()
    return source


def _split_tokens(raw: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[;,/|]+", raw) if p.strip()]
    deduped: list[str] = []
    for part in parts:
        cleaned = part.upper()
        if cleaned and cleaned not in deduped:
            deduped.append(cleaned)
    return deduped


def normalize_ttd_status(target_type: str | None, raw_status: str | None = None) -> str | None:
    """Map TTD TARGTYPE or status strings into canonical development stage labels."""
    combined = f"{raw_status or ''} {target_type or ''}".strip().lower()
    if not combined:
        return None
    if "successful" in combined or "approved" in combined:
        return "Approved"
    if "clinical" in combined:
        return "Clinical Trial"
    if "patent" in combined:
        return "Patented"
    if "discontinu" in combined or "terminat" in combined:
        return "Discontinued"
    if "literature" in combined or "research" in combined or "preclinical" in combined:
        return "Preclinical/Literature"
    return (raw_status or target_type or "").strip() or None


def _parse_p1_kv_lines(lines: list[str]) -> list[TtdTargetRecord]:
    grouped: dict[str, dict[str, Any]] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or set(stripped) <= {"-", "=", "_"}:
            continue
        parts = stripped.split("\t")
        if len(parts) < 3:
            continue
        ttd_id = parts[0].strip().upper()
        if not _TTD_ID_RE.match(ttd_id):
            continue
        field_code = parts[1].strip().upper()
        if field_code not in _P1_KNOWN_FIELDS:
            continue
        value = "\t".join(parts[2:]).strip()
        if not value:
            continue

        bucket = grouped.setdefault(
            ttd_id,
            {
                "target_name": None,
                "gene_names": [],
                "uniprot_ids": [],
                "target_type": None,
                "biochemical_class": None,
                "drug_ids": set(),
                "indications": [],
            },
        )
        if field_code == "TARGNAME" and not bucket["target_name"]:
            bucket["target_name"] = value[:255]
        elif field_code == "GENENAME":
            for sym in _split_tokens(value):
                if sym not in bucket["gene_names"]:
                    bucket["gene_names"].append(sym)
        elif field_code == "UNIPROID":
            for acc in re.split(r"[;,\s/|]+", value):
                cleaned = acc.strip().upper()
                if cleaned and cleaned not in bucket["uniprot_ids"]:
                    bucket["uniprot_ids"].append(cleaned)
        elif field_code == "TARGTYPE":
            bucket["target_type"] = value
        elif field_code == "BIOCLASS":
            bucket["biochemical_class"] = value
        elif field_code == "DRUGINFO":
            drug_id = value.split("\t")[0].split()[0].strip()
            if drug_id:
                bucket["drug_ids"].add(drug_id)
        elif field_code == "INDICATI":
            ind = _ICD_SUFFIX_RE.sub("", value).strip()
            if ind and ind not in bucket["indications"]:
                bucket["indications"].append(ind)

    records: list[TtdTargetRecord] = []
    for ttd_id, data in grouped.items():
        records.append(
            TtdTargetRecord(
                ttd_id=ttd_id,
                target_name=data["target_name"],
                gene_names=tuple(data["gene_names"]),
                uniprot_ids=tuple(data["uniprot_ids"]),
                target_type=data["target_type"],
                highest_status=normalize_ttd_status(data["target_type"]),
                biochemical_class=data["biochemical_class"],
                drug_count=len(data["drug_ids"]),
                indications=tuple(data["indications"][:8]),
            )
        )
    return records


def _parse_delimited_ttd(text: str) -> list[TtdTargetRecord]:
    sample = "\n".join(text.splitlines()[:10])
    delimiter = "\t" if "\t" in sample else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    if not reader.fieldnames:
        return []

    records: list[TtdTargetRecord] = []
    for raw_row in reader:
        row = {
            (k or "").strip().lower().replace(" ", "_"): (v or "").strip()
            for k, v in raw_row.items()
        }
        ttd_id = (
            row.get("ttd_id") or row.get("target_id") or row.get("ttdid") or ""
        ).upper()
        if not ttd_id:
            continue
        raw_genes = row.get("gene_name") or row.get("hgnc_symbol") or row.get("gene_names") or ""
        raw_uniprot = (
            row.get("uniprot_id") or row.get("uniprot_accession") or row.get("uniprot") or ""
        )
        target_type = row.get("target_type") or row.get("targtype") or None
        raw_status = row.get("highest_status") or row.get("status") or None
        bioclass = row.get("biochemical_class") or row.get("bioclass") or None
        raw_ind = row.get("indications") or row.get("indication") or ""
        ind_list = [x.strip() for x in re.split(r"[;|]+", raw_ind) if x.strip()][:8]
        raw_count = row.get("drug_count") or "0"
        try:
            drug_count = int(raw_count)
        except ValueError:
            drug_count = 0

        records.append(
            TtdTargetRecord(
                ttd_id=ttd_id,
                target_name=(row.get("target_name") or row.get("name") or None),
                gene_names=tuple(_split_tokens(raw_genes)),
                uniprot_ids=tuple(_split_tokens(raw_uniprot)),
                target_type=target_type,
                highest_status=normalize_ttd_status(target_type, raw_status),
                biochemical_class=bioclass,
                drug_count=drug_count,
                indications=tuple(ind_list),
            )
        )
    return records


def parse_ttd_file(file_path: Path) -> list[TtdTargetRecord]:
    """Parse either TTD `P1-01` key-value text or delimited TSV/CSV target export."""
    if not file_path.exists():
        raise FileNotFoundError(f"TTD file not found: {file_path}")
    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    kv_records = _parse_p1_kv_lines(lines)
    if kv_records:
        return kv_records
    return _parse_delimited_ttd(text)


def _ttd_meta_payload(rec: TtdTargetRecord) -> dict[str, Any]:
    return {
        "ttd_id": rec.ttd_id,
        "target_name": rec.target_name,
        "target_type": rec.target_type,
        "highest_status": rec.highest_status,
        "biochemical_class": rec.biochemical_class,
        "drug_count": rec.drug_count,
        "indications": list(rec.indications),
        "url": f"https://db.idrblab.net/ttd/data/target/details/{rec.ttd_id}",
        "synced_at": utc_now().isoformat(),
    }


async def run_ttd_import(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    file_path: Path,
    create_missing: bool = False,
    progress: ProgressCallback | None = None,
) -> TtdImportSummary:
    """Import TTD target development stages, drugs count, and indications into Target rows."""
    emit = progress or (lambda _msg: None)
    records = parse_ttd_file(file_path)

    async with session_factory() as session:
        source = await ensure_ttd_source(session)
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {"file": str(file_path), "create_missing": create_missing},
        )
        await session.commit()
        run_id, source_id = run.id, source.id

    summary = TtdImportSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        records_parsed=len(records),
    )

    async with session_factory() as session:
        existing_targets = list((await session.execute(select(Target))).scalars())
        by_symbol: dict[str, Target] = {}
        by_uniprot: dict[str, Target] = {}
        for tgt in existing_targets:
            if tgt.hgnc_symbol:
                by_symbol[tgt.hgnc_symbol.strip().upper()] = tgt
            if tgt.uniprot_accession:
                by_uniprot[tgt.uniprot_accession.strip().upper()] = tgt

        for rec in records:
            matched: Target | None = None
            for sym in rec.gene_names:
                matched = by_symbol.get(sym)
                if matched is not None:
                    break
            if matched is None:
                for acc in rec.uniprot_ids:
                    matched = by_uniprot.get(acc)
                    if matched is not None:
                        break

            payload = _ttd_meta_payload(rec)
            if matched is not None:
                summary.targets_matched += 1
                if not matched.name and rec.target_name:
                    matched.name = rec.target_name[:255]
                if not matched.gene_family and rec.biochemical_class:
                    matched.gene_family = rec.biochemical_class[:128]
                if not matched.uniprot_accession and rec.uniprot_ids:
                    matched.uniprot_accession = rec.uniprot_ids[0][:64]
                existing_meta = (
                    dict(matched.extra_meta) if isinstance(matched.extra_meta, dict) else {}
                )
                existing_meta["ttd"] = payload
                matched.extra_meta = existing_meta
                summary.targets_updated += 1
                continue

            if create_missing and rec.gene_names:
                primary_sym = rec.gene_names[0][:64]
                if primary_sym in by_symbol:
                    continue
                new_tgt = Target(
                    hgnc_symbol=primary_sym,
                    name=rec.target_name[:255] if rec.target_name else None,
                    uniprot_accession=rec.uniprot_ids[0][:64] if rec.uniprot_ids else None,
                    gene_family=rec.biochemical_class[:128] if rec.biochemical_class else None,
                    extra_meta={"ttd": payload},
                )
                session.add(new_tgt)
                by_symbol[primary_sym] = new_tgt
                if new_tgt.uniprot_accession:
                    by_uniprot[new_tgt.uniprot_accession] = new_tgt
                summary.targets_created += 1
            else:
                summary.targets_unmatched += 1

        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.records_fetched = summary.records_parsed
            run.records_inserted = summary.targets_created
            run.records_updated = summary.targets_updated
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            source = await session.get(DataSource, source_id)
            if source is not None:
                source.last_synced_at = run.started_at
        await session.commit()

    emit(
        f"TTD import complete: parsed={summary.records_parsed} "
        f"matched={summary.targets_matched} updated={summary.targets_updated} "
        f"created={summary.targets_created} unmatched={summary.targets_unmatched}"
    )
    return summary
