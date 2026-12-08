import json
from pathlib import Path

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, ReviewStatus
from src.drugs.models import Drug, DrugTarget, Target
from src.ingestion.constants import SyncStatus
from src.ingestion.opentargets import (
    OPENTARGETS_GRAPHQL_URL,
    run_opentargets_sync,
)
from src.ingestion.ttd import parse_ttd_file, run_ttd_import


async def test_run_opentargets_sync_idempotent_and_preserves_meta(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        drug = Drug(
            canonical_name="Trastuzumab Deruxtecan",
            modality=DrugModality.ADC,
            highest_phase="APPROVED",
            review_status=ReviewStatus.VERIFIED,
        )
        t_erbb2 = Target(
            hgnc_symbol="ERBB2",
            name="Receptor tyrosine-protein kinase erbB-2",
            uniprot_accession="P04626",
            extra_meta={"custom_note": "keep-me"},
        )
        t_miss = Target(hgnc_symbol="UNKNOWN_XYZ")
        session.add_all([drug, t_erbb2, t_miss])
        await session.flush()
        session.add(DrugTarget(drug_id=drug.id, target_id=t_erbb2.id, is_primary=True))
        await session.commit()

    calls = {"ERBB2": 0, "UNKNOWN_XYZ": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == OPENTARGETS_GRAPHQL_URL
        body = json.loads(request.content.decode("utf-8"))
        q = body["variables"]["q"]
        calls[q] = calls.get(q, 0) + 1
        if q == "ERBB2":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "search": {
                            "hits": [
                                {
                                    "id": "ENSG00000141736",
                                    "name": "ERBB2",
                                    "object": {
                                        "id": "ENSG00000141736",
                                        "approvedSymbol": "ERBB2",
                                        "approvedName": "erb-b2 receptor tyrosine kinase 2",
                                        "biotype": "protein_coding",
                                        "tractability": [
                                            {
                                                "label": "Approved Drug",
                                                "modality": "SM",
                                                "value": True,
                                            },
                                            {
                                                "label": "Approved Drug",
                                                "modality": "AB",
                                                "value": True,
                                            },
                                            {
                                                "label": "Small Molecule Binder",
                                                "modality": "PR",
                                                "value": True,
                                            },
                                            {
                                                "label": "Phase 1 Clinical",
                                                "modality": "OC",
                                                "value": False,
                                            },
                                        ],
                                        "safetyLiabilities": [
                                            {"event": "Cardiotoxicity", "effects": []},
                                            {"event": "Cardiotoxicity", "effects": []},
                                            {"event": "Pneumonitis", "effects": []},
                                        ],
                                        "associatedDiseases": {
                                            "count": 420,
                                            "rows": [
                                                {
                                                    "score": 0.77912,
                                                    "disease": {
                                                        "id": "EFO_0003060",
                                                        "name": "non-small cell lung carcinoma",
                                                        "therapeuticAreas": [
                                                            {"name": "cancer or benign tumor"}
                                                        ],
                                                    },
                                                },
                                                {
                                                    "score": 0.91,
                                                    "disease": {
                                                        "id": "MONDO_0001",
                                                        "name": "hypertension",
                                                        "therapeuticAreas": [
                                                            {"name": "cardiovascular disease"}
                                                        ],
                                                    },
                                                },
                                            ],
                                        },
                                    },
                                }
                            ]
                        }
                    }
                },
            )
        return httpx.Response(200, json={"data": {"search": {"hits": []}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await run_opentargets_sync(
            session_factory,
            client,
            limit=10,
            force=False,
            request_delay=0.0,
        )
        assert first.status == SyncStatus.SUCCESS
        assert first.targets_checked == 2
        assert first.targets_updated == 1
        assert first.targets_not_found == 1

        # Running again without --force skips already-enriched ERBB2
        second = await run_opentargets_sync(
            session_factory,
            client,
            limit=10,
            force=False,
            symbols=["ERBB2"],
            request_delay=0.0,
        )
        assert second.targets_checked == 0
        assert calls["ERBB2"] == 1

        # Running with force=True re-fetches ERBB2
        forced = await run_opentargets_sync(
            session_factory,
            client,
            limit=10,
            force=True,
            symbols=["ERBB2"],
            request_delay=0.0,
        )
        assert forced.targets_updated == 1
        assert calls["ERBB2"] == 2

    async with session_factory() as session:
        tgt = (
            await session.execute(select(Target).where(Target.hgnc_symbol == "ERBB2"))
        ).scalar_one()
        assert tgt.ensembl_id == "ENSG00000141736"
        assert tgt.extra_meta is not None
        assert tgt.extra_meta["custom_note"] == "keep-me"
        ot = tgt.extra_meta["opentargets"]
        assert ot["max_oncology_score"] == 0.7791
        assert len(ot["top_oncology_diseases"]) == 1
        assert ot["tractability"]["sm"] == "Approved Drug"
        assert ot["tractability"]["ab"] == "Approved Drug"
        assert ot["tractability"]["pr"] == "Druggable"
        assert ot["tractability"]["oc"] is None
        assert ot["safety_liability_count"] == 3
        assert ot["safety_events"] == ["Cardiotoxicity", "Pneumonitis"]


async def test_parse_ttd_and_import_preserves_opentargets(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    p1_file = tmp_path / "P1-01-TTD_target_download.txt"
    p1_file.write_text(
        "\n".join(
            [
                "TTD - Therapeutic Target Database",
                "---------------------------------",
                "T47101\tTARGETID\tT47101",
                "T47101\tUNIPROID\tP04626",
                "T47101\tTARGNAME\tReceptor tyrosine-protein kinase erbB-2",
                "T47101\tGENENAME\tERBB2; HER2",
                "T47101\tTARGTYPE\tSuccessful target",
                "T47101\tBIOCLASS\tKinase",
                "T47101\tDRUGINFO\tD01234\tTrastuzumab\tApproved",
                "T47101\tDRUGINFO\tD05678\tPertuzumab\tApproved",
                "T47101\tINDICATI\tBreast cancer [ICD-11: 2C6Z]",
                "T99901\tTARGETID\tT99901",
                "T99901\tUNIPROID\tP00533",
                "T99901\tGENENAME\tALIAS_ONLY",
                "T99901\tTARGTYPE\tClinical trial target",
                "T99901\tINDICATI\tNon-small-cell lung cancer",
            ]
        ),
        encoding="utf-8",
    )

    parsed_kv = parse_ttd_file(p1_file)
    assert len(parsed_kv) == 2
    assert parsed_kv[0].highest_status == "Approved"
    assert parsed_kv[0].drug_count == 2
    assert parsed_kv[0].indications == ("Breast cancer",)

    tsv_file = tmp_path / "ttd_export.tsv"
    tsv_file.write_text(
        "ttd_id\thgnc_symbol\tuniprot_id\ttarget_type\thighest_status\t"
        "biochemical_class\tdrug_count\tindications\n"
        "T10002\tKRAS\tP01116\tSuccessful target\tApproved\tGTPase\t4\t"
        "NSCLC;Colorectal cancer\n",
        encoding="utf-8",
    )
    parsed_tsv = parse_ttd_file(tsv_file)
    assert len(parsed_tsv) == 1
    assert parsed_tsv[0].gene_names == ("KRAS",)

    async with session_factory() as session:
        t_erbb2 = Target(
            hgnc_symbol="ERBB2",
            uniprot_accession="P04626",
            extra_meta={"opentargets": {"ensembl_id": "ENSG00000141736"}},
        )
        t_egfr = Target(hgnc_symbol="EGFR", uniprot_accession="P00533")
        session.add_all([t_erbb2, t_egfr])
        await session.commit()

    res = await run_ttd_import(session_factory, file_path=p1_file, create_missing=False)
    assert res.status == SyncStatus.SUCCESS
    assert res.targets_matched == 2
    assert res.targets_updated == 2

    async with session_factory() as session:
        erbb2 = (
            await session.execute(select(Target).where(Target.hgnc_symbol == "ERBB2"))
        ).scalar_one()
        assert erbb2.extra_meta is not None
        assert erbb2.extra_meta["opentargets"]["ensembl_id"] == "ENSG00000141736"
        assert erbb2.extra_meta["ttd"]["ttd_id"] == "T47101"
        assert erbb2.extra_meta["ttd"]["highest_status"] == "Approved"
        assert erbb2.extra_meta["ttd"]["drug_count"] == 2

        egfr = (
            await session.execute(select(Target).where(Target.hgnc_symbol == "EGFR"))
        ).scalar_one()
        assert egfr.extra_meta is not None
        assert egfr.extra_meta["ttd"]["ttd_id"] == "T99901"
        assert egfr.extra_meta["ttd"]["highest_status"] == "Clinical Trial"


async def test_targets_api_filters_and_context(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    drug = Drug(
        canonical_name="Enhertu",
        modality=DrugModality.ADC,
        highest_phase="APPROVED",
        review_status=ReviewStatus.VERIFIED,
    )
    t_enriched = Target(
        hgnc_symbol="ERBB2",
        name="Receptor tyrosine-protein kinase erbB-2",
        uniprot_accession="P04626",
        ensembl_id="ENSG00000141736",
        extra_meta={
            "opentargets": {
                "ensembl_id": "ENSG00000141736",
                "approved_symbol": "ERBB2",
                "tractability": {"sm": "Approved Drug", "ab": "Approved Drug"},
                "safety_liability_count": 2,
                "safety_events": ["Cardiotoxicity"],
                "total_associated_diseases": 100,
                "max_oncology_score": 0.81,
                "top_oncology_diseases": [
                    {
                        "disease_id": "EFO_0000305",
                        "disease_name": "breast carcinoma",
                        "score": 0.81,
                    }
                ],
            },
            "ttd": {
                "ttd_id": "T47101",
                "highest_status": "Approved",
                "drug_count": 5,
                "indications": ["Breast cancer"],
            },
        },
    )
    t_plain = Target(hgnc_symbol="CD47", uniprot_accession="Q08722")
    db_session.add_all([drug, t_enriched, t_plain])
    await db_session.flush()
    db_session.add(DrugTarget(drug_id=drug.id, target_id=t_enriched.id, is_primary=True))
    await db_session.commit()

    resp_all = await client.get("/api/v1/targets")
    assert resp_all.status_code == 200
    payload_all = resp_all.json()
    assert payload_all["total"] == 2
    assert payload_all["items"][0]["hgnc_symbol"] == "ERBB2"
    assert payload_all["items"][0]["drug_count"] == 1
    assert payload_all["items"][0]["opentargets"]["max_oncology_score"] == 0.81
    assert payload_all["items"][0]["ttd"]["highest_status"] == "Approved"

    resp_filtered = await client.get(
        "/api/v1/targets",
        params={"tractability": "SM", "enriched_only": "true", "q": "ERBB2"},
    )
    assert resp_filtered.status_code == 200
    payload_f = resp_filtered.json()
    assert payload_f["total"] == 1
    assert payload_f["items"][0]["hgnc_symbol"] == "ERBB2"

    resp_pr = await client.get("/api/v1/targets", params={"tractability": "PR"})
    assert resp_pr.status_code == 200
    assert resp_pr.json()["total"] == 0
