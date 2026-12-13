from enum import StrEnum


class DrugModality(StrEnum):
    """High-level therapeutic modality classification."""

    SMALL_MOLECULE = "SMALL_MOLECULE"
    MONOCLONAL_ANTIBODY = "MONOCLONAL_ANTIBODY"
    BISPECIFIC = "BISPECIFIC"
    ADC = "ADC"
    PROTAC = "PROTAC"
    CELL_THERAPY = "CELL_THERAPY"
    VACCINE = "VACCINE"
    NUCLEIC_ACID = "NUCLEIC_ACID"
    OTHER = "OTHER"


class SequenceType(StrEnum):
    """Biological macromolecule sequence type."""

    AMINO_ACID = "AMINO_ACID"
    NUCLEOTIDE = "NUCLEOTIDE"
    CDR_H3 = "CDR_H3"


class SequenceEntityType(StrEnum):
    """Entity kind owning a biological sequence record."""

    DRUG = "DRUG"
    TARGET = "TARGET"


class EntityType(StrEnum):
    """Canonical entity types participating in alias resolution and doc links."""

    DRUG = "DRUG"
    TARGET = "TARGET"
    INDICATION = "INDICATION"
    ORGANIZATION = "ORGANIZATION"


class AliasType(StrEnum):
    """Classification of an entity alias."""

    CODE_NAME = "CODE_NAME"
    INN = "INN"
    BRAND = "BRAND"
    ZH_NAME = "ZH_NAME"
    SYNONYM = "SYNONYM"


class OrgRole(StrEnum):
    """Organization role in a drug asset's lifecycle."""

    ORIGINATOR = "ORIGINATOR"
    LICENSEE = "LICENSEE"
    CO_DEVELOPER = "CO_DEVELOPER"
    SPONSOR = "SPONSOR"


class ReviewStatus(StrEnum):
    """Human-in-the-loop verification status."""

    AUTO = "AUTO"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class DrugRole(StrEnum):
    """Pipeline classification distinguishing innovative assets from legacy backbones/noise."""

    INNOVATIVE = "INNOVATIVE"
    CHEMO_BACKBONE = "CHEMO_BACKBONE"
    SUPPORTIVE = "SUPPORTIVE"
    NON_DRUG_NOISE = "NON_DRUG_NOISE"


class DrugScope(StrEnum):
    """Preset scope filter for the drug pipeline library."""

    PIPELINE = "pipeline"
    INNOVATIVE = "innovative"
    ALL = "all"


class DrugSortBy(StrEnum):
    """Supported sort orders for drug listing endpoints."""

    ACTIVITY = "activity"
    LATEST_ACTIVITY = "latest_activity"
    PRIMARY_TRIALS = "primary_trials"
    TOTAL_TRIALS = "total_trials"
    PHASE = "phase"


class ErrorCode(StrEnum):
    """Domain error codes for the drugs domain."""

    DRUG_NOT_FOUND = "DRUG_NOT_FOUND"
    TARGET_NOT_FOUND = "TARGET_NOT_FOUND"


DRUG_INTERVENTION_TYPES: frozenset[str] = frozenset({"DRUG", "BIOLOGICAL", "COMBINATION_PRODUCT"})

EXCLUDED_INTERVENTION_TERMS: frozenset[str] = frozenset(
    {
        "placebo",
        "placebo oral tablet",
        "matching placebo",
        "saline",
        "normal saline",
        "0.9% sodium chloride",
        "sodium chloride",
        "standard of care",
        "soc",
        "best supportive care",
        "bsc",
        "observation",
        "no intervention",
        "sham",
        "vehicle",
        "sugar pill",
        "control",
        "active comparator",
        "chemotherapy",
        "immunotherapy",
        "radiation",
        "surgery",
        "rescue medication",
        "hormone therapy",
        "androgen deprivation therapy",
        "cancer therapeutic procedure",
        "treatment",
        "standard therapy",
        "radiotherapy",
        "radiation therapy",
        "external beam radiation",
        "brachytherapy",
        "active surveillance",
        "follow-up",
        "biopsy",
        "blood draw",
        "pet scan",
        "mri",
        "ct scan",
        "quality of life",
        "questionnaire",
        "dietary supplement",
        "exercise",
        "physical activity",
        "counseling",
        "education",
        "supportive care",
        "palliative care",
        "investigational drug",
        "study drug",
        "usual care",
        "routine care",
        "physician choice",
        "physician's choice",
        "doctor's choice",
    }
)

CHEMO_BACKBONE_TERMS: frozenset[str] = frozenset(
    {
        "carboplatin",
        "cisplatin",
        "oxaliplatin",
        "nedaplatin",
        "lobaplatin",
        "cyclophosphamide",
        "ifosfamide",
        "paclitaxel",
        "docetaxel",
        "cabazitaxel",
        "nab-paclitaxel",
        "nab paclitaxel",
        "gemcitabine",
        "fluorouracil",
        "5-fluorouracil",
        "5-fu",
        "capecitabine",
        "tegafur",
        "s-1",
        "pemetrexed",
        "methotrexate",
        "doxorubicin",
        "epirubicin",
        "daunorubicin",
        "idarubicin",
        "liposomal doxorubicin",
        "irinotecan",
        "topotecan",
        "etoposide",
        "teniposide",
        "vincristine",
        "vinblastine",
        "vinorelbine",
        "temozolomide",
        "fludarabine",
        "bendamustine",
        "melphalan",
        "busulfan",
        "chlorambucil",
        "bleomycin",
        "mitomycin",
        "mitomycin c",
        "cytarabine",
        "azacitidine",
        "decitabine",
        "mercaptopurine",
        "hydroxyurea",
        "dacarbazine",
        "lomustine",
        "carmustine",
        "mitoxantrone",
        "thiotepa",
        "trabectedin",
        "eribulin",
        "procarbazine",
        "streptozocin",
        "clofarabine",
        "cladribine",
        "pentostatin",
        "nelarabine",
        "busulphan",
    }
)

SUPPORTIVE_TERMS: frozenset[str] = frozenset(
    {
        "dexamethasone",
        "prednisone",
        "prednisolone",
        "methylprednisolone",
        "hydrocortisone",
        "ondansetron",
        "granisetron",
        "palonosetron",
        "aprepitant",
        "fosaprepitant",
        "rolapitant",
        "netupitant",
        "filgrastim",
        "pegfilgrastim",
        "lenograstim",
        "lipegfilgrastim",
        "leucovorin",
        "calcium folinate",
        "folinic acid",
        "folic acid",
        "vitamin b12",
        "cyanocobalamin",
        "mesna",
        "diphenhydramine",
        "acetaminophen",
        "paracetamol",
        "ibuprofen",
        "lidocaine",
        "morphine",
        "fentanyl",
        "oxycodone",
        "hydromorphone",
        "tramadol",
        "zoledronic acid",
        "pamidronate",
        "ranitidine",
        "famotidine",
        "omeprazole",
        "pantoprazole",
        "lorazepam",
        "metoclopramide",
        "olanzapine",
        "allopurinol",
        "rasburicase",
        "amifostine",
        "dexrazoxane",
        "mannitol",
        "heparin",
        "enoxaparin",
        "aspirin",
        "metformin",
        "covid-19 vaccine",
        "mrna covid-19 vaccine",
        "influenza vaccine",
    }
)

_SALT_FORMULATION_SUFFIXES: tuple[str, ...] = (
    " injection",
    " infusion",
    " tablet",
    " tablets",
    " capsule",
    " capsules",
    " solution",
    " iv",
    " oral",
    " hydrochloride",
    " hcl",
    " sodium",
    " phosphate",
    " sulfate",
    " mesylate",
    " tartrate",
    " acetate",
    " maleate",
    " citrate",
    " succinate",
    " protein-bound",
    " protein bound",
    " liposomal",
    " liposome",
    " pegylated",
    " disodium",
)

PHASE_PRIORITY: dict[str, int] = {
    "EARLY_PHASE1": 1,
    "PHASE1": 2,
    "PHASE1/PHASE2": 3,
    "PHASE2": 4,
    "PHASE2/PHASE3": 5,
    "PHASE3": 6,
    "PHASE4": 7,
    "APPROVED": 8,
}

_ADC_SUFFIXES = (
    "deruxtecan",
    "vedotin",
    "govitecan",
    "emtansine",
    "ozogamicin",
    "mafodotin",
    "soravtansine",
    "tesirine",
    "ravtansine",
    "mertansine",
    "pasudotox",
)

_SMALL_MOLECULE_SUFFIXES = (
    "tinib",
    "ciclib",
    "parib",
    "zomib",
    "lisib",
    "rafenib",
    "metinib",
    "sertib",
    "lutamide",
    "platin",
    "rubicin",
    "taxel",
    "tecan",
    "stat",
    "degib",
    "clax",
    "imod",
    "nib",
)


def higher_phase(current: str | None, candidate: str | None) -> str | None:
    """Return whichever clinical/regulatory phase is more advanced."""
    if not candidate:
        return current
    if not current:
        return candidate
    if PHASE_PRIORITY.get(candidate, 0) > PHASE_PRIORITY.get(current, 0):
        return candidate
    return current


def infer_modality(
    name: str,
    intervention_type: str | None = None,
    chembl_type: str | None = None,
) -> DrugModality:
    """Infer drug modality from INN/name patterns, intervention type, or ChEMBL molecule type."""
    lower = name.strip().lower()

    if any(
        token in lower for token in ("car-t", "car t", "tcr-t", "til ", "nk cell", "cell therapy")
    ):
        return DrugModality.CELL_THERAPY
    if any(token in lower for token in ("mrna-", "mrna ", "vaccine", "vax")):
        return DrugModality.VACCINE
    if any(token in lower for token in ("protac", "degrader")):
        return DrugModality.PROTAC
    if any(token in lower for token in ("sirna", "aso ", "antisense", "oligonucleotide")):
        return DrugModality.NUCLEIC_ACID
    if any(suffix in lower for suffix in _ADC_SUFFIXES) or "adc" in lower.split():
        return DrugModality.ADC
    if "bispecific" in lower or any(
        lower.endswith(suffix) for suffix in ("tamab", "mig", "tebentafusp")
    ):
        return DrugModality.BISPECIFIC
    if any(token in lower for token in ("mab", "cept")):
        return DrugModality.MONOCLONAL_ANTIBODY
    if any(lower.endswith(suffix) for suffix in _SMALL_MOLECULE_SUFFIXES):
        return DrugModality.SMALL_MOLECULE

    if chembl_type:
        ct = chembl_type.lower()
        if "antibody" in ct:
            return DrugModality.MONOCLONAL_ANTIBODY
        if "small molecule" in ct:
            return DrugModality.SMALL_MOLECULE
        if "oligonucleotide" in ct:
            return DrugModality.NUCLEIC_ACID

    if intervention_type == "BIOLOGICAL":
        return DrugModality.MONOCLONAL_ANTIBODY
    if intervention_type == "DRUG":
        return DrugModality.SMALL_MOLECULE
    return DrugModality.OTHER


def _strip_salt_or_formulation(lower_name: str) -> str:
    """Strip common salt or dosage-form suffixes for backbone/supportive matching."""
    cleaned = lower_name.strip()
    changed = True
    while changed:
        changed = False
        for suffix in _SALT_FORMULATION_SUFFIXES:
            if cleaned.endswith(suffix) and len(cleaned) > len(suffix) + 2:
                cleaned = cleaned[: -len(suffix)].strip()
                changed = True
    return cleaned


def classify_drug_role(canonical_name: str, inn_name: str | None = None) -> DrugRole:
    """Classify a drug record as INNOVATIVE, CHEMO_BACKBONE, SUPPORTIVE, or NON_DRUG_NOISE."""
    candidates = [canonical_name, inn_name]
    normalized_list = [c.strip().lower() for c in candidates if c and c.strip()]
    if not normalized_list:
        return DrugRole.NON_DRUG_NOISE

    for norm in normalized_list:
        if norm in EXCLUDED_INTERVENTION_TERMS:
            return DrugRole.NON_DRUG_NOISE
        if norm.startswith(("placebo", "matching placebo", "no intervention", "standard of care")):
            return DrugRole.NON_DRUG_NOISE
        if "therapeutic procedure" in norm or norm.startswith("rescue medication"):
            return DrugRole.NON_DRUG_NOISE
        if "investigator" in norm and "choice" in norm:
            return DrugRole.NON_DRUG_NOISE

    # Guard against misclassifying ADCs (e.g. payloads like govitecan/deruxtecan/tirumotecan).
    for norm in normalized_list:
        if any(suffix in norm for suffix in _ADC_SUFFIXES) or "tirumotecan" in norm:
            return DrugRole.INNOVATIVE

    for norm in normalized_list:
        stripped = _strip_salt_or_formulation(norm)
        if norm in CHEMO_BACKBONE_TERMS or stripped in CHEMO_BACKBONE_TERMS:
            return DrugRole.CHEMO_BACKBONE

    for norm in normalized_list:
        stripped = _strip_salt_or_formulation(norm)
        if norm in SUPPORTIVE_TERMS or stripped in SUPPORTIVE_TERMS:
            return DrugRole.SUPPORTIVE
        if "covid-19" in norm and "vaccine" in norm:
            return DrugRole.SUPPORTIVE

    return DrugRole.INNOVATIVE
