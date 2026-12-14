import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, DrugRole
from src.drugs.models import Drug, DrugTarget, Target
from src.ingestion.target_backfill import (
    extract_targets_from_drug_name,
    extract_targets_from_intervention_metadata,
    extract_targets_from_trial_titles,
    run_target_backfill,
    split_combo_drug_name,
    strip_drug_formulation_suffix,
)
from src.trials.models import ClinicalTrial, TrialDrug


def test_extract_targets_from_trial_titles_radiopharmaceutical_aky2519() -> None:
    trials = [
        (
            "NCT07581184",
            "A Study of [225Ac]Ac-AKY-2519 in Patients With Metastatic CRPC",
            "BActinium-1: A Phase 1b, Multicenter, Open-label Study to Evaluate "
            "the Safety and Efficacy of Intravenous Administration of B7-H3 "
            "Radiopharmaceutical ([225Ac]Ac-AKY-2519) in Metastatic CRPC",
        ),
        (
            "NCT07887971",
            "A Study of [225Ac]Ac-AKY-2519 in Patients With B7-H3 Expressing Solid Tumors",
            "BActinium-2: A Phase 1b, 2 Part Study of a B7-H3 "
            "Radiopharmaceutical ([225Ac]Ac AKY 2519)",
        ),
    ]
    res = extract_targets_from_trial_titles("[225Ac]Ac-AKY-2519", trials)
    assert [r.hgnc_symbol for r in res] == ["CD276"]


def test_extract_targets_from_trial_titles_radiopharmaceutical_aky1189() -> None:
    trials = [
        (
            "NCT07020117",
            "A Study of [225Ac]Ac-AKY-1189 in Patients With Solid Tumors",
            "NECTINIUM-2: A Phase 1b Study to Evaluate a Nectin-4 "
            "Radiopharmaceutical ([225Ac]Ac-AKY-1189)",
        )
    ]
    res = extract_targets_from_trial_titles("[225Ac]Ac-AKY-1189", trials)
    assert [r.hgnc_symbol for r in res] == ["NECTIN4"]


def test_extract_targets_from_trial_titles_bispecific() -> None:
    trials = [
        (
            "NCT05000001",
            "A Study of AZD2936 Anti-TIGIT/Anti-PD-1 Bispecific Antibody in NSCLC",
            None,
        )
    ]
    res = extract_targets_from_trial_titles("AZD2936", trials)
    assert {r.hgnc_symbol for r in res} == {"TIGIT", "PDCD1"}


def test_extract_targets_from_drug_name_cues() -> None:
    res1 = extract_targets_from_drug_name("Anti-CD19/CD22 CAR-T")
    assert {r.hgnc_symbol for r in res1} == {"CD19", "CD22"}

    res2 = extract_targets_from_drug_name("BCMA CAR-T")
    assert [r.hgnc_symbol for r in res2] == ["TNFRSF17"]

    # Plain code name without cue should yield nothing
    assert extract_targets_from_drug_name("AKY-2519") == []


def test_extract_targets_from_trial_titles_anti_false_positive_guards() -> None:
    # Patient mutation biomarker should not be attributed to XYZ-101
    assert (
        extract_targets_from_trial_titles(
            "XYZ-101",
            [("NCT00000001", "A Study of XYZ-101 in Patients With EGFR-Mutant NSCLC", None)],
        )
        == []
    )
    # Combination partner or HER2-positive population should not be attributed to XYZ-102
    assert (
        extract_targets_from_trial_titles(
            "XYZ-102",
            [("NCT00000002", "Pembrolizumab Plus XYZ-102 in HER2-Positive Breast Cancer", None)],
        )
        == []
    )
    # Expressing population without modality cue binding B7-H3 to XYZ-103 should not match
    assert (
        extract_targets_from_trial_titles(
            "XYZ-103",
            [("NCT00000003", "A Study of XYZ-103 in B7-H3 Expressing Solid Tumors", None)],
        )
        == []
    )


def test_name_normalization_and_combo_splitting() -> None:
    assert strip_drug_formulation_suffix("Obrixtamig - parenteral 1") == "Obrixtamig"
    assert strip_drug_formulation_suffix("[225Ac]Ac-AKY-2519 (therapeutic)") == "[225Ac]Ac-AKY-2519"
    assert split_combo_drug_name("Trastuzumab+Pertuzumab") == ["Trastuzumab", "Pertuzumab"]
    assert split_combo_drug_name("AKY-2519") == []


@pytest.mark.asyncio
async def test_run_target_backfill_stages_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        her2 = Target(hgnc_symbol="ERBB2", name="HER2")
        session.add(her2)
        await session.flush()

        # Existing linked drugs for Stage 1 inheritance
        trastuzumab = Drug(
            canonical_name="Trastuzumab",
            modality=DrugModality.MONOCLONAL_ANTIBODY,
            drug_role=DrugRole.INNOVATIVE,
        )
        pertuzumab = Drug(
            canonical_name="Pertuzumab",
            modality=DrugModality.MONOCLONAL_ANTIBODY,
            drug_role=DrugRole.INNOVATIVE,
        )
        session.add_all([trastuzumab, pertuzumab])
        await session.flush()
        session.add_all(
            [
                DrugTarget(drug_id=trastuzumab.id, target_id=her2.id, is_primary=True),
                DrugTarget(drug_id=pertuzumab.id, target_id=her2.id, is_primary=True),
            ]
        )

        # Stage 1 combo
        combo = Drug(
            canonical_name="Trastuzumab+Pertuzumab",
            modality=DrugModality.MONOCLONAL_ANTIBODY,
            drug_role=DrugRole.INNOVATIVE,
        )
        # Stage 2 curated (with formulation suffix)
        obrix = Drug(
            canonical_name="Obrixtamig - parenteral 1",
            modality=DrugModality.BISPECIFIC,
            drug_role=DrugRole.INNOVATIVE,
        )
        # Stage 3a name cue
        cart = Drug(
            canonical_name="BCMA CAR-T",
            modality=DrugModality.CELL_THERAPY,
            drug_role=DrugRole.INNOVATIVE,
        )
        # Stage 3b trial title
        aky = Drug(
            canonical_name="[225Ac]Ac-AKY-2519",
            modality=DrugModality.SMALL_MOLECULE,
            drug_role=DrugRole.INNOVATIVE,
        )
        trial = ClinicalTrial(
            nct_id="NCT07581184",
            brief_title="A Study of [225Ac]Ac-AKY-2519",
            official_title="Phase 1b Study of B7-H3 Radiopharmaceutical ([225Ac]Ac-AKY-2519)",
        )
        session.add_all([combo, obrix, cart, aky, trial])
        await session.flush()
        session.add(TrialDrug(clinical_trial_id=trial.id, drug_id=aky.id))
        await session.commit()

        combo_id, obrix_id, cart_id, aky_id = combo.id, obrix.id, cart.id, aky.id

    # First run
    summary1 = await run_target_backfill(session_factory)
    assert summary1.drugs_checked == 4
    assert summary1.drugs_linked == 4
    assert summary1.stage1_norm_drugs == 1
    assert summary1.stage2_curated_drugs == 1
    assert summary1.stage3_name_drugs == 1
    assert summary1.stage3_trial_text_drugs == 1

    async with session_factory() as session:
        async def _syms(did: int) -> set[str]:
            rows = (
                await session.execute(
                    select(Target.hgnc_symbol)
                    .join(DrugTarget, DrugTarget.target_id == Target.id)
                    .where(DrugTarget.drug_id == did)
                )
            ).scalars()
            return set(rows)

        assert await _syms(combo_id) == {"ERBB2"}
        assert await _syms(obrix_id) == {"DLL3", "CD3E"}
        assert await _syms(cart_id) == {"TNFRSF17"}
        assert await _syms(aky_id) == {"CD276"}

    # Second run must be completely idempotent
    summary2 = await run_target_backfill(session_factory)
    assert summary2.drugs_checked == 0
    assert summary2.links_created == 0


def test_extended_drug_name_and_combo_patterns() -> None:
    assert split_combo_drug_name("Nivolumab & Ipilimumab") == ["Nivolumab", "Ipilimumab"]

    car = extract_targets_from_drug_name("Autologous CD19CAR T-cells")
    assert [r.hgnc_symbol for r in car] == ["CD19"]

    trispec = extract_targets_from_drug_name("BCMAxGPRC5DxCD3")
    assert {r.hgnc_symbol for r in trispec} == {"TNFRSF17", "GPRC5D", "CD3E"}

    bispec = extract_targets_from_drug_name("ANTI-PD1 × ANTI-CTLA4")
    assert {r.hgnc_symbol for r in bispec} == {"PDCD1", "CTLA4"}


def test_extract_targets_from_intervention_metadata() -> None:
    interventions = [
        {
            "type": "BIOLOGICAL",
            "name": "Etentamig",
            "other_names": [
                "ABBV-383",
                "Anti-alpha BCMA/Anti-alpha CD3 T-cell Engaging Bispecific Antibody TNB-383B",
            ],
        },
        {
            "type": "DRUG",
            "name": "Ramantamig",
            "other_names": ["BCMAxGPRC5DxCD3"],
        },
        {
            "type": "DRUG",
            "name": "XmAb20717",
            "other_names": ["ANTI-PD1 × ANTI-CTLA4 BISPECIFIC MONOCLONAL ANTIBODY"],
        },
        {
            "type": "DRUG",
            "name": "NOVEL-ADC-1",
            "other_names": [],
            "description": "An antibody-drug conjugate directed against Claudin 18.2.",
        },
    ]

    r_eten = extract_targets_from_intervention_metadata("Etentamig", interventions, "NCT01")
    assert {r.hgnc_symbol for r in r_eten} == {"TNFRSF17", "CD3E"}

    r_rama = extract_targets_from_intervention_metadata("Ramantamig", interventions, "NCT02")
    assert {r.hgnc_symbol for r in r_rama} == {"TNFRSF17", "GPRC5D", "CD3E"}

    r_xmab = extract_targets_from_intervention_metadata("XmAb20717", interventions, "NCT03")
    assert {r.hgnc_symbol for r in r_xmab} == {"PDCD1", "CTLA4"}

    r_desc = extract_targets_from_intervention_metadata("NOVEL-ADC-1", interventions, "NCT04")
    assert [r.hgnc_symbol for r in r_desc] == ["CLDN18"]
