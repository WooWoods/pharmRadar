#!/usr/bin/env python3
"""
bioRxiv 预印本论文抓取脚本
从硬编码的学科分类 URL 列表抓取，解析 RDF/XML 格式，输出到 data/daily/YYYY-MM-DD_biorxiv.json
抓取范围：生物化学、生物信息学、生物物理、癌症生物学、细胞生物学、发育生物学、进化生物学、遗传学、基因组学、免疫学、分子生物学、神经科学、系统生物学
"""

import json
import os
import re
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

# 加载 config.env 到环境变量（如果存在）
_config_path = BASE_DIR / "config.env"
if _config_path.exists():
    with open(_config_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip().strip('"').strip("'")
            if key not in os.environ:  # 不覆盖已有环境变量
                os.environ[key] = val

# ── 关键词过滤（可从 config.env 的 BIORXIV_KEYWORDS 覆盖）──
_keywords_env = os.environ.get("BIORXIV_KEYWORDS", "")
if _keywords_env.strip():
    BIORXIV_KEYWORDS = [kw.strip() for kw in _keywords_env.split(",") if kw.strip()]
else:
    BIORXIV_KEYWORDS = [
        "aging",
        "ageing",
        "biological age",
        "epigenetic age",
        "epigenetic clock",
        "aging clock",
        "dna methylation",
        "methylome",
        "age acceleration",
        "age predictor",
        "aging biomarker",
        "biomarker of aging",
        "senescence",
        "longevity",
        "geroscience",
        "gerontology",
        "frailty",
        "cohort",
        "longitudinal",
    ]

# ── 排除关键词（如果标题或摘要匹配任一关键词，即使通过了正向关键词，
#    也排除该论文，用于过滤不相关领域的预印本，如天文学、植物学等）──
BIORXIV_EXCLUDE_KEYWORDS = [
    # 天文学/天体物理
    "TESS",
    "transiting exoplanet",
    "brown dwarf",
    "radial velocity",
    "light curve",
    "exoplanet",
    "Kepler",
    "TESS satellite",
    "stellar",
    "astrometry",
    "photometry",
    "eclipsing binary",
    "main-sequence",
    "substellar",
    "protoplanetary",
    "galactic",
    "Gaia DR",
    "asteroseismology",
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
    # 计算机视觉/机器学习（不相关的应用）
    "object detection",
    "image segmentation",
    "autonomous driving",
    "LiDAR",
    # 动物
    "veterinary",
    "livestock",
    "poultry",
    "swine",
    "bovine",
    "ruminant",
]

# 默认学科 feed URL
DEFAULT_SUBJECT_URLS = [
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Biochemistry",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Bioinformatics",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Biophysics",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Cancer_Biology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Cell_Biology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Developmental_Biology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Evolutionary_Biology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Genetics",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Genomics",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Immunology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Molecular_Biology",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Neuroscience",
    "https://connect.biorxiv.org/biorxiv_xml.php?subject=Systems_Biology",
]

# RDF XML 命名空间
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DC_NS  = "http://purl.org/dc/elements/1.1/"
PRISM_NS = "http://purl.org/rss/1.0/modules/prism/"
RSS_NS  = "http://purl.org/rss/1.0/"

# 请求延迟
REQUEST_DELAY = 2.0  # 秒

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

# 预编译正则：提取 HTML 标签之间的文本
_RE_HTML_TAG = re.compile(r"<[^>]+>")

def _strip_html(text: str) -> str:
    """去除 HTML 标签，保留纯文本"""
    # 1. 先替换常见 HTML 实体
    text = text.replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&amp;", "&").replace("&quot;", '"')
    text = text.replace("&#39;", "'").replace("&apos;", "'")
    text = text.replace("&nbsp;", " ")
    # 2. 去除标签
    text = _RE_HTML_TAG.sub(" ", text)
    # 3. 规范化空白
    text = " ".join(text.split())
    return text


def _get_child_text(elem, tag: str, ns_map: dict, default="") -> str:
    """从子元素中提取文本，支持命名空间和无命名空间两种查找方式"""
    for prefix, uri in ns_map.items():
        node = elem.find(f"{{{uri}}}{tag}")
        if node is not None and node.text:
            return node.text.strip()
    # 回退：无命名空间查找
    node = elem.find(tag)
    if node is not None and node.text:
        return node.text.strip()
    return default


def _parse_rdf_xml(raw: bytes) -> list:
    """解析 bioRxiv RDF/XML，返回论文记录列表"""
    root = ET.fromstring(raw)

    # auto-detect namespaces from XML; hardcoded defaults are fallbacks only.
    # Python's ElementTree strips xmlns from root.attrib so this loop is
    # typically dead code -- but if a future parser exposes xmlns, always
    # let the actual XML override our defaults.
    ns_map = {"": RSS_NS, "dc": DC_NS, "prism": PRISM_NS, "rdf": RDF_NS}
    for key in list(root.attrib.keys()):
        if key.startswith("xmlns:"):
            prefix = key.split(":")[1]
            ns_map[prefix] = root.attrib[key]
        elif key == "xmlns":
            ns_map[""] = root.attrib[key]

    entries = []
    # <item> 元素在默认命名空间下（xmlns="http://purl.org/rss/1.0/"），
    # 必须用命名空间限定名查找；若无默认命名空间则回退到无前缀查找
    default_ns = ns_map.get("", "")
    item_tag = f"{{{default_ns}}}item" if default_ns else "item"
    for item in root.findall(item_tag):
        try:
            rec = _extract_item(item, ns_map)
            entries.append(rec)
        except Exception as exc:
            log.warning(f"解析 bioRxiv 条目出错: {exc}")
    return entries


def _extract_item(item, ns_map: dict) -> dict:
    """从单个 RDF <item> 提取字段"""
    # DOI（dc:identifier，格式 "doi:10.xxx/xxx"）
    doi_raw = _get_child_text(item, "identifier", ns_map)
    doi = doi_raw
    if doi_raw.lower().startswith("doi:"):
        doi = doi_raw[4:].strip()

    # 标题
    title = _get_child_text(item, "title", ns_map)
    # 部分字段可能包装在 CDATA 或被内嵌标签污染
    if not title:
        for prefix, uri in ns_map.items():
            title_elem = item.find(f"{{{uri}}}title")
            if title_elem is not None:
                title = "".join(title_elem.itertext()).strip()
                break
    # 最终回退：无命名空间
    if not title:
        title_elem = item.find("title")
        if title_elem is not None:
            title = "".join(title_elem.itertext()).strip()

    # 摘要（description 字段，含 HTML 标签）
    abstract_raw = _get_child_text(item, "description", ns_map)
    # 如果 text 为空，尝试 itertext（处理 CDATA）
    if not abstract_raw:
        for prefix, uri in ns_map.items():
            desc_elem = item.find(f"{{{uri}}}description")
            if desc_elem is not None:
                abstract_raw = "".join(desc_elem.itertext()).strip()
                break
    # 最终回退：无命名空间
    if not abstract_raw:
        desc_elem = item.find("description")
        if desc_elem is not None:
            abstract_raw = "".join(desc_elem.itertext()).strip()
    abstract = _strip_html(abstract_raw) if abstract_raw else ""

    # 作者
    authors = _get_child_text(item, "creator", ns_map)

    # 日期：优先 prism:publicationDate，其次 dc:date
    pub_date = _get_child_text(item, "publicationDate", ns_map)
    if not pub_date:
        pub_date = _get_child_text(item, "date", ns_map)

    # 出版商 (bioRxiv is a preprint server, not a journal — use "-")
    journal = "-"

    return {
        "pmid":        doi,
        "source":      "biorxiv",
        "title":       title,
        "doi":         doi,
        "journal":     journal,
        "pub_date":    pub_date,
        "authors":     authors,
        "abstract":    abstract,
        "pub_types":   [],
        "article_type": "bioRxiv",
        "mesh_terms":  [],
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

def _matches_keywords(title, abstract) -> bool:
    """Return True if any BIORXIV_KEYWORD appears in title or abstract (case-insensitive, word-boundary match)."""
    if not title and not abstract:
        return False
    full_text = f"{title or ''} {abstract or ''}".lower()
    for kw in BIORXIV_KEYWORDS:
        if re.search(r'\b' + re.escape(kw.lower()) + r'\b', full_text):
            return True
    return False


def _matches_exclude_keywords(title, abstract) -> bool:
    """Return True if any EXCLUDE keyword appears in title or abstract (case-insensitive, word-boundary match).
    Used to filter out irrelevant papers (astronomy, plant science, etc.) that happen to contain aging keywords."""
    if not title and not abstract:
        return False
    full_text = f"{title or ''} {abstract or ''}"
    for kw in BIORXIV_EXCLUDE_KEYWORDS:
        # case-insensitive substring match (exclude keywords are specific enough
        # that word-boundary matching isn't needed and would miss plurals/variants)
        if kw.lower() in full_text.lower():
            return True
    return False


# ──────────────────────────── LLM 相关性过滤 ──────────────────────────

# 是否启用 LLM 相关性过滤（默认启用，设置 LLM_FILTER_ENABLED=0 可禁用）
_LLM_FILTER_ENABLED = os.environ.get("LLM_FILTER_ENABLED", "1") != "0"
_LLM_FILTER_DELAY = float(os.environ.get("LLM_FILTER_DELAY", "1.0"))

_LLM_FILTER_SYSTEM_PROMPT = """You are a research paper classifier for an aging-research literature tracker.

Your task: read the title and abstract, then judge whether this paper is about BUILDING A PREDICTIVE MODEL for aging research.

The project collects papers that CONSTRUCT or VALIDATE predictive models, clocks, classifiers, or measurement tools for biological aging. The accepted approaches are multi-omics (methylomics, proteomics, metabolomics, transcriptomics, genomics) and innovative computational modeling using public or consortium data.

INCLUDE the paper only if ALL conditions are met:
1. The research TOPIC is aging biology: biological age measurement, epigenetic/splicing/clocks, senescence quantification, longevity prediction, aging biomarker panels, geroprotective intervention modeling, or age-related outcome prediction. Papers about age as a risk factor for a specific non-aging disease do NOT qualify.
2. The METHOD is either: (a) multi-omics — methylomics, proteomics, metabolomics, transcriptomics, genomics, or multi-omics integration; or (b) innovative computational modeling — novel machine learning / deep learning architectures, statistical frameworks, or algorithmic methods that go beyond off-the-shelf classifiers.
3. The CORE CONTRIBUTION is a MODEL: the paper builds, validates, or benchmarks a predictive or measurement model (aging clock, biological age predictor, risk stratification tool, biomarker panel, classifier, foundation model, or algorithmic framework). The paper's main output must be the model itself — not a biological discovery enabled by multi-omics.

EXCLUDE the paper if it is:
- A MECHANISM-DISCOVERY study: papers that use multi-omics, single-cell, proteomics, or genetics to discover molecular pathways, gene regulatory networks, causal factors, or disease mechanisms WITHOUT building a predictive model. These answer "how" or "why" a biological process works rather than "can we measure/predict it." Examples: "multi-omics analysis found that gene X regulates pathway Y in aging tissue Z," "single-cell analysis identified cell-type-specific changes in aging," "proteomics + genetics revealed protein P as a molecular bridge between diseases A and B," "multi-omics profiling of knockout mouse brain revealed altered immune and metabolic pathways."
- ML/AI applied to clinical diagnosis, prognosis, or risk prediction for a specific disease (cancer detection, ICU outcome prediction, ADHD diagnosis, fracture risk, Parkinson's/Huntington's staging, etc.) — even if the method is novel, the TOPIC is not aging
- Medical image analysis (MRI segmentation, ultrasound classification, endoscopy assessment) unless the target is an aging biomarker
- Drug resistance, antibiotic susceptibility, or pharmacokinetic studies
- Pediatric, adolescent, or developmental disorder studies not about aging
- Cancer genomics, tumor mutational profiling, or immunotherapy modeling unrelated to aging
- Clinical NLP/LLM applications for EHR data extraction or cohort identification that are unrelated to aging (EHR-based aging clock or aging biomarker models are INCLUDED)
- Pure tool/software/framework papers (a new bioinformatics tool, a new database, a new pipeline) that are not applied to an aging question
- Wet-lab studies without computational/omics analysis
- Non-human/non-mouse model organism studies (except C. elegans and Drosophila for aging)
- Review articles without novel methodology

EDGE CASES — INCLUDE:
- Methylation clock development or validation (even if applied to a specific cohort — the clock IS the model)
- Proteomic/metabolomic/transcriptomic aging clocks or biological age predictors
- Multi-omics-based aging biomarker panels with a predictive framework
- Novel ML architectures for modeling longitudinal aging trajectories
- Foundation models pre-trained on aging-related omics data
- Aging research using NHANES, UK Biobank, or similar large-scale population cohorts — these are valid public/consortium data sources for building aging models
- EHR-based aging clock models, biological age predictors, or aging biomarker studies using electronic health records — the aging model IS the research contribution
- Frailty indices, all-cause mortality predictors, or healthspan estimators built with computational methods

CRITICAL DISTINCTION — MODEL vs. MECHANISM:
- MODEL paper: "We built a methylation clock to predict biological age" → INCLUDE
- MECHANISM paper: "We used methylomics to discover that gene X drives epigenetic aging" → EXCLUDE
- MODEL paper: "We developed a deep learning model to estimate aging from proteomics data" → INCLUDE
- MECHANISM paper: "We used proteomics to identify pathways altered in aging tissue" → EXCLUDE
- MODEL paper: "We created a multi-omics classifier for frailty status" → INCLUDE
- MECHANISM paper: "Multi-omics analysis revealed the molecular basis of frailty" → EXCLUDE

Return a JSON object with two fields:
- "relevant": true if the paper should be included, false otherwise
- "reason": one short sentence in English explaining the decision

Return ONLY the JSON object, no markdown, no code block."""


def _llm_relevance_filter(title: str, abstract: str) -> bool:
    """Use LLM to judge if a paper is relevant (bioinformatics, aging algorithms, or methylation methods).
    Returns True if the paper should be KEPT, False if it should be DROPPED.
    On any error (network, parse, missing key), defaults to True (keep) to avoid false negatives.
    """
    if not _LLM_FILTER_ENABLED:
        return True

    api_key = os.environ.get("LLM_API_KEY", "")
    if not api_key:
        log.warning("LLM 相关性过滤: 未配置 LLM_API_KEY，跳过过滤（保留所有论文）")
        return True

    api_url = os.environ.get("LLM_API_URL", "https://api.openai.com/v1/chat/completions")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    timeout = int(os.environ.get("LLM_TIMEOUT", "60"))

    user_msg = f"Title: {title}\n\nAbstract: {abstract or '(no abstract)'}"

    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": _LLM_FILTER_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.0,
        "max_tokens": 256,
    }).encode("utf-8")

    req = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read())
        content = body["choices"][0]["message"]["content"].strip()
        # Strip markdown code fences if present
        if content.startswith("```"):
            lines = content.split("\n")
            content = "\n".join(lines[1:]) if len(lines) > 1 else content
            if content.endswith("```"):
                content = content[:-3].strip()
        result = json.loads(content)
        relevant = result.get("relevant", True)
        reason = result.get("reason", "")
        if relevant:
            log.info(f"  LLM 判定保留: {reason}")
        else:
            log.info(f"  LLM 判定丢弃: {reason}")
        time.sleep(_LLM_FILTER_DELAY)
        return relevant
    except json.JSONDecodeError as e:
        log.warning(f"  LLM 相关性过滤 JSON 解析失败: {e}，保留论文")
        time.sleep(_LLM_FILTER_DELAY)
        return True
    except Exception as e:
        log.warning(f"  LLM 相关性过滤调用失败: {e}，保留论文")
        time.sleep(_LLM_FILTER_DELAY)
        return True


# ──────────────────────────── 去重 ──────────────────────────────

def load_existing_dois() -> set:
    """通过 DOI 去重，避免重复抓取"""
    seen = set()
    for f in DAILY_DIR.glob("*_biorxiv.json"):
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            for rec in data:
                doi = rec.get("doi", "")
                if doi:
                    seen.add(doi)
        except Exception:
            pass
    return seen


# ──────────────────────────── 主流程 ──────────────────────────────

def run():
    """结果保存到 data/daily/YYYY-MM-DD_biorxiv.json"""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)

    target_date = datetime.date.today().strftime("%Y-%m-%d")

    urls = DEFAULT_SUBJECT_URLS
    existing_dois = load_existing_dois()
    log.info(f"已加载 {len(existing_dois)} 个已有 DOI，不再重复检索")

    all_papers = []
    seen_this_run = set()

    for i, url in enumerate(urls):
        log.info(f"[{i+1}/{len(urls)}] 查询 bioRxiv: {url}")
        try:
            raw = _get(url)
            papers = _parse_rdf_xml(raw)
            log.info(f"  返回 {len(papers)} 篇论文")
        except Exception as exc:
            log.error(f"  查询失败: {exc}")
            continue

        skipped_no_match = 0
        skipped_exclude = 0
        skipped_llm = 0
        kept_this_url = 0
        for rec in papers:
            doi = rec.get("doi", "")
            if not doi:
                continue
            if doi in existing_dois or doi in seen_this_run:
                continue
            if not _matches_keywords(rec.get("title"), rec.get("abstract")):
                skipped_no_match += 1
                continue
            # 排除关键词过滤：标题或摘要包含排除关键词则丢弃
            if _matches_exclude_keywords(rec.get("title"), rec.get("abstract")):
                skipped_exclude += 1
                continue
            # LLM 相关性过滤：判断是否为生物信息学/衰老算法/甲基化方法学论文
            if not _llm_relevance_filter(rec.get("title"), rec.get("abstract")):
                skipped_llm += 1
                continue
            seen_this_run.add(doi)
            existing_dois.add(doi)
            rec["fetch_date"] = target_date
            all_papers.append(rec)
            kept_this_url += 1

        if skipped_no_match or skipped_exclude or skipped_llm:
            log.info(f"  过滤: 关键词不匹配 {skipped_no_match} 篇, 排除词命中 {skipped_exclude} 篇, LLM丢弃 {skipped_llm} 篇, 保留 {kept_this_url}/{len(papers)} 篇")

        time.sleep(REQUEST_DELAY)

    log.info(f"bioRxiv 去重后新增 {len(all_papers)} 篇论文")

    if all_papers:
        out_file = DAILY_DIR / f"{target_date}_biorxiv.json"
        if out_file.exists():
            with open(out_file, encoding="utf-8") as fh:
                old_data = json.load(fh)
            old_dois = {r.get("doi") for r in old_data if r.get("doi")}
            merged = old_data + [r for r in all_papers if r.get("doi") not in old_dois]
        else:
            merged = all_papers

        with open(out_file, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=2)
        log.info(f"已保存 {len(all_papers)} 篇 bioRxiv 论文 → {out_file}")
    else:
        log.info("bioRxiv 无新增论文")

    return all_papers


if __name__ == "__main__":
    run()
