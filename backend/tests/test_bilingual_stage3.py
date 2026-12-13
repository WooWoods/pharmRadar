"""Stage 3 tests: protection rules, glossary/salt matcher, MiniMax guardrails, admin override."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import DrugModality
from src.drugs.models import Drug
from src.intelligence.config import TranslationSettings
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.intelligence.translator import (
    GlossaryMatcher,
    I18nSource,
    MiniMaxTranslator,
    TranslationJob,
    can_overwrite_field,
    is_rd_code,
    match_and_fill_drug_zh_names,
    process_translation_job,
    validate_translation_output,
    with_i18n_source,
)


def test_protection_rules_prevent_automated_overwrite() -> None:
    meta_official = with_i18n_source(None, "zh_name", I18nSource.OFFICIAL_INN)
    assert can_overwrite_field(meta_official, "zh_name", I18nSource.MINIMAX) is False
    assert can_overwrite_field(meta_official, "zh_name", I18nSource.ADMIN) is True

    meta_curated = with_i18n_source(None, "zh_name", I18nSource.CURATED_INN)
    assert can_overwrite_field(meta_curated, "zh_name", I18nSource.MINIMAX) is False
    assert can_overwrite_field(meta_curated, "zh_name", I18nSource.OFFICIAL_INN) is True

    meta_admin = with_i18n_source(None, "zh_title", I18nSource.ADMIN)
    assert can_overwrite_field(meta_admin, "zh_title", I18nSource.MINIMAX) is False
    assert can_overwrite_field(meta_admin, "zh_title", I18nSource.OFFICIAL_INN) is False
    assert can_overwrite_field(meta_admin, "zh_title", I18nSource.ADMIN) is True

    meta_minimax = with_i18n_source(None, "zh_title", I18nSource.MINIMAX)
    assert can_overwrite_field(meta_minimax, "zh_title", I18nSource.MINIMAX) is True


def test_glossary_matcher_exact_salt_and_rd_code() -> None:
    matcher = GlossaryMatcher()
    assert matcher.size > 400

    exact = matcher.match("Pembrolizumab")
    assert exact is not None
    assert exact.zh_name == "帕博利珠单抗"
    assert exact.source == I18nSource.OFFICIAL_INN

    salt = matcher.match("Osimertinib Mesylate")
    assert salt is not None
    assert salt.zh_name == "甲磺酸奥希替尼"

    assert is_rd_code("AZD9291") is True
    assert is_rd_code("DS-8201") is True
    assert is_rd_code("SHR-1210") is True
    assert matcher.match("DS-8201") is None


@pytest.mark.asyncio
async def test_match_and_fill_drug_zh_names_idempotent_and_respects_admin(
    db_session: AsyncSession,
) -> None:
    d1 = Drug(
        canonical_name="Pembrolizumab",
        inn_name="pembrolizumab",
        modality=DrugModality.MONOCLONAL_ANTIBODY,
    )
    d2 = Drug(
        canonical_name="Osimertinib",
        inn_name="osimertinib",
        zh_name="管理员锁定名",
        modality=DrugModality.SMALL_MOLECULE,
        extra_meta=with_i18n_source(None, "zh_name", I18nSource.ADMIN),
    )
    db_session.add_all([d1, d2])
    await db_session.commit()

    stats1 = await match_and_fill_drug_zh_names(db_session)
    assert stats1["updated"] == 1
    assert stats1["skipped_protected"] == 1

    await db_session.refresh(d1)
    await db_session.refresh(d2)
    assert d1.zh_name == "帕博利珠单抗"
    assert d2.zh_name == "管理员锁定名"

    # Second run is idempotent
    stats2 = await match_and_fill_drug_zh_names(db_session)
    assert stats2["updated"] == 0


def test_validate_translation_output_rejects_dirty_or_wrong_script() -> None:
    assert validate_translation_output("not json", "zh") is None
    assert validate_translation_output('{"translated": "Only English text"}', "zh") is None
    assert (
        validate_translation_output('{"translated": "帕博利珠单抗联合化疗"}', "zh")
        == "帕博利珠单抗联合化疗"
    )
    assert (
        validate_translation_output('{"translated": "纯中文没有英文"}', "en") is None
    )
    assert (
        validate_translation_output(
            '{"translated": "Phase III trial met primary OS endpoint."}',
            "en",
        )
        == "Phase III trial met primary OS endpoint."
    )


@pytest.mark.asyncio
async def test_minimax_translator_mock_and_writeback(db_session: AsyncSession) -> None:
    def _mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = body["messages"][1]["content"]
        assert "Glossary:" in user_msg
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"translated": "Phase 3 trial of Pembrolizumab in NSCLC"},
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
        )

    cfg = TranslationSettings(
        translation_enabled=True,
        translation_base_url="https://api.minimax.example/v1",
        translation_api_key="test-key",
        translation_model="MiniMax-M2.5",
    )
    translator = MiniMaxTranslator(settings_override=cfg)

    ev = RdEvent(
        event_type=EventType.RESULT_READOUT,
        severity=EventSeverity.P1,
        title="帕博利珠单抗肺癌三期临床试验读出",
        zh_title="帕博利珠单抗肺癌三期临床试验读出",
        evidence_tier=EvidenceTier.L2,
        fingerprint="test-minimax-ev-1",
    )
    db_session.add(ev)
    await db_session.commit()

    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_handler)) as mock_client:
        ok = await process_translation_job(
            db_session,
            mock_client,
            translator,
            TranslationJob("rd_event", ev.id, "en"),
        )
        assert ok is True
        await db_session.refresh(ev)
        assert ev.en_title == "Phase 3 trial of Pembrolizumab in NSCLC"
        assert ev.extra_meta is not None
        assert ev.extra_meta["i18n_source"]["en_title"] == I18nSource.MINIMAX.value


@pytest.mark.asyncio
async def test_admin_translation_override_endpoints_and_lock(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    drug = Drug(canonical_name="TestDrug-101", modality=DrugModality.ADC)
    ev = RdEvent(
        event_type=EventType.DISCOVERY,
        severity=EventSeverity.P2,
        title="TestDrug-101 preclinical readout",
        evidence_tier=EvidenceTier.L3,
        fingerprint="test-admin-override-ev-1",
    )
    db_session.add_all([drug, ev])
    await db_session.commit()

    # Unauthenticated request is rejected
    unauth = await client.patch(
        f"/api/v1/admin/translations/drugs/{drug.id}",
        json={"zh_name": "测试药"},
    )
    assert unauth.status_code == 401

    headers = {"X-Admin-Token": "test-admin-token"}
    resp_drug = await client.patch(
        f"/api/v1/admin/translations/drugs/{drug.id}",
        headers=headers,
        json={"zh_name": "测试单抗-101", "zh_description": "人工锁定描述"},
    )
    assert resp_drug.status_code == 200
    assert resp_drug.json()["zh_name"] == "测试单抗-101"

    await db_session.refresh(drug)
    assert can_overwrite_field(drug.extra_meta, "zh_name", I18nSource.MINIMAX) is False
    assert can_overwrite_field(drug.extra_meta, "zh_description", I18nSource.MINIMAX) is False

    resp_ev = await client.patch(
        f"/api/v1/admin/translations/events/{ev.id}",
        headers=headers,
        json={"zh_title": "测试事件中文标题", "en_title": "Test Event EN Title"},
    )
    assert resp_ev.status_code == 200
    assert resp_ev.json()["zh_title"] == "测试事件中文标题"
    assert resp_ev.json()["en_title"] == "Test Event EN Title"
