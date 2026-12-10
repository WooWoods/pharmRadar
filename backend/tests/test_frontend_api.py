from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import EvidenceDoc, RdEvent
from src.main import app
from src.portal import service as portal_service
from src.portal.router import get_http_client
from src.trials.constants import EndpointType
from src.trials.models import ClinicalResult, ClinicalTrial, TrialDrug


@pytest.fixture
async def seeded_api_data(db_session: AsyncSession) -> dict[str, int | str]:
    portal_service.invalidate_dashboard_cache()
    await seed_sources_from_excel(db_session, Path("数据信息源汇总.xlsx"))

    drug_verified = Drug(
        canonical_name="Trastuzumab deruxtecan",
        inn_name="trastuzumab deruxtecan",
        modality=DrugModality.ADC,
        highest_phase="APPROVED",
        chembl_id="CHEMBL4297524",
        review_status=ReviewStatus.VERIFIED,
    )
    drug_pending = Drug(
        canonical_name="XYZ-ADC-202",
        modality=DrugModality.ADC,
        highest_phase="PHASE1",
        review_status=ReviewStatus.PENDING,
    )
    target_her2 = Target(hgnc_symbol="ERBB2", uniprot_accession="P04626", name="HER2")
    trial_with_res = ClinicalTrial(
        nct_id="NCT03529110",
        brief_title="DESTINY-Breast03 Trastuzumab Deruxtecan Study",
        phase="PHASE3",
        overall_status="ACTIVE_NOT_RECRUITING",
        has_results=True,
        lead_sponsor_name="Daiichi Sankyo",
        last_update_posted_date=date(2026, 11, 15),
    )
    trial_no_res = ClinicalTrial(
        nct_id="NCT06000002",
        brief_title="Early Phase Trial of XYZ-ADC-202",
        phase="PHASE1",
        overall_status="RECRUITING",
        has_results=False,
        lead_sponsor_name="TestBio",
        last_update_posted_date=date(2026, 10, 10),
    )
    db_session.add_all([drug_verified, drug_pending, target_her2, trial_with_res, trial_no_res])
    await db_session.flush()

    db_session.add(
        EntityAlias(
            entity_type=EntityType.DRUG,
            entity_id=drug_verified.id,
            alias="T-DXd",
            normalized_key="tdxd",
            alias_type="CODE_NAME",
        )
    )
    db_session.add(
        DrugTarget(
            drug_id=drug_verified.id,
            target_id=target_her2.id,
            action_type="BINDING AGENT",
            mechanism_of_action="HER2 ADC",
        )
    )
    db_session.add(
        TrialDrug(
            clinical_trial_id=trial_with_res.id,
            drug_id=drug_verified.id,
            intervention_name="Trastuzumab deruxtecan",
            arm_role="DRUG",
        )
    )
    db_session.add(
        RegulatoryApproval(
            drug_id=drug_verified.id,
            agency="FDA",
            application_number="BLA761139",
            submission_number="1",
            brand_name="ENHERTU",
            approval_date=date(2026, 11, 1),
        )
    )

    doc_pubmed = EvidenceDoc(
        doc_type=DocType.PUBMED,
        source_name="PubMed",
        external_id="PMID39990001",
        title="DESTINY-Breast03 Final Overall Survival Analysis",
        published_at=datetime(2026, 11, 10, tzinfo=UTC),
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
    )
    doc_preprint = EvidenceDoc(
        doc_type=DocType.PREPRINT,
        source_name="medRxiv",
        external_id="MEDRXIV-001",
        title="Novel HER2 ADC Biomarker Preprint",
        published_at=datetime(2026, 11, 20, tzinfo=UTC),
        evidence_tier=EvidenceTier.L2,
        is_preprint=True,
    )
    db_session.add_all([doc_pubmed, doc_preprint])
    await db_session.flush()

    db_session.add(
        ClinicalResult(
            clinical_trial_id=trial_with_res.id,
            endpoint_type=EndpointType.OS,
            endpoint_title="Overall Survival",
            arm_group="T-DXd vs T-DM1",
            metric_value="52.6",
            unit="months",
            hazard_ratio="0.64",
            p_value="<0.0001",
            evidence_doc_id=doc_pubmed.id,
        )
    )
    db_session.add_all(
        [
            RdEvent(
                event_type=EventType.APPROVAL,
                severity=EventSeverity.P0,
                title="FDA Approved Enhertu Update",
                zh_title="FDA 批准德曲妥珠单抗新适应症",
                zh_summary="基于 DESTINY-Breast 研究获批",
                event_date=date(2026, 11, 5),
                drug_id=drug_verified.id,
                evidence_tier=EvidenceTier.L1,
                fingerprint="api-test-ev-1",
            ),
            RdEvent(
                event_type=EventType.TRIAL_TERMINATED,
                severity=EventSeverity.P0,
                title="Safety Hold on Comparator Trial",
                zh_title="对照试验因安全性暂停",
                zh_summary="发生严重不良反应暂停入组",
                event_date=date(2026, 11, 25),
                clinical_trial_id=trial_no_res.id,
                evidence_tier=EvidenceTier.L2,
                fingerprint="api-test-ev-2",
            ),
        ]
    )

    ct_source = (
        await db_session.execute(select(DataSource).where(DataSource.code == "clinicaltrials_gov"))
    ).scalar_one()
    db_session.add(
        SyncRun(
            data_source_id=ct_source.id,
            status=SyncStatus.SUCCESS,
            records_fetched=120,
            records_inserted=100,
            records_updated=20,
            events_generated=5,
        )
    )
    await db_session.commit()
    return {
        "drug_verified_id": drug_verified.id,
        "drug_pending_id": drug_pending.id,
        "trial_nct": trial_with_res.nct_id,
    }


async def test_dashboard_and_faceted_list_apis(
    client: AsyncClient,
    seeded_api_data: dict[str, int | str],
) -> None:
    dash_resp = await client.get("/api/v1/dashboard/overview")
    assert dash_resp.status_code == 200
    dash = dash_resp.json()
    assert dash["counts"]["drug_count"] == 2
    assert dash["counts"]["pending_review_count"] == 1
    assert dash["counts"]["trial_count"] == 2
    assert len(dash["phase_dist"]) >= 1
    assert len(dash["modality_dist"]) >= 1
    assert any(item["name"] == "ERBB2" for item in dash["top_targets"])
    assert len(dash["recent_events"]) == 2
    assert len(dash["source_health"]) >= 1

    # /api/v1/drugs with filters and enriched summary fields
    drug_resp = await client.get(
        "/api/v1/drugs",
        params={
            "q": "T-DXd",
            "modality": "ADC",
            "phase": "APPROVED",
            "target": "ERBB2",
            "review_status": "VERIFIED",
        },
    )
    assert drug_resp.status_code == 200
    drug_payload = drug_resp.json()
    assert drug_payload["total"] == 1
    assert drug_payload["items"][0]["id"] == seeded_api_data["drug_verified_id"]
    assert drug_payload["items"][0]["trial_count"] == 1
    assert drug_payload["items"][0]["targets"] == ["ERBB2"]

    # /api/v1/trials by NCT prefix, keyword, and has_results
    trial_nct_resp = await client.get("/api/v1/trials", params={"q": "NCT03529"})
    assert trial_nct_resp.status_code == 200
    assert trial_nct_resp.json()["total"] == 1

    trial_kw_resp = await client.get(
        "/api/v1/trials",
        params={"q": "DESTINY", "has_results": True},
    )
    assert trial_kw_resp.status_code == 200
    assert trial_kw_resp.json()["total"] == 1
    assert trial_kw_resp.json()["items"][0]["nct_id"] == "NCT03529110"

    # /api/v1/intelligence/events with risk_only, q, date_from, date_to
    risk_resp = await client.get(
        "/api/v1/intelligence/events",
        params={"risk_only": True, "q": "安全性", "date_from": "2026-11-20"},
    )
    assert risk_resp.status_code == 200
    risk_data = risk_resp.json()
    assert risk_data["total"] == 1
    assert risk_data["items"][0]["event_type"] == "TRIAL_TERMINATED"

    date_filtered_resp = await client.get(
        "/api/v1/intelligence/events",
        params={"date_from": "2026-11-01", "date_to": "2026-11-10"},
    )
    assert date_filtered_resp.status_code == 200
    assert date_filtered_resp.json()["total"] == 1
    assert date_filtered_resp.json()["items"][0]["event_type"] == "APPROVAL"


async def test_evidence_admin_imports_exports_and_openapi(
    client: AsyncClient,
    admin_client: AsyncClient,
    seeded_api_data: dict[str, int | str],
) -> None:
    # Evidence & clinical results
    ev_resp = await client.get(
        "/api/v1/evidence",
        params={"q": "Biomarker", "doc_type": "PREPRINT", "is_preprint": True},
    )
    assert ev_resp.status_code == 200
    ev_data = ev_resp.json()
    assert ev_data["total"] == 1
    assert ev_data["items"][0]["external_id"] == "MEDRXIV-001"

    cr_resp = await client.get("/api/v1/evidence/clinical-results")
    assert cr_resp.status_code == 200
    cr_items = cr_resp.json()["items"]
    assert len(cr_items) == 1
    assert cr_items[0]["nct_id"] == "NCT03529110"
    assert cr_items[0]["hazard_ratio"] == "0.64"

    # Admin overview & HITL drug review
    admin_resp = await admin_client.get("/api/v1/admin/overview")
    assert admin_resp.status_code == 200
    admin_data = admin_resp.json()
    assert len(admin_data["sources"]) == 37
    assert len(admin_data["runs"]) == 1
    assert len(admin_data["pending_drugs"]) == 1

    pending_id = seeded_api_data["drug_pending_id"]
    verify_resp = await admin_client.patch(
        f"/api/v1/admin/reviews/drugs/{pending_id}",
        json={"review_status": "VERIFIED"},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["review_status"] == "VERIFIED"

    bad_status_resp = await admin_client.patch(
        f"/api/v1/admin/reviews/drugs/{pending_id}",
        json={"review_status": "INVALID"},
    )
    assert bad_status_resp.status_code == 422

    missing_resp = await admin_client.patch(
        "/api/v1/admin/reviews/drugs/999999",
        json={"review_status": "REJECTED"},
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error_code"] == "DRUG_NOT_FOUND"

    # Manual article import (create + duplicate skip)
    article_payload = {
        "title": "T-DXd 新辅助治疗肿瘤研究最新披露",
        "source_name": "医药魔方",
        "url": "https://news.example.com/tdxd-neoadjuvant",
        "evidence_tier": "L4",
        "content": "Trastuzumab deruxtecan 在乳腺癌研究中取得积极进展。",
        "use_llm": False,
    }
    art1 = await admin_client.post("/api/v1/admin/import/article", json=article_payload)
    assert art1.status_code == 200
    assert art1.json()["created"] is True
    assert art1.json()["matched_drugs"] >= 1

    art2 = await admin_client.post("/api/v1/admin/import/article", json=article_payload)
    assert art2.status_code == 200
    assert art2.json()["created"] is False

    # RSS import via mocked HTTP client dependency override
    def _mock_rss_handler(_request: httpx.Request) -> httpx.Response:
        xml_body = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>Biopharma Feed</title>
            <item>
              <title>Phase 3 lung cancer ADC data announced</title>
              <link>https://rss.example.com/lung-adc</link>
              <description>Oncology antibody-drug conjugate trial update.</description>
            </item>
            <item>
              <title>Routine seasonal vitamin announcement</title>
              <link>https://rss.example.com/vitamin</link>
              <description>Routine consumer nutrition update.</description>
            </item>
          </channel>
        </rss>"""
        return httpx.Response(200, text=xml_body)

    async def _override_http_client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_rss_handler)) as mock_cli:
            yield mock_cli

    app.dependency_overrides[get_http_client] = _override_http_client
    try:
        rss_resp = await admin_client.post(
            "/api/v1/admin/import/rss",
            json={
                "feed_url": "https://rss.example.com/oncology.xml",
                "source_name": "TestRSS",
                "evidence_tier": "L4",
                "oncology_only": True,
            },
        )
    finally:
        app.dependency_overrides.pop(get_http_client, None)

    assert rss_resp.status_code == 200
    rss_data = rss_resp.json()
    assert rss_data["items_parsed"] == 2
    assert rss_data["matched_oncology"] == 1
    assert rss_data["created"] == 1

    # Export & report endpoints under /api/v1/*
    verified_id = seeded_api_data["drug_verified_id"]
    export_checks = [
        ("/api/v1/exports/drugs?format=csv", "text/csv", "oncology_drugs.csv"),
        (
            "/api/v1/exports/trials?format=xlsx&has_results=true",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "oncology_trials.xlsx",
        ),
        (
            "/api/v1/exports/events?format=csv&risk_only=true",
            "text/csv",
            "oncology_radar_events.csv",
        ),
        (f"/api/v1/drugs/{verified_id}/export.md", "text/markdown", f"drug_{verified_id}.md"),
        ("/api/v1/reports/weekly.md?days=30", "text/markdown", "oncology_weekly_"),
    ]
    for url, expected_ct, expected_fn in export_checks:
        resp = await client.get(url)
        assert resp.status_code == 200, url
        assert expected_ct in resp.headers["content-type"]
        assert expected_fn in resp.headers.get("content-disposition", "")

    # OpenAPI schema contains all new /api/v1/* routes
    openapi_resp = await client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    for expected_path in (
        "/api/v1/dashboard/overview",
        "/api/v1/evidence",
        "/api/v1/evidence/clinical-results",
        "/api/v1/admin/overview",
        "/api/v1/admin/reviews/drugs/{drug_id}",
        "/api/v1/admin/import/article",
        "/api/v1/admin/import/rss",
        "/api/v1/exports/drugs",
        "/api/v1/exports/trials",
        "/api/v1/exports/events",
        "/api/v1/drugs/{drug_id}/export.md",
        "/api/v1/reports/weekly.md",
    ):
        assert expected_path in paths, f"Missing from OpenAPI: {expected_path}"


async def test_dashboard_phase_dist_caps_long_tail(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    phases = [
        "PHASE2",
        "PHASE1",
        "PHASE3",
        "PHASE4",
        "EARLY_PHASE1",
        "PHASE1/PHASE2",
        "PHASE2/PHASE3",
        "UNSPECIFIED",
        "Pilot clinical trial",
        "Post-marketing clinical trial",
        "Phase-0",
    ]
    for idx, phase_name in enumerate(phases):
        count = 2 if idx == 0 else 1
        for sub in range(count):
            db_session.add(
                ClinicalTrial(
                    nct_id=f"NCT9900{idx:02d}{sub:02d}",
                    registry_name="CT.gov",
                    brief_title=f"Phase test trial {idx}-{sub}",
                    phase=phase_name,
                    overall_status="RECRUITING",
                )
            )
    await db_session.commit()
    portal_service.invalidate_dashboard_cache()

    resp = await client.get("/api/v1/dashboard/overview")
    assert resp.status_code == 200
    phase_dist = resp.json()["phase_dist"]
    assert len(phase_dist) == 9
    assert phase_dist[-1] == {"name": "OTHER", "value": 3}
    assert sum(item["value"] for item in phase_dist) == 12
