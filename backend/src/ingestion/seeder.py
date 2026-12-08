from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier
from src.ingestion.models import DataSource


@dataclass(frozen=True, slots=True)
class SourceSpec:
    """Whitelisted source mapping rule."""

    code: str
    tier: SourceTier
    collection_level: CollectionLevel
    is_enabled: bool


PUBLIC_DB_WHITELIST: dict[str, SourceSpec] = {
    "ClinicalTrials.gov": SourceSpec("clinicaltrials_gov", SourceTier.P0, CollectionLevel.L1, True),
    "PubMed / PMC": SourceSpec("pubmed_pmc", SourceTier.P0, CollectionLevel.L1, True),
    "ChEMBL": SourceSpec("chembl", SourceTier.P0, CollectionLevel.L1, True),
    "TTD (Therapeutic Target Database)": SourceSpec("ttd", SourceTier.P0, CollectionLevel.L3, True),
    "UniProt": SourceSpec("uniprot", SourceTier.P0, CollectionLevel.L1, True),
    "PubChem": SourceSpec("pubchem", SourceTier.P0, CollectionLevel.L1, True),
    "Europe PMC": SourceSpec("europe_pmc", SourceTier.P1, CollectionLevel.L1, False),
    "TCGA (The Cancer Genome Atlas)": SourceSpec("tcga", SourceTier.P1, CollectionLevel.L1, False),
    "CCLE (Cancer Cell Line Encyclopedia)": SourceSpec(
        "ccle_depmap", SourceTier.P1, CollectionLevel.L2, False
    ),
    "COSMIC": SourceSpec("cosmic", SourceTier.P1, CollectionLevel.L2, False),
    "ClinVar": SourceSpec("clinvar", SourceTier.P1, CollectionLevel.L1, False),
    "IEDB (Immune Epitope Database)": SourceSpec("iedb", SourceTier.P1, CollectionLevel.L1, False),
    "Reactome": SourceSpec("reactome", SourceTier.P1, CollectionLevel.L1, False),
    "AlphaFold DB": SourceSpec("alphafold_db", SourceTier.P1, CollectionLevel.L1, False),
}

WECHAT_WHITELIST: dict[str, SourceSpec] = {
    "医厦(PharmaCube)": SourceSpec("wechat_pharmacube", SourceTier.T1, CollectionLevel.L4, False),
    "摩熵医药": SourceSpec("wechat_pharnexcloud", SourceTier.T1, CollectionLevel.L4, False),
    "PharmaDJ (药渡)": SourceSpec("wechat_pharmadj", SourceTier.T1, CollectionLevel.L4, False),
    "研发客": SourceSpec("wechat_yanfake", SourceTier.T1, CollectionLevel.L4, False),
    "氨基观察": SourceSpec("wechat_amino", SourceTier.T1, CollectionLevel.L4, False),
    "即刻药闻": SourceSpec("wechat_jikeyao", SourceTier.T1, CollectionLevel.L4, False),
    "药明康德": SourceSpec("wechat_wuxiapptec", SourceTier.T1, CollectionLevel.L4, False),
    "菠萝因子": SourceSpec("wechat_pineapple", SourceTier.T1, CollectionLevel.L4, False),
    "细胞 therapy": SourceSpec("wechat_cell_therapy", SourceTier.T1, CollectionLevel.L4, False),
    "The Lancet 新英格兰医学杂志": SourceSpec(
        "wechat_nejm_frontiers", SourceTier.T1, CollectionLevel.L4, False
    ),
    "柳叶刀TheLancet": SourceSpec("wechat_lancet", SourceTier.T1, CollectionLevel.L4, False),
    "BioArt": SourceSpec("wechat_bioart", SourceTier.T1, CollectionLevel.L4, False),
    "奇点网": SourceSpec("wechat_geekheal", SourceTier.T2, CollectionLevel.L4, False),
    "学术经纬": SourceSpec("wechat_academic_latlong", SourceTier.T2, CollectionLevel.L4, False),
    "Nature Portfolio": SourceSpec(
        "wechat_nature_portfolio", SourceTier.T2, CollectionLevel.L4, False
    ),
    "Cell Press细胞科学": SourceSpec("wechat_cell_press", SourceTier.T2, CollectionLevel.L4, False),
    "智药局": SourceSpec("wechat_zhiyaoju", SourceTier.T2, CollectionLevel.L4, False),
    "医脉通": SourceSpec("wechat_medlive", SourceTier.T2, CollectionLevel.L4, False),
}

BUILTIN_OFFICIAL_SOURCES: list[dict[str, Any]] = [
    {
        "code": "openfda_drugsfda",
        "name": "openFDA Drugs@FDA",
        "category": "监管审批",
        "source_kind": SourceKind.REGULATORY,
        "collection_level": CollectionLevel.L1,
        "tier": SourceTier.P0,
        "operator": "美国 FDA",
        "url": "https://api.fda.gov/drug/drugsfda.json",
        "access_policy": "完全公开 (REST API)",
        "description": "FDA 抗癌药获批上市、适应症扩展与说明书变更官方接口",
        "is_enabled": True,
        "extra_meta": {"origin": "builtin"},
    },
    {
        "code": "sec_edgar",
        "name": "SEC EDGAR",
        "category": "企业公开披露",
        "source_kind": SourceKind.DISCLOSURE,
        "collection_level": CollectionLevel.L1,
        "tier": SourceTier.P0,
        "operator": "美国 SEC",
        "url": "https://data.sec.gov/",
        "access_policy": "完全公开 (需规范邮箱 User-Agent)",
        "description": "美股肿瘤 Biotech 8-K/10-Q/10-K 临床试验与管线变动官方披露",
        "is_enabled": True,
        "extra_meta": {"origin": "builtin"},
    },
    {
        "code": "fda_orange_book",
        "name": "FDA Orange Book",
        "category": "医药专利与独占期",
        "source_kind": SourceKind.REGULATORY,
        "collection_level": CollectionLevel.L2,
        "tier": SourceTier.P1,
        "operator": "美国 FDA",
        "url": "https://download.open.fda.gov/drug/orangebook/drug-orangebook-0001-of-0001.json.zip",
        "access_policy": "完全公开 (Bulk JSON)",
        "description": "FDA 橙皮书小分子药物核心专利到期日与市场独占期官方月度包",
        "is_enabled": False,
        "extra_meta": {"origin": "builtin"},
    },
    {
        "code": "who_ictrp",
        "name": "WHO ICTRP",
        "category": "多国临床注册聚合",
        "source_kind": SourceKind.REGULATORY,
        "collection_level": CollectionLevel.L2,
        "tier": SourceTier.P1,
        "operator": "世界卫生组织 WHO",
        "url": "https://trialsearch.who.int/",
        "access_policy": "公开快照导出 (XML/CSV)",
        "description": "聚合全球多国一级临床注册平台（含中国 ChiCTR、欧盟等）",
        "is_enabled": True,
        "extra_meta": {"origin": "builtin"},
    },
    {
        "code": "ema_medicines",
        "name": "EMA Medicines Data",
        "category": "监管审批",
        "source_kind": SourceKind.REGULATORY,
        "collection_level": CollectionLevel.L2,
        "tier": SourceTier.P0,
        "operator": "欧洲药品管理局 EMA",
        "url": "https://www.ema.europa.eu/en/medicines/download-medicine-data",
        "access_policy": "完全公开 (每日 JSON/Excel)",
        "description": "欧盟人用药品授权、孤儿药认定与 EPAR 结构化数据",
        "is_enabled": True,
        "extra_meta": {"origin": "builtin"},
    },
]


@dataclass(slots=True)
class SeedReport:
    """Summary of curated data source seeding."""

    inserted: int = 0
    updated: int = 0
    total: int = 0
    by_tier: dict[str, int] | None = None


def _clean_cell(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _parse_excel_sources(excel_path: Path) -> list[dict[str, Any]]:
    """Read curated public DB and WeChat sources from the Excel workbook."""
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    wb = openpyxl.load_workbook(excel_path, data_only=True)
    records: list[dict[str, Any]] = []
    try:
        db_sheet = wb["公共数据库1"]
        for row in list(db_sheet.iter_rows(values_only=True))[1:]:
            if not any(row):
                continue
            name = _clean_cell(row[2])
            spec = PUBLIC_DB_WHITELIST.get(name)
            if spec is None:
                continue
            records.append(
                {
                    "code": spec.code,
                    "name": name,
                    "category": _clean_cell(row[1]),
                    "source_kind": SourceKind.PUBLIC_DB,
                    "collection_level": spec.collection_level,
                    "tier": spec.tier,
                    "operator": _clean_cell(row[3]),
                    "url": _clean_cell(row[4]),
                    "access_policy": _clean_cell(row[5]),
                    "description": _clean_cell(row[6]),
                    "is_enabled": spec.is_enabled,
                    "extra_meta": {"origin": "excel_public_db", "excel_seq": row[0]},
                }
            )

        mp_sheet = wb["公众号1"]
        for row in list(mp_sheet.iter_rows(values_only=True))[1:]:
            if not any(row):
                continue
            name = _clean_cell(row[1])
            spec = WECHAT_WHITELIST.get(name)
            if spec is None:
                continue
            records.append(
                {
                    "code": spec.code,
                    "name": name,
                    "category": "行业资讯与公众号",
                    "source_kind": SourceKind.WECHAT_MP,
                    "collection_level": spec.collection_level,
                    "tier": spec.tier,
                    "operator": _clean_cell(row[2]),
                    "url": None,
                    "access_policy": "HITL 人工投喂 / 标准 RSS",
                    "description": _clean_cell(row[5]),
                    "is_enabled": spec.is_enabled,
                    "extra_meta": {
                        "origin": "excel_wechat_mp",
                        "excel_seq": row[0],
                        "video_channel": _clean_cell(row[3]),
                        "region": _clean_cell(row[4]),
                    },
                }
            )
    finally:
        wb.close()

    return records


async def seed_sources_from_excel(session: AsyncSession, excel_path: Path) -> SeedReport:
    """Idempotently upsert whitelisted Excel sources and built-in official L1/L2 sources."""
    parsed_records = _parse_excel_sources(excel_path) + BUILTIN_OFFICIAL_SOURCES

    existing_rows = list((await session.execute(select(DataSource))).scalars())
    existing_by_code = {row.code: row for row in existing_rows}

    inserted = 0
    updated = 0

    for item in parsed_records:
        existing = existing_by_code.get(item["code"])
        if existing is None:
            session.add(DataSource(**item))
            inserted += 1
            continue

        changed = False
        for field in (
            "name",
            "category",
            "source_kind",
            "collection_level",
            "tier",
            "operator",
            "url",
            "access_policy",
            "description",
            "is_enabled",
            "extra_meta",
        ):
            new_val = item[field]
            old_val = getattr(existing, field)
            if str(old_val) != str(new_val) and old_val != new_val:
                setattr(existing, field, new_val)
                changed = True
        if changed:
            updated += 1

    await session.commit()

    all_rows = list((await session.execute(select(DataSource))).scalars())
    by_tier: dict[str, int] = {}
    for row in all_rows:
        by_tier[row.tier] = by_tier.get(row.tier, 0) + 1

    return SeedReport(
        inserted=inserted,
        updated=updated,
        total=len(all_rows),
        by_tier=by_tier,
    )
