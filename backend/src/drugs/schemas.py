from datetime import date, datetime
from typing import Any

from pydantic import Field

from src.drugs.constants import DrugRole
from src.models import CustomModel


class TargetLinkOut(CustomModel):
    """Linked molecular target and mechanism of action."""

    id: int
    hgnc_symbol: str
    name: str | None = None
    uniprot_accession: str | None = None
    action_type: str | None = None
    mechanism_of_action: str | None = None
    is_primary: bool


class DrugAliasOut(CustomModel):
    """Registered alias / code name for a drug."""

    alias: str
    alias_type: str
    source_name: str | None = None


class DrugTrialLinkOut(CustomModel):
    """Concise clinical trial linked to a drug."""

    nct_id: str
    brief_title: str
    zh_brief_title: str | None = None
    display_title: str | None = None
    phase: str | None = None
    overall_status: str | None = None
    has_results: bool
    last_update_posted_date: date | None = None


class DrugApprovalOut(CustomModel):
    """Regulatory approval linked to a drug."""

    agency: str
    application_number: str
    submission_number: str | None = None
    brand_name: str | None = None
    approval_type: str | None = None
    approval_date: date | None = None
    source_url: str | None = None


class LinkedEvidenceOut(CustomModel):
    """Linked literature / disclosure evidence document."""

    id: int
    doc_type: str
    source_name: str
    external_id: str
    title: str
    en_title: str | None = None
    zh_title: str | None = None
    display_title: str | None = None
    published_at: datetime | None = None
    url: str | None = None
    evidence_tier: str
    is_preprint: bool


class DrugSummary(CustomModel):
    """Concise drug representation for list & search endpoints."""

    id: int
    canonical_name: str
    inn_name: str | None = None
    zh_name: str | None = None
    display_name: str | None = None
    modality: str
    highest_phase: str | None = None
    chembl_id: str | None = None
    fda_unii: str | None = None
    pubchem_cid: str | None = None
    review_status: str
    drug_role: str = DrugRole.INNOVATIVE
    is_ai_pharma: bool = False
    ai_tags: list[str] = Field(default_factory=list)
    updated_at: datetime
    trial_count: int = 0
    primary_trial_count: int = 0
    recent_trial_count: int = 0
    recent_event_count: int = 0
    latest_activity_date: date | None = None
    targets: list[str] = Field(default_factory=list)


class DrugDetail(DrugSummary):
    """Full cross-entity drug profile."""

    description: str | None = None
    zh_description: str | None = None
    display_description: str | None = None
    extra_meta: dict[str, Any] | None = None
    created_at: datetime
    targets: list[TargetLinkOut] = []
    aliases: list[DrugAliasOut] = []
    approvals: list[DrugApprovalOut] = []
    trials: list[DrugTrialLinkOut] = []
    evidence_docs: list[LinkedEvidenceOut] = []


class DrugListResponse(CustomModel):
    """Paginated list response for drugs."""

    total: int
    items: list[DrugSummary]


class TargetDiseaseAssociationOut(CustomModel):
    """Top oncology disease association from Open Targets."""

    disease_id: str
    disease_name: str
    score: float


class TargetTractabilityOut(CustomModel):
    """Open Targets tractability tier summary per modality."""

    sm: str | None = None
    ab: str | None = None
    pr: str | None = None
    oc: str | None = None
    positive_labels: list[str] = Field(default_factory=list)


class TargetOpenTargetsOut(CustomModel):
    """Open Targets Platform enrichment snapshot for a target."""

    ensembl_id: str
    approved_symbol: str | None = None
    approved_name: str | None = None
    biotype: str | None = None
    url: str | None = None
    tractability: TargetTractabilityOut = Field(default_factory=TargetTractabilityOut)
    safety_liability_count: int = 0
    safety_events: list[str] = Field(default_factory=list)
    total_associated_diseases: int = 0
    max_oncology_score: float | None = None
    top_oncology_diseases: list[TargetDiseaseAssociationOut] = Field(default_factory=list)
    synced_at: str | None = None


class TargetTtdOut(CustomModel):
    """TTD (Therapeutic Target Database) development context for a target."""

    ttd_id: str
    target_name: str | None = None
    target_type: str | None = None
    highest_status: str | None = None
    biochemical_class: str | None = None
    drug_count: int = 0
    indications: list[str] = Field(default_factory=list)
    url: str | None = None
    synced_at: str | None = None


class TargetDrugBriefOut(CustomModel):
    """Concise drug asset linked to a target."""

    id: int
    canonical_name: str
    modality: str
    highest_phase: str | None = None


class TargetSummaryOut(CustomModel):
    """Target workbench summary combining pipeline assets, Open Targets, and TTD context."""

    id: int
    hgnc_symbol: str
    name: str | None = None
    uniprot_accession: str | None = None
    ensembl_id: str | None = None
    gene_family: str | None = None
    drug_count: int = 0
    drugs: list[TargetDrugBriefOut] = Field(default_factory=list)
    opentargets: TargetOpenTargetsOut | None = None
    ttd: TargetTtdOut | None = None


class TargetListResponse(CustomModel):
    """Paginated list response for molecular targets."""

    total: int
    items: list[TargetSummaryOut]
