from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.tools import TOOLS_BY_NAME, ToolError, ToolResult
from src.drugs.models import Drug, DrugTarget, Target
from src.trials.models import ClinicalTrial, TrialDrug


async def _seed(session: AsyncSession) -> dict[str, Any]:
    """Four drugs, one target, three trials.

    Pembrolizumab links to two trials and to the PDCD1 target. One trial links
    to both Pembrolizumab and a combination record whose name contains it, so a
    name search hits that trial twice. The last trial has no phase and no start
    date.
    """
    pembrolizumab = Drug(
        canonical_name="Pembrolizumab",
        inn_name="pembrolizumab",
        modality="MONOCLONAL_ANTIBODY",
        highest_phase="APPROVED",
        chembl_id="CHEMBL3137343",
    )
    carboplatin = Drug(
        canonical_name="Carboplatin",
        modality="SMALL_MOLECULE",
        highest_phase="APPROVED",
    )
    novel = Drug(canonical_name="XYZ-001", modality="ADC", highest_phase=None)
    combo = Drug(
        canonical_name="Carboplatin + Pembrolizumab",
        modality="SMALL_MOLECULE",
        highest_phase="PHASE3",
    )
    pdcd1 = Target(hgnc_symbol="PDCD1", name="Programmed cell death protein 1")
    session.add_all([pembrolizumab, carboplatin, novel, combo, pdcd1])
    await session.flush()
    session.add(DrugTarget(drug_id=pembrolizumab.id, target_id=pdcd1.id, is_primary=True))

    first = ClinicalTrial(
        nct_id="NCT10000001",
        brief_title="Pembrolizumab in NSCLC",
        phase="PHASE3",
        overall_status="RECRUITING",
        start_date=date(2021, 3, 1),
        lead_sponsor_name="NCI",
    )
    second = ClinicalTrial(
        nct_id="NCT10000002",
        brief_title="Pembrolizumab plus chemotherapy",
        phase="PHASE2",
        overall_status="COMPLETED",
        start_date=date(2023, 6, 1),
        lead_sponsor_name="NCI",
    )
    third = ClinicalTrial(
        nct_id="NCT10000003",
        brief_title="Carboplatin in ovarian cancer",
        phase=None,
        overall_status="TERMINATED",
        has_results=True,
        lead_sponsor_name="Other Sponsor",
    )
    session.add_all([first, second, third])
    await session.flush()
    session.add_all(
        [
            TrialDrug(clinical_trial_id=first.id, drug_id=pembrolizumab.id),
            TrialDrug(clinical_trial_id=second.id, drug_id=pembrolizumab.id),
            TrialDrug(clinical_trial_id=second.id, drug_id=carboplatin.id),
            TrialDrug(clinical_trial_id=second.id, drug_id=combo.id),
            TrialDrug(clinical_trial_id=third.id, drug_id=carboplatin.id),
        ]
    )
    await session.commit()
    return {"pembrolizumab": pembrolizumab, "carboplatin": carboplatin, "novel": novel}


async def _call(session: AsyncSession, tool: str, **args: Any) -> ToolResult:
    return await TOOLS_BY_NAME[tool].handler(session, args)


async def test_search_drugs_returns_rows_with_trial_counts_and_targets(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_drugs", q="Pembrolizumab")

    # A name search also hits the combination record that contains the name.
    assert {row["canonical_name"] for row in result.rows} == {
        "Pembrolizumab",
        "Carboplatin + Pembrolizumab",
    }
    assert result.rows[0]["canonical_name"] == "Pembrolizumab"
    assert result.rows[0]["trial_count"] == 2
    assert result.rows[0]["targets"] == ["PDCD1"]
    assert result.total == 2
    assert "关键词=Pembrolizumab" in result.note


async def test_search_drugs_filters_by_modality(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_drugs", modality="small_molecule")

    assert {row["canonical_name"] for row in result.rows} == {
        "Carboplatin",
        "Carboplatin + Pembrolizumab",
    }
    assert "模态=SMALL_MOLECULE" in result.note


async def test_search_drugs_rejects_unknown_modality(db_session: AsyncSession) -> None:
    await _seed(db_session)
    with pytest.raises(ToolError) as exc_info:
        await _call(db_session, "search_drugs", modality="PILL")
    assert "modality" in str(exc_info.value)


async def test_search_drugs_clamps_limit(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_drugs", limit=10_000)
    assert len(result.rows) == 4


async def test_aggregate_drugs_by_modality_counts_and_shares(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_drugs", group_by="modality")

    assert [(row["name"], row["count"]) for row in result.rows] == [
        ("SMALL_MOLECULE", 2),
        ("ADC", 1),
        ("MONOCLONAL_ANTIBODY", 1),
    ]
    # Each share is rounded to one decimal, so three equal groups sum to 99.9.
    assert sum(row["share_pct"] for row in result.rows) == pytest.approx(100.0, abs=0.2)
    assert "按模态分组" in result.note


async def test_aggregate_drugs_keeps_missing_phase_as_unspecified(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_drugs", group_by="highest_phase")

    assert [(row["name"], row["count"]) for row in result.rows] == [
        ("APPROVED", 2),
        ("PHASE3", 1),
        ("UNSPECIFIED", 1),
    ]
    assert "UNSPECIFIED" in result.note


async def test_aggregate_drugs_by_target_only_counts_linked_drugs(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_drugs", group_by="target")

    assert [(row["name"], row["count"]) for row in result.rows] == [("PDCD1", 1)]
    assert result.total == 1
    assert "仅 1 个有靶点关联" in result.note


async def test_aggregate_drugs_by_ai_pharma_uses_meta_flag(db_session: AsyncSession) -> None:
    seeded = await _seed(db_session)
    seeded["novel"].extra_meta = {"is_ai_pharma": True}
    await db_session.commit()

    result = await _call(db_session, "aggregate_drugs", group_by="is_ai_pharma")

    assert [(row["name"], row["count"]) for row in result.rows] == [(False, 3), (True, 1)]
    assert "AI_BIOTECH" in result.note


async def test_aggregate_drugs_rejects_unknown_group_by(db_session: AsyncSession) -> None:
    with pytest.raises(ToolError) as exc_info:
        await _call(db_session, "aggregate_drugs", group_by="sponsor")
    assert "group_by" in str(exc_info.value)


async def test_get_drug_profile_by_name_and_by_id(db_session: AsyncSession) -> None:
    seeded = await _seed(db_session)

    by_name = await _call(db_session, "get_drug_profile", name="Pembrolizumab")
    by_id = await _call(db_session, "get_drug_profile", drug_id=seeded["pembrolizumab"].id)

    assert by_name.rows == by_id.rows
    row = by_name.rows[0]
    assert row["chembl_id"] == "CHEMBL3137343"
    assert row["trial_count"] == 2
    assert row["approval_count"] == 0
    assert row["targets"] == ["PDCD1"]


async def test_get_drug_profile_reports_unknown_drug(db_session: AsyncSession) -> None:
    await _seed(db_session)
    with pytest.raises(ToolError) as exc_info:
        await _call(db_session, "get_drug_profile", name="NoSuchDrug")
    assert "未找到" in str(exc_info.value)


async def test_get_drug_profile_requires_an_identifier(db_session: AsyncSession) -> None:
    with pytest.raises(ToolError):
        await _call(db_session, "get_drug_profile")


async def test_tool_schemas_are_well_formed() -> None:
    for spec in TOOLS_BY_NAME.values():
        schema = spec.to_openai()
        assert schema["type"] == "function"
        assert schema["function"]["name"] == spec.name
        assert schema["function"]["parameters"]["type"] == "object"


async def test_search_trials_lists_each_matching_trial_once(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_trials", drug="Pembrolizumab")

    # NCT10000002 links to two records whose name contains "Pembrolizumab".
    assert [row["nct_id"] for row in result.rows] == ["NCT10000002", "NCT10000001"]
    assert result.total == 2
    assert "联合用药记录也会命中" in result.note


async def test_search_trials_serializes_dates(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_trials", q="NCT10000001")

    assert result.rows[0]["start_date"] == "2021-03-01"
    assert result.rows[0]["lead_sponsor_name"] == "NCI"


async def test_search_trials_by_nct_prefix(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "search_trials", q="NCT10000003")

    assert [row["nct_id"] for row in result.rows] == ["NCT10000003"]
    assert result.rows[0]["phase"] is None


async def test_aggregate_trials_by_phase(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_trials", group_by="phase")

    assert [(row["name"], row["count"]) for row in result.rows] == [
        ("PHASE2", 1),
        ("PHASE3", 1),
        ("UNSPECIFIED", 1),
    ]
    assert "UNSPECIFIED" in result.note
    assert "3 条试验为分母" in result.note


async def test_aggregate_trials_by_start_year_is_ascending_and_skips_missing_dates(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_trials", group_by="start_year")

    assert [(row["name"], row["count"]) for row in result.rows] == [("2021", 1), ("2023", 1)]
    assert "缺失开始日期的试验不计入" in result.note
    assert "2 条试验为分母" in result.note


async def test_aggregate_trials_by_sponsor_reports_truncation(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_trials", group_by="lead_sponsor", top_n=1)

    assert [(row["name"], row["count"]) for row in result.rows] == [("NCI", 2)]
    assert "仅展示前 1 个分组" in result.note
    # The share is against all three trials, not against the shown group alone.
    assert result.rows[0]["share_pct"] == 66.7


async def test_aggregate_trials_by_has_results_counts_distinct_trials(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(
        db_session, "aggregate_trials", group_by="has_results", drug="Pembrolizumab"
    )

    assert [(row["name"], row["count"]) for row in result.rows] == [(False, 2)]
    assert result.total == 2


async def test_aggregate_trials_by_target(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "aggregate_trials", group_by="phase", target="PDCD1")

    assert [(row["name"], row["count"]) for row in result.rows] == [("PHASE2", 1), ("PHASE3", 1)]
    assert "靶点关联很稀疏" in result.note


async def test_search_trials_by_drug_and_target_combined(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(
        db_session,
        "search_trials",
        drug="Pembrolizumab",
        target="PDCD1",
    )

    assert [row["nct_id"] for row in result.rows] == ["NCT10000002", "NCT10000001"]
    assert result.total == 2


async def test_aggregate_trials_by_drug_and_target_combined(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(
        db_session,
        "aggregate_trials",
        group_by="phase",
        drug="Pembrolizumab",
        target="PDCD1",
    )

    assert [(row["name"], row["count"]) for row in result.rows] == [
        ("PHASE2", 1),
        ("PHASE3", 1),
    ]
    assert result.total == 2


async def test_aggregate_trials_rejects_unknown_group_by(db_session: AsyncSession) -> None:
    with pytest.raises(ToolError) as exc_info:
        await _call(db_session, "aggregate_trials", group_by="country")
    assert "group_by" in str(exc_info.value)


async def test_get_target_landscape_lists_drugs_with_trial_counts(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    result = await _call(db_session, "get_target_landscape", hgnc_symbol="pdcd1")

    assert [(row["canonical_name"], row["trial_count"]) for row in result.rows] == [
        ("Pembrolizumab", 2)
    ]
    assert result.rows[0]["hgnc_symbol"] == "PDCD1"
    assert "关联 1 个药物" in result.note
    assert "靶点关联很稀疏" in result.note


async def test_get_target_landscape_reports_unknown_target(db_session: AsyncSession) -> None:
    await _seed(db_session)
    with pytest.raises(ToolError) as exc_info:
        await _call(db_session, "get_target_landscape", hgnc_symbol="NOPE")
    assert "rank_targets" in str(exc_info.value)


async def test_rank_targets_counts_drugs_and_distinct_trials(db_session: AsyncSession) -> None:
    await _seed(db_session)
    result = await _call(db_session, "rank_targets")

    assert result.rows == [
        {
            "hgnc_symbol": "PDCD1",
            "name": "Programmed cell death protein 1",
            "drug_count": 1,
            "trial_count": 2,
        }
    ]
    assert "不代表全部药物的靶点分布" in result.note
