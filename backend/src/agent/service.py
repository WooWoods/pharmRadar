"""The table-building agent: plan, call read-only tools, render tables, summarize.

The run is a generator of SSE payloads. It yields `step`, `tool`, `artifact`,
`delta`, `done` and `error` events, one JSON object per event.
"""

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.artifacts import build_chart_artifact, build_table_artifact
from src.agent.config import agent_settings
from src.agent.schemas import Artifact
from src.agent.tools import TOOLS_BY_NAME, ToolError, ToolResult, execute_tool, tool_schemas
from src.chat import service as chat_service
from src.exceptions import AppException, BadRequestException
from src.i18n import DEFAULT_LOCALE, Locale
from src.intelligence.config import IntelligenceSettings, intelligence_settings

PROMPT_VERSION = "v1.1.0"
_PROMPT_PATH = Path(__file__).parent / "prompts" / f"system_{PROMPT_VERSION}.md"
SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")

MAX_HISTORY_TURNS = 10
MAX_TASK_ECHO_CHARS = 60

RENDER_TABLE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "render_table",
        "description": (
            "把已经取到的工具结果做成一张表。表里的行由系统根据 source_refs 自动填充，"
            "不要在这个工具的参数里写任何数值。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "表标题，不超过 80 字"},
                "source_refs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": '要展示的工具结果 ref，例如 ["t1"] 或 ["t2", "t3"]',
                },
                "columns": {
                    "type": "array",
                    "description": "要展示的列及其中文列名；省略则沿用工具结果的列",
                    "items": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string", "description": "工具结果里的列 key"},
                            "label": {"type": "string", "description": "表头显示的中文列名"},
                        },
                        "required": ["key", "label"],
                    },
                },
                "note": {
                    "type": "string",
                    "description": "读表时要注意什么，一句话；不要重复系统自动生成的口径",
                },
            },
            "required": ["title", "source_refs"],
        },
    },
}

RENDER_CHART_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "render_chart",
        "description": (
            "把一个已经取到的工具结果画成图。图上的值由系统根据 source_ref 自动填充，"
            "不要在这个工具的参数里写任何数值。只画一个数值列。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "图标题，不超过 80 字"},
                "source_ref": {
                    "type": "string",
                    "description": '要画的工具结果 ref，例如 "t1"',
                },
                "kind": {
                    "type": "string",
                    "enum": ["bar", "hbar"],
                    "description": (
                        "hbar：横向条形，用于类别比大小（最多 20 个）；"
                        "bar：柱状，用于年份等有序类别（最多 12 个）"
                    ),
                },
                "category_key": {
                    "type": "string",
                    "description": "类别列的 key，例如 name、hgnc_symbol、canonical_name",
                },
                "value_key": {
                    "type": "string",
                    "description": "数值列的 key，必须是数字，例如 count、trial_count",
                },
                "highlight": {
                    "type": "string",
                    "description": "要强调的类别名；省略则全部同色",
                },
                "note": {
                    "type": "string",
                    "description": "读图时要注意什么，一句话；不要重复系统自动生成的口径",
                },
            },
            "required": ["title", "source_ref", "kind", "category_key", "value_key"],
        },
    },
}

SUMMARY_SYSTEM = (
    "你是 PharmRadar 的数据助手。用中文写一段简短总结：做了什么、关键发现、数据口径与局限。"
    "只使用材料里出现的数字，不添加材料中没有的数字。不提供用药建议、剂量或治疗推荐。"
)
SUMMARY_SYSTEM_EN = (
    "You are PharmRadar's data assistant. Write a concise English summary covering: "
    "what was queried, key findings, data scope, and limitations. "
    "Use only numbers present in the provided materials; "
    "never invent numbers or give medical/dosing recommendations."
)
EN_SYSTEM_DIRECTIVE = (
    "\n\nLanguage requirement: The user's interface is in English. "
    "Write all table titles, column labels, chart labels, and notes in clear, professional English."
)

_STOP_REASONS: dict[str, str] = {
    "max_steps": "已达到最大步数",
    "wall_clock": "已超过时间上限",
    "max_rework": "工具调用连续失败次数过多",
}


@dataclass(slots=True)
class ToolCall:
    """One tool call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any]
    arguments_error: str | None = None


@dataclass(slots=True)
class AssistantTurn:
    """One non-streaming model response, with its tool calls parsed out."""

    raw: dict[str, Any]
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}…"


def _step(phase: str, action: str, basis: str, result: str, next_step: str) -> dict[str, Any]:
    """One process-log line in the fixed 动作/依据/结果/下一步 format."""
    return {
        "step": {
            "phase": phase,
            "action": action,
            "basis": basis,
            "result": result,
            "next": next_step,
        }
    }


def _tool_event(
    ref: str,
    call: ToolCall,
    status: str,
    *,
    rows: int | None = None,
    ms: int | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ref": ref,
        "name": call.name,
        "args": call.arguments,
        "status": status,
    }
    if rows is not None:
        payload["rows"] = rows
    if ms is not None:
        payload["ms"] = ms
    if error is not None:
        payload["error"] = error
    return {"tool": payload}


def _parse_tool_calls(message: dict[str, Any]) -> list[ToolCall]:
    """Read tool calls off an assistant message, keeping unparsable ones as errors."""
    calls: list[ToolCall] = []
    raw_calls = message.get("tool_calls")
    if not isinstance(raw_calls, list):
        return calls
    for raw in raw_calls:
        if not isinstance(raw, dict):
            continue
        function = raw.get("function")
        if not isinstance(function, dict):
            continue
        name = str(function.get("name") or "")
        arguments = function.get("arguments")
        try:
            parsed = json.loads(arguments) if isinstance(arguments, str) else arguments
            if not isinstance(parsed, dict):
                raise ValueError("arguments must be a JSON object")
            calls.append(ToolCall(id=str(raw.get("id") or ""), name=name, arguments=parsed))
        except ValueError:
            calls.append(
                ToolCall(
                    id=str(raw.get("id") or ""),
                    name=name,
                    arguments={},
                    arguments_error="工具参数不是合法的 JSON 对象",
                )
            )
    return calls


def _add_usage(total: dict[str, int], usage: dict[str, int]) -> None:
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(key)
        if isinstance(value, int):
            total[key] += value


async def _complete_with_tools(
    client: httpx.AsyncClient,
    messages: list[dict[str, Any]],
    cfg: IntelligenceSettings,
) -> AssistantTurn:
    """One non-streaming model turn with the tool schemas attached."""
    payload = {
        "model": cfg.model,
        "temperature": agent_settings.agent_temperature,
        "stream": False,
        "messages": messages,
        "tools": [*tool_schemas(), RENDER_TABLE_TOOL, RENDER_CHART_TOOL],
        "tool_choice": "auto",
    }
    headers = {
        "Authorization": f"Bearer {cfg.openai_apikey}",
        "Content-Type": "application/json",
    }
    timeout = httpx.Timeout(cfg.llm_timeout_seconds, connect=10.0)
    response = await client.post(
        f"{cfg.openai_baseurl.rstrip('/')}/chat/completions",
        json=payload,
        headers=headers,
        timeout=timeout,
    )
    if response.status_code >= 400:
        raise chat_service.upstream_error(
            f"LLM 上游返回 HTTP {response.status_code}：{chat_service.error_detail(response.text)}"
        )
    try:
        body = response.json()
        choices = body["choices"]
        message = choices[0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise chat_service.upstream_error("LLM 上游返回了无法解析的响应") from exc
    if not isinstance(message, dict):
        raise chat_service.upstream_error("LLM 上游返回了无法解析的响应")
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    return AssistantTurn(raw=message, tool_calls=_parse_tool_calls(message), usage=usage)


def _summary_messages(
    task: str,
    results: dict[str, ToolResult],
    artifacts: list[Artifact],
    stop_reason: str,
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> list[dict[str, Any]]:
    """Material for the final write-up; the model sees results, never raw tables."""
    digest = {
        "tool_results": [result.to_model_view(max_rows=10) for result in results.values()],
        "tables": [
            {
                "title": artifact.title,
                "columns": [column.label for column in artifact.columns],
                "rows": len(artifact.rows),
                "note": artifact.note,
            }
            for artifact in artifacts
            if artifact.type == "table"
        ],
        "charts": [
            {
                "title": artifact.title,
                "kind": artifact.chart.kind,
                "value_label": artifact.chart.value_label,
                "categories": len(artifact.chart.series),
                "note": artifact.note,
            }
            for artifact in artifacts
            if artifact.type == "chart"
        ],
        "stop_reason": stop_reason,
    }
    unfinished = ""
    if stop_reason != "completed":
        reason = _STOP_REASONS.get(stop_reason, stop_reason)
        unfinished = (
            f"The task did not complete ({reason}); state this upfront.\n"
            if locale == "en"
            else f"任务没有完成（{reason}），请在总结开头如实说明。\n"
        )
    if locale == "en":
        return [
            {"role": "system", "content": SUMMARY_SYSTEM_EN},
            {
                "role": "user",
                "content": (
                    f"User task: {task}\n\n"
                    f"Materials:\n{json.dumps(digest, ensure_ascii=False)}\n\n"
                    f"{unfinished}"
                    "Requirements: under 150 words; state what was done, list 2-4 key numbers, "
                    "and end with one sentence on data limitations. "
                    "If no data was retrieved, state that directly without fabricating."
                ),
            },
        ]
    return [
        {"role": "system", "content": SUMMARY_SYSTEM},
        {
            "role": "user",
            "content": (
                f"用户任务：{task}\n\n"
                f"材料：\n{json.dumps(digest, ensure_ascii=False)}\n\n"
                f"{unfinished}"
                "要求：150 字以内；先说做了什么，再列 2-4 个关键数字，最后写一句数据局限。"
                "如果没有取到任何数据，直接说明没有取到，不要编造。"
            ),
        },
    ]


async def run_agent(
    client: httpx.AsyncClient,
    session: AsyncSession,
    *,
    messages: list[dict[str, Any]],
    locale: Locale = DEFAULT_LOCALE,
    settings_override: IntelligenceSettings | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run one agent task and yield its SSE payloads.

    `messages` is an OpenAI-style list whose last entry is the user's task.
    Configuration and upstream connection failures before the first event
    surface as exceptions; failures later in the run become `error` events.
    """
    cfg = settings_override or intelligence_settings
    if not cfg.is_configured:
        raise BadRequestException(
            "LLM is not configured: set openai_apikey in .env first.",
            error_code="LLM_NOT_CONFIGURED",
        )

    started = time.monotonic()
    deadline = started + agent_settings.agent_wall_clock_seconds
    task = str(messages[-1]["content"])
    history = [
        {"role": turn["role"], "content": turn["content"]}
        for turn in messages[:-1]
        if turn.get("role") in {"user", "assistant"} and isinstance(turn.get("content"), str)
    ][-MAX_HISTORY_TURNS:]
    system_prompt = SYSTEM_PROMPT + (EN_SYSTEM_DIRECTIVE if locale == "en" else "")
    conversation: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": task},
    ]

    results: dict[str, ToolResult] = {}
    artifacts: list[Artifact] = []
    usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    stop_reason = "completed"
    steps = 0
    call_seq = 0
    rework = 0
    last_phase: str | None = None
    wants_more_tools = False
    # Artifact ids are unique per run, so cached artifacts from earlier runs in
    # the same conversation are never overwritten by a later run's numbering.
    run_token = uuid4().hex[:8]

    yield _step(
        "S1 规划",
        "解析任务并选择工具",
        f"任务：{_clip(task, MAX_TASK_ECHO_CHARS)}",
        "交由模型规划取数步骤",
        "调用 LLM 规划",
    )

    for step_index in range(1, agent_settings.agent_max_steps + 1):
        if time.monotonic() >= deadline:
            stop_reason = "wall_clock"
            break
        steps = step_index
        turn = await _complete_with_tools(client, conversation, cfg)
        _add_usage(usage, turn.usage)
        # Still asking for tools: if the loop ends here, the run is unfinished.
        wants_more_tools = bool(turn.tool_calls)
        if not turn.tool_calls:
            break
        conversation.append(turn.raw)

        for call in turn.tool_calls:
            if time.monotonic() >= deadline:
                stop_reason = "wall_clock"
                break
            call_seq += 1
            ref = f"t{call_seq}"
            spec = TOOLS_BY_NAME.get(call.name)
            if call.name == "render_table":
                phase = "S4 制表"
            elif call.name == "render_chart":
                phase = "S4 绘图"
            else:
                phase = spec.phase if spec else "S2 检索"
            if phase != last_phase:
                yield _step(
                    phase,
                    f"调用 {call.name}",
                    "按任务需要取数或制表",
                    f"参数：{_clip(json.dumps(call.arguments, ensure_ascii=False), 80)}",
                    "执行工具",
                )
                last_phase = phase
            yield _tool_event(ref, call, "running")

            began = time.monotonic()
            try:
                if call.arguments_error:
                    raise ToolError(call.arguments_error)
                if call.name in {"render_table", "render_chart"}:
                    if len(artifacts) >= agent_settings.agent_max_artifacts:
                        raise ToolError(
                            f"一次任务最多生成 {agent_settings.agent_max_artifacts} 个产出"
                        )
                    artifact_id = f"{run_token}-{len(artifacts) + 1}"
                    if call.name == "render_table":
                        artifact = build_table_artifact(artifact_id, call.arguments, results)
                        row_count = len(artifact.rows)
                        tool_content: dict[str, Any] = {
                            "artifact_id": artifact.id,
                            "title": artifact.title,
                            "rows": row_count,
                            "columns": [column.label for column in artifact.columns],
                        }
                    else:
                        artifact = build_chart_artifact(artifact_id, call.arguments, results)
                        row_count = len(artifact.chart.series)
                        tool_content = {
                            "artifact_id": artifact.id,
                            "title": artifact.title,
                            "kind": artifact.chart.kind,
                            "categories": [point.name for point in artifact.chart.series],
                        }
                    artifacts.append(artifact)
                elif spec is not None:
                    result = await execute_tool(spec, session, call.arguments, locale=locale)
                    result.ref = ref
                    results[ref] = result
                    row_count = len(result.rows)
                    tool_content = result.to_model_view()
                else:
                    known = "、".join(TOOLS_BY_NAME)
                    raise ToolError(
                        f"未知工具 {call.name}；可用工具：{known}、render_table、render_chart"
                    )
            except ToolError as exc:
                rework += 1
                yield _tool_event(ref, call, "error", error=str(exc))
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps({"error": str(exc)}, ensure_ascii=False),
                    }
                )
                if rework > agent_settings.agent_max_rework:
                    stop_reason = "max_rework"
                    break
                continue

            elapsed_ms = int((time.monotonic() - began) * 1000)
            yield _tool_event(ref, call, "ok", rows=row_count, ms=elapsed_ms)
            conversation.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(tool_content, ensure_ascii=False),
                }
            )
            if call.name in {"render_table", "render_chart"}:
                yield {"artifact": artifacts[-1].model_dump()}

        if stop_reason != "completed":
            break

    if stop_reason == "completed" and wants_more_tools:
        stop_reason = "max_steps"

    yield _step(
        "S5 校验",
        "核对表内数字来源",
        "每张表的行都取自工具结果，模型不提供数值",
        f"{len(artifacts)} 个产出、{len(results)} 次取数，数字均可追溯",
        "生成总结",
    )
    yield _step(
        "S6 交付",
        "生成文字总结",
        "基于工具结果与已生成的表",
        "开始流式输出",
        "结束",
    )

    try:
        async for delta in chat_service.stream_chat_completion(
            client,
            messages=_summary_messages(task, results, artifacts, stop_reason, locale=locale),
            temperature=0.3,
            locale=locale,
            settings_override=cfg,
        ):
            yield {"delta": delta}
    except AppException as exc:
        yield {"error": {"code": exc.error_code, "message": exc.message}}
    except httpx.HTTPError as exc:
        yield {
            "error": {
                "code": "LLM_UPSTREAM_ERROR",
                "message": chat_service.connection_error_message(exc, locale=locale),
            }
        }

    yield {
        "done": {
            "stop_reason": stop_reason,
            "steps": steps,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "artifacts": len(artifacts),
            "prompt_version": PROMPT_VERSION,
            "usage": usage,
        }
    }
