import io
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import EvidenceDoc, RdEvent
from src.portal import service as portal_service
from src.trials.models import ClinicalTrial, TrialChangelog, TrialDrug


@pytest.fixture
async def portal_seed(db_session: AsyncSession) -> tuple[int, int, str]:
    portal_service.invalidate_dashboard_cache()
    await seed_sources_from_excel(db_session, Path("数据信息源汇总.xlsx"))

    drug_verified = Drug(
        canonical_name="Osimertinib",
        inn_name="osimertinib",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="APPROVED",
        chembl_id="CHEMBL3353410",
        review_status=ReviewStatus.AUTO,
    )
    drug_pending = Drug(
        canonical_name="TEST-XYZ-101",
        modality=DrugModality.ADC,
        highest_phase="PHASE1",
        review_status=ReviewStatus.PENDING,
    )
    target = Target(hgnc_symbol="EGFR", uniprot_accession="P00533", name="EGFR")
    trial = ClinicalTrial(
        nct_id="NCT02296125",
        brief_title="FLAURA Osimertinib Study",
        phase="PHASE3",
        overall_status="TERMINATED",
        has_results=True,
        lead_sponsor_name="AstraZeneca",
        last_update_posted_date=date(2026, 11, 20),
    )
    db_session.add_all([drug_verified, drug_pending, target, trial])
    await db_session.flush()

    db_session.add(
        EntityAlias(
            entity_type=EntityType.DRUG,
            entity_id=drug_verified.id,
            alias="AZD9291",
            normalized_key="azd9291",
            alias_type="CODE_NAME",
        )
    )
    db_session.add(
        DrugTarget(
            drug_id=drug_verified.id,
            target_id=target.id,
            action_type="INHIBITOR",
            mechanism_of_action="EGFR inhibitor",
        )
    )
    db_session.add(
        TrialDrug(
            clinical_trial_id=trial.id,
            drug_id=drug_verified.id,
            intervention_name="Osimertinib",
            arm_role="DRUG",
        )
    )
    db_session.add(
        TrialChangelog(
            clinical_trial_id=trial.id,
            field_name="overall_status",
            old_value="RECRUITING",
            new_value="TERMINATED",
        )
    )
    db_session.add(
        RegulatoryApproval(
            drug_id=drug_verified.id,
            agency="FDA",
            application_number="NDA208065",
            submission_number="1",
            brand_name="TAGRISSO",
            approval_date=date(2026, 10, 15),
        )
    )
    db_session.add_all(
        [
            RdEvent(
                event_type=EventType.APPROVAL,
                severity=EventSeverity.P0,
                title="FDA Approved Tagrisso",
                zh_title="FDA 批准 Osimertinib",
                event_date=date(2026, 10, 15),
                drug_id=drug_verified.id,
                evidence_tier=EvidenceTier.L1,
                fingerprint="portal-fp-1",
            ),
            RdEvent(
                event_type=EventType.TRIAL_TERMINATED,
                severity=EventSeverity.P1,
                title="NCT02296125 Terminated",
                zh_title="NCT02296125 试验终止",
                event_date=date(2026, 11, 20),
                clinical_trial_id=trial.id,
                evidence_tier=EvidenceTier.L2,
                fingerprint="portal-fp-2",
            ),
        ]
    )
    db_session.add(
        EvidenceDoc(
            doc_type=DocType.PUBMED,
            source_name="N Engl J Med",
            external_id="39990001",
            title="Osimertinib Overall Survival Trial",
            evidence_tier=EvidenceTier.L2,
            is_preprint=False,
        )
    )
    await db_session.commit()
    return drug_verified.id, drug_pending.id, trial.nct_id


async def test_all_six_dashboards_and_details(
    client: AsyncClient,
    admin_client: AsyncClient,
    portal_seed: tuple[int, int, str],
) -> None:
    drug_id, _pending_id, nct_id = portal_seed

    dash = await client.get("/")
    assert dash.status_code == 200
    assert "全球抗癌药研发态势概览" in dash.text
    assert "Osimertinib" in dash.text or "FDA 批准" in dash.text

    radar = await client.get("/radar")
    assert radar.status_code == 200
    assert "FDA 批准 Osimertinib" in radar.text
    assert "NCT02296125 试验终止" in radar.text

    risk_only = await client.get("/radar", params={"risk_only": "true"})
    assert risk_only.status_code == 200
    assert "NCT02296125 试验终止" in risk_only.text
    assert "FDA 批准 Osimertinib" not in risk_only.text

    # Alias search via normalized entity_alias
    drugs_alias = await client.get("/drugs", params={"q": "AZD9291", "target": "EGFR"})
    assert drugs_alias.status_code == 200
    assert "Osimertinib" in drugs_alias.text

    drug_detail = await client.get(f"/drugs/{drug_id}")
    assert drug_detail.status_code == 200
    assert "CHEMBL3353410" in drug_detail.text
    assert "TAGRISSO" in drug_detail.text

    trials = await client.get("/trials", params={"q": "NCT02296125"})
    assert trials.status_code == 200
    assert "FLAURA Osimertinib Study" in trials.text

    trial_detail = await client.get(f"/trials/{nct_id}")
    assert trial_detail.status_code == 200
    assert "RECRUITING" in trial_detail.text and "TERMINATED" in trial_detail.text

    evidence = await client.get("/evidence", params={"q": "Osimertinib", "is_preprint": ""})
    assert evidence.status_code == 200
    assert "Osimertinib Overall Survival Trial" in evidence.text

    admin = await admin_client.get("/admin")
    assert admin.status_code == 200
    assert "TEST-XYZ-101" in admin.text


async def test_exports_and_admin_review_workflow(
    client: AsyncClient,
    admin_client: AsyncClient,
    portal_seed: tuple[int, int, str],
) -> None:
    drug_id, pending_id, _nct_id = portal_seed

    csv_resp = await client.get("/export/drugs", params={"format": "csv"})
    assert csv_resp.status_code == 200
    assert "Osimertinib" in csv_resp.text

    xlsx_resp = await client.get("/export/trials", params={"format": "xlsx"})
    assert xlsx_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    ws = wb.active
    assert ws.cell(row=1, column=1).value == "NCT编号"
    assert ws.cell(row=2, column=1).value == "NCT02296125"

    ev_xlsx = await client.get("/export/events", params={"format": "xlsx", "risk_only": "true"})
    assert ev_xlsx.status_code == 200

    md_resp = await client.get(f"/drugs/{drug_id}/export.md")
    assert md_resp.status_code == 200
    assert "# 单药研发档案：Osimertinib" in md_resp.text
    assert "EGFR" in md_resp.text

    review_resp = await admin_client.post(
        f"/admin/reviews/drugs/{pending_id}",
        data={"review_status": "VERIFIED"},
        follow_redirects=False,
    )
    assert review_resp.status_code == 303

    admin_after = await admin_client.get("/admin")
    assert "TEST-XYZ-101" not in admin_after.text
