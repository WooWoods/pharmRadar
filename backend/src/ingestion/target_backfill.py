from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs import service as drug_service
from src.drugs.constants import DrugRole, EntityType
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.intelligence.config import intelligence_settings
from src.trials.models import ClinicalTrial, TrialDrug

logger = logging.getLogger(__name__)


def _norm_target_key(raw: str) -> str:
    """Normalize a target alias string for lookup."""
    text = (
        raw.strip()
        .replace("α", "alpha")
        .replace("β", "beta")
        .replace("γ", "gamma")
        .replace("δ", "delta")
    )
    return re.sub(r"[^a-z0-9]+", "", text.lower())


# Canonical oncology target aliases -> (HGNC symbol, canonical protein name)
_RAW_ONCOLOGY_TARGET_ALIASES: list[tuple[list[str], str, str]] = [
    (["PD-1", "PD1", "PDCD1", "CD279"], "PDCD1", "Programmed cell death protein 1"),
    (["PD-L1", "PDL1", "CD274", "B7-H1", "B7H1"], "CD274", "Programmed cell death 1 ligand 1"),
    (["CTLA-4", "CTLA4", "CD152"], "CTLA4", "Cytotoxic T-lymphocyte protein 4"),
    (["HER2", "HER-2", "ERBB2", "Neu"], "ERBB2", "Receptor tyrosine-protein kinase erbB-2"),
    (["HER3", "HER-3", "ERBB3"], "ERBB3", "Receptor tyrosine-protein kinase erbB-3"),
    (["EGFR", "HER1", "ERBB1"], "EGFR", "Epidermal growth factor receptor"),
    (["EGFRvIII"], "EGFR", "Epidermal growth factor receptor"),
    (["TROP2", "TROP-2", "TACSTD2"], "TACSTD2", "Tumor-associated calcium signal transducer 2"),
    (["B7-H3", "B7H3", "CD276"], "CD276", "CD276 antigen"),
    (["B7-H4", "B7H4", "VTCN1"], "VTCN1", "V-set domain-containing T-cell activation inhibitor 1"),
    (["CLDN18.2", "CLDN18", "Claudin 18.2", "Claudin-18.2", "Claudin18.2"], "CLDN18", "Claudin-18"),
    (["CLDN6", "Claudin 6", "Claudin-6", "Claudin6"], "CLDN6", "Claudin-6"),
    (["Nectin-4", "Nectin4", "NECTIN4", "PVRL4"], "NECTIN4", "Nectin-4"),
    (
        ["BCMA", "TNFRSF17", "CD269"],
        "TNFRSF17",
        "Tumor necrosis factor receptor superfamily member 17",
    ),
    (["GPRC5D"], "GPRC5D", "G-protein coupled receptor family C group 5 member D"),
    (["FcRH5", "FCRL5", "CD307e"], "FCRL5", "Fc receptor-like protein 5"),
    (["DLL3"], "DLL3", "Delta-like protein 3"),
    (["TIGIT"], "TIGIT", "T-cell immunoreceptor with Ig and ITIM domains"),
    (["LAG-3", "LAG3", "CD223"], "LAG3", "Lymphocyte activation gene 3 protein"),
    (["TIM-3", "TIM3", "HAVCR2"], "HAVCR2", "Hepatitis A virus cellular receptor 2"),
    (["VEGF", "VEGF-A", "VEGFA"], "VEGFA", "Vascular endothelial growth factor A"),
    (["VEGFR2", "VEGFR-2", "KDR"], "KDR", "Vascular endothelial growth factor receptor 2"),
    (["MET", "c-Met", "cMET"], "MET", "Hepatocyte growth factor receptor"),
    (
        ["FOLR1", "FRα", "FRalpha", "FR-alpha", "Folate Receptor Alpha", "FR alpha"],
        "FOLR1",
        "Folate receptor alpha",
    ),
    (["CEACAM5", "CEA"], "CEACAM5", "Carcinoembryonic antigen-related cell adhesion molecule 5"),
    (["MSLN", "Mesothelin"], "MSLN", "Mesothelin"),
    (["GPC3", "Glypican-3", "Glypican 3"], "GPC3", "Glypican-3"),
    (["ROR1"], "ROR1", "Inactive tyrosine-protein kinase transmembrane receptor ROR1"),
    (["MUC1"], "MUC1", "Mucin-1"),
    (["MUC16", "CA125", "CA-125"], "MUC16", "Mucin-16"),
    (["CD19"], "CD19", "B-lymphocyte antigen CD19"),
    (["CD20", "MS4A1"], "MS4A1", "B-lymphocyte antigen CD20"),
    (["CD22"], "CD22", "B-cell receptor CD22"),
    (["CD3", "CD3E", "CD3ε"], "CD3E", "T-cell surface glycoprotein CD3 epsilon chain"),
    (["CD33"], "CD33", "Myeloid cell surface antigen CD33"),
    (["CD38"], "CD38", "ADP-ribosyl cyclase/cyclic ADP-ribose hydrolase 1"),
    (["CD40"], "CD40", "Tumor necrosis factor receptor superfamily member 5"),
    (["CD47"], "CD47", "Leukocyte surface antigen CD47"),
    (["CD73", "NT5E"], "NT5E", "5'-nucleotidase"),
    (["CD79b", "CD79B"], "CD79B", "B-cell antigen receptor complex-associated protein beta chain"),
    (["CD123", "IL3RA"], "IL3RA", "Interleukin-3 receptor subunit alpha"),
    (["FLT3"], "FLT3", "Receptor-type tyrosine-protein kinase FLT3"),
    (["KLK2", "hK2"], "KLK2", "Kallikrein-2"),
    (["CDH6"], "CDH6", "Cadherin-6"),
    (["PSMA", "FOLH1"], "FOLH1", "Glutamate carboxypeptidase 2"),
    (
        ["4-1BB", "41BB", "CD137", "TNFRSF9"],
        "TNFRSF9",
        "Tumor necrosis factor receptor superfamily member 9",
    ),
    (
        ["OX40", "CD134", "TNFRSF4"],
        "TNFRSF4",
        "Tumor necrosis factor receptor superfamily member 4",
    ),
    (["NKG2A", "KLRC1"], "KLRC1", "NKG2-A/NKG2-B type II integral membrane protein"),
    (
        ["SIRPα", "SIRPalpha", "SIRPA", "SIRP-alpha"],
        "SIRPA",
        "Tyrosine-protein phosphatase non-receptor type substrate 1",
    ),
    (["CCR8"], "CCR8", "C-C chemokine receptor type 8"),
    (["CD70"], "CD70", "CD70 antigen"),
    (["CD27"], "CD27", "CD27 antigen"),
    (["CD30", "TNFRSF8"], "TNFRSF8", "Tumor necrosis factor receptor superfamily member 8"),
    (["SLAMF7", "CS1"], "SLAMF7", "SLAM family member 7"),
    (["AXL"], "AXL", "Tyrosine-protein kinase receptor UFO"),
    (["ALK"], "ALK", "ALK tyrosine kinase receptor"),
    (["ROS1"], "ROS1", "Proto-oncogene tyrosine-protein kinase ROS"),
    (["KRAS"], "KRAS", "GTPase KRas"),
    (["BRAF"], "BRAF", "Serine/threonine-protein kinase B-raf"),
    (["BTK"], "BTK", "Tyrosine-protein kinase BTK"),
    (["BCL2", "BCL-2"], "BCL2", "Apoptosis regulator Bcl-2"),
    (["PARP", "PARP1"], "PARP1", "Poly [ADP-ribose] polymerase 1"),
    (["CDK4"], "CDK4", "Cyclin-dependent kinase 4"),
    (["CDK6"], "CDK6", "Cyclin-dependent kinase 6"),
    (["FGFR2"], "FGFR2", "Fibroblast growth factor receptor 2"),
    (["FGFR3"], "FGFR3", "Fibroblast growth factor receptor 3"),
    (["RET"], "RET", "Proto-oncogene tyrosine-protein kinase receptor Ret"),
    (["NTRK", "NTRK1", "TRK"], "NTRK1", "High affinity nerve growth factor receptor"),
    (["PRMT5"], "PRMT5", "Protein arginine N-methyltransferase 5"),
    (["WEE1"], "WEE1", "Wee1-like protein kinase"),
    (["ATR"], "ATR", "Serine/threonine-protein kinase ATR"),
    (["EZH2"], "EZH2", "Histone-lysine N-methyltransferase EZH2"),
    (["IDH1"], "IDH1", "Isocitrate dehydrogenase [NADP] cytoplasmic"),
    (["IDH2"], "IDH2", "Isocitrate dehydrogenase [NADP], mitochondrial"),
    (["MENIN", "MEN1"], "MEN1", "Menin"),
    (["MDM2"], "MDM2", "E3 ubiquitin-protein ligase Mdm2"),
    (
        ["TGF-β", "TGFβ", "TGFB1", "TGF-beta"],
        "TGFB1",
        "Transforming growth factor beta-1 proprotein",
    ),
    (["IL-2", "IL2"], "IL2", "Interleukin-2"),
    (["IL-15", "IL15"], "IL15", "Interleukin-15"),
    (["STING", "STING1"], "STING1", "Stimulator of interferon genes protein"),
    (["SEZ6"], "SEZ6", "Seizure protein 6 homolog"),
    (["LRRC15"], "LRRC15", "Leucine-rich repeat-containing protein 15"),
    (["LY6G6D"], "LY6G6D", "Lymphocyte antigen 6 complex locus protein G6d"),
    (["STEAP1"], "STEAP1", "Metalloreductase STEAP1"),
    (["Tissue Factor", "TF", "F3"], "F3", "Tissue factor"),
    (["Integrin beta-6", "ITGB6"], "ITGB6", "Integrin beta-6"),
    (["Liv-1", "LIV1", "SLC39A6"], "SLC39A6", "Zinc transporter ZIP6"),
    (["NaPi2b", "SLC34A2"], "SLC34A2", "Sodium-dependent phosphate transport protein 2B"),
    (["5T4", "TPBG"], "TPBG", "Trophoblast glycoprotein"),
    (["EphA2", "EPHA2"], "EPHA2", "Ephrin type-A receptor 2"),
    (["A2AR", "ADORA2A"], "ADORA2A", "Adenosine receptor A2a"),
    (["CSF1R"], "CSF1R", "Macrophage colony-stimulating factor 1 receptor"),
    (["CXCR4"], "CXCR4", "C-X-C chemokine receptor type 4"),
    (["CCR4"], "CCR4", "C-C chemokine receptor type 4"),
    (["PDGFR", "PDGFRA"], "PDGFRA", "Platelet-derived growth factor receptor alpha"),
    (["KIT", "c-KIT", "cKIT"], "KIT", "Mast/stem cell growth factor receptor Kit"),
    (["JAK1"], "JAK1", "Tyrosine-protein kinase JAK1"),
    (["JAK2"], "JAK2", "Tyrosine-protein kinase JAK2"),
    (["TYK2"], "TYK2", "Non-receptor tyrosine-protein kinase TYK2"),
    (["SHP2", "PTPN11"], "PTPN11", "Tyrosine-protein phosphatase non-receptor type 11"),
    (["SOS1"], "SOS1", "Son of sevenless homolog 1"),
    (["WRN"], "WRN", "RecQ-mediated genome instability / Werner syndrome ATP-dependent helicase"),
    (["USP1"], "USP1", "Ubiquitin carboxyl-terminal hydrolase 1"),
    (["KIF18A"], "KIF18A", "Kinesin-like protein KIF18A"),
    (["KAT6A"], "KAT6A", "Histone acetyltransferase KAT6A"),
    (["CDK2"], "CDK2", "Cyclin-dependent kinase 2"),
    (
        ["PI3Kα", "PI3Kalpha", "PIK3CA"],
        "PIK3CA",
        "Phosphatidylinositol 4,5-bisphosphate 3-kinase catalytic subunit alpha",
    ),
    (["AKT1"], "AKT1", "RAC-alpha serine/threonine-protein kinase"),
    (["MTOR", "mTOR"], "MTOR", "Serine/threonine-protein kinase mTOR"),
    (["PLK1"], "PLK1", "Serine/threonine-protein kinase PLK1"),
    (["AURKA"], "AURKA", "Aurora kinase A"),
    (["CHK1", "CHEK1"], "CHEK1", "Serine/threonine-protein kinase Chk1"),
    (["SSTR2"], "SSTR2", "Somatostatin receptor type 2"),
    (["GRPR"], "GRPR", "Gastrin-releasing peptide receptor"),
    (["FAP"], "FAP", "Prolyl endopeptidase FAP"),
    (["CAIX", "CA9", "CA-IX"], "CA9", "Carbonic anhydrase 9"),
    (["LGR5"], "LGR5", "Leucine-rich repeat-containing G-protein coupled receptor 5"),
    (["BTLA"], "BTLA", "B- and T-lymphocyte attenuator"),
    (["TL1A", "TNFSF15"], "TNFSF15", "Tumor necrosis factor ligand superfamily member 15"),
]

ONCOLOGY_TARGET_ALIASES: dict[str, tuple[str, str]] = {}
CANONICAL_TARGET_NAMES: dict[str, str] = {}
_SURFACE_ALIASES: list[str] = []

for _aliases, _symbol, _prot_name in _RAW_ONCOLOGY_TARGET_ALIASES:
    CANONICAL_TARGET_NAMES[_symbol] = _prot_name
    for _alias in _aliases:
        ONCOLOGY_TARGET_ALIASES[_norm_target_key(_alias)] = (_symbol, _prot_name)
        _SURFACE_ALIASES.append(_alias)

# Longest-first surface regex so "PD-L1" beats "PD-1" and "EGFRvIII" beats "EGFR"
_SURFACE_PATTERNS: list[str] = []
for _alias in sorted(set(_SURFACE_ALIASES), key=len, reverse=True):
    _escaped = re.escape(_alias)
    _escaped = _escaped.replace(r"\-", r"[-\s]?").replace(r"\ ", r"[-\s]+")
    _SURFACE_PATTERNS.append(_escaped)

TARGET_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:anti[-\s]?)?(" + "|".join(_SURFACE_PATTERNS) + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# Multi-target expression like "Anti-TIGIT/Anti-PD-1", "B7-H3", "CD19/CD22", "BCMA x CD3"
_SINGLE_TARGET_FRAG = r"(?:anti[-\s]?)?(?:" + "|".join(_SURFACE_PATTERNS) + r")"
_MULTI_TARGET_PHRASE = (
    r"(?:"
    + _SINGLE_TARGET_FRAG
    + r"(?:\s*(?:/|x|×|\+|and)\s*"
    + _SINGLE_TARGET_FRAG
    + r"){0,3})"
)

_MODALITY_CUES = (
    r"(?:"
    r"radiopharmaceutical|radioconjugate|radioimmunoconjugate|"
    r"antibody[-\s]*drug\s+conjugate|adc|"
    r"bispecific\s+antibody|trispecific\s+antibody|monoclonal\s+antibody|antibody|mab|"
    r"bispecific\s+t[-\s]*cell\s+engager|t[-\s]*cell\s+engager|bispecific|trispecific|engager|bite|"
    r"car[-\s]*t(?:\s*cell(?:\s+therapy)?)?|car[-\s]*nk(?:\s*cell(?:\s+therapy)?)?|tcr[-\s]*t|"
    r"inhibitor|degrader|protac|agonist|antagonist|conjugate|immunotherapy|therapy"
    r")"
)

_MODALITY_PREFIX_QUALIFIER = r"(?:[-\s]+(?:directed|targeted|targeting|specific|binding))?"

_DRUG_NAME_MODALITY_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"anti[-\s]?" + _SINGLE_TARGET_FRAG
    + r"|"
    + _SINGLE_TARGET_FRAG + r"(?:\s*(?:/|x|×|\+)\s*" + _SINGLE_TARGET_FRAG + r")*"
    + r"(?=[-\s]+" + _MODALITY_CUES + r"|-\w)"
    r")",
    re.IGNORECASE,
)

_DRUG_NAME_HAS_CUE_RE = re.compile(
    r"(?:^anti[-\s]|" + _MODALITY_CUES + r"|directed|targeted|car\b)",
    re.IGNORECASE,
)

_CAR_COMPACT_RE = re.compile(
    r"(?<![A-Za-z0-9])(" + "|".join(_SURFACE_PATTERNS) + r")[-\s]?CAR(?:[-\s]?T)?\b",
    re.IGNORECASE,
)

_MULTI_TARGET_X_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    + _SINGLE_TARGET_FRAG
    + r"(?:\s*(?:x|×|/)\s*"
    + _SINGLE_TARGET_FRAG
    + r"){1,3}(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_FORBIDDEN_SPAN_RE = re.compile(
    r"\b(?:in\s+patients|with|plus|combined\s+with|in\s+combination|versus|vs\.?|expressing|positive|mutant|mutated|amplified|rearranged|or)\b",
    re.IGNORECASE,
)

# Curated modern oncology biologics, ADCs, bispecifics & radiopharmaceuticals
# Keyed by drug_service.normalize_alias_key(name) -> (hgnc_symbols, action_type, moa_label)
_RAW_CURATED_DRUGS: list[tuple[list[str], list[str], str, str]] = [
    (
        ["Ivonescimab", "AK112", "SMT112"],
        ["PDCD1", "VEGFA"],
        "BISPECIFIC_ANTIBODY",
        "PD-1 / VEGF bispecific antibody",
    ),
    (
        ["Sacituzumab tirumotecan", "SKB264", "MK-2870"],
        ["TACSTD2"],
        "ADC",
        "TROP2-directed antibody-drug conjugate",
    ),
    (
        ["Pumitamig", "BNT326", "PM8002"],
        ["CD274", "VEGFA"],
        "BISPECIFIC_ANTIBODY",
        "PD-L1 / VEGF bispecific antibody",
    ),
    (
        ["AZD2936", "Rilvegostomig"],
        ["TIGIT", "PDCD1"],
        "BISPECIFIC_ANTIBODY",
        "TIGIT / PD-1 bispecific antibody",
    ),
    (
        ["BL-B01D1", "Izalontamab brengitecan"],
        ["EGFR", "ERBB3"],
        "BISPECIFIC_ADC",
        "EGFR / HER3 bispecific antibody-drug conjugate",
    ),
    (
        ["Linvoseltamab", "REGN5458"],
        ["TNFRSF17", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "BCMA x CD3 bispecific T-cell engager",
    ),
    (
        ["Ifinatamab deruxtecan", "DS-7300", "DS-7300a", "I-DXd"],
        ["CD276"],
        "ADC",
        "B7-H3-directed antibody-drug conjugate",
    ),
    (
        ["Botensilimab", "AGEN1181"],
        ["CTLA4"],
        "ANTIBODY",
        "Fc-enhanced anti-CTLA-4 monoclonal antibody",
    ),
    (
        ["Obrixtamig", "BI 764532"],
        ["DLL3", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "DLL3 x CD3 bispecific T-cell engager",
    ),
    (
        ["PF-08634404", "SSGJ-707"],
        ["PDCD1", "VEGFA"],
        "BISPECIFIC_ANTIBODY",
        "PD-1 / VEGF bispecific antibody",
    ),
    (
        ["Becotatug vedotin", "MRG003"],
        ["EGFR"],
        "ADC",
        "EGFR-directed antibody-drug conjugate",
    ),
    (
        ["Cevostamab", "BFCR4350A"],
        ["FCRL5", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "FcRH5 x CD3 bispecific T-cell engager",
    ),
    (
        ["Telisotuzumab adizutecan", "ABBV-400"],
        ["MET"],
        "ADC",
        "c-Met-directed antibody-drug conjugate",
    ),
    (
        ["Telisotuzumab vedotin", "ABBV-399"],
        ["MET"],
        "ADC",
        "c-Met-directed antibody-drug conjugate",
    ),
    (
        ["Volrustomig", "MEDI5752"],
        ["PDCD1", "CTLA4"],
        "BISPECIFIC_ANTIBODY",
        "PD-1 / CTLA-4 bispecific antibody",
    ),
    (
        ["JNJ-78278343", "Pasritamig"],
        ["KLK2", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "KLK2 x CD3 bispecific T-cell engager",
    ),
    (
        ["DS-6000a", "Raludotatug deruxtecan", "R-DXd"],
        ["CDH6"],
        "ADC",
        "CDH6-directed antibody-drug conjugate",
    ),
    (["Ezabenlimab", "BI 754091"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (
        ["Surovatamig", "AZD0486", "TNB-486"],
        ["CD19", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "CD19 x CD3 bispecific T-cell engager",
    ),
    (
        ["Datopotamab deruxtecan", "Dato-DXd", "DS-1062"],
        ["TACSTD2"],
        "ADC",
        "TROP2-directed antibody-drug conjugate",
    ),
    (
        ["Patritumab deruxtecan", "HER3-DXd", "U3-1402"],
        ["ERBB3"],
        "ADC",
        "HER3-directed antibody-drug conjugate",
    ),
    (["Zolbetuximab", "IMAB362"], ["CLDN18"], "ANTIBODY", "Anti-CLDN18.2 monoclonal antibody"),
    (
        ["Cadonilimab", "AK104"],
        ["PDCD1", "CTLA4"],
        "BISPECIFIC_ANTIBODY",
        "PD-1 / CTLA-4 bispecific antibody",
    ),
    (
        ["Zanidatamab", "ZW25"],
        ["ERBB2"],
        "BISPECIFIC_ANTIBODY",
        "Biparatopic anti-HER2 bispecific antibody",
    ),
    (
        ["Tarlatamab", "AMG 757"],
        ["DLL3", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "DLL3 x CD3 bispecific T-cell engager",
    ),
    (
        ["Odronextamab", "REGN1979"],
        ["MS4A1", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "CD20 x CD3 bispecific antibody",
    ),
    (
        ["Talquetamab", "JNJ-64407564"],
        ["GPRC5D", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "GPRC5D x CD3 bispecific antibody",
    ),
    (
        ["Elranatamab", "PF-06863135"],
        ["TNFRSF17", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "BCMA x CD3 bispecific antibody",
    ),
    (
        ["Teclistamab", "JNJ-64007957"],
        ["TNFRSF17", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "BCMA x CD3 bispecific antibody",
    ),
    (
        ["Glofitamab", "RO7082859"],
        ["MS4A1", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "CD20 x CD3 bispecific antibody",
    ),
    (
        ["Epcoritamab", "GEN3013"],
        ["MS4A1", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "CD20 x CD3 bispecific antibody",
    ),
    (
        ["Mosunetuzumab", "RO7030816"],
        ["MS4A1", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "CD20 x CD3 bispecific antibody",
    ),
    (
        ["Mirvetuximab soravtansine", "IMGN853"],
        ["FOLR1"],
        "ADC",
        "FRalpha-directed antibody-drug conjugate",
    ),
    (
        ["Enfortumab vedotin", "ASG-22ME"],
        ["NECTIN4"],
        "ADC",
        "Nectin-4-directed antibody-drug conjugate",
    ),
    (["Tisotumab vedotin"], ["F3"], "ADC", "Tissue factor-directed antibody-drug conjugate"),
    (
        ["Loncastuximab tesirine", "ADCT-402"],
        ["CD19"],
        "ADC",
        "CD19-directed antibody-drug conjugate",
    ),
    (
        ["Amivantamab", "JNJ-61186372"],
        ["EGFR", "MET"],
        "BISPECIFIC_ANTIBODY",
        "EGFR / c-Met bispecific antibody",
    ),
    (
        ["Zenocutuzumab", "MCLA-128"],
        ["ERBB2", "ERBB3"],
        "BISPECIFIC_ANTIBODY",
        "HER2 / HER3 bispecific antibody",
    ),
    (
        ["Petosemtamab", "MCLA-158"],
        ["EGFR", "LGR5"],
        "BISPECIFIC_ANTIBODY",
        "EGFR / LGR5 bispecific antibody",
    ),
    (["Disitamab vedotin", "RC48"], ["ERBB2"], "ADC", "HER2-directed antibody-drug conjugate"),
    (
        ["Trastuzumab rezetecan", "SHR-A1811"],
        ["ERBB2"],
        "ADC",
        "HER2-directed antibody-drug conjugate",
    ),
    (
        ["Tusamitamab ravtansine", "SAR408701"],
        ["CEACAM5"],
        "ADC",
        "CEACAM5-directed antibody-drug conjugate",
    ),
    (
        ["Sigvotatug vedotin", "SGN-B6A"],
        ["ITGB6"],
        "ADC",
        "Integrin beta-6-directed antibody-drug conjugate",
    ),
    (["Domvanalimab", "AB154"], ["TIGIT"], "ANTIBODY", "Anti-TIGIT monoclonal antibody"),
    (["Tiragolumab", "MTIG7192A"], ["TIGIT"], "ANTIBODY", "Anti-TIGIT monoclonal antibody"),
    (["Vibostolimab", "MK-7684"], ["TIGIT"], "ANTIBODY", "Anti-TIGIT monoclonal antibody"),
    (["Ociperlimab", "BGB-A1217"], ["TIGIT"], "ANTIBODY", "Anti-TIGIT monoclonal antibody"),
    (["Fianlimab", "REGN3767"], ["LAG3"], "ANTIBODY", "Anti-LAG-3 monoclonal antibody"),
    (["Relatlimab", "BMS-986016"], ["LAG3"], "ANTIBODY", "Anti-LAG-3 monoclonal antibody"),
    (["Tislelizumab", "BGB-A317"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Toripalimab", "JS001"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Sintilimab", "IBI308"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Camrelizumab", "SHR-1210"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Serplulimab", "HLX10"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Penpulimab", "AK105"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (
        ["Zimberelimab", "AB122", "GLS-010"],
        ["PDCD1"],
        "ANTIBODY",
        "Anti-PD-1 monoclonal antibody",
    ),
    (["Retifanlimab", "INCMGA00012"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Balstilimab", "AGEN2034"], ["PDCD1"], "ANTIBODY", "Anti-PD-1 monoclonal antibody"),
    (["Sugemalimab", "CS1001"], ["CD274"], "ANTIBODY", "Anti-PD-L1 monoclonal antibody"),
    (["Adebrelimab", "SHR-1316"], ["CD274"], "ANTIBODY", "Anti-PD-L1 monoclonal antibody"),
    (
        ["Envafolimab", "KN035"],
        ["CD274"],
        "ANTIBODY",
        "Subcutaneous anti-PD-L1 single-domain antibody",
    ),
    (
        ["Gotistobart", "ONC-392"],
        ["CTLA4"],
        "ANTIBODY",
        "pH-sensitive anti-CTLA-4 monoclonal antibody",
    ),
    (["Sabatolimab", "MBG453"], ["HAVCR2"], "ANTIBODY", "Anti-TIM-3 monoclonal antibody"),
    (
        ["Vobramitamab duocarmazine", "MGC018"],
        ["CD276"],
        "ADC",
        "B7-H3-directed antibody-drug conjugate",
    ),
    (
        ["Puxitatug samrotecan", "AZD8205"],
        ["VTCN1"],
        "ADC",
        "B7-H4-directed antibody-drug conjugate",
    ),
    (
        ["Emiltatug ledadotin", "XMT-1660"],
        ["VTCN1"],
        "ADC",
        "B7-H4-directed antibody-drug conjugate",
    ),
    (
        ["Xaluritamig", "AMG 509"],
        ["STEAP1", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "STEAP1 x CD3 bispecific T-cell engager",
    ),
    (
        ["Trastuzumab pamirtecan", "BNT323", "DB-1303"],
        ["ERBB2"],
        "ADC",
        "HER2-directed antibody-drug conjugate",
    ),
    (
        ["Etentamig", "ABBV-383", "TNB-383B"],
        ["TNFRSF17", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "BCMA x CD3 bispecific T-cell engager",
    ),
    (
        ["Ubamatamab", "REGN4018"],
        ["MUC16", "CD3E"],
        "BISPECIFIC_ANTIBODY",
        "MUC16 x CD3 bispecific antibody",
    ),
    (["Tifcemalimab", "JS004"], ["BTLA"], "ANTIBODY", "Anti-BTLA monoclonal antibody"),
    (
        ["Afimkibart", "RVT-3101", "PF-06480605", "RO7790121"],
        ["TNFSF15"],
        "ANTIBODY",
        "Anti-TL1A monoclonal antibody",
    ),
    (
        ["XmAb20717", "Vudalimab"],
        ["PDCD1", "CTLA4"],
        "BISPECIFIC_ANTIBODY",
        "PD-1 / CTLA-4 bispecific antibody",
    ),
    (["XmAb24306", "RO7310729"], ["IL15"], "CYTOKINE", "IL-15/IL-15Ralpha Fc fusion protein"),
    (
        ["Ramantamig", "JNJ-79635322"],
        ["TNFRSF17", "GPRC5D", "CD3E"],
        "TRISPECIFIC_ANTIBODY",
        "BCMA x GPRC5D x CD3 trispecific antibody",
    ),
]

CURATED_ONCOLOGY_DRUG_TARGETS: dict[str, tuple[list[str], str, str]] = {}
for _names, _syms, _action, _moa in _RAW_CURATED_DRUGS:
    for _n in _names:
        _k = drug_service.normalize_alias_key(_n)
        if _k:
            CURATED_ONCOLOGY_DRUG_TARGETS[_k] = (_syms, _action, _moa)


@dataclass(slots=True)
class ExtractedTarget:
    """Target extraction result with provenance."""

    hgnc_symbol: str
    protein_name: str
    action_type: str | None = None
    mechanism_of_action: str | None = None
    source_stage: str = "stage3_trial_text"
    evidence: str | None = None


@dataclass(slots=True)
class TargetBackfillSummary:
    """Summary metrics from running target backfill."""

    drugs_checked: int = 0
    drugs_linked: int = 0
    links_created: int = 0
    targets_created: int = 0
    stage1_norm_drugs: int = 0
    stage2_curated_drugs: int = 0
    stage3_name_drugs: int = 0
    stage3_trial_text_drugs: int = 0
    stage4_llm_drugs: int = 0
    dry_run: bool = False
    sample_links: list[dict[str, Any]] = field(default_factory=list)


_SUFFIX_PATTERNS = [
    re.compile(
        r"\s*[-–—]\s*(?:parenteral|intravenous|subcutaneous|oral|iv|sc)\s*\d*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"\s*\((?:therapeutic|imaging|diagnostic|intravenous|subcutaneous|"
        r"oral|iv|sc|monotherapy)\)\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"\s+(?:injection|solution|infusion|monotherapy|suspension|tablet|capsule|powder)\s*$",
        re.IGNORECASE,
    ),
    re.compile(r"\s+(?:IV|SC)\s*$", re.IGNORECASE),
]


def strip_drug_formulation_suffix(name: str) -> str:
    """Strip formulation, route, and trial-role suffixes from a drug name."""
    cleaned = re.sub(r"\s+", " ", name.strip())
    for _ in range(3):
        updated = cleaned
        for pat in _SUFFIX_PATTERNS:
            updated = pat.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned if len(cleaned) >= 2 else name.strip()


def split_combo_drug_name(name: str) -> list[str]:
    """Split explicit combination names like 'Trastuzumab+Pertuzumab' into component names."""
    cleaned = strip_drug_formulation_suffix(name)
    if not any(sep in cleaned for sep in ("+", " / ", ";", " and ", " & ")):
        return []
    # Do not split target pairs or chemical brackets
    if re.search(r"\b(?:anti|bispecific|trispecific|car-t)\b", cleaned, re.IGNORECASE):
        return []
    parts = re.split(
        r"\s*(?:\+|;|&|(?:\s/\s)|(?:\sand\s))\s*", cleaned, flags=re.IGNORECASE
    )
    parts = [strip_drug_formulation_suffix(p) for p in parts if p and len(p.strip()) >= 3]
    if not (2 <= len(parts) <= 3):
        return []
    # Reject if any component is purely a target name rather than a drug name
    for part in parts:
        if _norm_target_key(part) in ONCOLOGY_TARGET_ALIASES:
            return []
    return parts


def _resolve_target_phrase(phrase: str) -> list[tuple[str, str]]:
    """Parse a matched target phrase into unique canonical (hgnc_symbol, protein_name) pairs."""
    normalized_phrase = re.sub(r"(?<=[A-Z0-9])x(?=[A-Z0-9])|×", " / ", phrase)
    resolved: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in TARGET_TOKEN_RE.finditer(normalized_phrase):
        token = match.group(1)
        info = ONCOLOGY_TARGET_ALIASES.get(_norm_target_key(token))
        if info and info[0] not in seen:
            seen.add(info[0])
            resolved.append(info)
    return resolved


def extract_targets_from_drug_name(drug_name: str) -> list[ExtractedTarget]:
    """Extract targets when the drug's own name contains an explicit target + modality cue."""
    cleaned = strip_drug_formulation_suffix(drug_name)
    has_cue = bool(_DRUG_NAME_HAS_CUE_RE.search(cleaned))
    car_matches = list(_CAR_COMPACT_RE.finditer(cleaned))
    multi_x_matches = list(_MULTI_TARGET_X_RE.finditer(cleaned))
    if not has_cue and not car_matches and not multi_x_matches:
        return []

    found: list[ExtractedTarget] = []
    seen: set[str] = set()

    def _add_from_phrase(phrase: str) -> None:
        for symbol, prot_name in _resolve_target_phrase(phrase):
            if symbol not in seen:
                seen.add(symbol)
                found.append(
                    ExtractedTarget(
                        hgnc_symbol=symbol,
                        protein_name=prot_name,
                        action_type="TARGETED_AGENT",
                        mechanism_of_action=f"Extracted from drug name '{drug_name}' [name-cue]",
                        source_stage="stage3_name",
                        evidence=cleaned,
                    )
                )

    if has_cue:
        for match in _DRUG_NAME_MODALITY_RE.finditer(cleaned):
            _add_from_phrase(match.group(0))
    for match in car_matches:
        _add_from_phrase(match.group(1))
    for match in multi_x_matches:
        resolved = _resolve_target_phrase(match.group(0))
        if len(resolved) >= 2:
            _add_from_phrase(match.group(0))
    return found


def extract_targets_from_intervention_metadata(
    drug_name: str,
    interventions: list[dict[str, Any]] | None,
    nct_id: str,
) -> list[ExtractedTarget]:
    """Mine matched intervention's other_names and description for molecular targets."""
    if not interventions:
        return []
    drug_key = drug_service.normalize_alias_key(strip_drug_formulation_suffix(drug_name))
    raw_key = drug_service.normalize_alias_key(drug_name)
    if not drug_key and not raw_key:
        return []

    found: dict[str, ExtractedTarget] = {}
    for item in interventions:
        if not isinstance(item, dict):
            continue
        iname = str(item.get("name") or "").strip()
        if not iname:
            continue
        ikey = drug_service.normalize_alias_key(strip_drug_formulation_suffix(iname))
        iraw_key = drug_service.normalize_alias_key(iname)
        if ikey not in (drug_key, raw_key) and iraw_key not in (drug_key, raw_key):
            continue

        # 1. Check other_names via curated lookup + explicit target-cue extraction
        for other in item.get("other_names") or []:
            other_str = str(other).strip()
            if not other_str:
                continue
            ok = drug_service.normalize_alias_key(strip_drug_formulation_suffix(other_str))
            if ok in CURATED_ONCOLOGY_DRUG_TARGETS:
                syms, action_type, moa_label = CURATED_ONCOLOGY_DRUG_TARGETS[ok]
                for sym in syms:
                    if sym not in found:
                        found[sym] = ExtractedTarget(
                            hgnc_symbol=sym,
                            protein_name=CANONICAL_TARGET_NAMES.get(sym, sym),
                            action_type=action_type,
                            mechanism_of_action=f"{moa_label} [other-name:{other_str[:60]}]",
                            source_stage="stage2_curated",
                            evidence=f"{nct_id} other_name: {other_str}",
                        )
            for ext in extract_targets_from_drug_name(other_str):
                if ext.hgnc_symbol not in found:
                    found[ext.hgnc_symbol] = ExtractedTarget(
                        hgnc_symbol=ext.hgnc_symbol,
                        protein_name=ext.protein_name,
                        action_type=ext.action_type,
                        mechanism_of_action=(
                            f"From {nct_id} other_name '{other_str[:80]}' [other-name-cue]"
                        ),
                        source_stage="stage3_name",
                        evidence=f"{nct_id}: {other_str}",
                    )

        # 2. Check intervention description using NCIt-style pharmacology clause parser
        desc = str(item.get("description") or "").strip()
        if desc:
            from src.ingestion.ncit import extract_targets_from_ncit_definition

            for ext in extract_targets_from_ncit_definition(desc, concept_code=nct_id):
                if ext.hgnc_symbol not in found:
                    found[ext.hgnc_symbol] = ExtractedTarget(
                        hgnc_symbol=ext.hgnc_symbol,
                        protein_name=ext.protein_name,
                        action_type=ext.action_type,
                        mechanism_of_action=f"From {nct_id} description [interv-desc]",
                        source_stage="stage3_trial_text",
                        evidence=f"{nct_id}: {desc[:120]}",
                    )
    return list(found.values())


def _build_drug_match_patterns(drug_name: str) -> list[re.Pattern[str]]:
    """Build regex patterns matching drug_name and its hyphen/space variants in trial titles."""
    variants: list[str] = []
    for cand in (drug_name.strip(), strip_drug_formulation_suffix(drug_name)):
        if cand and cand not in variants:
            variants.append(cand)
        # Handle radiolabeled prefix like "[225Ac]Ac-AKY-2519" -> also allow "AKY-2519"
        stripped_rad = re.sub(
            r"^\[?\d{2,3}[A-Za-z]{1,2}\]?(?:[A-Za-z]{1,2})?[-\s]+", "", cand
        ).strip()
        if stripped_rad and len(stripped_rad) >= 5 and stripped_rad not in variants:
            variants.append(stripped_rad)

    patterns: list[re.Pattern[str]] = []
    for var in variants:
        tokens = [re.escape(tok) for tok in re.split(r"[-\s]+", var) if tok]
        if not tokens:
            continue
        pat_str = r"(?<![A-Za-z0-9])" + r"[-\s]*".join(tokens) + r"(?![A-Za-z0-9])"
        patterns.append(re.compile(pat_str, re.IGNORECASE))
    return patterns


def extract_targets_from_trial_titles(
    drug_name: str,
    trials: list[tuple[str, str | None, str | None]],
) -> list[ExtractedTarget]:
    """Extract targets from trial titles using strict local drug-target binding patterns."""
    drug_patterns = _build_drug_match_patterns(drug_name)
    if not drug_patterns:
        return []

    drug_alt = "(?:" + "|".join(p.pattern for p in drug_patterns) + ")"

    # Pattern A: "<TargetPhrase> <ModalityCue> (<Drug>)"
    pat_a = re.compile(
        r"(?P<targets>"
        + _MULTI_TARGET_PHRASE
        + r")"
        + _MODALITY_PREFIX_QUALIFIER
        + r"\s+"
        + _MODALITY_CUES
        + r"\s*\(\s*"
        + drug_alt
        + r"\s*\)",
        re.IGNORECASE,
    )

    # Pattern B: "<Drug>[, ]+(?:a|an)?\s*<TargetPhrase>[- ]?(?:directed|targeted)?\s*<ModalityCue>"
    pat_b = re.compile(
        drug_alt
        + r"(?:\s*,\s*(?:an?|the)\s+|\s+)"
        + r"(?P<targets>"
        + _MULTI_TARGET_PHRASE
        + r")"
        + _MODALITY_PREFIX_QUALIFIER
        + r"\s+"
        + _MODALITY_CUES,
        re.IGNORECASE,
    )

    # Pattern C: "<TargetPhrase>[-directed/targeted] <ModalityCue> (?:called |named )?<Drug>"
    pat_c = re.compile(
        r"(?P<targets>"
        + _MULTI_TARGET_PHRASE
        + r")"
        + _MODALITY_PREFIX_QUALIFIER
        + r"\s+"
        + _MODALITY_CUES
        + r"\s+(?:called\s+|named\s+)?"
        + drug_alt,
        re.IGNORECASE,
    )

    found: dict[str, ExtractedTarget] = {}
    for nct_id, brief_title, official_title in trials:
        for title in (official_title, brief_title):
            if not title:
                continue
            for pat in (pat_a, pat_b, pat_c):
                for match in pat.finditer(title):
                    span_text = match.group(0)
                    if _FORBIDDEN_SPAN_RE.search(span_text):
                        continue
                    targets_group = match.group("targets")
                    for symbol, prot_name in _resolve_target_phrase(targets_group):
                        if symbol not in found:
                            found[symbol] = ExtractedTarget(
                                hgnc_symbol=symbol,
                                protein_name=prot_name,
                                action_type="TARGETED_AGENT",
                                mechanism_of_action=(
                                    f"Extracted from {nct_id} title: {span_text[:120]} [trial-text]"
                                ),
                                source_stage="stage3_trial_text",
                                evidence=f"{nct_id}: {span_text}",
                            )
    return list(found.values())


async def _extract_targets_via_llm(
    client: httpx.AsyncClient,
    batch: list[tuple[Drug, list[tuple[str, str | None, str | None]]]],
    valid_symbols: set[str],
) -> dict[int, list[ExtractedTarget]]:
    """Optional Stage 4: batch LLM extraction using configured OpenAI-compatible endpoint."""
    if not intelligence_settings.is_configured or not batch:
        return {}

    items_payload = []
    for drug, trials in batch:
        items_payload.append(
            {
                "drug_id": drug.id,
                "drug_name": drug.canonical_name,
                "modality": drug.modality,
                "trial_titles": [
                    f"{nct}: {off or brief or ''}"[:260]
                    for nct, brief, off in trials[:3]
                ],
            }
        )

    system_prompt = (
        "You are an oncology pharmacology curator. For each investigational drug, "
        "identify ONLY its direct molecular target(s) as HGNC gene symbols (e.g., PDCD1, CD274, "
        "ERBB2, TACSTD2, CD276, NECTIN4, DLL3, TNFRSF17, FOLH1, MS4A1). "
        "Do NOT return targets of combination partners or patient selection biomarkers unless the "
        "drug itself targets them. Return strict JSON: "
        '{"results": [{"drug_id": int, "targets": [{"hgnc_symbol": str, '
        '"confidence": "HIGH"|"MEDIUM"|"LOW", "evidence_quote": str}]}]}'
    )

    url = f"{intelligence_settings.openai_baseurl.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {intelligence_settings.openai_apikey}"}
    payload = {
        "model": intelligence_settings.model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(items_payload, ensure_ascii=False)},
        ],
    }

    resp = await client.post(
        url,
        headers=headers,
        json=payload,
        timeout=intelligence_settings.llm_timeout_seconds,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    parsed = json.loads(content)

    out: dict[int, list[ExtractedTarget]] = {}
    for item in parsed.get("results") or []:
        did = item.get("drug_id")
        if not isinstance(did, int):
            continue
        extracted: list[ExtractedTarget] = []
        for t in item.get("targets") or []:
            conf = str(t.get("confidence") or "").upper()
            quote = str(t.get("evidence_quote") or "").strip()
            raw_sym = str(t.get("hgnc_symbol") or "").strip()
            if conf not in ("HIGH", "MEDIUM") or not quote or not raw_sym:
                continue
            alias_info = ONCOLOGY_TARGET_ALIASES.get(_norm_target_key(raw_sym))
            if alias_info:
                sym, pname = alias_info
            elif raw_sym.upper() in valid_symbols:
                sym = raw_sym.upper()
                pname = CANONICAL_TARGET_NAMES.get(sym, sym)
            else:
                continue
            extracted.append(
                ExtractedTarget(
                    hgnc_symbol=sym,
                    protein_name=pname,
                    action_type="TARGETED_AGENT",
                    mechanism_of_action=f"LLM extracted: {quote[:140]} [llm]",
                    source_stage="stage4_llm",
                    evidence=quote,
                )
            )
        if extracted:
            out[did] = extracted
    return out


async def run_target_backfill(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    modalities: list[str] | None = None,
    limit: int | None = None,
    use_llm: bool = False,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
) -> TargetBackfillSummary:
    """Run multi-stage target backfill for missing-target INNOVATIVE drugs."""
    emit = progress or (lambda msg: logger.info("%s", msg))
    summary = TargetBackfillSummary(dry_run=dry_run)

    if use_llm and not intelligence_settings.is_configured:
        emit(
            "Warning: --use-llm requested but openai_apikey is not configured; "
            "skipping Stage 4 LLM."
        )
        use_llm = False

    async with session_factory() as session:
        # Load existing targets
        existing_targets: dict[str, Target] = {}
        for tgt in (await session.execute(select(Target))).scalars():
            existing_targets[tgt.hgnc_symbol] = tgt

        # Load existing DrugTarget pairs and targets per drug_id
        existing_dt_pairs: set[tuple[int, int]] = set()
        targets_by_drug_id: dict[int, list[tuple[Target, str | None, str | None]]] = defaultdict(
            list
        )
        dt_rows = (
            await session.execute(
                select(DrugTarget, Target).join(Target, Target.id == DrugTarget.target_id)
            )
        ).all()
        for dt, tgt in dt_rows:
            existing_dt_pairs.add((dt.drug_id, dt.target_id))
            targets_by_drug_id[dt.drug_id].append((tgt, dt.action_type, dt.mechanism_of_action))

        # Build lookup from normalized drug name/alias -> source drug_id that ALREADY has targets
        linked_name_to_drug: dict[str, tuple[int, str]] = {}
        for d in (await session.execute(select(Drug))).scalars():
            if d.id not in targets_by_drug_id:
                continue
            for raw_name in (d.canonical_name, d.inn_name):
                if raw_name:
                    k = drug_service.normalize_alias_key(raw_name)
                    if k and k not in linked_name_to_drug:
                        linked_name_to_drug[k] = (d.id, d.canonical_name)

        alias_rows = (
            await session.execute(
                select(EntityAlias).where(EntityAlias.entity_type == EntityType.DRUG)
            )
        ).scalars()
        for al in alias_rows:
            if al.entity_id in targets_by_drug_id and al.normalized_key:
                linked_name_to_drug.setdefault(al.normalized_key, (al.entity_id, al.alias))

        # Query missing-target INNOVATIVE drugs ordered by trial count descending
        has_target_subq = select(DrugTarget.id).where(DrugTarget.drug_id == Drug.id).exists()
        stmt = (
            select(Drug, func.count(TrialDrug.clinical_trial_id).label("tc"))
            .outerjoin(TrialDrug, TrialDrug.drug_id == Drug.id)
            .where(Drug.drug_role == DrugRole.INNOVATIVE, ~has_target_subq)
            .group_by(Drug.id)
            .order_by(func.count(TrialDrug.clinical_trial_id).desc(), Drug.id.asc())
        )
        if modalities:
            stmt = stmt.where(Drug.modality.in_(modalities))
        if limit is not None:
            stmt = stmt.limit(limit)

        candidates = list((await session.execute(stmt)).all())
        summary.drugs_checked = len(candidates)

        candidate_ids = [d.id for d, _ in candidates]
        trials_by_drug: dict[int, list[tuple[str, str | None, str | None]]] = defaultdict(list)
        interventions_by_drug: dict[int, list[tuple[str, list[dict[str, Any]] | None]]] = (
            defaultdict(list)
        )
        if candidate_ids:
            # Chunk IN clause for SQLite safety
            for idx in range(0, len(candidate_ids), 500):
                chunk_ids = candidate_ids[idx : idx + 500]
                t_rows = (
                    await session.execute(
                        select(
                            TrialDrug.drug_id,
                            ClinicalTrial.nct_id,
                            ClinicalTrial.brief_title,
                            ClinicalTrial.official_title,
                            ClinicalTrial.interventions_json,
                            ClinicalTrial.extra_meta,
                        )
                        .join(ClinicalTrial, ClinicalTrial.id == TrialDrug.clinical_trial_id)
                        .where(TrialDrug.drug_id.in_(chunk_ids))
                    )
                ).all()
                for did, nct, brief, official, interv_json, extra_meta in t_rows:
                    brief_summary = (
                        str(extra_meta.get("brief_summary"))
                        if isinstance(extra_meta, dict) and extra_meta.get("brief_summary")
                        else None
                    )
                    trials_by_drug[did].append((nct, brief, official or brief_summary))
                    if brief_summary and official:
                        trials_by_drug[did].append((nct, None, brief_summary))
                    if interv_json:
                        interventions_by_drug[did].append((nct, interv_json))

        llm_pending: list[tuple[Drug, list[tuple[str, str | None, str | None]]]] = []

        async def _apply_extracted(
            drug: Drug, extracted: list[ExtractedTarget], stage: str
        ) -> None:
            if not extracted:
                return
            summary.drugs_linked += 1
            if len(summary.sample_links) < 30:
                summary.sample_links.append(
                    {
                        "drug_id": drug.id,
                        "canonical_name": drug.canonical_name,
                        "modality": drug.modality,
                        "stage": stage,
                        "targets": [e.hgnc_symbol for e in extracted],
                        "evidence": extracted[0].evidence,
                    }
                )
            if dry_run:
                summary.links_created += len(extracted)
                return

            now_iso = datetime.now(UTC).isoformat()
            meta = dict(drug.extra_meta or {})
            meta["target_enrichment"] = {
                "stage": stage,
                "targets": [e.hgnc_symbol for e in extracted],
                "updated_at": now_iso,
            }
            drug.extra_meta = meta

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

        for drug, _tc in candidates:
            # Stage 1: L1 Name Normalization & Combo Decomposition
            stripped = strip_drug_formulation_suffix(drug.canonical_name)
            stripped_key = drug_service.normalize_alias_key(stripped)
            stage1_extracted: list[ExtractedTarget] = []
            seen_syms: set[str] = set()

            if stripped_key and stripped_key in linked_name_to_drug:
                src_id, src_name = linked_name_to_drug[stripped_key]
                for tgt, act, _moa in targets_by_drug_id[src_id]:
                    if tgt.hgnc_symbol not in seen_syms:
                        seen_syms.add(tgt.hgnc_symbol)
                        stage1_extracted.append(
                            ExtractedTarget(
                                hgnc_symbol=tgt.hgnc_symbol,
                                protein_name=tgt.name or tgt.hgnc_symbol,
                                action_type=act,
                                mechanism_of_action=f"Inherited from {src_name} [name-norm]",
                                source_stage="stage1_norm",
                                evidence=src_name,
                            )
                        )
            else:
                for comp in split_combo_drug_name(drug.canonical_name):
                    comp_key = drug_service.normalize_alias_key(comp)
                    if comp_key in linked_name_to_drug:
                        src_id, src_name = linked_name_to_drug[comp_key]
                        for tgt, act, _moa in targets_by_drug_id[src_id]:
                            if tgt.hgnc_symbol not in seen_syms:
                                seen_syms.add(tgt.hgnc_symbol)
                                stage1_extracted.append(
                                    ExtractedTarget(
                                        hgnc_symbol=tgt.hgnc_symbol,
                                        protein_name=tgt.name or tgt.hgnc_symbol,
                                        action_type=act,
                                        mechanism_of_action=(
                                            f"Inherited from {src_name} [combo-split]"
                                        ),
                                        source_stage="stage1_norm",
                                        evidence=f"{drug.canonical_name} -> {src_name}",
                                    )
                                )

            if stage1_extracted:
                summary.stage1_norm_drugs += 1
                await _apply_extracted(drug, stage1_extracted, "stage1_norm")
                continue

            # Stage 2: Curated Modern Oncology Biologics Dictionary
            curated_hit = None
            for cand_name in (drug.canonical_name, stripped, drug.inn_name):
                if not cand_name:
                    continue
                ck = drug_service.normalize_alias_key(cand_name)
                if ck in CURATED_ONCOLOGY_DRUG_TARGETS:
                    curated_hit = (cand_name, CURATED_ONCOLOGY_DRUG_TARGETS[ck])
                    break
            if curated_hit is None:
                for comp in split_combo_drug_name(drug.canonical_name):
                    ck = drug_service.normalize_alias_key(comp)
                    if ck in CURATED_ONCOLOGY_DRUG_TARGETS:
                        curated_hit = (comp, CURATED_ONCOLOGY_DRUG_TARGETS[ck])
                        break

            if curated_hit is not None:
                matched_name, (syms, action_type, moa_label) = curated_hit
                stage2_extracted = [
                    ExtractedTarget(
                        hgnc_symbol=sym,
                        protein_name=CANONICAL_TARGET_NAMES.get(sym, sym),
                        action_type=action_type,
                        mechanism_of_action=f"{moa_label} [curated]",
                        source_stage="stage2_curated",
                        evidence=matched_name,
                    )
                    for sym in syms
                ]
                summary.stage2_curated_drugs += 1
                await _apply_extracted(drug, stage2_extracted, "stage2_curated")
                continue

            # Stage 3a: Drug-name target + modality cue & intervention metadata (other_names / desc)
            stage3_name = extract_targets_from_drug_name(drug.canonical_name)
            if stage3_name:
                summary.stage3_name_drugs += 1
                await _apply_extracted(drug, stage3_name, "stage3_name")
                continue

            interv_extracted: list[ExtractedTarget] = []
            seen_interv_syms: set[str] = set()
            for nct_id, interv_json in interventions_by_drug.get(drug.id, []):
                for ext in extract_targets_from_intervention_metadata(
                    drug.canonical_name, interv_json, nct_id
                ):
                    if ext.hgnc_symbol not in seen_interv_syms:
                        seen_interv_syms.add(ext.hgnc_symbol)
                        interv_extracted.append(ext)
            if interv_extracted:
                stage_label = interv_extracted[0].source_stage
                if stage_label == "stage2_curated":
                    summary.stage2_curated_drugs += 1
                elif stage_label == "stage3_name":
                    summary.stage3_name_drugs += 1
                else:
                    summary.stage3_trial_text_drugs += 1
                await _apply_extracted(drug, interv_extracted, stage_label)
                continue

            # Stage 3b: Strict trial-title local binding extraction
            drug_trials = trials_by_drug.get(drug.id, [])
            stage3_trials = extract_targets_from_trial_titles(drug.canonical_name, drug_trials)
            if stage3_trials:
                summary.stage3_trial_text_drugs += 1
                await _apply_extracted(drug, stage3_trials, "stage3_trial_text")
                continue

            if use_llm and drug_trials:
                llm_pending.append((drug, drug_trials))

        # Stage 4: Optional LLM extraction for remaining drugs with trial context
        if use_llm and llm_pending:
            valid_symbols = set(existing_targets.keys()) | set(CANONICAL_TARGET_NAMES.keys())
            async with httpx.AsyncClient() as client:
                for idx in range(0, len(llm_pending), 15):
                    batch = llm_pending[idx : idx + 15]
                    try:
                        llm_results = await _extract_targets_via_llm(client, batch, valid_symbols)
                    except Exception as exc:
                        emit(f"Warning: LLM batch failed ({exc}); stopping Stage 4.")
                        break
                    for drug, _ in batch:
                        extracted = llm_results.get(drug.id)
                        if extracted:
                            summary.stage4_llm_drugs += 1
                            await _apply_extracted(drug, extracted, "stage4_llm")

        if not dry_run:
            await session.commit()

    emit(
        f"Target backfill complete (dry_run={dry_run}): checked={summary.drugs_checked}, "
        f"linked={summary.drugs_linked}, links_created={summary.links_created}, "
        f"targets_created={summary.targets_created} "
        f"[s1={summary.stage1_norm_drugs}, s2={summary.stage2_curated_drugs}, "
        f"s3_name={summary.stage3_name_drugs}, s3_title={summary.stage3_trial_text_drugs}, "
        f"s4_llm={summary.stage4_llm_drugs}]"
    )
    return summary
