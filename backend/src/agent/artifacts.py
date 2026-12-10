"""Turn tool results into table artifacts.

The model picks which tool results a table shows and how its columns are
labelled. It cannot pass row values: rows are copied from the stored results,
which is what keeps a table's numbers traceable to a tool call.
"""

from typing import Any

from src.agent.schemas import ArtifactColumn, ChartArtifact, ChartPoint, ChartSpec, TableArtifact
from src.agent.tools import ToolError, ToolResult, max_rows

MAX_TITLE_CHARS = 80
MAX_LABEL_CHARS = 40
MAX_NOTE_CHARS = 300
MAX_HBAR_CATEGORIES = 20
MAX_BAR_CATEGORIES = 12
CHART_KINDS = ("bar", "hbar")


def _as_sentence(text: str) -> str:
    return text if text.endswith(("。", "；", "！", "？")) else f"{text}。"


def build_table_artifact(
    artifact_id: str,
    args: dict[str, Any],
    results: dict[str, ToolResult],
) -> TableArtifact:
    """Assemble one table artifact from stored tool results.

    Raises ToolError when the request cannot be honoured; the caller feeds the
    message back to the model so it can correct the call.
    """
    raw_refs = args.get("source_refs")
    if not isinstance(raw_refs, list) or not raw_refs:
        raise ToolError('source_refs 必须是非空数组，填工具结果里的 ref，例如 ["t1"]')
    refs = list(dict.fromkeys(str(ref).strip() for ref in raw_refs))
    unknown = [ref for ref in refs if ref not in results]
    if unknown:
        available = "、".join(sorted(results)) or "无"
        raise ToolError(f"未知的 ref：{'、'.join(unknown)}；目前可用的 ref：{available}")
    selected = [results[ref] for ref in refs]

    available_columns: dict[str, ArtifactColumn] = {}
    for result in selected:
        for column in result.columns:
            available_columns.setdefault(
                column.key,
                ArtifactColumn(key=column.key, label=column.label, align=column.align),
            )

    requested = args.get("columns")
    if requested is None:
        columns = list(available_columns.values())
    else:
        if not isinstance(requested, list) or not requested:
            raise ToolError("columns 必须是非空数组，或省略以沿用工具结果的列")
        columns = []
        for item in requested:
            if not isinstance(item, dict):
                raise ToolError("columns 的每一项必须是对象，包含 key 和 label")
            key = str(item.get("key") or "").strip()
            if key not in available_columns:
                allowed = "、".join(available_columns)
                raise ToolError(f"列 {key!r} 不在所选工具结果中；可用列：{allowed}")
            label = str(item.get("label") or available_columns[key].label).strip()
            columns.append(
                ArtifactColumn(
                    key=key,
                    label=label[:MAX_LABEL_CHARS] or available_columns[key].label,
                    align=available_columns[key].align,
                )
            )
    if not columns:
        raise ToolError("所选工具结果没有可用列")

    keys = [column.key for column in columns]
    rows = [{key: row.get(key) for key in keys} for result in selected for row in result.rows]
    if not rows:
        raise ToolError("所选工具结果没有数据行，换一个 ref 或先重新检索")
    limit = max_rows()
    if len(rows) > limit:
        raise ToolError(
            f"一张表最多 {limit} 行，当前 {len(rows)} 行；"
            "请缩小检索范围，或改用 aggregate_drugs 汇总"
        )

    title = str(args.get("title") or "").strip()[:MAX_TITLE_CHARS] or "数据表"
    note = "".join(dict.fromkeys(_as_sentence(result.note) for result in selected))
    model_note = str(args.get("note") or "").strip()[:MAX_NOTE_CHARS]
    if model_note:
        note += f"补充：{_as_sentence(model_note)}"

    return TableArtifact(
        id=artifact_id,
        title=title,
        columns=columns,
        rows=rows,
        note=note,
        source_refs=refs,
    )


def _category_name(value: Any) -> str:
    """Render a category cell the way the panel does."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(str(item) for item in value) or "—"
    return str(value) or "—"


def _numeric(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def build_chart_artifact(
    artifact_id: str,
    args: dict[str, Any],
    results: dict[str, ToolResult],
) -> ChartArtifact:
    """Assemble one chart artifact from a single stored tool result.

    Raises ToolError when the request cannot be honoured; the caller feeds the
    message back to the model so it can correct the call.
    """
    ref = str(args.get("source_ref") or "").strip()
    if not ref:
        raise ToolError('source_ref 必填，填工具结果里的 ref，例如 "t1"')
    if ref not in results:
        available = "、".join(sorted(results)) or "无"
        raise ToolError(f"未知的 ref：{ref}；目前可用的 ref：{available}")
    result = results[ref]

    kind = str(args.get("kind") or "").strip()
    if kind not in CHART_KINDS:
        raise ToolError(f"kind 必须是 {' 或 '.join(CHART_KINDS)}")
    category_key = str(args.get("category_key") or "").strip()
    value_key = str(args.get("value_key") or "").strip()
    keys = {column.key: column.label for column in result.columns}
    for key, field in ((category_key, "category_key"), (value_key, "value_key")):
        if key not in keys:
            raise ToolError(f"{field}={key!r} 不在工具结果中；可用列：{'、'.join(keys)}")
    if category_key == value_key:
        raise ToolError("category_key 和 value_key 必须是两列不同的列")

    limit = MAX_BAR_CATEGORIES if kind == "bar" else MAX_HBAR_CATEGORIES
    if not result.rows:
        raise ToolError("该工具结果没有数据行，换一个 ref 或先重新检索")
    if len(result.rows) > limit:
        raise ToolError(
            f"{kind} 图最多 {limit} 个类别，当前 {len(result.rows)} 个；"
            "请用更小的 top_n 重新聚合，或改用 hbar"
        )

    highlight = str(args.get("highlight") or "").strip()
    series: list[ChartPoint] = []
    seen: set[str] = set()
    for index, row in enumerate(result.rows):
        name = _category_name(row.get(category_key))
        if name in seen:
            raise ToolError(f"类别 {name!r} 重复出现，图表无法区分；请换一个分组维度")
        seen.add(name)
        value = _numeric(row.get(value_key))
        if value is None:
            raise ToolError(
                f"第 {index + 1} 行的 {value_key} 不是数字（{row.get(value_key)!r}），"
                "请换一个数值列，例如 count"
            )
        series.append(
            ChartPoint(name=name, value=value, emphasized=bool(highlight) and name == highlight)
        )

    if highlight and not any(point.emphasized for point in series):
        raise ToolError(f"highlight={highlight!r} 不在类别中；类别：{'、'.join(seen)}")

    title = str(args.get("title") or "").strip()[:MAX_TITLE_CHARS] or "数据图"
    note = _as_sentence(result.note)
    model_note = str(args.get("note") or "").strip()[:MAX_NOTE_CHARS]
    if model_note:
        note += f"补充：{_as_sentence(model_note)}"

    return ChartArtifact(
        id=artifact_id,
        title=title,
        chart=ChartSpec(
            kind=kind,
            category_label=keys[category_key],
            value_label=keys[value_key],
            series=series,
        ),
        note=note,
        source_refs=[ref],
    )
