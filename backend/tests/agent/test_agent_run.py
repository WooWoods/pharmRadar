import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.config import agent_settings
from src.agent.router import router as agent_router
from src.intelligence.config import intelligence_settings
from src.main import app
from src.portal.router import get_http_client
from tests.agent.test_tools import _seed


def _tool_turn(*calls: tuple[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call_{index}",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                        for index, (name, args) in enumerate(calls, start=1)
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _plain_turn() -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": ""}}]}


class FakeLlm:
    """OpenAI-compatible endpoint that replays scripted tool turns, then streams a summary."""

    def __init__(
        self, turns: list[dict[str, Any]], summary: tuple[str, ...] = ("共 3 个药物。",)
    ) -> None:
        self.turns = turns
        self.summary = summary
        self.calls: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        self.calls.append(body)
        if body.get("stream"):
            frames = [
                f"data: {json.dumps({'choices': [{'delta': {'content': text}}]})}\n\n".encode()
                for text in self.summary
            ]
            return httpx.Response(200, content=b"".join(frames) + b"data: [DONE]\n\n")
        turn = self.turns.pop(0) if self.turns else _plain_turn()
        return httpx.Response(200, json=turn)

    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(self)) as client:
            yield client

    def install(self) -> None:
        app.dependency_overrides[get_http_client] = self._client


def _configure_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    monkeypatch.setattr(intelligence_settings, "openai_baseurl", "https://api.example.com/v1")
    monkeypatch.setattr(intelligence_settings, "model", "deepseek-flash")


def _events(response: httpx.Response) -> list[dict[str, Any]]:
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]


def _of(events: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    return [event[key] for event in events if key in event]


async def _run(client: httpx.AsyncClient, task: str = "整理药品数据，出一份表") -> httpx.Response:
    return await client.post(
        "/api/v1/agent/run", json={"messages": [{"role": "user", "content": task}]}
    )


async def test_run_streams_steps_tools_artifact_and_summary(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    fake = FakeLlm(
        [
            _tool_turn(("search_drugs", {"limit": 5})),
            _tool_turn(
                (
                    "render_table",
                    {
                        "title": "药物清单",
                        "source_refs": ["t1"],
                        "columns": [
                            {"key": "canonical_name", "label": "药物"},
                            {"key": "trial_count", "label": "试验数"},
                        ],
                    },
                )
            ),
            _plain_turn(),
        ],
        summary=("共 ", "3 个药物。"),
    )
    fake.install()

    response = await _run(client)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(response)

    phases = [step["phase"] for step in _of(events, "step")]
    assert phases == ["S1 规划", "S2 检索", "S4 制表", "S5 校验", "S6 交付"]
    first_step = _of(events, "step")[0]
    assert set(first_step) == {"phase", "action", "basis", "result", "next"}

    tools = _of(events, "tool")
    assert [(tool["name"], tool["status"]) for tool in tools] == [
        ("search_drugs", "running"),
        ("search_drugs", "ok"),
        ("render_table", "running"),
        ("render_table", "ok"),
    ]
    assert tools[1]["rows"] == 4
    assert tools[1]["ref"] == "t1"

    artifacts = _of(events, "artifact")
    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact["type"] == "table"
    assert artifact["title"] == "药物清单"
    assert artifact["source_refs"] == ["t1"]
    assert [column["label"] for column in artifact["columns"]] == ["药物", "试验数"]
    assert [column["align"] for column in artifact["columns"]] == ["left", "right"]
    # Rows are the seeded drugs, not anything the model wrote.
    assert {row["canonical_name"] for row in artifact["rows"]} == {
        "Pembrolizumab",
        "Carboplatin",
        "Carboplatin + Pembrolizumab",
        "XYZ-001",
    }
    assert "检索条件" in artifact["note"]

    assert [event["delta"] for event in events if "delta" in event] == ["共 ", "3 个药物。"]
    done = _of(events, "done")[0]
    assert done["stop_reason"] == "completed"
    assert done["artifacts"] == 1
    assert done["steps"] == 3
    assert done["prompt_version"] == "v1.1.0"
    assert done["usage"]["total_tokens"] == 30


async def test_tool_schemas_and_results_reach_the_model(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    fake = FakeLlm([_tool_turn(("search_drugs", {"q": "Pembrolizumab"})), _plain_turn()])
    fake.install()

    await _run(client)

    first_call = fake.calls[0]
    assert first_call["stream"] is False
    assert first_call["model"] == "deepseek-flash"
    tool_names = {tool["function"]["name"] for tool in first_call["tools"]}
    assert tool_names == {
        "search_drugs",
        "aggregate_drugs",
        "get_drug_profile",
        "search_trials",
        "aggregate_trials",
        "get_target_landscape",
        "rank_targets",
        "render_table",
        "render_chart",
    }
    assert first_call["messages"][0]["role"] == "system"
    assert first_call["messages"][-1] == {"role": "user", "content": "整理药品数据，出一份表"}

    # The second call carries the assistant tool call and the tool result with its ref.
    second_messages = fake.calls[1]["messages"]
    assert second_messages[-2]["tool_calls"][0]["function"]["name"] == "search_drugs"
    tool_message = json.loads(second_messages[-1]["content"])
    assert tool_message["ref"] == "t1"
    assert tool_message["rows"][0]["canonical_name"] == "Pembrolizumab"


async def test_bad_ref_is_reported_and_the_model_can_retry(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    fake = FakeLlm(
        [
            _tool_turn(("search_drugs", {})),
            _tool_turn(("render_table", {"title": "药物清单", "source_refs": ["t9"]})),
            _tool_turn(("render_table", {"title": "药物清单", "source_refs": ["t1"]})),
            _plain_turn(),
        ]
    )
    fake.install()

    events = _events(await _run(client))

    tools = _of(events, "tool")
    failed = [tool for tool in tools if tool["status"] == "error"]
    assert len(failed) == 1
    assert "t9" in failed[0]["error"]
    assert len(_of(events, "artifact")) == 1
    assert _of(events, "done")[0]["stop_reason"] == "completed"


async def test_run_stops_after_too_many_tool_errors(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    monkeypatch.setattr(agent_settings, "agent_max_rework", 1)
    fake = FakeLlm(
        [
            _tool_turn(("search_drugs", {})),
            _tool_turn(("render_table", {"title": "a", "source_refs": ["t9"]})),
            _tool_turn(("render_table", {"title": "b", "source_refs": ["t8"]})),
            _tool_turn(("render_table", {"title": "c", "source_refs": ["t7"]})),
            _plain_turn(),
        ]
    )
    fake.install()

    events = _events(await _run(client))

    assert len([tool for tool in _of(events, "tool") if tool["status"] == "error"]) == 2
    assert _of(events, "artifact") == []
    assert _of(events, "done")[0]["stop_reason"] == "max_rework"


async def test_run_stops_immediately_within_turn_when_rework_exceeded(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    monkeypatch.setattr(agent_settings, "agent_max_rework", 1)
    fake = FakeLlm(
        [
            _tool_turn(
                ("render_table", {"title": "a", "source_refs": ["t9"]}),
                ("render_table", {"title": "b", "source_refs": ["t8"]}),
                ("render_table", {"title": "c", "source_refs": ["t7"]}),
            ),
            _plain_turn(),
        ]
    )
    fake.install()

    events = _events(await _run(client))

    assert len([tool for tool in _of(events, "tool") if tool["status"] == "error"]) == 2
    assert _of(events, "done")[0]["stop_reason"] == "max_rework"


async def test_run_stops_at_the_step_limit(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    monkeypatch.setattr(agent_settings, "agent_max_steps", 2)
    fake = FakeLlm([_tool_turn(("search_drugs", {})), _tool_turn(("search_drugs", {}))])
    fake.install()

    events = _events(await _run(client))

    assert _of(events, "done")[0]["stop_reason"] == "max_steps"
    assert len([tool for tool in _of(events, "tool") if tool["status"] == "ok"]) == 2


async def test_run_rejects_history_not_ending_with_user(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_llm(monkeypatch)
    response = await client.post(
        "/api/v1/agent/run", json={"messages": [{"role": "assistant", "content": "你好"}]}
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID_MESSAGE_HISTORY"


async def test_run_reports_missing_key_as_http_error(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "")
    response = await _run(client)
    assert response.status_code == 400
    assert response.json()["error_code"] == "LLM_NOT_CONFIGURED"


async def test_unreachable_upstream_becomes_an_error_event(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_llm(monkeypatch)

    def _unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("", request=request)

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_unreachable)) as http_client:
            yield http_client

    app.dependency_overrides[get_http_client] = _client

    response = await _run(client)

    assert response.status_code == 200
    error = _of(_events(response), "error")[0]
    assert error["code"] == "LLM_UPSTREAM_ERROR"
    assert "ConnectError" in error["message"]


async def test_status_reports_limits(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "")
    monkeypatch.setattr(intelligence_settings, "model", "deepseek-flash")
    response = await client.get("/api/v1/agent/status")

    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["model"] == "deepseek-flash"
    assert body["prompt_version"] == "v1.1.0"
    assert body["max_steps"] == agent_settings.agent_max_steps
    assert body["max_rows"] == agent_settings.agent_max_rows


def test_router_is_mounted_under_agent_prefix() -> None:
    paths = {route.path for route in agent_router.routes}
    assert "/api/v1/agent/run" in paths
    assert "/api/v1/agent/status" in paths


async def test_run_renders_a_chart_from_a_trial_aggregation(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    fake = FakeLlm(
        [
            _tool_turn(("aggregate_trials", {"group_by": "phase"})),
            _tool_turn(
                (
                    "render_chart",
                    {
                        "title": "试验阶段分布",
                        "source_ref": "t1",
                        "kind": "hbar",
                        "category_key": "name",
                        "value_key": "count",
                        "highlight": "PHASE3",
                    },
                )
            ),
            _plain_turn(),
        ]
    )
    fake.install()

    events = _events(await _run(client, "按阶段画一张试验分布图"))

    assert [step["phase"] for step in _of(events, "step")] == [
        "S1 规划",
        "S3 加工",
        "S4 绘图",
        "S5 校验",
        "S6 交付",
    ]
    artifact = _of(events, "artifact")[0]
    assert artifact["type"] == "chart"
    assert artifact["title"] == "试验阶段分布"
    assert artifact["chart"]["kind"] == "hbar"
    assert artifact["chart"]["category_label"] == "阶段"
    assert artifact["chart"]["value_label"] == "试验数"
    # Values are the seeded trial counts: one per phase, one without a phase.
    assert [(point["name"], point["value"]) for point in artifact["chart"]["series"]] == [
        ("PHASE2", 1),
        ("PHASE3", 1),
        ("UNSPECIFIED", 1),
    ]
    assert [point["emphasized"] for point in artifact["chart"]["series"]] == [False, True, False]
    assert _of(events, "done")[0]["artifacts"] == 1


async def test_run_reports_a_bad_chart_request_and_recovers(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    fake = FakeLlm(
        [
            _tool_turn(("aggregate_drugs", {"group_by": "modality"})),
            _tool_turn(
                (
                    "render_chart",
                    {
                        "title": "x",
                        "source_ref": "t1",
                        "kind": "pie",
                        "category_key": "name",
                        "value_key": "count",
                    },
                )
            ),
            _tool_turn(
                (
                    "render_chart",
                    {
                        "title": "按模态汇总",
                        "source_ref": "t1",
                        "kind": "hbar",
                        "category_key": "name",
                        "value_key": "count",
                    },
                )
            ),
            _plain_turn(),
        ]
    )
    fake.install()

    events = _events(await _run(client))

    failed = [tool for tool in _of(events, "tool") if tool["status"] == "error"]
    assert len(failed) == 1
    assert "kind" in failed[0]["error"]
    assert _of(events, "artifact")[0]["type"] == "chart"
    assert _of(events, "done")[0]["stop_reason"] == "completed"


async def test_artifact_ids_are_unique_across_runs(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed(db_session)
    _configure_llm(monkeypatch)
    turns = [
        _tool_turn(("search_drugs", {})),
        _tool_turn(("render_table", {"title": "药物清单", "source_refs": ["t1"]})),
        _plain_turn(),
    ]
    fake = FakeLlm([*turns, *turns])
    fake.install()

    first = _of(_events(await _run(client, "第一次")), "artifact")[0]["id"]
    second = _of(_events(await _run(client, "第二次")), "artifact")[0]["id"]

    assert first != second
    assert len({first.split("-")[0], second.split("-")[0]}) == 2
