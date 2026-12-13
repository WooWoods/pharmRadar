"""Stage 3 Batch 1 offline high-value bilingual backfill script (idempotent).

Steps:
  3.1  SQL zero-cost same-language prefill (rd_event.en_title, evidence_doc.en_title)
  3.2  Import authoritative INN glossary + salt rules into drug.zh_name & rebuild drug_fts
  3.3  Import curated data_source_en_map.json + export/import high-value batches
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

# Ensure `src` is importable when invoked as `python scripts/backfill_bilingual_batch1.py`
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from src import orm  # noqa: E402, F401
from src.approvals.models import RegulatoryApproval  # noqa: E402
from src.database import SessionFactory, engine  # noqa: E402
from src.drugs.models import Organization  # noqa: E402
from src.ingestion.models import DataSource  # noqa: E402
from src.intelligence.models import EvidenceDoc, RdEvent  # noqa: E402
from src.intelligence.translator import (  # noqa: E402
    GlossaryMatcher,
    I18nSource,
    can_overwrite_field,
    has_cjk,
    match_and_fill_drug_zh_names,
    with_i18n_source,
)

_DATA_SOURCE_MAP_PATH = _BACKEND_DIR / "data" / "glossary" / "data_source_en_map.json"


async def run_step_3_1(session: AsyncSession, *, dry_run: bool = False) -> dict[str, int]:
    """Copy English-source titles into en_title when no CJK characters are present."""
    ev_updated = 0
    doc_updated = 0

    events = list(
        (
            await session.execute(
                select(RdEvent).where(
                    (RdEvent.en_title.is_(None)) | (RdEvent.en_title == "")
                )
            )
        ).scalars()
    )
    for ev in events:
        if not ev.title or has_cjk(ev.title):
            continue
        if not can_overwrite_field(ev.extra_meta, "en_title", I18nSource.SAME_LANG):
            continue
        if not dry_run:
            ev.en_title = ev.title
            ev.extra_meta = with_i18n_source(ev.extra_meta, "en_title", I18nSource.SAME_LANG)
        ev_updated += 1

    docs = list(
        (
            await session.execute(
                select(EvidenceDoc).where(
                    (EvidenceDoc.en_title.is_(None)) | (EvidenceDoc.en_title == "")
                )
            )
        ).scalars()
    )
    for doc in docs:
        if not doc.title or has_cjk(doc.title):
            continue
        if not can_overwrite_field(doc.extra_meta, "en_title", I18nSource.SAME_LANG):
            continue
        if not dry_run:
            doc.en_title = doc.title
            doc.extra_meta = with_i18n_source(doc.extra_meta, "en_title", I18nSource.SAME_LANG)
        doc_updated += 1

    if not dry_run and (ev_updated > 0 or doc_updated > 0):
        await session.commit()

    return {"rd_event_en_title": ev_updated, "evidence_doc_en_title": doc_updated}


async def rebuild_fts_indexes(session: AsyncSession, tables: tuple[str, ...]) -> None:
    """Rebuild SQLite FTS5 indexes cleanly."""
    for fts_table in tables:
        await session.execute(text(f"INSERT INTO {fts_table}({fts_table}) VALUES('rebuild');"))
    await session.commit()


async def run_step_3_2(session: AsyncSession, *, dry_run: bool = False) -> dict[str, int]:
    """Import inn_zh_map.csv + salt rules into drug.zh_name and rebuild drug_fts."""
    matcher = GlossaryMatcher()
    stats = await match_and_fill_drug_zh_names(session, matcher, dry_run=dry_run)
    if not dry_run:
        await rebuild_fts_indexes(session, ("drug_fts",))
    return stats


async def run_step_3_3_sources(
    session: AsyncSession,
    *,
    map_path: Path = _DATA_SOURCE_MAP_PATH,
    dry_run: bool = False,
) -> dict[str, int]:
    """Fill data_source.en_name / en_category / en_description from curated JSON."""
    raw_json = await asyncio.to_thread(map_path.read_text, encoding="utf-8")
    mapping: dict[str, dict[str, str]] = json.loads(raw_json)
    sources = list((await session.execute(select(DataSource))).scalars())
    updated = 0
    for src in sources:
        entry = mapping.get(src.code)
        if not entry:
            continue
        changed = False
        for field in ("en_name", "en_category", "en_description"):
            val = entry.get(field)
            if not val:
                continue
            if not can_overwrite_field(src.extra_meta, field, I18nSource.CURATED_INN):
                continue
            if getattr(src, field) != val:
                if not dry_run:
                    setattr(src, field, val)
                    src.extra_meta = with_i18n_source(
                        src.extra_meta, field, I18nSource.CURATED_INN
                    )
                changed = True
        if changed:
            updated += 1
    if not dry_run and updated > 0:
        await session.commit()
    return {"data_source_updated": updated, "total": len(sources)}


async def export_high_value_batch(session: AsyncSession, out_path: Path) -> dict[str, int]:
    """Export top-500 orgs, deduplicated approval indications, and P0/P1 events for curation."""
    orgs = list(
        (
            await session.execute(
                select(Organization)
                .where((Organization.zh_name.is_(None)) | (Organization.zh_name == ""))
                .order_by(Organization.id)
                .limit(500)
            )
        ).scalars()
    )
    approvals = list(
        (
            await session.execute(
                select(RegulatoryApproval).where(
                    RegulatoryApproval.indication_summary.is_not(None),
                    (RegulatoryApproval.zh_indication_summary.is_(None))
                    | (RegulatoryApproval.zh_indication_summary == ""),
                )
            )
        ).scalars()
    )
    unique_indications = sorted(
        {a.indication_summary.strip() for a in approvals if a.indication_summary}
    )
    events = list(
        (
            await session.execute(
                select(RdEvent)
                .where(
                    RdEvent.severity.in_(["P0", "P1"]),
                    (RdEvent.en_title.is_(None)) | (RdEvent.en_title == ""),
                )
                .order_by(RdEvent.id.desc())
                .limit(2000)
            )
        ).scalars()
    )

    payload: dict[str, Any] = {
        "organizations": [{"id": o.id, "name": o.name, "zh_name": ""} for o in orgs],
        "approval_indications": [
            {"indication_summary": text_val, "zh_indication_summary": ""}
            for text_val in unique_indications
        ],
        "rd_events": [
            {
                "id": e.id,
                "title": e.title,
                "zh_title": e.zh_title,
                "zh_summary": e.zh_summary,
                "en_title": e.en_title or "",
                "en_summary": e.en_summary or "",
            }
            for e in events
        ],
    }
    def _write_payload() -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    await asyncio.to_thread(_write_payload)
    return {
        "organizations": len(orgs),
        "approval_indications": len(unique_indications),
        "rd_events": len(events),
    }


async def import_high_value_batch(
    session: AsyncSession,
    in_path: Path,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Import curated JSON batch back into organization, regulatory_approval, and rd_event."""
    raw_json = await asyncio.to_thread(in_path.read_text, encoding="utf-8")
    payload = json.loads(raw_json)
    counts = {"organizations": 0, "approvals": 0, "rd_events": 0}

    for item in payload.get("organizations", []):
        zh = (item.get("zh_name") or "").strip()
        if not zh:
            continue
        org = await session.get(Organization, int(item["id"]))
        if org and can_overwrite_field(org.extra_meta, "zh_name", I18nSource.CURATED_INN):
            if not dry_run:
                org.zh_name = zh
                org.extra_meta = with_i18n_source(
                    org.extra_meta, "zh_name", I18nSource.CURATED_INN
                )
            counts["organizations"] += 1

    indication_map = {
        (item.get("indication_summary") or "").strip(): (
            item.get("zh_indication_summary") or ""
        ).strip()
        for item in payload.get("approval_indications", [])
        if (item.get("zh_indication_summary") or "").strip()
    }
    if indication_map:
        approvals = list(
            (
                await session.execute(
                    select(RegulatoryApproval).where(
                        RegulatoryApproval.indication_summary.is_not(None)
                    )
                )
            ).scalars()
        )
        for app in approvals:
            key = (app.indication_summary or "").strip()
            zh_ind = indication_map.get(key)
            if not zh_ind:
                continue
            if can_overwrite_field(
                app.extra_meta, "zh_indication_summary", I18nSource.CURATED_INN
            ):
                if not dry_run:
                    app.zh_indication_summary = zh_ind
                    app.extra_meta = with_i18n_source(
                        app.extra_meta, "zh_indication_summary", I18nSource.CURATED_INN
                    )
                counts["approvals"] += 1

    for item in payload.get("rd_events", []):
        ev = await session.get(RdEvent, int(item["id"]))
        if ev is None:
            continue
        changed = False
        for field in ("en_title", "en_summary"):
            val = (item.get(field) or "").strip()
            if val and can_overwrite_field(ev.extra_meta, field, I18nSource.CURATED_INN):
                if not dry_run:
                    setattr(ev, field, val)
                    ev.extra_meta = with_i18n_source(
                        ev.extra_meta, field, I18nSource.CURATED_INN
                    )
                changed = True
        if changed:
            counts["rd_events"] += 1

    if not dry_run:
        await session.commit()
    return counts


async def main() -> None:
    parser = argparse.ArgumentParser(description="PharmRadar Stage 3 Batch 1 backfill")
    parser.add_argument(
        "--step",
        choices=["3.1", "3.2", "3.3", "all"],
        default="all",
        help="Which backfill step to run.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report counts without writing.")
    parser.add_argument("--export-batch", type=Path, help="Export offline curation batch JSON.")
    parser.add_argument("--import-batch", type=Path, help="Import curated batch JSON.")
    args = parser.parse_args()

    try:
        async with SessionFactory() as session:
            if args.export_batch:
                res = await export_high_value_batch(session, args.export_batch)
                print(f"Exported batch: {res}")
                return
            if args.import_batch:
                res = await import_high_value_batch(
                    session, args.import_batch, dry_run=args.dry_run
                )
                print(f"Imported batch (dry_run={args.dry_run}): {res}")
                return

            if args.step in ("3.1", "all"):
                res31 = await run_step_3_1(session, dry_run=args.dry_run)
                print(f"Step 3.1 (same-language prefill, dry_run={args.dry_run}): {res31}")
            if args.step in ("3.2", "all"):
                res32 = await run_step_3_2(session, dry_run=args.dry_run)
                print(f"Step 3.2 (INN + salt rules, dry_run={args.dry_run}): {res32}")
            if args.step in ("3.3", "all"):
                res33 = await run_step_3_3_sources(session, dry_run=args.dry_run)
                print(f"Step 3.3 (data_source en_*, dry_run={args.dry_run}): {res33}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
