"""Build and verify the core INN English-to-Chinese drug glossary."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
from pathlib import Path

import openpyxl

BACKEND_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BACKEND_DIR / "data" / "pharm_intelligence.db"
GLOSSARY_DIR = BACKEND_DIR / "data" / "glossary"
RAW_DIR = GLOSSARY_DIR / "raw"

NMPA_IMPORTED_PATH = RAW_DIR / "nmpa_imported_drugs.xlsx"
NMPA_DOMESTIC_PATH = RAW_DIR / "nmpa_domestic_drugs.xlsx"
YUANYANYAO_CSV_PATH = RAW_DIR / "yuanyanyao_drugs.csv"

NMPA_ZH_NAMES_PATH = GLOSSARY_DIR / "nmpa_zh_names.txt"
INN_ZH_MAP_PATH = GLOSSARY_DIR / "inn_zh_map.csv"

CSV_HEADERS = [
    "en_name",
    "base_inn",
    "salt_en",
    "zh_name",
    "source",
    "nmpa_verified",
    "highest_phase",
    "trial_count",
    "notes",
]

PHASE_PRIORITY: dict[str, int] = {
    "APPROVED": 1,
    "PHASE4": 2,
    "PHASE3": 3,
    "PHASE2/PHASE3": 4,
}

ZH_DOSAGE_SUFFIXES: tuple[str, ...] = tuple(
    sorted(
        [
            "注射用浓溶液",
            "注射用冻干粉针",
            "注射用无菌粉末",
            "冻干粉针剂",
            "皮下注射液",
            "静脉注射液",
            "肠溶微丸胶囊",
            "缓释微丸胶囊",
            "口腔崩解片",
            "吸入粉雾剂",
            "干混悬剂",
            "口服溶液",
            "口服混悬液",
            "膜衣片",
            "薄膜衣片",
            "糖衣片",
            "分散片",
            "肠溶片",
            "缓释片",
            "控释片",
            "咀嚼片",
            "含片",
            "泡腾片",
            "软胶囊",
            "硬胶囊",
            "肠溶胶囊",
            "缓释胶囊",
            "注射液",
            "注射剂",
            "滴眼液",
            "滴鼻液",
            "眼膏",
            "乳膏",
            "软膏",
            "凝胶",
            "贴剂",
            "喷雾剂",
            "气雾剂",
            "粉雾剂",
            "颗粒",
            "胶囊",
            "片",
            "散",
            "丸",
            "膏",
            "液",
        ],
        key=len,
        reverse=True,
    )
)

EN_DOSAGE_SUFFIXES: tuple[str, ...] = tuple(
    sorted(
        [
            "Dispersible Tablets",
            "Film-Coated Tablets",
            "Extended-Release Tablets",
            "Sustained-Release Tablets",
            "Chewable Tablets",
            "Tablets",
            "Hard Capsules",
            "Soft Capsules",
            "Capsules",
            "Concentrate for Solution for Infusion",
            "Solution for Injection",
            "Powder for Concentrate for Solution for Infusion",
            "For Injection",
            "Injection",
            "Oral Solution",
            "Inhalation Powder",
            "Oral Suspension",
            "Eye Drops",
            "Cream",
            "Gel",
            "Ointment",
        ],
        key=len,
        reverse=True,
    )
)

# (salt_en_lower, prefix_zh, suffix_zh)
SALT_ZH_RULES: dict[str, tuple[str, str]] = {
    "dihydrochloride": ("二盐酸", ""),
    "hydrochloride": ("盐酸", ""),
    "disodium phosphate": ("", "磷酸二钠"),
    "sodium phosphate": ("", "磷酸钠"),
    "phosphate": ("磷酸", ""),
    "disodium": ("", "二钠"),
    "sodium": ("", "钠"),
    "potassium": ("", "钾"),
    "calcium": ("", "钙"),
    "magnesium": ("", "镁"),
    "mesylate": ("甲磺酸", ""),
    "mesilate": ("甲磺酸", ""),
    "dimaleate": ("二马来酸", ""),
    "maleate": ("马来酸", ""),
    "tosylate": ("甲苯磺酸", ""),
    "tosilate": ("甲苯磺酸", ""),
    "besylate": ("苯磺酸", ""),
    "besilate": ("苯磺酸", ""),
    "hemifumarate": ("半富马酸", ""),
    "fumarate": ("富马酸", ""),
    "succinate": ("琥珀酸", ""),
    "tartrate": ("酒石酸", ""),
    "citrate": ("枸橼酸", ""),
    "acetate": ("醋酸", ""),
    "sulfate": ("硫酸", ""),
    "sulphate": ("硫酸", ""),
    "hydrobromide": ("氢溴酸", ""),
    "bromide": ("溴", ""),
    "chloride": ("氯", ""),
    "nitrate": ("硝酸", ""),
    "benzoate": ("苯甲酸", ""),
    "lactate": ("乳酸", ""),
    "malate": ("苹果酸", ""),
    "oxalate": ("草酸", ""),
    "gluconate": ("葡萄糖酸", ""),
    "tromethamine": ("", "氨丁三醇"),
    "meglumine": ("", "葡甲胺"),
    "liposomal": ("", "脂质体"),
    "liposome": ("", "脂质体"),
}

SALT_REGEX = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(SALT_ZH_RULES, key=len, reverse=True)) + r")\b",
    re.I,
)

ZH_SALT_PREFIXES: tuple[str, ...] = tuple(
    sorted(
        {p for p, _ in SALT_ZH_RULES.values() if p}
        | {
            "重酒石酸",
            "对甲苯磺酸",
            "甲苯磺酸",
            "硫酸氢",
            "富马酸",
            "枸橼酸",
            "柠檬酸",
            "氢氯化物",
            "盐酸",
            "甲磺酸",
            "马来酸",
            "苹果酸",
            "琥珀酸",
            "酒石酸",
            "磷酸",
            "硫酸",
            "醋酸",
            "乙酸",
        },
        key=len,
        reverse=True,
    )
)
ZH_SALT_SUFFIXES: tuple[str, ...] = tuple(
    sorted({s for _, s in SALT_ZH_RULES.values() if s} | {"脂质体", "微球", "钠", "钾", "钙", "镁"}, key=len, reverse=True)
)

CODE_RE = re.compile(
    r"^[A-Z0-9]{1,6}[-_ ][A-Z]?\d{2,}|^[A-Z]{2,5}\d{3,}|^\[?\d+[A-Za-z]+\]?",
    re.I,
)
DIRTY_RE = re.compile(
    r"(\+|/|±|×|,|\(|\)|\b(and|or|with|plus|vs\.?|versus|regimen|therapy|chemotherapy|"
    r"placebo|standard of care|soc|mg|mcg|ug|ml|m2|cycle|cycles|dose|arm|cohort|"
    r"biosimilar|mouth rinse|standard|control|observation|surgery|radiation|radiotherapy|"
    r"best supportive|physician|investigator)\b|\d+\s*(mg|g|ml|%|iu|ug|mcg))",
    re.I,
)
ZH_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def strip_zh_dosage(name: str) -> set[str]:
    """Return raw name and dosage-form-stripped Chinese variants."""
    cleaned = re.sub(r"[（(][^）)]*[）)]", "", name).strip()
    variants: set[str] = set()
    if not cleaned:
        return variants
    variants.add(cleaned)

    base = cleaned
    changed = True
    while changed:
        changed = False
        for suf in ZH_DOSAGE_SUFFIXES:
            if base.endswith(suf) and len(base) > len(suf) + 1:
                base = base[: -len(suf)].strip()
                variants.add(base)
                changed = True
                break

    for prefix in ("注射用", "复方"):
        if base.startswith(prefix) and len(base) > len(prefix) + 1:
            variants.add(base[len(prefix) :].strip())
    if cleaned.startswith("注射用") and len(cleaned) > 4:
        variants.add(cleaned[3:].strip())
    return {v for v in variants if v and ZH_CHAR_RE.search(v)}


def strip_zh_salt(zh_name: str) -> str:
    """Strip common Chinese salt prefixes/suffixes for base INN lookup."""
    s = zh_name.strip()
    for pref in ZH_SALT_PREFIXES:
        if s.startswith(pref) and len(s) > len(pref) + 1:
            s = s[len(pref) :].strip()
            break
    for suf in ZH_SALT_SUFFIXES:
        if s.endswith(suf) and len(s) > len(suf) + 1:
            s = s[: -len(suf)].strip()
            break
    return s


def extract_nmpa_zh_names() -> set[str]:
    """Extract normalized Chinese generic names from NMPA imported and domestic Excel files."""
    names: set[str] = set()
    specs = [
        (NMPA_IMPORTED_PATH, "进口"),
        (NMPA_DOMESTIC_PATH, "国产"),
    ]
    for path, sheet_name in specs:
        if not path.exists():
            continue
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet_name]
        rows_iter = ws.iter_rows(values_only=True)
        _title_row = next(rows_iter, None)
        header_row = next(rows_iter, None)
        if not header_row:
            wb.close()
            continue
        headers = [str(h).strip() if h is not None else "" for h in header_row]
        try:
            prod_idx = headers.index("产品名称")
        except ValueError:
            prod_idx = 2
        for row in rows_iter:
            if not row or len(row) <= prod_idx:
                continue
            val = row[prod_idx]
            if val is None:
                continue
            text = str(val).strip()
            if text:
                names.update(strip_zh_dosage(text))
        wb.close()

    GLOSSARY_DIR.mkdir(parents=True, exist_ok=True)
    NMPA_ZH_NAMES_PATH.write_text("\n".join(sorted(names)) + "\n", encoding="utf-8")
    return names


def load_nmpa_zh_names() -> set[str]:
    """Load cached NMPA Chinese names, extracting if missing."""
    if NMPA_ZH_NAMES_PATH.exists():
        lines = NMPA_ZH_NAMES_PATH.read_text(encoding="utf-8").splitlines()
        if lines:
            return {ln.strip() for ln in lines if ln.strip()}
    return extract_nmpa_zh_names()


def strip_en_dosage(name: str) -> str:
    """Strip English dosage-form suffixes from productNameEn."""
    s = re.sub(r"\s+", " ", name).strip()
    changed = True
    while changed:
        changed = False
        for suf in EN_DOSAGE_SUFFIXES:
            if s.lower().endswith(" " + suf.lower()) and len(s) > len(suf) + 2:
                s = s[: -(len(suf) + 1)].strip(" ,;-")
                changed = True
                break
    return s


def split_base_and_salt(en_name: str) -> tuple[str, str]:
    """Extract (base_inn_lower, salt_en_lower) from an English drug name."""
    matches = [m.group(1).lower() for m in SALT_REGEX.finditer(en_name)]
    base = SALT_REGEX.sub("", en_name)
    base = re.sub(r"\s+", " ", base).strip(" ,;-/").lower()
    salt_str = " ".join(matches)
    return base, salt_str


def compose_zh_with_salt(base_zh: str, salt_en: str) -> str:
    """Compose a Chinese salt name from base_zh and salt_en."""
    if not base_zh or not salt_en:
        return base_zh
    tokens = salt_en.lower().split()
    result = base_zh
    # Try full phrase first, then individual tokens
    if salt_en.lower() in SALT_ZH_RULES:
        pref, suf = SALT_ZH_RULES[salt_en.lower()]
        if pref and not result.startswith(pref):
            result = pref + result
        if suf and not result.endswith(suf):
            result = result + suf
        return result
    for tok in tokens:
        if tok in SALT_ZH_RULES:
            pref, suf = SALT_ZH_RULES[tok]
            if pref and not result.startswith(pref):
                result = pref + result
            if suf and not result.endswith(suf):
                result = result + suf
    return result


def load_yuanyanyao_seeds() -> dict[str, str]:
    """Load English -> Chinese generic name seeds from yuanyanyao_drugs.csv."""
    seeds: dict[str, str] = {}
    if not YUANYANYAO_CSV_PATH.exists():
        return seeds
    with YUANYANYAO_CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            zh = (row.get("genericName") or "").strip()
            en_prod = (row.get("productNameEn") or "").strip()
            if not zh or not en_prod or "/" in zh or "/" in en_prod:
                continue
            en_clean = strip_en_dosage(en_prod)
            if en_clean:
                seeds.setdefault(en_clean.lower(), zh)
                base, _ = split_base_and_salt(en_clean)
                if base:
                    # Only map base if zh doesn't already start with salt prefix
                    base_zh = strip_zh_salt(zh)
                    seeds.setdefault(base, base_zh or zh)
    return seeds


def is_clean_single_agent(name: str) -> bool:
    """Return True if name looks like a clean single-agent generic drug name."""
    s = name.strip()
    if not s or len(s) > 45 or len(s.split()) > 3:
        return False
    if ZH_CHAR_RE.search(s):
        return False
    if CODE_RE.search(s) or DIRTY_RE.search(s):
        return False
    return True


def build_nmpa_lookup(nmpa_names: set[str]) -> set[str]:
    """Expand NMPA names with salt-stripped base INN names for verification."""
    expanded = set(nmpa_names)
    for n in nmpa_names:
        base = strip_zh_salt(n)
        if base:
            expanded.add(base)
    return expanded


def is_nmpa_verified(zh_name: str, nmpa_lookup: set[str]) -> bool:
    """Check whether zh_name or its salt-stripped base appears in NMPA catalog."""
    if not zh_name:
        return False
    if zh_name in nmpa_lookup:
        return True
    stripped = strip_zh_salt(zh_name)
    return bool(stripped and stripped in nmpa_lookup)


def export_glossary() -> None:
    """Extract NMPA names, query core DB drugs, pre-fill seeds, and write CSV."""
    nmpa_names = extract_nmpa_zh_names()
    nmpa_lookup = build_nmpa_lookup(nmpa_names)
    print(f"Extracted {len(nmpa_names)} unique normalized NMPA Chinese names -> {NMPA_ZH_NAMES_PATH}")

    seeds = load_yuanyanyao_seeds()
    print(f"Loaded {len(seeds)} Yuanyanyao seed entries")

    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    db_rows = cur.execute(
        """
        SELECT d.canonical_name, d.inn_name, d.highest_phase, COUNT(td.id) AS trial_count
        FROM drug d
        LEFT JOIN trial_drug td ON td.drug_id = d.id
        WHERE d.highest_phase IN ('APPROVED', 'PHASE4', 'PHASE3', 'PHASE2/PHASE3')
        GROUP BY d.id
        """
    ).fetchall()
    con.close()

    dedup: dict[str, dict[str, object]] = {}
    for cname, inn, phase, tcount in db_rows:
        s = (cname or "").strip()
        if not is_clean_single_agent(s):
            continue
        key = s.lower()
        prio = PHASE_PRIORITY.get(phase, 99)
        if key not in dedup:
            dedup[key] = {
                "en_name": s,
                "inn_name": (inn or "").strip(),
                "highest_phase": phase,
                "prio": prio,
                "trial_count": int(tcount or 0),
            }
        else:
            dedup[key]["trial_count"] = int(dedup[key]["trial_count"]) + int(tcount or 0)
            if prio < int(dedup[key]["prio"]):
                dedup[key]["highest_phase"] = phase
                dedup[key]["prio"] = prio

    # Preserve existing curated rows if CSV already exists
    existing: dict[str, dict[str, str]] = {}
    if INN_ZH_MAP_PATH.exists():
        with INN_ZH_MAP_PATH.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                existing[(r.get("en_name") or "").strip().lower()] = r

    out_rows: list[dict[str, str]] = []
    for key, info in dedup.items():
        en_name = str(info["en_name"])
        base_inn, salt_en = split_base_and_salt(en_name)
        if not base_inn:
            base_inn = key

        prev = existing.get(key, {})
        zh_name = (prev.get("zh_name") or "").strip()
        source = (prev.get("source") or "").strip()
        notes = (prev.get("notes") or "").strip()

        if not zh_name:
            if key in seeds:
                zh_name = seeds[key]
                source = "YUANYANYAO_NMPA"
            elif base_inn in seeds:
                zh_name = compose_zh_with_salt(seeds[base_inn], salt_en) if salt_en else seeds[base_inn]
                source = "YUANYANYAO_NMPA"

        verified = "true" if (zh_name and is_nmpa_verified(zh_name, nmpa_lookup)) else ("false" if zh_name else "")
        out_rows.append(
            {
                "en_name": en_name,
                "base_inn": base_inn,
                "salt_en": salt_en,
                "zh_name": zh_name,
                "source": source,
                "nmpa_verified": verified,
                "highest_phase": str(info["highest_phase"]),
                "trial_count": str(info["trial_count"]),
                "notes": notes,
            }
        )

    out_rows.sort(
        key=lambda r: (
            PHASE_PRIORITY.get(r["highest_phase"], 99),
            -int(r["trial_count"]),
            r["en_name"].lower(),
        )
    )

    GLOSSARY_DIR.mkdir(parents=True, exist_ok=True)
    with INN_ZH_MAP_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(out_rows)

    print(f"Exported {len(out_rows)} core drugs -> {INN_ZH_MAP_PATH}")
    print_stats(out_rows)


def verify_glossary() -> None:
    """Propagate base_inn salts, cross-check against NMPA, and print summary stats."""
    if not INN_ZH_MAP_PATH.exists():
        raise FileNotFoundError(f"Missing {INN_ZH_MAP_PATH}; run --export first.")

    nmpa_names = load_nmpa_zh_names()
    nmpa_lookup = build_nmpa_lookup(nmpa_names)
    with INN_ZH_MAP_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    # Build base_inn -> zh_name lookup from verified/curated entries
    base_to_zh: dict[str, str] = {}
    for r in rows:
        zh = (r.get("zh_name") or "").strip()
        base = (r.get("base_inn") or "").strip().lower()
        salt = (r.get("salt_en") or "").strip()
        if zh and base:
            if not salt:
                base_to_zh.setdefault(base, zh)
            else:
                stripped = strip_zh_salt(zh)
                if stripped:
                    base_to_zh.setdefault(base, stripped)

    composed_count = 0
    for r in rows:
        zh = (r.get("zh_name") or "").strip()
        base = (r.get("base_inn") or "").strip().lower()
        salt = (r.get("salt_en") or "").strip()
        if not zh and base in base_to_zh and salt:
            r["zh_name"] = compose_zh_with_salt(base_to_zh[base], salt)
            r["source"] = "SALT_COMPOSED"
            composed_count += 1
            zh = r["zh_name"]

        if zh:
            r["nmpa_verified"] = "true" if is_nmpa_verified(zh, nmpa_lookup) else "false"
        else:
            r["nmpa_verified"] = ""

    with INN_ZH_MAP_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Salt-composed {composed_count} entries. Verification complete.")
    print_stats(rows)


def print_stats(rows: list[dict[str, str]]) -> None:
    """Print phase and source breakdown."""
    total = len(rows)
    filled = sum(1 for r in rows if (r.get("zh_name") or "").strip())
    verified = sum(1 for r in rows if r.get("nmpa_verified") == "true")
    pending = total - filled
    print(f"Summary: total={total}, filled={filled}, nmpa_verified={verified}, pending={pending}")

    by_phase: dict[str, dict[str, int]] = {}
    for r in rows:
        ph = r.get("highest_phase") or "UNKNOWN"
        st = by_phase.setdefault(ph, {"total": 0, "filled": 0, "verified": 0})
        st["total"] += 1
        if (r.get("zh_name") or "").strip():
            st["filled"] += 1
        if r.get("nmpa_verified") == "true":
            st["verified"] += 1
    for ph in ("APPROVED", "PHASE4", "PHASE3", "PHASE2/PHASE3"):
        if ph in by_phase:
            st = by_phase[ph]
            print(f"  {ph:14s}: total={st['total']:4d}, filled={st['filled']:4d}, nmpa_verified={st['verified']:4d}")

    by_source: dict[str, int] = {}
    for r in rows:
        src = (r.get("source") or "UNFILLED").strip() or "UNFILLED"
        by_source[src] = by_source.get(src, 0) + 1
    print("  By source:", by_source)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and verify INN English-Chinese glossary.")
    parser.add_argument("--export", action="store_true", help="Export core drugs and NMPA names.")
    parser.add_argument("--verify", action="store_true", help="Cross-verify and propagate salt names.")
    args = parser.parse_args()

    if not args.export and not args.verify:
        parser.print_help()
        return

    if args.export:
        export_glossary()
    if args.verify:
        verify_glossary()


if __name__ == "__main__":
    main()
