import pytest

from src.agent.artifacts import build_chart_artifact, build_table_artifact
from src.agent.tools import ToolColumn, ToolError, ToolResult


def _result(ref: str, rows: list[dict], *, total: int | None = None) -> ToolResult:
    return ToolResult(
        ref=ref,
        tool="search_drugs",
        columns=[
            ToolColumn("canonical_name", "药物"),
            ToolColumn("trial_count", "试验数", "right"),
        ],
        rows=rows,
        note=f"检索条件：无；匹配 {total or len(rows)} 条。",
        total=total,
    )


def _store() -> dict[str, ToolResult]:
    return {
        "t1": _result("t1", [{"canonical_name": "Pembrolizumab", "trial_count": 525}]),
        "t2": _result("t2", [{"canonical_name": "Carboplatin", "trial_count": 351}]),
    }


def test_rows_come_from_tool_results_not_from_the_request() -> None:
    artifact = build_table_artifact(
        "art_1",
        {
            "title": "药物对比",
            "source_refs": ["t1"],
            "rows": [{"canonical_name": "MadeUpDrug", "trial_count": 9999}],
            "note": "试验数仅含已关联的试验",
        },
        _store(),
    )

    assert artifact.rows == [{"canonical_name": "Pembrolizumab", "trial_count": 525}]
    assert artifact.title == "药物对比"
    assert artifact.source_refs == ["t1"]
    assert "匹配 1 条" in artifact.note
    assert artifact.note.endswith("补充：试验数仅含已关联的试验。")


def test_columns_are_labelled_by_the_model_and_keep_alignment() -> None:
    artifact = build_table_artifact(
        "art_1",
        {
            "title": "药物对比",
            "source_refs": ["t1"],
            "columns": [
                {"key": "trial_count", "label": "试验数量"},
                {"key": "canonical_name", "label": "药物名称"},
            ],
        },
        _store(),
    )

    assert [(column.key, column.label, column.align) for column in artifact.columns] == [
        ("trial_count", "试验数量", "right"),
        ("canonical_name", "药物名称", "left"),
    ]
    # Projection follows the requested column order.
    assert artifact.rows == [{"trial_count": 525, "canonical_name": "Pembrolizumab"}]


def test_multiple_refs_are_concatenated_in_order() -> None:
    artifact = build_table_artifact(
        "art_1",
        {"title": "两种药", "source_refs": ["t2", "t1", "t2"]},
        _store(),
    )

    assert [row["canonical_name"] for row in artifact.rows] == ["Carboplatin", "Pembrolizumab"]
    assert artifact.source_refs == ["t2", "t1"]


def test_unknown_ref_is_rejected_with_the_available_refs() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_table_artifact("art_1", {"title": "x", "source_refs": ["t9"]}, _store())
    assert "t9" in str(exc_info.value)
    assert "t1" in str(exc_info.value)


def test_unknown_column_is_rejected() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_table_artifact(
            "art_1",
            {"title": "x", "source_refs": ["t1"], "columns": [{"key": "price", "label": "价格"}]},
            _store(),
        )
    assert "price" in str(exc_info.value)


def test_empty_refs_are_rejected() -> None:
    with pytest.raises(ToolError):
        build_table_artifact("art_1", {"title": "x", "source_refs": []}, _store())


def test_empty_result_is_rejected() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_table_artifact(
            "art_1", {"title": "x", "source_refs": ["t3"]}, {"t3": _result("t3", [])}
        )
    assert "没有数据行" in str(exc_info.value)


def test_row_cap_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.agent import artifacts as artifacts_module

    monkeypatch.setattr(artifacts_module, "max_rows", lambda: 2)
    rows = [{"canonical_name": f"Drug-{i}", "trial_count": i} for i in range(3)]
    with pytest.raises(ToolError) as exc_info:
        build_table_artifact(
            "art_1", {"title": "x", "source_refs": ["t1"]}, {"t1": _result("t1", rows)}
        )
    assert "最多 2 行" in str(exc_info.value)


def _grouped(ref: str, rows: list[dict], columns: list[ToolColumn] | None = None) -> ToolResult:
    return ToolResult(
        ref=ref,
        tool="aggregate_drugs",
        columns=columns
        or [
            ToolColumn("name", "模态"),
            ToolColumn("count", "药物数", "right"),
            ToolColumn("share_pct", "占比 %", "right"),
        ],
        rows=rows,
        note="检索条件：无；按模态分组。",
    )


def _chart_store() -> dict[str, ToolResult]:
    return {
        "t1": _grouped(
            "t1",
            [
                {"name": "SMALL_MOLECULE", "count": 4060, "share_pct": 72.1},
                {"name": "MONOCLONAL_ANTIBODY", "count": 1163, "share_pct": 20.6},
            ],
        )
    }


def test_chart_values_come_from_the_tool_result() -> None:
    artifact = build_chart_artifact(
        "art_1",
        {
            "title": "按模态汇总",
            "source_ref": "t1",
            "kind": "hbar",
            "category_key": "name",
            "value_key": "count",
            "values": [1, 2, 3],
        },
        _chart_store(),
    )

    assert artifact.type == "chart"
    assert artifact.chart.kind == "hbar"
    assert artifact.chart.category_label == "模态"
    assert artifact.chart.value_label == "药物数"
    assert [(point.name, point.value) for point in artifact.chart.series] == [
        ("SMALL_MOLECULE", 4060),
        ("MONOCLONAL_ANTIBODY", 1163),
    ]
    assert all(point.emphasized is False for point in artifact.chart.series)
    assert artifact.source_refs == ["t1"]
    assert "按模态分组" in artifact.note


def test_chart_highlight_emphasizes_one_category() -> None:
    artifact = build_chart_artifact(
        "art_1",
        {
            "title": "x",
            "source_ref": "t1",
            "kind": "hbar",
            "category_key": "name",
            "value_key": "share_pct",
            "highlight": "MONOCLONAL_ANTIBODY",
        },
        _chart_store(),
    )

    assert [point.emphasized for point in artifact.chart.series] == [False, True]
    assert artifact.chart.value_label == "占比 %"


def test_chart_renders_boolean_and_missing_categories() -> None:
    store = {
        "t1": _grouped(
            "t1",
            [{"name": True, "count": 3}, {"name": None, "count": 1}],
            [ToolColumn("name", "是否有结果"), ToolColumn("count", "试验数", "right")],
        )
    }
    artifact = build_chart_artifact(
        "art_1",
        {
            "title": "x",
            "source_ref": "t1",
            "kind": "bar",
            "category_key": "name",
            "value_key": "count",
        },
        store,
    )

    assert [point.name for point in artifact.chart.series] == ["是", "—"]


def test_chart_rejects_unknown_ref_and_columns() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t9",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
            },
            _chart_store(),
        )
    assert "t9" in str(exc_info.value)

    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "price",
            },
            _chart_store(),
        )
    assert "price" in str(exc_info.value)


def test_chart_rejects_unknown_kind_and_non_numeric_values() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "pie",
                "category_key": "name",
                "value_key": "count",
            },
            _chart_store(),
        )
    assert "kind" in str(exc_info.value)

    store = {"t1": _grouped("t1", [{"name": "A", "count": "many"}])}
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
            },
            store,
        )
    assert "不是数字" in str(exc_info.value)


def test_chart_rejects_booleans_as_values() -> None:
    store = {
        "t1": _grouped(
            "t1",
            [{"name": "A", "flag": True}],
            [ToolColumn("name", "名称"), ToolColumn("flag", "标记")],
        )
    }
    with pytest.raises(ToolError):
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "flag",
            },
            store,
        )


def test_chart_rejects_duplicate_categories() -> None:
    store = {"t1": _grouped("t1", [{"name": "A", "count": 1}, {"name": "A", "count": 2}])}
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
            },
            store,
        )
    assert "重复" in str(exc_info.value)


def test_chart_rejects_a_highlight_that_is_not_a_category() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
                "highlight": "ADC",
            },
            _chart_store(),
        )
    assert "ADC" in str(exc_info.value)


def test_chart_caps_the_number_of_categories() -> None:
    rows = [{"name": f"Group-{index}", "count": index} for index in range(13)]

    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "bar",
                "category_key": "name",
                "value_key": "count",
            },
            {"t1": _grouped("t1", rows)},
        )
    assert "最多 12 个类别" in str(exc_info.value)

    # The same rows fit a horizontal bar chart.
    artifact = build_chart_artifact(
        "art_1",
        {
            "title": "x",
            "source_ref": "t1",
            "kind": "hbar",
            "category_key": "name",
            "value_key": "count",
        },
        {"t1": _grouped("t1", rows)},
    )
    assert len(artifact.chart.series) == 13

    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
            },
            {
                "t1": _grouped(
                    "t1", rows + [{"name": f"Extra-{index}", "count": 1} for index in range(8)]
                )
            },
        )
    assert "最多 20 个类别" in str(exc_info.value)


def test_chart_rejects_an_empty_result() -> None:
    with pytest.raises(ToolError) as exc_info:
        build_chart_artifact(
            "art_1",
            {
                "title": "x",
                "source_ref": "t1",
                "kind": "hbar",
                "category_key": "name",
                "value_key": "count",
            },
            {"t1": _grouped("t1", [])},
        )
    assert "没有数据行" in str(exc_info.value)
