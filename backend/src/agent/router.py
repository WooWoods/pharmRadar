import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from src.agent import service as agent_service
from src.agent.config import agent_settings
from src.agent.schemas import AgentRunRequest, AgentStatusResponse
from src.agent.tools import max_rows
from src.chat import service as chat_service
from src.database import DbDep
from src.exceptions import AppException, BadRequestException
from src.i18n import Locale, LocaleDep
from src.intelligence.config import intelligence_settings
from src.portal.router import HttpClientDep

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse_event(payload: dict[str, Any]) -> bytes:
    """Encode one server-sent event frame."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


async def _to_sse_stream(
    events: AsyncIterator[dict[str, Any]],
    *,
    locale: Locale = "zh",
) -> AsyncIterator[bytes]:
    """Wrap agent events as SSE frames; errors after the headers are sent become events."""
    try:
        async for event in events:
            yield _sse_event(event)
    except AppException as exc:
        yield _sse_event({"error": {"code": exc.error_code, "message": exc.message}})
    except httpx.HTTPError as exc:
        yield _sse_event(
            {
                "error": {
                    "code": "LLM_UPSTREAM_ERROR",
                    "message": chat_service.connection_error_message(exc, locale=locale),
                }
            }
        )
    finally:
        await events.aclose()


@router.get(
    "/status",
    summary="Report whether the agent can run",
    description="The chat UI offers agent mode only while this reports `configured: true`.",
)
async def agent_status_endpoint() -> AgentStatusResponse:
    return AgentStatusResponse(
        configured=intelligence_settings.is_configured,
        model=intelligence_settings.model,
        prompt_version=agent_service.PROMPT_VERSION,
        max_steps=agent_settings.agent_max_steps,
        max_rows=max_rows(),
    )


@router.post(
    "/run",
    summary="Run the table-building agent",
    description=(
        "Run one agent task and stream its progress as server-sent events with "
        "`step`, `tool`, `artifact`, `delta`, `done` or `error` payloads. Table "
        "artifacts carry rows taken from tool results, never from the model."
    ),
)
async def agent_run_endpoint(
    payload: AgentRunRequest,
    client: HttpClientDep,
    db: DbDep,
    request_locale: LocaleDep,
) -> StreamingResponse:
    if payload.messages[-1].role != "user":
        raise BadRequestException(
            "Invalid message history: the last message must be from the user.",
            error_code="INVALID_MESSAGE_HISTORY",
        )
    if not intelligence_settings.is_configured:
        raise BadRequestException(
            "LLM is not configured: set openai_apikey in .env first.",
            error_code="LLM_NOT_CONFIGURED",
        )

    effective_locale = (
        payload.locale if "locale" in payload.model_fields_set else request_locale
    )
    messages = [{"role": message.role, "content": message.content} for message in payload.messages]
    return StreamingResponse(
        _to_sse_stream(
            agent_service.run_agent(client, db, messages=messages, locale=effective_locale),
            locale=effective_locale,
        ),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )
