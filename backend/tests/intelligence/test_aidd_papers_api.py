from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import EvidenceDoc


async def test_list_aidd_papers_filtering_sorting_and_facets(
    db_session: AsyncSession,
    client: AsyncClient,
) -> None:
    """Verify AIDD paper endpoint excludes non-AIDD docs, computes facets, sorts, and filters."""
    high_score_older = EvidenceDoc(
        doc_type=DocType.PREPRINT,
        source_name="arXiv q-bio.BM (Biomolecules)",
        external_id="arxiv:2612.00001",
        title="PocketDiff: Structure-Based De Novo Molecular Generation for Oncology Targets",
        zh_title="PocketDiff：面向肿瘤靶点的基于结构从头分子生成",
        abstract="We introduce a diffusion model for ligand generation in lung cancer.",
        zh_summary="提出面向肺癌靶点的扩散模型从头分子生成方法。",
        published_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        url="https://arxiv.org/abs/2612.00001",
        evidence_tier=EvidenceTier.L3,
        is_preprint=True,
        extra_meta={
            "is_ai_pharma": True,
            "ai_tags": ["ai_pharma", "aidd_molecule_gen"],
            "aidd_subtopics": ["aidd_molecule_gen", "aidd_docking_affinity"],
            "aidd_score": 88,
            "aidd_source_group": "arxiv",
            "feed_code": "arxiv_qbio_bm",
            "has_oncology_context": True,
            "authors": "Zhang Wei, Li Ming",
        },
    )
    lower_score_newer = EvidenceDoc(
        doc_type=DocType.PUBMED,
        source_name="Nature Machine Intelligence",
        external_id="doi:10.1038/s42256-026-0001",
        title="Benchmarking ADMET Predictors Across Diverse Chemical Scaffolds",
        zh_title="跨多样化学骨架的 ADMET 预测模型基准评估",
        abstract="Systematic evaluation of ADMET toxicity predictors.",
        zh_summary="系统评估不同化学骨架上的 ADMET 与毒性预测性能。",
        published_at=datetime(2026, 12, 5, 12, 0, tzinfo=UTC),
        url="https://doi.org/10.1038/s42256-026-0001",
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        extra_meta={
            "is_ai_pharma": True,
            "ai_tags": ["ai_pharma", "aidd_admet_tox"],
            "aidd_subtopics": ["aidd_admet_tox"],
            "aidd_score": 64,
            "aidd_source_group": "journal",
            "feed_code": "nature_mi",
            "has_oncology_context": False,
            "doi": "10.1038/s42256-026-0001",
        },
    )
    non_aidd_doc = EvidenceDoc(
        doc_type=DocType.PUBMED,
        source_name="PubMed",
        external_id="pmid:99999999",
        title="Phase 3 Chemotherapy Trial in Colorectal Cancer",
        published_at=datetime(2026, 12, 6, 8, 0, tzinfo=UTC),
        evidence_tier=EvidenceTier.L2,
        is_preprint=False,
        extra_meta={"pmid": "99999999"},
    )
    db_session.add_all([high_score_older, lower_score_newer, non_aidd_doc])
    await db_session.commit()

    # Default sort=score excludes non-AIDD doc and orders by score desc
    resp = await client.get("/api/v1/intelligence/aidd-papers")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total"] == 2
    assert [item["external_id"] for item in payload["items"]] == [
        "arxiv:2612.00001",
        "doi:10.1038/s42256-026-0001",
    ]
    assert {f["key"]: f["count"] for f in payload["subtopic_counts"]} == {
        "aidd_admet_tox": 1,
        "aidd_docking_affinity": 1,
        "aidd_molecule_gen": 1,
    }
    assert {f["key"]: f["count"] for f in payload["source_group_counts"]} == {
        "arxiv": 1,
        "journal": 1,
    }

    # sort=recent orders newest published_at first
    recent_resp = await client.get("/api/v1/intelligence/aidd-papers", params={"sort": "recent"})
    assert recent_resp.status_code == 200
    assert [item["external_id"] for item in recent_resp.json()["items"]] == [
        "doi:10.1038/s42256-026-0001",
        "arxiv:2612.00001",
    ]

    # Filter by subtopic
    sub_resp = await client.get(
        "/api/v1/intelligence/aidd-papers",
        params={"subtopic": "aidd_molecule_gen"},
    )
    assert sub_resp.status_code == 200
    assert sub_resp.json()["total"] == 1
    assert sub_resp.json()["items"][0]["external_id"] == "arxiv:2612.00001"
    # Corpus facet counts stay populated when filtered
    assert len(sub_resp.json()["subtopic_counts"]) == 3

    # Filter by source_group & is_preprint
    journal_resp = await client.get(
        "/api/v1/intelligence/aidd-papers",
        params={"source_group": "journal", "is_preprint": "false"},
    )
    assert journal_resp.status_code == 200
    assert journal_resp.json()["total"] == 1
    assert journal_resp.json()["items"][0]["external_id"] == "doi:10.1038/s42256-026-0001"

    # Filter by oncology_only, min_score, and q
    onco_resp = await client.get(
        "/api/v1/intelligence/aidd-papers",
        params={"oncology_only": "true", "min_score": 80, "q": "Zhang Wei"},
    )
    assert onco_resp.status_code == 200
    assert onco_resp.json()["total"] == 1
    assert onco_resp.json()["items"][0]["authors"] == "Zhang Wei, Li Ming"
