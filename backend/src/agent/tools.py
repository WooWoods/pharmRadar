"""Read-only tools the agent may call.

Every number that ends up in an artifact is produced here, by SQL. The model
sees the results and decides how to present them, but it never supplies a
value of its own.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import String, desc, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.config import agent_settings
from src.approvals import models as approval_models
from src.drugs import models as drug_models
from src.drugs import service as drug_service
from src.drugs.constants import DrugModality, DrugSortBy, ReviewStatus
from src.i18n import DEFAULT_LOCALE, Locale, pick_required_text
from src.portal import service as portal_service
from src.trials import models as trial_models

Align = Literal["left", "right"]

MAX_TOP_N = 50
MAX_TOOL_LIMIT = 100
UNSPECIFIED = "UNSPECIFIED"


class ToolError(Exception):
    """A tool call that failed in a way the model can correct on its next step."""


@dataclass(slots=True)
class ToolColumn:
    """One column of a tool result."""

    key: str
    label: str
    align: Align = "left"

    def to_dict(self) -> dict[str, str]:
        return {"key": self.key, "label": self.label, "align": self.align}


@dataclass(slots=True)
class ToolResult:
    """What one successful tool call returned, plus the caveats behind it."""

    ref: str
    tool: str
    columns: list[ToolColumn]
    rows: list[dict[str, Any]]
    note: str
    total: int | None = None

    def to_model_view(self, max_rows: int = 20) -> dict[str, Any]:
        """Compact JSON handed back to the model; long results are truncated."""
        return {
            "ref": self.ref,
            "tool": self.tool,
            "columns": [column.to_dict() for column in self.columns],
            "total": self.total if self.total is not None else len(self.rows),
            "returned": len(self.rows),
            "rows": self.rows[:max_rows],
            "note": self.note,
        }


ToolHandler = Callable[[AsyncSession, dict[str, Any]], Awaitable[ToolResult]]


@dataclass(slots=True)
class ToolSpec:
    """A tool the model may call: its JSON Schema and its executor."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    phase: str

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _opt_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _clamp_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"参数必须是整数，收到：{value!r}") from exc
    return max(minimum, min(maximum, number))


def _enum_value(value: Any, enum_cls: type, field: str) -> str | None:
    """Normalize a model-supplied enum value, accepting any letter case."""
    raw = _opt_str(value)
    if raw is None:
        return None
    try:
        return str(enum_cls(raw.upper()))
    except ValueError as exc:
        allowed = ", ".join(str(member) for member in enum_cls)
        raise ToolError(f"{field} 必须是以下之一：{allowed}") from exc


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return bool(value)


_FILTER_LABELS: dict[str, str] = {
    "q": "关键词",
    "modality": "模态",
    "phase": "最高阶段",
    "target_symbol": "靶点",
    "review_status": "复核状态",
    "ai_pharma_only": "仅 AI 药企",
}


def _drug_filters(args: dict[str, Any]) -> dict[str, Any]:
    """Pull the shared drug filters out of model-supplied arguments."""
    return {
        "q": _opt_str(args.get("q")),
        "modality": _enum_value(args.get("modality"), DrugModality, "modality"),
        "phase": _opt_str(args.get("phase")),
        "target_symbol": _opt_str(args.get("target")),
        "review_status": _enum_value(args.get("review_status"), ReviewStatus, "review_status"),
        "ai_pharma_only": _bool(args.get("ai_pharma_only", False)),
    }


def _describe_filters(filters: dict[str, Any]) -> str:
    parts = [f"{label}={filters[key]}" for key, label in _FILTER_LABELS.items() if filters.get(key)]
    return "、".join(parts) or "无"


_DRUG_FILTER_SCHEMA: dict[str, Any] = {
    "q": {
        "type": "string",
        "description": "药物名称、别名或研发代号的关键词，例如 'Osimertinib' 或 'AZD9291'",
    },
    "modality": {
        "type": "string",
        "description": "模态，例如 SMALL_MOLECULE、MONOCLONAL_ANTIBODY、ADC、CELL_THERAPY",
    },
    "phase": {
        "type": "string",
        "description": "最高阶段，例如 PHASE1、PHASE2、PHASE3、APPROVED",
    },
    "target": {"type": "string", "description": "靶点 HGNC 符号，例如 PDCD1、EGFR"},
    "review_status": {
        "type": "string",
        "description": "复核状态：AUTO、PENDING、VERIFIED、REJECTED",
    },
    "ai_pharma_only": {
        "type": "boolean",
        "description": "是否只保留 AI 药企相关药物",
        "default": False,
    },
}


async def _target_coverage(session: AsyncSession) -> str:
    """State how many drugs carry target links, so notes never overstate coverage."""
    linked = int(
        (
            await session.execute(select(func.count(func.distinct(drug_models.DrugTarget.drug_id))))
        ).scalar_one()
    )
    total = int((await session.execute(select(func.count(drug_models.Drug.id)))).scalar_one())
    return f"全库 {total} 个药物中仅 {linked} 个有靶点关联"


async def _search_drugs(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    filters = _drug_filters(args)
    limit = _clamp_int(args.get("limit"), default=20, minimum=1, maximum=MAX_TOOL_LIMIT)
    total, items = await portal_service.search_drugs_portal(
        session,
        sort_by=DrugSortBy.TOTAL_TRIALS,
        limit=limit,
        **filters,
    )
    rows = [
        {
            "id": item["drug"].id,
            "canonical_name": item["drug"].canonical_name,
            "zh_name": item["drug"].zh_name,
            "modality": item["drug"].modality,
            "highest_phase": item["drug"].highest_phase,
            "review_status": item["drug"].review_status,
            "is_ai_pharma": item["is_ai_pharma"],
            "trial_count": item["trial_count"],
            "targets": item["targets"],
        }
        for item in items
    ]
    columns = [
        ToolColumn("id", "ID", "right"),
        ToolColumn("canonical_name", "药物"),
        ToolColumn("modality", "模态"),
        ToolColumn("highest_phase", "最高阶段"),
        ToolColumn("review_status", "复核状态"),
        ToolColumn("is_ai_pharma", "AI 药企"),
        ToolColumn("trial_count", "试验数", "right"),
        ToolColumn("targets", "靶点"),
    ]
    note = (
        f"检索条件：{_describe_filters(filters)}；匹配 {total} 条，"
        f"返回前 {len(rows)} 条；试验数来自 trial_drug 关联，不代表全部试验。"
    )
    return ToolResult(
        ref="",
        tool="search_drugs",
        columns=columns,
        rows=rows,
        note=note,
        total=total,
    )


_DRUG_GROUP_BY: dict[str, str] = {
    "modality": "模态",
    "highest_phase": "最高阶段",
    "review_status": "复核状态",
    "is_ai_pharma": "是否 AI 药企",
    "target": "靶点",
}


async def _aggregate_drugs(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    group_by = _opt_str(args.get("group_by"))
    if group_by not in _DRUG_GROUP_BY:
        raise ToolError(f"group_by 必须是以下之一：{', '.join(_DRUG_GROUP_BY)}")
    label = _DRUG_GROUP_BY[group_by]
    top_n = _clamp_int(args.get("top_n"), default=20, minimum=1, maximum=MAX_TOP_N)
    filters = _drug_filters(args)
    base = (await portal_service.filtered_drug_stmt(session, **filters)).subquery()

    if group_by == "target":
        stmt = (
            select(
                drug_models.Target.hgnc_symbol.label("name"),
                func.count(func.distinct(base.c.id)).label("count"),
            )
            .select_from(base)
            .join(drug_models.DrugTarget, drug_models.DrugTarget.drug_id == base.c.id)
            .join(drug_models.Target, drug_models.Target.id == drug_models.DrugTarget.target_id)
            .group_by(drug_models.Target.hgnc_symbol)
            .order_by(desc("count"), drug_models.Target.hgnc_symbol)
            .limit(top_n)
        )
    elif group_by == "is_ai_pharma":
        ai_flag = or_(
            base.c.extra_meta["is_ai_pharma"].as_boolean().is_(True),
            base.c.id.in_(portal_service.ai_org_drug_subquery()),
        )
        stmt = (
            select(ai_flag.label("name"), func.count(base.c.id).label("count"))
            .group_by(ai_flag)
            .order_by(desc("count"))
            .limit(top_n)
        )
    else:
        key = func.coalesce(base.c[group_by], UNSPECIFIED)
        stmt = (
            select(key.label("name"), func.count(base.c.id).label("count"))
            .group_by(key)
            .order_by(desc("count"), key)
            .limit(top_n)
        )

    raw = (await session.execute(stmt)).all()
    counted = sum(int(count) for _, count in raw)
    rows = [
        {
            "name": bool(name) if group_by == "is_ai_pharma" else name,
            "count": int(count),
            "share_pct": round(int(count) / counted * 100, 1) if counted else 0.0,
        }
        for name, count in raw
    ]
    columns = [
        ToolColumn("name", label),
        ToolColumn("count", "药物数", "right"),
        ToolColumn("share_pct", "占比 %", "right"),
    ]

    caveats = [f"检索条件：{_describe_filters(filters)}", f"按{label}分组"]
    if group_by == "target":
        caveats.append(f"仅统计有靶点关联的药物（{await _target_coverage(session)}）")
    if group_by == "is_ai_pharma":
        caveats.append("AI 药企指 extra_meta 标记或关联 AI_BIOTECH 机构的药物")
    if any(row["name"] == UNSPECIFIED for row in rows):
        caveats.append(f"缺失值记为 {UNSPECIFIED}")
    if len(rows) == top_n:
        caveats.append(f"仅展示前 {top_n} 个分组")
    caveats.append(f"占比以本次分组合计 {counted} 个药物为分母")
    return ToolResult(
        ref="",
        tool="aggregate_drugs",
        columns=columns,
        rows=rows,
        note="；".join(caveats) + "。",
        total=counted,
    )


async def _get_drug_profile(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    drug_id = args.get("drug_id")
    name = _opt_str(args.get("name"))
    if drug_id is None and name is None:
        raise ToolError("需要提供 drug_id 或 name 之一")

    trial_count = 0
    targets: list[str] = []
    if drug_id is not None:
        try:
            drug = await drug_service.get_drug_by_id(session, int(drug_id))
        except (TypeError, ValueError) as exc:
            raise ToolError(f"drug_id 必须是整数，收到：{drug_id!r}") from exc
        if drug is None:
            raise ToolError(f"未找到 id={drug_id} 的药物")
        trial_count = int(
            (
                await session.execute(
                    select(func.count(trial_models.TrialDrug.id)).where(
                        trial_models.TrialDrug.drug_id == drug.id
                    )
                )
            ).scalar_one()
        )
        targets = list(
            (
                await session.execute(
                    select(drug_models.Target.hgnc_symbol)
                    .join(
                        drug_models.DrugTarget,
                        drug_models.DrugTarget.target_id == drug_models.Target.id,
                    )
                    .where(drug_models.DrugTarget.drug_id == drug.id)
                    .order_by(drug_models.Target.hgnc_symbol)
                )
            ).scalars()
        )
    else:
        _, items = await portal_service.search_drugs_portal(
            session,
            q=name,
            sort_by=DrugSortBy.TOTAL_TRIALS,
            limit=1,
        )
        if not items:
            raise ToolError(f"未找到名为 {name} 的药物")
        item = items[0]
        drug = item["drug"]
        trial_count = item["trial_count"]
        targets = item["targets"]

    approval_count = int(
        (
            await session.execute(
                select(func.count(approval_models.RegulatoryApproval.id)).where(
                    approval_models.RegulatoryApproval.drug_id == drug.id
                )
            )
        ).scalar_one()
    )
    row = {
        "id": drug.id,
        "canonical_name": drug.canonical_name,
        "inn_name": drug.inn_name,
        "modality": drug.modality,
        "highest_phase": drug.highest_phase,
        "chembl_id": drug.chembl_id,
        "fda_unii": drug.fda_unii,
        "review_status": drug.review_status,
        "is_ai_pharma": drug.is_ai_pharma,
        "trial_count": trial_count,
        "approval_count": approval_count,
        "targets": targets,
    }
    columns = [
        ToolColumn("id", "ID", "right"),
        ToolColumn("canonical_name", "药物"),
        ToolColumn("inn_name", "INN"),
        ToolColumn("modality", "模态"),
        ToolColumn("highest_phase", "最高阶段"),
        ToolColumn("chembl_id", "ChEMBL ID"),
        ToolColumn("fda_unii", "FDA UNII"),
        ToolColumn("review_status", "复核状态"),
        ToolColumn("is_ai_pharma", "AI 药企"),
        ToolColumn("trial_count", "试验数", "right"),
        ToolColumn("approval_count", "获批数", "right"),
        ToolColumn("targets", "靶点"),
    ]
    note = (
        f"药物 {drug.canonical_name} 的主档；试验数来自 trial_drug 关联，"
        f"获批数来自 regulatory_approval；靶点可能为空（{await _target_coverage(session)}）。"
    )
    return ToolResult(ref="", tool="get_drug_profile", columns=columns, rows=[row], note=note)


# --- Clinical trials ---------------------------------------------------------

_TRIAL_FILTER_LABELS: dict[str, str] = {
    "q": "关键词",
    "phase": "阶段",
    "overall_status": "状态",
    "has_results": "有结果",
    "drug": "药物",
    "target_symbol": "靶点",
}


def _opt_bool(value: Any) -> bool | None:
    """Tri-state filter: absent stays absent, so it does not filter anything."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    return None


def _trial_filters(args: dict[str, Any]) -> dict[str, Any]:
    """Pull the shared trial filters out of model-supplied arguments."""
    return {
        "q": _opt_str(args.get("q")),
        "phase": _opt_str(args.get("phase")),
        "overall_status": _opt_str(args.get("overall_status")),
        "has_results": _opt_bool(args.get("has_results")),
        "drug": _opt_str(args.get("drug")),
        "target_symbol": _opt_str(args.get("target")),
    }


def _describe_trial_filters(filters: dict[str, Any]) -> str:
    parts = [
        f"{label}={filters[key]}"
        for key, label in _TRIAL_FILTER_LABELS.items()
        if filters.get(key) is not None and filters.get(key) is not False
    ]
    return "、".join(parts) or "无"


_TRIAL_FILTER_SCHEMA: dict[str, Any] = {
    "q": {
        "type": "string",
        "description": "NCT 编号或标题/申办方关键词，例如 'NCT01234567' 或 'NSCLC'",
    },
    "phase": {
        "type": "string",
        "description": "试验阶段，例如 PHASE1、PHASE2、PHASE3、PHASE1/PHASE2",
    },
    "overall_status": {
        "type": "string",
        "description": "试验状态，例如 RECRUITING、COMPLETED、TERMINATED",
    },
    "has_results": {"type": "boolean", "description": "是否已登记结果；省略则不限"},
    "drug": {
        "type": "string",
        "description": "按药物名称筛选（包含匹配），例如 'Pembrolizumab'",
    },
    "target": {"type": "string", "description": "按靶点 HGNC 符号筛选，例如 'EGFR'"},
}


async def _trial_link_coverage(session: AsyncSession) -> str:
    """State how many trials are linked to a drug, so notes never overstate coverage."""
    linked = int(
        (
            await session.execute(
                select(func.count(func.distinct(trial_models.TrialDrug.clinical_trial_id)))
            )
        ).scalar_one()
    )
    total = int(
        (await session.execute(select(func.count(trial_models.ClinicalTrial.id)))).scalar_one()
    )
    return f"全库 {total} 条试验中 {linked} 条有关联药物"


async def _search_trials(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    filters = _trial_filters(args)
    limit = _clamp_int(args.get("limit"), default=20, minimum=1, maximum=MAX_TOOL_LIMIT)
    # The drug and target filters join through trial_drug, so a trial can match
    # through several drugs; count and list each trial once.
    base = (await portal_service.filtered_trial_stmt(session, **filters)).subquery()
    total = int((await session.execute(select(func.count(func.distinct(base.c.id))))).scalar_one())
    trials = list(
        (
            await session.execute(
                select(trial_models.ClinicalTrial)
                .where(trial_models.ClinicalTrial.id.in_(select(base.c.id)))
                .order_by(
                    desc(trial_models.ClinicalTrial.last_update_posted_date),
                    desc(trial_models.ClinicalTrial.id),
                )
                .limit(limit)
            )
        ).scalars()
    )
    rows = [
        {
            "nct_id": trial.nct_id,
            "brief_title": trial.brief_title[:120],
            "zh_brief_title": trial.zh_brief_title[:120] if trial.zh_brief_title else None,
            "phase": trial.phase,
            "overall_status": trial.overall_status,
            "has_results": trial.has_results,
            "enrollment_count": trial.enrollment_count,
            "start_date": trial.start_date.isoformat() if trial.start_date else None,
            "lead_sponsor_name": trial.lead_sponsor_name,
        }
        for trial in trials
    ]
    columns = [
        ToolColumn("nct_id", "NCT 编号"),
        ToolColumn("brief_title", "标题"),
        ToolColumn("phase", "阶段"),
        ToolColumn("overall_status", "状态"),
        ToolColumn("has_results", "有结果"),
        ToolColumn("enrollment_count", "入组数", "right"),
        ToolColumn("start_date", "开始日期"),
        ToolColumn("lead_sponsor_name", "申办方"),
    ]
    caveats = [
        f"检索条件：{_describe_trial_filters(filters)}",
        f"匹配 {total} 条，返回前 {len(rows)} 条",
    ]
    if filters["drug"]:
        caveats.append("药物按名称包含匹配，联合用药记录也会命中")
    if filters["drug"] or filters["target_symbol"]:
        caveats.append(
            f"药物/靶点筛选依赖试验与药物的关联（{await _trial_link_coverage(session)}）"
        )
    if filters["target_symbol"]:
        caveats.append(f"靶点关联很稀疏（{await _target_coverage(session)}）")
    return ToolResult(
        ref="",
        tool="search_trials",
        columns=columns,
        rows=rows,
        note="；".join(caveats) + "。",
        total=total,
    )


_TRIAL_GROUP_BY: dict[str, str] = {
    "phase": "阶段",
    "overall_status": "状态",
    "has_results": "是否有结果",
    "lead_sponsor": "申办方",
    "start_year": "开始年份",
}


async def _aggregate_trials(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    group_by = _opt_str(args.get("group_by"))
    if group_by not in _TRIAL_GROUP_BY:
        raise ToolError(f"group_by 必须是以下之一：{', '.join(_TRIAL_GROUP_BY)}")
    label = _TRIAL_GROUP_BY[group_by]
    top_n = _clamp_int(args.get("top_n"), default=20, minimum=1, maximum=MAX_TOP_N)
    filters = _trial_filters(args)
    base = (await portal_service.filtered_trial_stmt(session, **filters)).subquery()

    # The drug and target filters join through trial_drug, which can repeat a
    # trial once per matching drug, so every count is over distinct trials.
    count = func.count(func.distinct(base.c.id))
    if group_by == "has_results":
        key = base.c.has_results
        stmt = select(key.label("name"), count.label("count")).group_by(key).order_by(desc("count"))
    elif group_by == "start_year":
        # A time series reads oldest to newest, so take the most recent years
        # and put them back in ascending order.
        key = func.cast(extract("year", base.c.start_date), String)
        stmt = (
            select(key.label("name"), count.label("count"))
            .where(base.c.start_date.is_not(None))
            .group_by(key)
            .order_by(desc(key))
            .limit(top_n)
        )
    else:
        column = {
            "phase": base.c.phase,
            "overall_status": base.c.overall_status,
            "lead_sponsor": base.c.lead_sponsor_name,
        }[group_by]
        key = func.coalesce(column, UNSPECIFIED)
        stmt = (
            select(key.label("name"), count.label("count"))
            .group_by(key)
            .order_by(desc("count"), key)
            .limit(top_n)
        )

    raw = (await session.execute(stmt)).all()
    if group_by == "start_year":
        raw = sorted(raw, key=lambda row: row[0])
    # Shares are against the whole filtered population, not just the shown groups.
    total_stmt = select(func.count(func.distinct(base.c.id)))
    if group_by == "start_year":
        total_stmt = total_stmt.where(base.c.start_date.is_not(None))
    counted = int((await session.execute(total_stmt)).scalar_one())
    rows = [
        {
            "name": bool(name) if group_by == "has_results" else name,
            "count": int(value),
            "share_pct": round(int(value) / counted * 100, 1) if counted else 0.0,
        }
        for name, value in raw
    ]
    columns = [
        ToolColumn("name", label),
        ToolColumn("count", "试验数", "right"),
        ToolColumn("share_pct", "占比 %", "right"),
    ]

    caveats = [f"检索条件：{_describe_trial_filters(filters)}", f"按{label}分组"]
    if group_by == "start_year":
        caveats.append(
            f"按开始日期的年份升序，只含最近 {len(rows)} 个年份；缺失开始日期的试验不计入"
        )
    if any(row["name"] == UNSPECIFIED for row in rows):
        caveats.append(f"缺失值记为 {UNSPECIFIED}")
    if filters["drug"]:
        caveats.append("药物按名称包含匹配，联合用药记录也会命中")
    if filters["drug"] or filters["target_symbol"]:
        caveats.append(
            f"药物/靶点筛选依赖试验与药物的关联（{await _trial_link_coverage(session)}）"
        )
    if filters["target_symbol"]:
        caveats.append(f"靶点关联很稀疏（{await _target_coverage(session)}）")
    if len(rows) == top_n and group_by != "start_year":
        caveats.append(f"仅展示前 {top_n} 个分组")
    denominator = "有开始日期的" if group_by == "start_year" else "符合检索条件的"
    caveats.append(f"占比以{denominator} {counted} 条试验为分母")
    return ToolResult(
        ref="",
        tool="aggregate_trials",
        columns=columns,
        rows=rows,
        note="；".join(caveats) + "。",
        total=counted,
    )


# --- Targets -----------------------------------------------------------------


async def _get_target_landscape(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    symbol = _opt_str(args.get("hgnc_symbol"))
    if symbol is None:
        raise ToolError("需要提供 hgnc_symbol，例如 'PDCD1'")
    target = (
        await session.execute(
            select(drug_models.Target).where(
                func.upper(drug_models.Target.hgnc_symbol) == symbol.upper()
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise ToolError(f"未找到靶点 {symbol}；用 rank_targets 查看库中已有的靶点")

    trial_sub = (
        select(
            trial_models.TrialDrug.drug_id,
            func.count(trial_models.TrialDrug.id).label("trial_cnt"),
        )
        .group_by(trial_models.TrialDrug.drug_id)
        .subquery()
    )
    stmt = (
        select(
            drug_models.Drug,
            drug_models.DrugTarget,
            func.coalesce(trial_sub.c.trial_cnt, 0).label("trial_cnt"),
        )
        .join(drug_models.DrugTarget, drug_models.DrugTarget.drug_id == drug_models.Drug.id)
        .outerjoin(trial_sub, trial_sub.c.drug_id == drug_models.Drug.id)
        .where(drug_models.DrugTarget.target_id == target.id)
        .order_by(desc("trial_cnt"), drug_models.Drug.canonical_name)
    )
    rows = [
        {
            "hgnc_symbol": target.hgnc_symbol,
            "canonical_name": drug.canonical_name,
            "modality": drug.modality,
            "highest_phase": drug.highest_phase,
            "action_type": link.action_type,
            "mechanism_of_action": link.mechanism_of_action,
            "is_primary": link.is_primary,
            "trial_count": int(trial_cnt),
        }
        for drug, link, trial_cnt in (await session.execute(stmt)).all()
    ]
    columns = [
        ToolColumn("hgnc_symbol", "靶点"),
        ToolColumn("canonical_name", "药物"),
        ToolColumn("modality", "模态"),
        ToolColumn("highest_phase", "最高阶段"),
        ToolColumn("action_type", "作用类型"),
        ToolColumn("mechanism_of_action", "作用机制"),
        ToolColumn("is_primary", "主要靶点"),
        ToolColumn("trial_count", "试验数", "right"),
    ]
    name = f"（{target.name}）" if target.name else ""
    note = (
        f"靶点 {target.hgnc_symbol}{name} 关联 {len(rows)} 个药物；"
        f"试验数来自 trial_drug 关联（{await _trial_link_coverage(session)}）；"
        f"靶点关联很稀疏（{await _target_coverage(session)}）。"
    )
    return ToolResult(
        ref="", tool="get_target_landscape", columns=columns, rows=rows, note=note, total=len(rows)
    )


async def _rank_targets(session: AsyncSession, args: dict[str, Any]) -> ToolResult:
    top_n = _clamp_int(args.get("top_n"), default=15, minimum=1, maximum=MAX_TOP_N)
    stmt = (
        select(
            drug_models.Target.hgnc_symbol,
            drug_models.Target.name,
            func.count(func.distinct(drug_models.DrugTarget.drug_id)).label("drug_count"),
            func.count(func.distinct(trial_models.TrialDrug.clinical_trial_id)).label(
                "trial_count"
            ),
        )
        .join(drug_models.DrugTarget, drug_models.DrugTarget.target_id == drug_models.Target.id)
        .outerjoin(
            trial_models.TrialDrug,
            trial_models.TrialDrug.drug_id == drug_models.DrugTarget.drug_id,
        )
        .group_by(drug_models.Target.id, drug_models.Target.hgnc_symbol, drug_models.Target.name)
        .order_by(desc("drug_count"), desc("trial_count"), drug_models.Target.hgnc_symbol)
        .limit(top_n)
    )
    rows = [
        {
            "hgnc_symbol": symbol,
            "name": name,
            "drug_count": int(drug_count),
            "trial_count": int(trial_count),
        }
        for symbol, name, drug_count, trial_count in (await session.execute(stmt)).all()
    ]
    columns = [
        ToolColumn("hgnc_symbol", "靶点"),
        ToolColumn("name", "名称"),
        ToolColumn("drug_count", "药物数", "right"),
        ToolColumn("trial_count", "试验数", "right"),
    ]
    note = (
        f"按关联药物数排序的前 {len(rows)} 个靶点；"
        f"试验数为该靶点下所有药物的去重试验数（{await _trial_link_coverage(session)}）；"
        f"靶点关联很稀疏（{await _target_coverage(session)}），不代表全部药物的靶点分布。"
    )
    return ToolResult(
        ref="", tool="rank_targets", columns=columns, rows=rows, note=note, total=len(rows)
    )


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_drugs",
        description=(
            "按条件检索药物列表，返回每个药物的模态、最高阶段、试验数和靶点。"
            "用于取明细行；需要按类别计数时改用 aggregate_drugs。"
        ),
        parameters={
            "type": "object",
            "properties": {
                **_DRUG_FILTER_SCHEMA,
                "limit": {
                    "type": "integer",
                    "description": f"返回条数，1-{MAX_TOOL_LIMIT}，默认 20",
                    "default": 20,
                },
            },
            "required": [],
        },
        handler=_search_drugs,
        phase="S2 检索",
    ),
    ToolSpec(
        name="aggregate_drugs",
        description=(
            "按一个维度对药物分组计数并计算占比。"
            "group_by 可选 modality、highest_phase、review_status、is_ai_pharma、target。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_by": {
                    "type": "string",
                    "enum": list(_DRUG_GROUP_BY),
                    "description": "分组维度",
                },
                **_DRUG_FILTER_SCHEMA,
                "top_n": {
                    "type": "integer",
                    "description": f"最多返回的分组数，1-{MAX_TOP_N}，默认 20",
                    "default": 20,
                },
            },
            "required": ["group_by"],
        },
        handler=_aggregate_drugs,
        phase="S3 加工",
    ),
    ToolSpec(
        name="get_drug_profile",
        description=(
            "取单个药物的主档：模态、最高阶段、ChEMBL/FDA 标识、试验数、获批数、靶点。"
            "做多个药物的对比表时，对每个药物各调用一次，再用 render_table 合并。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "drug_id": {"type": "integer", "description": "药物 ID，来自 search_drugs 的结果"},
                "name": {"type": "string", "description": "药物名称或别名，与 drug_id 二选一"},
            },
            "required": [],
        },
        handler=_get_drug_profile,
        phase="S2 检索",
    ),
    ToolSpec(
        name="search_trials",
        description=(
            "按条件检索临床试验，返回 NCT 编号、标题、阶段、状态、入组数、开始日期和申办方。"
            "用于取明细行；需要按类别计数时改用 aggregate_trials。"
        ),
        parameters={
            "type": "object",
            "properties": {
                **_TRIAL_FILTER_SCHEMA,
                "limit": {
                    "type": "integer",
                    "description": f"返回条数，1-{MAX_TOOL_LIMIT}，默认 20",
                    "default": 20,
                },
            },
            "required": [],
        },
        handler=_search_trials,
        phase="S2 检索",
    ),
    ToolSpec(
        name="aggregate_trials",
        description=(
            "按一个维度对临床试验分组计数并计算占比。"
            "group_by 可选 phase、overall_status、has_results、lead_sponsor、start_year。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "group_by": {
                    "type": "string",
                    "enum": list(_TRIAL_GROUP_BY),
                    "description": "分组维度",
                },
                **_TRIAL_FILTER_SCHEMA,
                "top_n": {
                    "type": "integer",
                    "description": f"最多返回的分组数，1-{MAX_TOP_N}，默认 20",
                    "default": 20,
                },
            },
            "required": ["group_by"],
        },
        handler=_aggregate_trials,
        phase="S3 加工",
    ),
    ToolSpec(
        name="get_target_landscape",
        description=(
            "查一个靶点下的药物格局：每个药物的模态、最高阶段、作用机制和试验数。"
            "做某靶点的竞争格局表或图时用它。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "hgnc_symbol": {
                    "type": "string",
                    "description": "靶点 HGNC 符号，例如 PDCD1、EGFR",
                },
            },
            "required": ["hgnc_symbol"],
        },
        handler=_get_target_landscape,
        phase="S2 检索",
    ),
    ToolSpec(
        name="rank_targets",
        description=(
            "按关联药物数排出靶点排行，返回每个靶点的药物数和去重试验数。"
            "注意：靶点关联很稀疏，只覆盖少数药物。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "top_n": {
                    "type": "integer",
                    "description": f"返回条数，1-{MAX_TOP_N}，默认 15",
                    "default": 15,
                },
            },
            "required": [],
        },
        handler=_rank_targets,
        phase="S3 加工",
    ),
)

TOOLS_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in TOOLS}


def tool_schemas() -> list[dict[str, Any]]:
    """JSON Schema list sent to the model as OpenAI-style tools."""
    return [spec.to_openai() for spec in TOOLS]


def max_rows() -> int:
    """Row cap shared by tool results and table artifacts."""
    return agent_settings.agent_max_rows


_EN_COLUMN_LABELS: dict[str, str] = {
    "药物": "Drug",
    "模态": "Modality",
    "最高阶段": "Highest Phase",
    "复核状态": "Review Status",
    "AI 药企": "AI Pharma",
    "是否 AI 药企": "AI Pharma",
    "试验数": "Trials",
    "靶点": "Targets",
    "药物数": "Drugs",
    "NCT 编号": "NCT ID",
    "标题": "Title",
    "阶段": "Phase",
    "状态": "Status",
    "有结果": "Has Results",
    "是否有结果": "Has Results",
    "入组数": "Enrollment",
    "开始日期": "Start Date",
    "开始年份": "Start Year",
    "申办方": "Sponsor",
    "批准机构": "Agency",
    "获批数": "Approvals",
    "靶点符号": "Target Symbol",
    "名称": "Name",
}


def localize_tool_result(result: ToolResult, locale: Locale = DEFAULT_LOCALE) -> ToolResult:
    """Apply locale-specific display values and column labels to a ToolResult."""
    localized_columns = (
        [
            ToolColumn(col.key, _EN_COLUMN_LABELS.get(col.label, col.label), col.align)
            for col in result.columns
        ]
        if locale == "en"
        else result.columns
    )
    localized_rows: list[dict[str, Any]] = []
    for row in result.rows:
        updated = dict(row)
        if "canonical_name" in updated:
            updated["display_name"] = pick_required_text(
                locale,
                zh=updated.get("zh_name") if isinstance(updated.get("zh_name"), str) else None,
                en=str(updated["canonical_name"]),
                fallback=str(updated["canonical_name"]),
            )
            if locale == "zh" and updated.get("zh_name"):
                updated["canonical_name"] = updated["zh_name"]
        if "brief_title" in updated:
            updated["brief_title"] = pick_required_text(
                locale,
                zh=updated.get("zh_brief_title")
                if isinstance(updated.get("zh_brief_title"), str)
                else None,
                en=str(updated["brief_title"]),
                fallback=str(updated["brief_title"]),
            )
        updated.pop("zh_name", None)
        updated.pop("zh_brief_title", None)
        localized_rows.append(updated)
    return ToolResult(
        ref=result.ref,
        tool=result.tool,
        columns=localized_columns,
        rows=localized_rows,
        note=result.note,
        total=result.total,
    )


async def execute_tool(
    spec: ToolSpec,
    session: AsyncSession,
    args: dict[str, Any],
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> ToolResult:
    """Run a tool handler and localize its result for the requested locale."""
    result = await spec.handler(session, args)
    return localize_tool_result(result, locale=locale)
