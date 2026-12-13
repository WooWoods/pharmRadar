from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs import models as drug_models
from src.i18n import DEFAULT_LOCALE, Locale, pick_localized_text, pick_required_text
from src.intelligence.constants import EventType
from src.intelligence.models import RdEvent
from src.models import utc_now
from src.trials import models as trial_models


async def generate_weekly_report(
    session: AsyncSession,
    *,
    days: int = 7,
    report_date: date | None = None,
    locale: Locale = DEFAULT_LOCALE,
) -> tuple[str, dict[str, int]]:
    """Generate a traceable bilingual Markdown weekly oncology R&D intelligence report."""
    end_date = report_date or utc_now().date()
    start_date = end_date - timedelta(days=days)

    events = list(
        (
            await session.execute(
                select(RdEvent)
                .where(
                    (RdEvent.event_date >= start_date) | (RdEvent.event_date.is_(None)),
                )
                .order_by(RdEvent.severity, desc(RdEvent.event_date), desc(RdEvent.id))
                .limit(200)
            )
        ).scalars()
    )

    total_drugs = int((await session.execute(select(func.count(drug_models.Drug.id)))).scalar_one())
    total_trials = int(
        (await session.execute(select(func.count(trial_models.ClinicalTrial.id)))).scalar_one()
    )
    new_trials_window = int(
        (
            await session.execute(
                select(func.count(trial_models.ClinicalTrial.id)).where(
                    trial_models.ClinicalTrial.last_update_posted_date >= start_date
                )
            )
        ).scalar_one()
    )

    top_targets = (
        await session.execute(
            select(
                drug_models.Target.hgnc_symbol,
                func.count(drug_models.DrugTarget.drug_id).label("cnt"),
            )
            .join(
                drug_models.DrugTarget,
                drug_models.DrugTarget.target_id == drug_models.Target.id,
            )
            .group_by(drug_models.Target.id, drug_models.Target.hgnc_symbol)
            .order_by(desc("cnt"), drug_models.Target.hgnc_symbol)
            .limit(10)
        )
    ).all()

    approvals = [ev for ev in events if ev.event_type == EventType.APPROVAL]
    advances = [
        ev for ev in events if ev.event_type in (EventType.RESULT_READOUT, EventType.PHASE_ADVANCE)
    ]
    risks = [
        ev for ev in events if ev.event_type in (EventType.TRIAL_TERMINATED, EventType.SAFETY_HOLD)
    ]
    disclosures = [ev for ev in events if ev.event_type in (EventType.DISCOVERY, EventType.BD_DEAL)]

    def _render_section(section_title: str, items: list[RdEvent]) -> list[str]:
        count_suffix = f" ({len(items)})" if locale == "en" else f"（{len(items)} 条）"
        block = [f"## {section_title}{count_suffix}", ""]
        if not items:
            block.append(
                "- No events recorded in this period."
                if locale == "en"
                else "- 本周期暂无该类别事件记录。"
            )
            block.append("")
            return block
        for ev in items[:40]:
            headline = pick_required_text(
                locale,
                zh=ev.zh_title,
                en=ev.en_title,
                fallback=ev.title,
            )
            summary = pick_localized_text(
                locale,
                zh=ev.zh_summary,
                en=ev.en_summary,
                fallback=ev.title,
            ) or ev.title
            dt = ev.event_date.isoformat() if ev.event_date else "-"
            if locale == "en":
                src = f"[Source]({ev.source_url})" if ev.source_url else "No external link"
                block.append(f"- **[{ev.severity}][{ev.evidence_tier}] {headline}** ({dt})")
            else:
                src = f"[原始出处]({ev.source_url})" if ev.source_url else "暂无外链"
                block.append(f"- **[{ev.severity}][{ev.evidence_tier}] {headline}**（{dt}）")
            block.append(f"  - {summary} · {src}")
        block.append("")
        return block

    if locale == "en":
        lines: list[str] = [
            f"# Global Oncology R&D Intelligence Weekly Report ({end_date.isoformat()})",
            "",
            (
                f"> Reporting Window: `{start_date.isoformat()}` to "
                f"`{end_date.isoformat()}` (Last {days} days)"
            ),
            "",
            "## Core Metrics",
            f"- Total oncology drugs: **{total_drugs}**",
            (
                f"- Total oncology trials: **{total_trials}** "
                f"(updated in window: **{new_trials_window}**)"
            ),
            f"- Events in window: **{len(events)}** (Approvals {len(approvals)} / "
            f"Clinical Advances {len(advances)} / Risk Alerts {len(risks)} / "
            f"Disclosures {len(disclosures)})",
            "",
        ]
        if top_targets:
            target_str = " · ".join(f"`{sym}` ({cnt})" for sym, cnt in top_targets)
            lines.extend(["### Top 10 Oncology Targets", target_str, ""])
        lines.extend(_render_section("1. Regulatory Approvals & Label Expansions", approvals))
        lines.extend(_render_section("2. Key Clinical Readouts & Phase Advances", advances))
        lines.extend(_render_section("3. Clinical Holds, Terminations & Safety Alerts", risks))
        lines.extend(_render_section("4. Corporate Disclosures & Industry Briefs", disclosures))
        lines.extend(
            [
                "---",
                "*Note: Automatically compiled by PharmRadar with evidence tiers "
                "(L1 Regulatory / L2 Registry & Peer-Reviewed / "
                "L3 Corporate Filing / L4 Media & Conference).*",
                "",
            ]
        )
    else:
        lines = [
            f"# 全球抗癌药研发情报周报（{end_date.isoformat()}）",
            "",
            f"> 统计周期：`{start_date.isoformat()}` 至 `{end_date.isoformat()}`（近 {days} 天）",
            "",
            "## 核心数据概览",
            f"- 在库抗癌药物总量：**{total_drugs}** 种",
            (
                f"- 在库肿瘤临床试验总量：**{total_trials}** 项"
                f"（本周期更新 **{new_trials_window}** 项）"
            ),
            f"- 本周期研发动态总计：**{len(events)}** 条（获批 {len(approvals)} / "
            f"临床进展 {len(advances)} / 风险预警 {len(risks)} / 披露快讯 {len(disclosures)}）",
            "",
        ]

        if top_targets:
            target_str = " · ".join(f"`{sym}` ({cnt})" for sym, cnt in top_targets)
            lines.extend(["### 在库热门抗癌靶点 Top 10", target_str, ""])

        lines.extend(_render_section("一、FDA 重磅获批与适应症扩展", approvals))
        lines.extend(_render_section("二、关键临床读出与阶段推进", advances))
        lines.extend(_render_section("三、临床失败与安全性风险预警", risks))
        lines.extend(_render_section("四、企业披露与行业快讯", disclosures))

        lines.extend(
            [
                "---",
                "*注：本报告由 PharmRadar（药研雷达）自动聚合生成，每条动态均标注证据等级"
                "（L1 官方监管 / L2 注册与顶刊 / L3 企业披露 / L4 媒体快讯），仅供参考。*",
                "",
            ]
        )

    counts = {
        "total_events": len(events),
        "approvals": len(approvals),
        "advances": len(advances),
        "risks": len(risks),
        "disclosures": len(disclosures),
    }
    return "\n".join(lines), counts


def save_weekly_report(
    markdown: str,
    report_date: date,
    output_dir: Path = Path("data/reports"),
) -> Path:
    """Persist weekly report Markdown to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"weekly_{report_date.isoformat()}.md"
    path.write_text(markdown, encoding="utf-8")
    return path
