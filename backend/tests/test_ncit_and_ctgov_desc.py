from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, DrugRole
from src.drugs.models import Drug, DrugTarget, EntityAlias, Target
from src.ingestion.ctgov_descriptions import run_ctgov_description_backfill
from src.ingestion.ncit import (
    extract_targets_from_ncit_definition,
    load_ncit_flat_file,
    run_ncit_enrichment,
)
from src.trials.models import ClinicalTrial, TrialDrug


def test_extract_targets_from_ncit_definition_multi_and_guards() -> None:
    ivonescimab_def = (
        "A humanized bispecific antibody targeting both programmed cell death protein 1 "
        "(PD-1) and vascular endothelial growth factor (VEGF), with potential antineoplastic "
        "activity in patients with EGFR-mutant NSCLC."
    )
    res1 = extract_targets_from_ncit_definition(ivonescimab_def, concept_code="C180000")
    assert {r.hgnc_symbol for r in res1} == {"PDCD1", "VEGFA"}

    ifinatamab_def = (
        "An antibody-drug conjugate (ADC) composed of a monoclonal antibody directed against "
        "B7-H3 (CD276) conjugated to a topoisomerase I inhibitor. Upon administration, "
        "it targets HER2-negative tumors."
    )
    res2 = extract_targets_from_ncit_definition(ifinatamab_def)
    assert [r.hgnc_symbol for r in res2] == ["CD276"]

    blb01d1_def = (
        "A bispecific antibody-drug conjugate targeting epidermal growth factor receptor (EGFR) "
        "and human epidermal growth factor receptor 3 (HER3)."
    )
    res3 = extract_targets_from_ncit_definition(blb01d1_def)
    assert {r.hgnc_symbol for r in res3} == {"EGFR", "ERBB3"}

    rdc_def = (
        "A radioconjugate composed of a Nectin-4-targeting peptide linked to actinium Ac 225, "
        "with potential antineoplastic activity."
    )
    res4 = extract_targets_from_ncit_definition(rdc_def)
    assert [r.hgnc_symbol for r in res4] == ["NECTIN4"]


@pytest.mark.asyncio
async def test_load_ncit_flat_file_and_run_enrichment_idempotent(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tsv_path = tmp_path / "Thesaurus.txt"
    tsv_path.write_text(
        "\n".join(
            [
                "C180001\thttp://iri/1\tC1\tAKY-999|Nectin4-RDC\t"
                "A radioconjugate composed of a Nectin-4-targeting ligand.\t"
                "Nectin4 Radioconjugate\t\tPharmacologic Substance",
                "C999999\thttp://iri/2\tC2\tLung Cancer\tA neoplasm of the lung.\t"
                "Lung Carcinoma\t\tNeoplastic Process",
            ]
        ),
        encoding="utf-8",
    )

    index = load_ncit_flat_file(tsv_path)
    assert "aky999" in index
    assert "lungcarcinoma" not in index

    async with session_factory() as session:
        drug = Drug(
            canonical_name="AKY-999",
            modality=DrugModality.OTHER,
            drug_role=DrugRole.INNOVATIVE,
        )
        session.add(drug)
        await session.commit()
        drug_id = drug.id

    summary1 = await run_ncit_enrichment(session_factory, file_path=tsv_path)
    assert summary1.drugs_checked == 1
    assert summary1.concepts_matched == 1
    assert summary1.drugs_linked == 1
    assert summary1.links_created == 1
    assert summary1.aliases_added >= 1

    async with session_factory() as session:
        syms = list(
            (
                await session.execute(
                    select(Target.hgnc_symbol)
                    .join(DrugTarget, DrugTarget.target_id == Target.id)
                    .where(DrugTarget.drug_id == drug_id)
                )
            ).scalars()
        )
        assert syms == ["NECTIN4"]
        db_drug = await session.get(Drug, drug_id)
        assert db_drug is not None and db_drug.description is not None
        aliases = list(
            (
                await session.execute(
                    select(EntityAlias.alias).where(EntityAlias.entity_id == drug_id)
                )
            ).scalars()
        )
        assert "Nectin4-RDC" in aliases

    summary2 = await run_ncit_enrichment(session_factory, file_path=tsv_path)
    assert summary2.drugs_checked == 0
    assert summary2.links_created == 0


@pytest.mark.asyncio
async def test_run_ctgov_description_backfill_mocked(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        drug = Drug(
            canonical_name="XYZ-777",
            modality=DrugModality.ADC,
            drug_role=DrugRole.INNOVATIVE,
        )
        trial = ClinicalTrial(
            nct_id="NCT09999999",
            brief_title="A Study of XYZ-777",
            interventions_json=[{"type": "DRUG", "name": "XYZ-777", "other_names": []}],
        )
        session.add_all([drug, trial])
        await session.flush()
        session.add(TrialDrug(clinical_trial_id=trial.id, drug_id=drug.id))
        await session.commit()
        trial_id = trial.id

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "studies": [
                    {
                        "protocolSection": {
                            "identificationModule": {"nctId": "NCT09999999"},
                            "descriptionModule": {
                                "briefSummary": "Study evaluating XYZ-777 in solid tumors."
                            },
                            "armsInterventionsModule": {
                                "interventions": [
                                    {
                                        "name": "XYZ-777",
                                        "description": (
                                            "An antibody-drug conjugate targeting TROP2."
                                        ),
                                        "otherNames": ["TROP2-ADC-777"],
                                    }
                                ]
                            },
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        summary = await run_ctgov_description_backfill(
            session_factory,
            client,
            limit=10,
            delay=0.0,
        )

    assert summary.trials_checked == 1
    assert summary.trials_updated == 1
    assert summary.interventions_enriched == 1

    async with session_factory() as session:
        db_trial = await session.get(ClinicalTrial, trial_id)
        assert db_trial is not None
        assert db_trial.extra_meta is not None
        assert db_trial.extra_meta["brief_summary"] == "Study evaluating XYZ-777 in solid tumors."
        assert db_trial.extra_meta.get("ctgov_desc_checked_at")
        assert db_trial.interventions_json is not None
        interv = db_trial.interventions_json[0]
        assert interv["description"] == "An antibody-drug conjugate targeting TROP2."
        assert "TROP2-ADC-777" in interv["other_names"]
