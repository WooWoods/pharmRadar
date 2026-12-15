from datetime import date, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import DrugModality, DrugRole, ReviewStatus, classify_drug_role
from src.drugs.models import Drug
from src.drugs.normalizer import backfill_drug_and_trial_roles, extract_entities_from_trials
from src.ingestion.clinicaltrials import parse_study
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.trials.constants import TrialDrugRole
from src.trials.models import ClinicalTrial, TrialDrug


def test_classify_drug_role_distinguishes_innovative_backbones_supportive_and_noise() -> None:
    assert classify_drug_role("Sacituzumab tirumotecan") == DrugRole.INNOVATIVE
    assert classify_drug_role("Trastuzumab deruxtecan") == DrugRole.INNOVATIVE
    assert classify_drug_role("Ivonescimab") == DrugRole.INNOVATIVE
    assert classify_drug_role("BL-B01D1") == DrugRole.INNOVATIVE

    assert classify_drug_role("Carboplatin") == DrugRole.CHEMO_BACKBONE
    assert classify_drug_role("Cisplatin Injection") == DrugRole.CHEMO_BACKBONE
    assert classify_drug_role("Cyclophosphamide") == DrugRole.CHEMO_BACKBONE
    assert classify_drug_role("Paclitaxel") == DrugRole.CHEMO_BACKBONE
    assert classify_drug_role("Fludarabine Phosphate") == DrugRole.CHEMO_BACKBONE

    assert classify_drug_role("Dexamethasone") == DrugRole.SUPPORTIVE
    assert classify_drug_role("Pegfilgrastim") == DrugRole.SUPPORTIVE
    assert classify_drug_role("mRNA COVID-19 Vaccine") == DrugRole.SUPPORTIVE

    assert classify_drug_role("Rescue Medication") == DrugRole.NON_DRUG_NOISE
    assert classify_drug_role("Cancer Therapeutic Procedure") == DrugRole.NON_DRUG_NOISE
    assert classify_drug_role("Treatment") == DrugRole.NON_DRUG_NOISE


def test_parse_study_extracts_arm_types() -> None:
    study = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT99990001", "briefTitle": "Test Study"},
            "statusModule": {"overallStatus": "RECRUITING"},
            "designModule": {"phases": ["PHASE3"], "studyType": "INTERVENTIONAL"},
            "armsInterventionsModule": {
                "armGroups": [
                    {"label": "Arm A", "type": "EXPERIMENTAL"},
                    {"label": "Arm B", "type": "ACTIVE_COMPARATOR"},
                ],
                "interventions": [
                    {
                        "type": "BIOLOGICAL",
                        "name": "Ivonescimab",
                        "armGroupLabels": ["Arm A"],
                    },
                    {
                        "type": "DRUG",
                        "name": "Carboplatin",
                        "armGroupLabels": ["Arm A", "Arm B"],
                    },
                    {
                        "type": "DRUG",
                        "name": "Paclitaxel",
                        "armGroupLabels": ["Arm B"],
                    },
                ],
            },
        }
    }
    record = parse_study(study)
    assert record is not None
    by_name = {item["name"]: item["arm_types"] for item in record.interventions}
    assert by_name["Ivonescimab"] == ["EXPERIMENTAL"]
    assert by_name["Carboplatin"] == ["ACTIVE_COMPARATOR", "EXPERIMENTAL"]
    assert by_name["Paclitaxel"] == ["ACTIVE_COMPARATOR"]


async def test_extract_and_backfill_study_roles_idempotent(db_session: AsyncSession) -> None:
    trial = ClinicalTrial(
        nct_id="NCT88880001",
        brief_title="Ivonescimab + Carboplatin vs Paclitaxel",
        phase="PHASE3",
        overall_status="RECRUITING",
        start_date=date.today() - timedelta(days=30),
        interventions_json=[
            {"type": "BIOLOGICAL", "name": "Ivonescimab", "arm_types": ["EXPERIMENTAL"]},
            {
                "type": "DRUG",
                "name": "Carboplatin",
                "arm_types": ["ACTIVE_COMPARATOR", "EXPERIMENTAL"],
            },
            {"type": "DRUG", "name": "Paclitaxel", "arm_types": ["ACTIVE_COMPARATOR"]},
        ],
    )
    db_session.add(trial)
    await db_session.commit()

    await extract_entities_from_trials(db_session)

    links = (
        await db_session.execute(
            select(Drug.canonical_name, Drug.drug_role, TrialDrug.study_role)
            .join(TrialDrug, TrialDrug.drug_id == Drug.id)
            .where(TrialDrug.clinical_trial_id == trial.id)
        )
    ).all()
    role_map = {name: (d_role, s_role) for name, d_role, s_role in links}
    assert role_map["Ivonescimab"] == (DrugRole.INNOVATIVE, TrialDrugRole.EXPERIMENTAL)
    assert role_map["Carboplatin"] == (DrugRole.CHEMO_BACKBONE, TrialDrugRole.BACKBONE)
    assert role_map["Paclitaxel"] == (DrugRole.CHEMO_BACKBONE, TrialDrugRole.COMPARATOR)

    # Running backfill again should be idempotent (0 updates needed).
    stats = await backfill_drug_and_trial_roles(db_session)
    assert stats.drugs_updated == 0
    assert stats.trial_drugs_updated == 0


async def test_drugs_api_scope_and_sort_by(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    chemo = Drug(
        canonical_name="Carboplatin",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="APPROVED",
        review_status=ReviewStatus.VERIFIED,
        drug_role=DrugRole.CHEMO_BACKBONE,
    )
    approved_innov = Drug(
        canonical_name="Pembrolizumab",
        modality=DrugModality.MONOCLONAL_ANTIBODY,
        highest_phase="APPROVED",
        review_status=ReviewStatus.VERIFIED,
        drug_role=DrugRole.INNOVATIVE,
    )
    pipeline_hot = Drug(
        canonical_name="BL-B01D1",
        modality=DrugModality.ADC,
        highest_phase="PHASE3",
        review_status=ReviewStatus.AUTO,
        drug_role=DrugRole.INNOVATIVE,
    )
    noise = Drug(
        canonical_name="Rescue Medication",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="PHASE3",
        review_status=ReviewStatus.AUTO,
        drug_role=DrugRole.NON_DRUG_NOISE,
    )
    db_session.add_all([chemo, approved_innov, pipeline_hot, noise])
    await db_session.flush()

    trial_old = ClinicalTrial(
        nct_id="NCT77770001",
        brief_title="Old Chemo Trial",
        phase="PHASE3",
        start_date=date(2015, 1, 1),
        last_update_posted_date=date(2018, 1, 1),
    )
    trial_new = ClinicalTrial(
        nct_id="NCT77770002",
        brief_title="New ADC Trial",
        phase="PHASE3",
        start_date=date.today() - timedelta(days=30),
        last_update_posted_date=date.today() - timedelta(days=5),
    )
    db_session.add_all([trial_old, trial_new])
    await db_session.flush()

    db_session.add_all(
        [
            TrialDrug(
                clinical_trial_id=trial_old.id,
                drug_id=chemo.id,
                study_role=TrialDrugRole.COMPARATOR,
            ),
            TrialDrug(
                clinical_trial_id=trial_new.id,
                drug_id=chemo.id,
                study_role=TrialDrugRole.BACKBONE,
            ),
            TrialDrug(
                clinical_trial_id=trial_new.id,
                drug_id=pipeline_hot.id,
                study_role=TrialDrugRole.EXPERIMENTAL,
            ),
            RdEvent(
                event_type=EventType.RESULT_READOUT,
                severity=EventSeverity.P0,
                title="BL-B01D1 Phase 3 readout",
                event_date=date.today() - timedelta(days=2),
                drug_id=pipeline_hot.id,
                evidence_tier=EvidenceTier.L1,
                fingerprint="test-drug-role-ev-1",
            ),
        ]
    )
    await db_session.commit()

    # scope=pipeline excludes APPROVED, CHEMO_BACKBONE, and NON_DRUG_NOISE
    resp_pipeline = await client.get(
        "/api/v1/drugs",
        params={"scope": "pipeline", "sort_by": "activity"},
    )
    assert resp_pipeline.status_code == 200
    p_data = resp_pipeline.json()
    assert [it["canonical_name"] for it in p_data["items"]] == ["BL-B01D1"]
    assert p_data["items"][0]["primary_trial_count"] == 1
    assert p_data["items"][0]["recent_event_count"] == 1

    # scope=innovative includes Pembrolizumab + BL-B01D1, excludes Carboplatin & noise
    resp_innov = await client.get(
        "/api/v1/drugs",
        params={"scope": "innovative", "sort_by": "activity"},
    )
    assert resp_innov.status_code == 200
    innov_names = [it["canonical_name"] for it in resp_innov.json()["items"]]
    assert innov_names == ["BL-B01D1", "Pembrolizumab"]

    # scope=all includes Carboplatin (primary=0, total=2), still excludes noise
    resp_all = await client.get(
        "/api/v1/drugs",
        params={"scope": "all", "sort_by": "activity"},
    )
    assert resp_all.status_code == 200
    all_items = resp_all.json()["items"]
    all_names = [it["canonical_name"] for it in all_items]
    assert "Rescue Medication" not in all_names
    assert all_names[0] == "BL-B01D1"
    carbo_item = next(it for it in all_items if it["canonical_name"] == "Carboplatin")
    assert carbo_item["drug_role"] == DrugRole.CHEMO_BACKBONE
    assert carbo_item["primary_trial_count"] == 0
    assert carbo_item["trial_count"] == 2

    # sort_by=total_trials puts Carboplatin (2 trials) ahead of BL-B01D1 (1 trial)
    resp_total = await client.get(
        "/api/v1/drugs",
        params={"scope": "all", "sort_by": "total_trials"},
    )
    assert resp_total.status_code == 200
    assert resp_total.json()["items"][0]["canonical_name"] == "Carboplatin"
