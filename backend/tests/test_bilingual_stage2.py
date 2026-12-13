"""Stage 2 bilingual tests for Chat, Agent tools/prompts, and Weekly Report."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.tools import TOOLS_BY_NAME, execute_tool
from src.chat.service import _apply_locale_instruction
from src.drugs.constants import DrugModality
from src.drugs.models import Drug
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.intelligence.reporter import generate_weekly_report


def test_chat_locale_instruction_en_vs_zh() -> None:
    base = [{"role": "system", "content": "You are helpful."}, {"role": "user", "content": "Hi"}]
    zh_msgs = _apply_locale_instruction(base, "zh")
    assert zh_msgs == base

    en_msgs = _apply_locale_instruction(base, "en")
    assert len(en_msgs) == 2
    assert "English" in str(en_msgs[0]["content"])

    no_sys = [{"role": "user", "content": "Hello"}]
    en_no_sys = _apply_locale_instruction(no_sys, "en")
    assert en_no_sys[0]["role"] == "system"
    assert "English" in str(en_no_sys[0]["content"])


@pytest.mark.asyncio
async def test_agent_execute_tool_localizes_columns_and_drug_names(
    db_session: AsyncSession,
) -> None:
    drug = Drug(
        canonical_name="Pembrolizumab",
        inn_name="pembrolizumab",
        zh_name="帕博利珠单抗",
        modality=DrugModality.MONOCLONAL_ANTIBODY,
        highest_phase="APPROVED",
    )
    db_session.add(drug)
    await db_session.commit()

    spec = TOOLS_BY_NAME["search_drugs"]
    res_zh = await execute_tool(spec, db_session, {"q": "Pembrolizumab"}, locale="zh")
    assert res_zh.columns[1].label == "药物"
    assert res_zh.rows[0]["display_name"] == "帕博利珠单抗"
    assert res_zh.rows[0]["canonical_name"] == "帕博利珠单抗"

    res_en = await execute_tool(spec, db_session, {"q": "Pembrolizumab"}, locale="en")
    assert res_en.columns[1].label == "Drug"
    assert res_en.rows[0]["display_name"] == "Pembrolizumab"
    assert res_en.rows[0]["canonical_name"] == "Pembrolizumab"


@pytest.mark.asyncio
async def test_weekly_report_bilingual_rendering(
    db_session: AsyncSession,
    client: httpx.AsyncClient,
) -> None:
    ev = RdEvent(
        event_type=EventType.APPROVAL,
        severity=EventSeverity.P0,
        title="FDA approves Osimertinib for EGFRm NSCLC",
        zh_title="FDA 批准奥希替尼用于 EGFR 突变 NSCLC",
        zh_summary="三期试验达到主要终点。",
        en_title="FDA approves Osimertinib for EGFRm NSCLC",
        en_summary="Phase 3 trial met primary endpoint.",
        event_date=date(2026, 12, 8),
        evidence_tier=EvidenceTier.L1,
        fingerprint="test-bilingual-report-ev-1",
    )
    db_session.add(ev)
    await db_session.commit()

    md_zh, counts_zh = await generate_weekly_report(
        db_session,
        days=7,
        report_date=date(2026, 12, 10),
        locale="zh",
    )
    assert counts_zh["approvals"] >= 1
    assert "全球抗癌药研发情报周报" in md_zh
    assert "FDA 批准奥希替尼用于 EGFR 突变 NSCLC" in md_zh

    md_en, counts_en = await generate_weekly_report(
        db_session,
        days=7,
        report_date=date(2026, 12, 10),
        locale="en",
    )
    assert counts_en["approvals"] >= 1
    assert "Global Oncology R&D Intelligence Weekly Report" in md_en
    assert "FDA approves Osimertinib for EGFRm NSCLC" in md_en

    resp = await client.get("/api/v1/reports/weekly.md?days=7&lang=en")
    assert resp.status_code == 200
    assert "Global Oncology R&D Intelligence Weekly Report" in resp.text
