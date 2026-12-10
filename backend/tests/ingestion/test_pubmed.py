import time
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality
from src.drugs.models import Drug, DrugTarget, Target
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource
from src.ingestion.pubmed import SOURCE_CODE, run_pubmed_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import EvidenceDoc, RdEvent
from src.trials.models import ClinicalTrial, TrialChangelog, TrialDrug


class FakePubMed:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "esearch.fcgi" in url:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["39000001", "39000002"]}})
        if "esummary.fcgi" in url:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "39000001": {
                            "uid": "39000001",
                            "pubdate": "2026 Oct 15",
                            "source": "N Engl J Med",
                            "title": "Osimertinib Phase 3 Overall Survival Update.",
                            "pubtype": ["Journal Article"],
                            "authors": [{"name": "Smith J"}],
                        },
                        "39000002": {
                            "uid": "39000002",
                            "pubdate": "2026 Nov",
                            "source": "medRxiv",
                            "title": "Preprint Biomarker Analysis of Osimertinib.",
                            "pubtype": ["Preprint"],
                            "authors": [{"name": "Doe A"}],
                        },
                    }
                },
            )
        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def full_graph_seed(session_factory: async_sessionmaker[AsyncSession]) -> tuple[int, str]:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        drug = Drug(
            canonical_name="Osimertinib",
            modality=DrugModality.SMALL_MOLECULE,
            highest_phase="APPROVED",
            chembl_id="CHEMBL3353410",
        )
        target = Target(hgnc_symbol="EGFR", uniprot_accession="P00533", name="EGFR")
        trial = ClinicalTrial(
            nct_id="NCT02296125",
            brief_title="FLAURA Phase 3 Osimertinib Trial",
            phase="PHASE3",
            overall_status="COMPLETED",
            has_results=True,
        )
        session.add_all([drug, target, trial])
        await session.flush()

        session.add(DrugTarget(drug_id=drug.id, target_id=target.id, action_type="INHIBITOR"))
        session.add(
            TrialDrug(
                clinical_trial_id=trial.id,
                drug_id=drug.id,
                intervention_name="Osimertinib",
                arm_role="DRUG",
            )
        )
        session.add(
            TrialChangelog(
                clinical_trial_id=trial.id,
                field_name="has_results",
                old_value="False",
                new_value="True",
            )
        )
        session.add(
            RegulatoryApproval(
                drug_id=drug.id,
                agency="FDA",
                application_number="NDA208065",
                submission_number="1",
                brand_name="TAGRISSO",
                approval_date=date(2015, 11, 13),
            )
        )
        session.add(
            RdEvent(
                event_type=EventType.APPROVAL,
                severity=EventSeverity.P0,
                title="FDA Approved Tagrisso",
                drug_id=drug.id,
                clinical_trial_id=trial.id,
                evidence_tier=EvidenceTier.L1,
                fingerprint="test-fp-1",
            )
        )
        await session.commit()
        return drug.id, trial.nct_id


async def test_pubmed_sync_and_cross_entity_penetration_apis(
    session_factory: async_sessionmaker[AsyncSession],
    full_graph_seed: tuple[int, str],
    client: httpx.AsyncClient,
) -> None:
    drug_id, nct_id = full_graph_seed
    fake = FakePubMed()
    async with fake.client() as pubmed_client:
        summary = await run_pubmed_sync(
            session_factory,
            pubmed_client,
            limit=10,
            request_delay=0,
            backoff_base=0,
        )
        assert summary.status is SyncStatus.SUCCESS
        assert summary.trials_checked == 1
        assert summary.docs_inserted == 2
        assert summary.links_created == 4  # 2 docs x (1 trial + 1 drug)

        # Second run skips already checked NCT ID
        second = await run_pubmed_sync(
            session_factory,
            pubmed_client,
            limit=10,
            request_delay=0,
            backoff_base=0,
        )
        assert second.trials_checked == 0

    async with session_factory() as session:
        docs = {d.external_id: d for d in (await session.execute(select(EvidenceDoc))).scalars()}
        assert docs["39000001"].doc_type == DocType.PUBMED
        assert docs["39000001"].is_preprint is False
        assert docs["39000002"].doc_type == DocType.PREPRINT
        assert docs["39000002"].is_preprint is True

    # Cross-entity drug profile endpoint
    drug_resp = await client.get(f"/api/v1/drugs/{drug_id}")
    assert drug_resp.status_code == 200
    d_json = drug_resp.json()
    assert d_json["targets"][0]["hgnc_symbol"] == "EGFR"
    assert d_json["approvals"][0]["application_number"] == "NDA208065"
    assert d_json["trials"][0]["nct_id"] == nct_id
    assert len(d_json["evidence_docs"]) == 2

    # Cross-entity trial detail endpoint
    trial_resp = await client.get(f"/api/v1/trials/{nct_id}")
    assert trial_resp.status_code == 200
    t_json = trial_resp.json()
    assert t_json["drugs"][0]["canonical_name"] == "Osimertinib"
    assert t_json["changelogs"][0]["field_name"] == "has_results"
    assert len(t_json["evidence_docs"]) == 2

    # Approvals & intelligence events endpoints
    app_resp = await client.get("/api/v1/approvals", params={"agency": "FDA"})
    assert app_resp.status_code == 200 and app_resp.json()["total"] == 1

    ev_resp = await client.get("/api/v1/intelligence/events", params={"severity": "P0"})
    assert ev_resp.status_code == 200 and ev_resp.json()["total"] == 1


async def test_pubmed_sync_enforces_rate_limit_across_concurrent_trials(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        for i in range(1, 6):
            session.add(
                ClinicalTrial(
                    nct_id=f"NCT9000000{i}",
                    brief_title=f"Rate limit test trial {i}",
                    phase="PHASE3",
                    overall_status="RECRUITING",
                    has_results=False,
                )
            )
        await session.commit()

    timestamps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "esearch.fcgi" in str(request.url):
            timestamps.append(time.monotonic())
            return httpx.Response(200, json={"esearchresult": {"idlist": []}})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as pubmed_client:
        summary = await run_pubmed_sync(
            session_factory,
            pubmed_client,
            limit=5,
            request_delay=0.05,
            backoff_base=0,
        )

    assert summary.status is SyncStatus.SUCCESS
    assert summary.trials_checked == 5
    assert len(timestamps) == 5
    for prev, curr in zip(timestamps, timestamps[1:], strict=False):
        assert curr - prev >= 0.04


async def test_request_json_with_retry_respects_retry_after_on_429() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.05"})
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        started = time.monotonic()
        payload = await request_json_with_retry(
            http_client,
            "https://example.test/api",
            backoff_base=0.0,
        )
        elapsed = time.monotonic() - started

    assert payload == {"ok": True}
    assert attempts == 2
    assert elapsed >= 0.04


async def test_pubmed_sync_filters_only_with_results_and_skips_non_nct(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        session.add_all(
            [
                ClinicalTrial(
                    nct_id="NCT10000001",
                    brief_title="With results NCT",
                    phase="PHASE3",
                    overall_status="COMPLETED",
                    has_results=True,
                ),
                ClinicalTrial(
                    nct_id="NCT10000002",
                    brief_title="Without results NCT",
                    phase="PHASE3",
                    overall_status="RECRUITING",
                    has_results=False,
                ),
                ClinicalTrial(
                    nct_id="ChiCTR2000000001",
                    brief_title="Non-NCT trial with results",
                    phase="PHASE3",
                    overall_status="COMPLETED",
                    has_results=True,
                ),
            ]
        )
        await session.commit()

    queried_terms: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "esearch.fcgi" in str(request.url):
            queried_terms.append(request.url.params.get("term", ""))
            return httpx.Response(200, json={"esearchresult": {"idlist": []}})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as pubmed_client:
        summary = await run_pubmed_sync(
            session_factory,
            pubmed_client,
            limit=None,
            only_with_results=True,
            request_delay=0,
            backoff_base=0,
        )

    assert summary.status is SyncStatus.SUCCESS
    assert summary.trials_checked == 1
    assert queried_terms == ["NCT10000001[si]"]


async def test_pubmed_sync_commits_in_batches_and_preserves_progress_on_failure(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        for i in range(1, 5):
            session.add(
                ClinicalTrial(
                    nct_id=f"NCT2000000{i}",
                    brief_title=f"Batch trial {i}",
                    phase="PHASE3",
                    overall_status="COMPLETED",
                    has_results=True,
                )
            )
        await session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "esearch.fcgi" in url:
            term = request.url.params.get("term", "")
            if term.startswith("NCT20000003"):
                return httpx.Response(500)
            pmid = "41000001" if term.startswith("NCT20000001") else "41000002"
            return httpx.Response(200, json={"esearchresult": {"idlist": [pmid]}})
        if "esummary.fcgi" in url:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "41000001": {
                            "uid": "41000001",
                            "pubdate": "2026 Jan 10",
                            "source": "J Clin Oncol",
                            "title": "Batch 1 paper A",
                            "pubtype": ["Journal Article"],
                        },
                        "41000002": {
                            "uid": "41000002",
                            "pubdate": "2026 Feb 12",
                            "source": "Lancet Oncol",
                            "title": "Batch 1 paper B",
                            "pubtype": ["Journal Article"],
                        },
                    }
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as pubmed_client:
        summary = await run_pubmed_sync(
            session_factory,
            pubmed_client,
            limit=None,
            batch_size=2,
            request_delay=0,
            backoff_base=0,
        )

    assert summary.status is SyncStatus.PARTIAL
    assert summary.trials_checked == 2
    assert summary.docs_inserted == 2

    async with session_factory() as session:
        source = (
            await session.execute(select(DataSource).where(DataSource.code == SOURCE_CODE))
        ).scalar_one()
        checked = set((source.extra_meta or {}).get("checked_ncts") or [])
        assert {"NCT20000001", "NCT20000002"}.issubset(checked)
        assert "NCT20000003" not in checked
        assert "NCT20000004" not in checked
