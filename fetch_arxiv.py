#!/usr/bin/env python3
"""
arXiv API 论文抓取脚本
从硬编码的查询 URL 列表抓取，解析 Atom XML 格式，输出到 data/daily/YYYY-MM-DD_arxiv.json
抓取范围：衰老时钟、生物年龄、表观遗传时钟等相关领域
"""

import json
import time
import datetime
import logging
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

# ──────────────────────────── 配置区 ──────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DAILY_DIR = DATA_DIR / "daily"
# 默认查询 URL
DEFAULT_QUERY_URLS = [
    "https://export.arxiv.org/api/query?search_query=ti%3A%22aging+clock%22+OR+abs%3A%22aging+clock%22+OR+%28ti%3A%22age+clock%22+OR+abs%3A%22age+clock%22%29&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22biological+age%22+OR+abs%3A%22biological+age%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22epigenetic+clock%22+OR+abs%3A%22epigenetic+clock%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22aging+biomarker%22+OR+abs%3A%22aging+biomarker%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22DNAm+clock%22+OR+abs%3A%22DNAm+clock%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22methylation+clock%22+OR+abs%3A%22methylation+clock%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22organ+aging%22+OR+abs%3A%22organ+aging%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22cellular+aging%22+OR+abs%3A%22cellular+aging%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22methylation+aging%22+OR+abs%3A%22methylation+aging%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22senescence+marker%22+OR+abs%3A%22senescence+marker%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22age+predictor%22+OR+abs%3A%22age+predictor%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22age+estimator%22+OR+abs%3A%22age+estimator%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22physiological+age%22+OR+abs%3A%22physiological+age%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22functional+age%22+OR+abs%3A%22functional+age%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22fitness+age%22+OR+abs%3A%22fitness+age%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22age-related+biomarker%22+OR+abs%3A%22age-related+biomarker%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
    "https://export.arxiv.org/api/query?search_query=ti%3A%22clock+of+aging%22+OR+abs%3A%22clock+of+aging%22&sortBy=lastUpdatedDate&sortOrder=descending&start=0&max_results=20",
]

# arXiv API 请求延迟（礼貌性）
REQUEST_DELAY = 3.0  # 秒

# ── 排除关键词（如果标题或摘要匹配任一关键词，排除该论文。
#    用于过滤 arXiv 搜索结果中的误匹配论文，如天文学（恒星年龄）、
#    植物学、材料科学等与生物衰老无关的领域）──
ARXIV_EXCLUDE_KEYWORDS = [
    # 天文学/天体物理（"age clock"/"age estimator" 误匹配恒星/星系年龄）
    "stellar",
    "star formation",
    "main-sequence",
    "brown dwarf",
    "exoplanet",
    "transiting exoplanet",
    "radial velocity",
    "light curve",
    "eclipsing binary",
    "solar-type",         # "solar-type stars"（太阳型恒星）
    "protoplanetary",
    "galactic",
    "galaxy",             # "galaxy"/"galaxies"（名词形式，补充形容词 "galactic"）
    "radio galaxy",       # 射电星系（先匹配长词）
    "globular cluster",
    "open cluster",
    "Milky Way",
    "asteroseismology",
    "helioseismology",    # 日震学（太阳的 asteroseismology）
    "astrometry",
    "photometry",
    "radio spectral index",     # 射电谱指数分析
    "isochrone",
    "metallicity",
    "Gaia DR",
    "TESS",
    "PLATO",              # ESA PLATO 空间望远镜（系外行星与星震学）
    "Kepler",
    "Hubble Space Telescope",
    "XMM-Newton",
    "Chandra X-ray",
    "coronal",
    "luminosity",
    "ROSAT",
    "MeerKAT",            # 南非射电望远镜阵列
    "VLA",                # Very Large Array（美国射电望远镜）
    "GMRT",               # Giant Metrewave Radio Telescope（印度射电望远镜）
    "BiSON network",              # Birmingham Solar Oscillations Network（日震学）
    "substellar",
    "supernova",
    "nebula",
    "cosmological",
    "redshift",
    "dark matter",
    "dark energy",
    # 地理空间/遥感（"age predictor"/"age estimator" 误匹配建筑物年龄估算）
    "GeoAI",             # 地理空间人工智能（建筑年龄估算）
    "geospatial",        # 地理空间分析
    "Google Earth",      # 谷歌地球影像
    "street view",       # 街景图像（建筑物属性推断）
    "rooftop",           # 建筑物屋顶（几何属性提取）
    # 植物学/农业
    "Arabidopsis",
    "plant",
    "crop",
    "rice",
    "wheat",
    "maize",
    "soybean",
    "photosynthesis",
    "chloroplast",
    # 水产/海洋
    "zebrafish",
    "Danio rerio",
    "fish",
    "coral",
    "aquaculture",
    # 地质/环境
    "soil",
    "sediment",
    "groundwater",
    "geological",
    "paleoclimate",
    # 材料科学
    "nanoparticle",
    "graphene",
    "polymer",
    "catalyst",
    # 动物
    "veterinary",
    "livestock",
    "poultry",
    "swine",
    "bovine",
    "ruminant",
]

# Atom XML 命名空间
ATOM_NS = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ──────────────────────────── HTTP 工具 ──────────────────────────────

def _get(url: str, retries=3, delay=5.0) -> bytes:
    """带重试的 HTTP GET"""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "meta-seubiomed/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception as exc:
            wait = delay * (attempt + 1)
            log.warning(f"请求失败 ({attempt+1}/{retries}): {exc}，等待 {wait:.1f}s 重试...")
            time.sleep(wait)
    raise RuntimeError(f"无法访问 {url}，已重试 {retries} 次")


# ──────────────────────────── XML 解析 ──────────────────────────────

def _get_text(elem, path, ns=ATOM_NS, default=""):
    """提取命名空间下的子元素文本"""
    node = elem.find(f"{{{ns}}}{path}")
    return (node.text or "").strip() if node is not None and node.text else default


def _parse_atom_xml(raw: bytes) -> list:
    """解析 arXiv Atom XML，返回论文记录列表"""
    # 处理 arXiv 返回的命名空间
    root = ET.fromstring(raw)

    # 确定命名空间映射
    ns = {"atom": ATOM_NS, "arxiv": ARXIV_NS}
    # 尝试从根元素自动检测
    if root.tag.startswith("{"):
        ns["atom"] = root.tag.split("}")[0][1:]

    entries = []
    for entry in root.findall(f"{{{ns['atom']}}}entry"):
        try:
            rec = _extract_entry(entry, ns)
            entries.append(rec)
        except Exception as exc:
            log.warning(f"解析 arXiv 条目出错: {exc}")
    return entries


def _extract_entry(entry, ns: dict) -> dict:
    """从单个 Atom <entry> 提取字段"""
    atom = ns["atom"]
    arxiv = ns["arxiv"]

    # arXiv ID：从 <id> 字段提取（格式：http://arxiv.org/abs/XXXX.XXXXXvN）
    id_url = _get_text(entry, "id", atom)
    arxiv_id = ""
    if id_url:
        # 提取 URL 末尾部分
        raw_id = id_url.split("/abs/")[-1] if "/abs/" in id_url else id_url.rsplit("/", 1)[-1]
        # 去除末尾版本号后缀（如 v1, v2, v3 等）
        if "v" in raw_id:
            idx = raw_id.rfind("v")
            if idx > 0 and raw_id[idx+1:].isdigit():
                arxiv_id = raw_id[:idx]
            else:
                arxiv_id = raw_id
        else:
            arxiv_id = raw_id

    # 标题
    title = _get_text(entry, "title", atom)
    # 清理换行和多余空格（arXiv 标题常含换行）
    title = " ".join(title.split())

    # 摘要
    abstract = _get_text(entry, "summary", atom)
    abstract = " ".join(abstract.split())

    # 发表日期
    published = _get_text(entry, "published", atom)
    pub_date = published[:10] if published else ""

    # 作者
    authors = []
    for auth in entry.findall(f"{{{atom}}}author"):
        name = _get_text(auth, "name", atom)
        if name:
            authors.append(name)
    author_str = "; ".join(authors[:10])
    if len(authors) > 10:
        author_str += " et al."

    # DOI（可能存在于 <link title="doi"> 中）
    doi = ""
    for link in entry.findall(f"{{{atom}}}link"):
        if link.get("title") == "doi":
            href = link.get("href", "")
            if "doi.org/" in href:
                doi = href.split("doi.org/")[-1]
            elif not doi:
                doi = href

    # 分类
    categories = []
    for cat in entry.findall(f"{{{atom}}}category"):
        cat_term = cat.get("term", "")
        if cat_term:
            categories.append(cat_term)

    # 主分类
    primary_cat = ""
    primary_node = entry.find(f"{{{arxiv}}}primary_category")
    if primary_node is not None:
        primary_cat = primary_node.get("term", "")

    # 期刊（arXiv 论文无期刊，填入分类或默认值）
    journal = primary_cat or (categories[0] if categories else "arXiv")

    return {
        "pmid":        arxiv_id,
        "source":      "arxiv",
        "title":       title,
        "doi":         doi,
        "journal":     journal,
        "pub_date":    pub_date,
        "authors":     author_str,
        "abstract":    abstract,
        "pub_types":   [],
        "article_type": "arXiv",
        "mesh_terms":  categories,
        "keywords":    [],
        # AI 摘要字段（由 summarize_papers.py 填写）
        "summary_zh":   "",
        "innovation":   "",
        "limitation":   "",
        "study_object": "",
        "disease":      "",
        "sample_size":  "",
        "ai_done":      False,
    }


# ──────────────────────────── 关键词过滤 ──────────────────────────

def _matches_exclude_keywords(title: str, abstract: str) -> bool:
    """Return True if any ARXIV_EXCLUDE_KEYWORD appears in title or abstract (case-insensitive substring match).
    Used to filter out irrelevant papers (astronomy, plant science, etc.) that happen to contain aging keywords."""
    if not title and not abstract:
        return False
    full_text = f"{title or ''} {abstract or ''}"
    for kw in ARXIV_EXCLUDE_KEYWORDS:
        # case-insensitive substring match (exclude keywords are specific enough
        # that word-boundary matching isn't needed and would miss plurals/variants)
        if kw.lower() in full_text.lower():
            return True
    return False


# ──────────────────────────── 去重 ──────────────────────────────

def load_existing_ids() -> set:
    """加载已有 arXiv 论文的 ID，避免重复抓取"""
    seen = set()
    for f in DAILY_DIR.glob("*_arxiv.json"):
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            for rec in data:
                if rec.get("pmid"):
                    seen.add(str(rec["pmid"]))
        except Exception:
            pass
    return seen


# ──────────────────────────── 主流程 ──────────────────────────────

def run(target_date: str = None):
    """
    target_date: YYYY-MM-DD，默认今天；将结果保存到 data/daily/{target_date}_arxiv.json
    """
    DAILY_DIR.mkdir(parents=True, exist_ok=True)

    if not target_date:
        target_date = datetime.date.today().strftime("%Y-%m-%d")

    urls = DEFAULT_QUERY_URLS
    existing = load_existing_ids()
    log.info(f"已有 {len(existing)} 篇 arXiv 文献记录，不再重复检索")

    all_papers = []
    seen_this_run = set()

    for i, url in enumerate(urls):
        log.info(f"[{i+1}/{len(urls)}] 查询 arXiv API: {url[:100]}...")
        try:
            raw = _get(url)
            papers = _parse_atom_xml(raw)
            log.info(f"  返回 {len(papers)} 篇论文")
        except Exception as exc:
            log.error(f"  查询失败: {exc}")
            continue

        skipped_exclude = 0
        kept_this_url = 0
        for rec in papers:
            rec_id = rec["pmid"]
            if rec_id in existing or rec_id in seen_this_run:
                continue

            # 排除关键词过滤：标题或摘要包含排除关键词则丢弃
            if _matches_exclude_keywords(rec.get("title", ""), rec.get("abstract", "")):
                skipped_exclude += 1
                continue

            seen_this_run.add(rec_id)
            existing.add(rec_id)
            rec["fetch_date"] = target_date
            all_papers.append(rec)
            kept_this_url += 1

        if skipped_exclude:
            log.info(f"  排除词命中 {skipped_exclude} 篇, 保留 {kept_this_url}/{len(papers)} 篇")

        time.sleep(REQUEST_DELAY)

    log.info(f"arXiv 去重后新增 {len(all_papers)} 篇论文")

    if all_papers:
        out_file = DAILY_DIR / f"{target_date}_arxiv.json"
        if out_file.exists():
            with open(out_file, encoding="utf-8") as fh:
                old_data = json.load(fh)
            old_ids = {r["pmid"] for r in old_data}
            merged = old_data + [r for r in all_papers if r["pmid"] not in old_ids]
        else:
            merged = all_papers

        with open(out_file, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=2)
        log.info(f"已保存 {len(all_papers)} 篇 arXiv 论文 → {out_file}")
    else:
        log.info("arXiv 无新增论文")

    return all_papers


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="arXiv API 论文抓取")
    parser.add_argument("--date", default=None, help="目标日期 YYYY-MM-DD（默认今天）")
    args = parser.parse_args()
    run(target_date=args.date)
