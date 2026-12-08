import re
from dataclasses import dataclass

from src.intelligence.constants import EventType

AI_PHARMA_KEYWORDS: tuple[str, ...] = (
    "ai-designed",
    "ai designed",
    "ai-discovered",
    "ai discovered",
    "ai-driven",
    "ai driven",
    "ai drug",
    "artificial intelligence",
    "machine learning",
    "generative ai",
    "generative biology",
    "generative protein",
    "de novo protein",
    "de novo antibody",
    "alphafold",
    "techbio",
    "foundation model",
    "ai制药",
    "ai 制药",
    "ai辅助",
    "ai 辅助",
    "ai设计",
    "ai研发",
    "生成式ai",
    "人工智能药物",
    "人工智能制药",
    "生成式蛋白",
)

AI_DESIGN_KEYWORDS: tuple[str, ...] = (
    "ai-designed",
    "ai designed",
    "ai-discovered",
    "ai discovered",
    "generative protein",
    "de novo protein",
    "de novo antibody",
    "alphafold",
    "ai设计",
    "生成式蛋白",
)

BD_DEAL_KEYWORDS: tuple[str, ...] = (
    "collaboration",
    "strategic partnership",
    "licensing agreement",
    "license agreement",
    "license-in",
    "license-out",
    "upfront payment",
    "milestone payment",
    "milestones",
    "research collaboration",
    "co-development",
    "战略合作",
    "授权协议",
    "许可协议",
    "里程碑付款",
    "首付款",
    "平台合作",
)

AIDD_SUBTOPICS: dict[str, tuple[str, ...]] = {
    "aidd_molecule_gen": (
        "molecular generation",
        "molecule generation",
        "de novo drug design",
        "de novo molecule",
        "de novo molecular",
        "lead optimization",
        "scaffold hopping",
        "fragment generation",
        "structure-based drug design",
        "ligand-based drug design",
        "pocket-conditioned",
    ),
    "aidd_protein_design": (
        "de novo protein",
        "de novo antibody",
        "protein design",
        "antibody design",
        "generative protein",
        "inverse folding",
        "rfdiffusion",
        "proteinmpnn",
        "binder design",
        "peptide design",
        "nanobody design",
    ),
    "aidd_structure_pred": (
        "alphafold",
        "rosettafold",
        "boltz-1",
        "boltz-2",
        "chai-1",
        "esmfold",
        "openfold",
        "protein structure prediction",
        "co-folding",
        "cofolding",
        "conformational ensemble",
    ),
    "aidd_docking_affinity": (
        "molecular docking",
        "blind docking",
        "protein-ligand",
        "binding affinity",
        "virtual screening",
        "scoring function",
        "free energy perturbation",
        "pose prediction",
        "diffdock",
        "drug-target interaction",
        "dti prediction",
    ),
    "aidd_admet_tox": (
        "admet",
        "pharmacokinetics",
        "cyp2d6",
        "cyp450",
        "drug metabolism",
        "toxicity prediction",
        "herg",
        "blood-brain barrier",
        "solubility prediction",
        "clearance prediction",
    ),
    "aidd_retrosynthesis": (
        "retrosynthesis",
        "reaction prediction",
        "synthesis planning",
        "forward synthesis",
        "chemical synthesis planning",
        "route planning",
    ),
    "aidd_target_discovery": (
        "target identification",
        "target discovery",
        "drug repurposing",
        "drug repositioning",
        "perturbation prediction",
        "synthetic lethality",
        "gene regulatory network",
    ),
    "aidd_phenotypic_imaging": (
        "cell painting",
        "phenotypic screening",
        "high-content imaging",
        "digital pathology",
        "histopathology",
        "spatial transcriptomics",
    ),
    "aidd_clinical_ai": (
        "clinical trial design",
        "trial outcome prediction",
        "patient stratification",
        "digital twin",
        "biomarker discovery",
        "survival prediction",
    ),
    "aidd_bio_foundation": (
        "protein language model",
        "chemical language model",
        "molecular foundation model",
        "dna foundation model",
        "genomic foundation model",
        "biological foundation model",
        "esm-2",
        "esm2",
        "esm3",
        "chemberta",
        "molformer",
    ),
}

# Unambiguous AIDD phrases that qualify as relevant without requiring separate bio/AI co-hit.
AIDD_STRONG_KEYWORDS: tuple[str, ...] = (
    *AI_PHARMA_KEYWORDS,
    "molecular generation",
    "molecule generation",
    "de novo drug design",
    "structure-based drug design",
    "ligand-based drug design",
    "scaffold hopping",
    "protein design",
    "antibody design",
    "inverse folding",
    "rfdiffusion",
    "proteinmpnn",
    "binder design",
    "peptide design",
    "rosettafold",
    "boltz-1",
    "boltz-2",
    "chai-1",
    "esmfold",
    "openfold",
    "protein structure prediction",
    "co-folding",
    "cofolding",
    "molecular docking",
    "blind docking",
    "virtual screening",
    "free energy perturbation",
    "diffdock",
    "drug-target interaction",
    "dti prediction",
    "admet",
    "retrosynthesis",
    "synthesis planning",
    "drug repurposing",
    "drug repositioning",
    "cell painting",
    "protein language model",
    "chemical language model",
    "molecular foundation model",
    "genomic foundation model",
    "biological foundation model",
    "chemberta",
    "molformer",
    "cheminformatics",
    "qsar",
)

AIDD_AI_METHOD_KEYWORDS: tuple[str, ...] = (
    "deep learning",
    "machine learning",
    "neural network",
    "graph neural",
    "transformer",
    "diffusion model",
    "flow matching",
    "reinforcement learning",
    "contrastive learning",
    "language model",
    "foundation model",
    "generative model",
    "large language model",
    "llm",
    "equvariant",
    "equivariant",
    "self-supervised",
    "multimodal",
)

AIDD_BIO_DRUG_KEYWORDS: tuple[str, ...] = (
    "drug discovery",
    "small molecule",
    "molecule",
    "molecular",
    "compound",
    "ligand",
    "protein",
    "antibody",
    "peptide",
    "target",
    "binding",
    "affinity",
    "inhibitor",
    "pharmacokinetic",
    "toxicity",
    "single-cell",
    "transcriptomic",
    "oncology",
    "cancer",
    "tumor",
    "tumour",
    "clinical trial",
    "biomarker",
    "therapeutic",
)

_AIDD_ONCOLOGY_KEYWORDS: tuple[str, ...] = (
    "cancer",
    "tumor",
    "tumour",
    "oncology",
    "carcinoma",
    "leukemia",
    "lymphoma",
    "myeloma",
    "melanoma",
    "sarcoma",
    "glioma",
    "glioblastoma",
    "immunotherapy",
    "adc",
    "antibody-drug conjugate",
    "protac",
    "kras",
    "egfr",
    "her2",
)

_BENCHMARK_CODE_KEYWORDS: tuple[str, ...] = (
    "benchmark",
    "dataset",
    "open-source",
    "open source",
    "github",
    "huggingface",
    "code is available",
    "weights are available",
)

AIDD_EXCLUDE_KEYWORDS: tuple[str, ...] = (
    # Astronomy / astrophysics
    "stellar",
    "star formation",
    "main-sequence",
    "brown dwarf",
    "exoplanet",
    "transiting exoplanet",
    "radial velocity",
    "light curve",
    "eclipsing binary",
    "galactic",
    "galaxy",
    "galaxies",
    "asteroseismology",
    "helioseismology",
    "astrometry",
    "photometry",
    "supernova",
    "cosmological",
    "redshift",
    "dark matter",
    "dark energy",
    "tess satellite",
    # Agriculture / plant science
    "arabidopsis",
    "photosynthesis",
    "chloroplast",
    "crop yield",
    "soybean",
    "maize",
    "wheat",
    "rice",
    # Marine / aquaculture
    "zebrafish",
    "danio rerio",
    "coral reef",
    "aquaculture",
    # Geology / climate
    "sediment",
    "groundwater",
    "geological",
    "paleoclimate",
    # Unrelated CV / robotics / remote sensing
    "autonomous driving",
    "lidar",
    "street view",
    "geospatial",
    # Livestock / veterinary
    "veterinary",
    "livestock",
    "poultry",
    "ruminant",
    # Energy materials
    "photovoltaic",
    "solar cell",
    "lithium-ion",
    "battery cathode",
)

_EXCLUDE_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(kw) for kw in AIDD_EXCLUDE_KEYWORDS) + r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class AiddPaperAssessment:
    """Relevance and multi-subtopic scoring assessment for an AIDD preprint or paper."""

    is_relevant: bool
    is_excluded: bool
    score: int
    subtopics: list[str]
    ai_tags: list[str]
    has_oncology_context: bool


def match_aidd_subtopics(text: str) -> list[str]:
    """Return ordered AIDD subtopic tags matching the supplied text."""
    lowered = text.lower()
    matched: list[str] = []
    for subtopic, keywords in AIDD_SUBTOPICS.items():
        if any(kw in lowered for kw in keywords):
            matched.append(subtopic)
    return matched


def score_aidd_paper(
    title: str,
    abstract: str,
    *,
    is_peer_reviewed: bool = False,
) -> AiddPaperAssessment:
    """Assess whether a scientific paper is AIDD-relevant and compute a 0-100 score."""
    title_clean = (title or "").strip()
    abstract_clean = (abstract or "").strip()
    full_text = f"{title_clean}\n{abstract_clean}"
    title_lower = title_clean.lower()
    full_lower = full_text.lower()

    if _EXCLUDE_PATTERN.search(full_text):
        return AiddPaperAssessment(
            is_relevant=False,
            is_excluded=True,
            score=0,
            subtopics=[],
            ai_tags=[],
            has_oncology_context=False,
        )

    subtopics = match_aidd_subtopics(full_lower)
    strong_hit = any(kw in full_lower for kw in AIDD_STRONG_KEYWORDS)
    ai_method_hit = any(kw in full_lower for kw in AIDD_AI_METHOD_KEYWORDS)
    bio_drug_hit = any(kw in full_lower for kw in AIDD_BIO_DRUG_KEYWORDS)

    # Require either an unambiguous AIDD concept or AI method + bio/drug context together.
    is_relevant = strong_hit or (ai_method_hit and bio_drug_hit)
    if not is_relevant:
        return AiddPaperAssessment(
            is_relevant=False,
            is_excluded=False,
            score=0,
            subtopics=[],
            ai_tags=[],
            has_oncology_context=False,
        )

    has_oncology = any(kw in full_lower for kw in _AIDD_ONCOLOGY_KEYWORDS)
    title_subtopic_hit = bool(match_aidd_subtopics(title_lower)) or any(
        kw in title_lower for kw in AIDD_STRONG_KEYWORDS
    )
    has_benchmark_or_code = any(kw in full_lower for kw in _BENCHMARK_CODE_KEYWORDS)

    score = 35
    score += min(len(subtopics) * 15, 30)
    if title_subtopic_hit:
        score += 15
    if has_oncology:
        score += 10
    if is_peer_reviewed:
        score += 10
    if has_benchmark_or_code:
        score += 5
    score = min(score, 100)

    ai_tags: list[str] = ["ai_pharma", *subtopics]
    if any(kw in full_lower for kw in AI_DESIGN_KEYWORDS) and "ai_drug_design" not in ai_tags:
        ai_tags.append("ai_drug_design")

    return AiddPaperAssessment(
        is_relevant=True,
        is_excluded=False,
        score=score,
        subtopics=subtopics,
        ai_tags=ai_tags,
        has_oncology_context=has_oncology,
    )


def classify_ai_pharma_signal(
    title: str,
    text: str,
    *,
    is_ai_org: bool = False,
) -> tuple[bool, list[str], EventType | None]:
    """Classify whether text represents an AI Pharma signal and/or BD deal."""
    haystack = f"{title}\n{text}".lower()
    is_ai_pharma = is_ai_org or any(kw in haystack for kw in AI_PHARMA_KEYWORDS)
    is_bd_deal = any(kw in haystack for kw in BD_DEAL_KEYWORDS)

    ai_tags: list[str] = []
    if is_ai_pharma:
        ai_tags.append("ai_pharma")
        if is_bd_deal:
            ai_tags.append("ai_bd_deal")
        if any(kw in haystack for kw in AI_DESIGN_KEYWORDS):
            ai_tags.append("ai_drug_design")
        for subtopic in match_aidd_subtopics(haystack):
            if subtopic not in ai_tags:
                ai_tags.append(subtopic)

    suggested_event_type = EventType.BD_DEAL if is_bd_deal else None
    return is_ai_pharma, ai_tags, suggested_event_type
