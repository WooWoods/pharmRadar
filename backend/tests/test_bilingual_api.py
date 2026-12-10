from datetime import UTC, date, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.approvals.constants import RegulatoryAgency
from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug
from src.i18n import parse_locale
from src.ingestion.constants import CollectionLevel, SourceKind, SourceTier
from src.ingestion.models import DataSource
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.trials.models import ClinicalTrial, TrialDrug


def test_parse_locale_resolution() -> None:
    assert parse_locale() == "zh"
    assert parse_locale(lang="en") == "en"
    assert parse_locale(lang="en-US") == "en"
    assert parse_locale(lang="zh-CN") == "zh"
    assert parse_locale(lang="en", accept_language="zh-CN,zh;q=0.9") == "en"
    assert parse_locale(accept_language="en-US,en;q=0.9,zh-CN;q=0.8") == "en"
    assert parse_locale(accept_language="fr-FR,zh-TW;q=0.8") == "zh"


async def test_bilingual_api_outputs_and_fts_search(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    drug = Drug(
        canonical_name="Osimertinib",
        inn_name="osimertinib",
        zh_name="奥希替尼",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="APPROVED",
        description="Third-generation EGFR tyrosine kinase inhibitor.",
        zh_description="第三代EGFR酪氨酸激酶抑制剂。",
        review_status=ReviewStatus.VERIFIED,
    )
    db_session.add(drug)
    await db_session.flush()

    trial = ClinicalTrial(
        nct_id="NCT99001122",
        brief_title="Osimertinib in EGFR-mutated NSCLC",
        zh_brief_title="奥希替尼治疗EGFR突变非小细胞肺癌",
        phase="PHASE3",
        overall_status="RECRUITING",
    )
    db_session.add(trial)
    await db_session.flush()

    db_session.add(TrialDrug(clinical_trial_id=trial.id, drug_id=drug.id))

    approval = RegulatoryApproval(
        drug_id=drug.id,
        agency=RegulatoryAgency.FDA,
        application_number="NDA208065",
        submission_number="SUPPL-1",
        brand_name="Tagrisso",
        generic_name="osimertinib",
        indication_summary="Treatment of metastatic EGFR T790M mutation-positive NSCLC.",
        zh_indication_summary="用于治疗EGFR T790M突变阳性转移性非小细胞肺癌。",
        approval_date=date(2025, 1, 15),
    )
    db_session.add(approval)

    doc = EvidenceDoc(
        doc_type="PUBMED",
        source_name="N Engl J Med",
        external_id="PMID-99001122",
        title="FLAURA2 overall survival results",
        en_title="FLAURA2 Overall Survival Update",
        zh_title="FLAURA2总生存期更新结果",
        abstract="Median overall survival improved with combination therapy.",
        en_summary="Combination therapy significantly improved overall survival.",
        zh_summary="联合治疗显著改善了总生存期。",
        published_at=datetime(2025, 2, 1, tzinfo=UTC),
        evidence_tier=EvidenceTier.L1,
    )
    db_session.add(doc)
    await db_session.flush()

    db_session.add_all(
        [
            DocEntityLink(
                doc_type="PUBMED",
                doc_id=doc.id,
                entity_type=EntityType.DRUG,
                entity_id=drug.id,
            ),
            DocEntityLink(
                doc_type="PUBMED",
                doc_id=doc.id,
                entity_type="CLINICAL_TRIAL",
                entity_id=trial.id,
            ),
        ]
    )

    event = RdEvent(
        event_type=EventType.RESULT_READOUT,
        severity=EventSeverity.P1,
        title="FLAURA2 OS readout",
        en_title="FLAURA2 OS Readout Announced",
        zh_title="FLAURA2总生存期结果公布",
        en_summary="Significant overall survival benefit in first-line EGFRm NSCLC.",
        zh_summary="一线EGFR突变非小细胞肺癌总生存期显著获益。",
        event_date=date(2025, 2, 2),
        drug_id=drug.id,
        clinical_trial_id=trial.id,
        evidence_doc_id=doc.id,
        evidence_tier=EvidenceTier.L1,
    )
    db_session.add(event)

    source = DataSource(
        code="clinicaltrials_gov",
        name="ClinicalTrials.gov 临床试验库",
        en_name="ClinicalTrials.gov Registry",
        category="临床试验",
        en_category="Clinical Trials",
        source_kind=SourceKind.PUBLIC_DB,
        collection_level=CollectionLevel.L1,
        tier=SourceTier.P0,
        description="全球临床试验注册库",
        en_description="Global registry of clinical studies",
        is_enabled=True,
    )
    db_session.add(source)
    await db_session.commit()

    # 1. Drug list & detail in zh vs en
    res_drug_zh = await client.get("/api/v1/drugs?lang=zh&q=奥希替尼")
    assert res_drug_zh.status_code == 200
    assert res_drug_zh.json()["total"] == 1
    assert res_drug_zh.json()["items"][0]["display_name"] == "奥希替尼"

    res_drug_en = await client.get(f"/api/v1/drugs/{drug.id}", headers={"Accept-Language": "en-US"})
    assert res_drug_en.status_code == 200
    detail_en = res_drug_en.json()
    assert detail_en["display_name"] == "Osimertinib"
    assert detail_en["display_description"] == "Third-generation EGFR tyrosine kinase inhibitor."
    assert detail_en["trials"][0]["display_title"] == "Osimertinib in EGFR-mutated NSCLC"
    assert detail_en["evidence_docs"][0]["display_title"] == "FLAURA2 Overall Survival Update"

    # 2. Trial list & detail FTS5 bilingual search
    res_trial_zh = await client.get("/api/v1/trials?lang=zh&q=非小细胞肺癌")
    assert res_trial_zh.status_code == 200
    assert res_trial_zh.json()["total"] == 1
    assert res_trial_zh.json()["items"][0]["display_title"] == "奥希替尼治疗EGFR突变非小细胞肺癌"

    res_trial_detail_zh = await client.get(f"/api/v1/trials/{trial.nct_id}?lang=zh")
    assert res_trial_detail_zh.status_code == 200
    assert res_trial_detail_zh.json()["drugs"][0]["display_name"] == "奥希替尼"
    assert (
        res_trial_detail_zh.json()["evidence_docs"][0]["display_title"]
        == "FLAURA2总生存期更新结果"
    )

    # 3. Approvals
    res_appr_zh = await client.get("/api/v1/approvals?lang=zh")
    assert res_appr_zh.status_code == 200
    assert (
        res_appr_zh.json()["items"][0]["display_indication_summary"]
        == "用于治疗EGFR T790M突变阳性转移性非小细胞肺癌。"
    )
    res_appr_en = await client.get("/api/v1/approvals?lang=en")
    assert (
        res_appr_en.json()["items"][0]["display_indication_summary"]
        == "Treatment of metastatic EGFR T790M mutation-positive NSCLC."
    )

    # 4. Radar events
    res_ev_en = await client.get("/api/v1/intelligence/events?lang=en&q=benefit")
    assert res_ev_en.status_code == 200
    assert res_ev_en.json()["total"] == 1
    assert res_ev_en.json()["items"][0]["display_title"] == "FLAURA2 OS Readout Announced"
    assert (
        res_ev_en.json()["items"][0]["display_summary"]
        == "Significant overall survival benefit in first-line EGFRm NSCLC."
    )

    # 5. Evidence FTS5 bilingual search
    res_evd_zh = await client.get("/api/v1/evidence?lang=zh&q=总生存期")
    assert res_evd_zh.status_code == 200
    assert res_evd_zh.json()["total"] == 1
    assert res_evd_zh.json()["items"][0]["display_title"] == "FLAURA2总生存期更新结果"
    assert res_evd_zh.json()["items"][0]["display_summary"] == "联合治疗显著改善了总生存期。"

    # 6. Data sources & Dashboard overview
    res_src_en = await client.get("/api/v1/sources?lang=en")
    assert res_src_en.status_code == 200
    assert res_src_en.json()["items"][0]["display_name"] == "ClinicalTrials.gov Registry"
    assert res_src_en.json()["items"][0]["display_category"] == "Clinical Trials"

    res_dash_en = await client.get("/api/v1/dashboard/overview?lang=en")
    assert res_dash_en.status_code == 200
    dash = res_dash_en.json()
    assert dash["recent_events"][0]["display_title"] == "FLAURA2 OS Readout Announced"
    assert dash["source_health"][0]["display_name"] == "ClinicalTrials.gov Registry"
