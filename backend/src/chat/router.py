import json
from collections.abc import AsyncIterator

import httpx
from fastapi import APIRouter, status
from fastapi.responses import StreamingResponse

from src.chat import service as chat_service
from src.chat.schemas import MAX_IMAGES_PER_REQUEST, ChatStatusResponse, ChatStreamRequest
from src.exceptions import AppException, BadRequestException
from src.i18n import Locale, LocaleDep
from src.intelligence.config import intelligence_settings
from src.portal.router import HttpClientDep

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse_event(payload: dict[str, object]) -> bytes:
    """Encode one server-sent event frame."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


def _connection_error(exc: httpx.HTTPError, *, locale: Locale = "zh") -> str:
    return chat_service.connection_error_message(exc, locale=locale)


async def _to_sse_stream(
    deltas: AsyncIterator[str],
    first: str | None,
    *,
    locale: Locale = "zh",
) -> AsyncIterator[bytes]:
    """Wrap text deltas as SSE frames; errors after the headers are sent become events."""
    try:
        if first:
            yield _sse_event({"delta": first})
        async for delta in deltas:
            if delta:
                yield _sse_event({"delta": delta})
        yield _sse_event({"done": True})
    except AppException as exc:
        yield _sse_event({"error": {"code": exc.error_code, "message": exc.message}})
    except httpx.HTTPError as exc:
        error = {"code": "LLM_UPSTREAM_ERROR", "message": _connection_error(exc, locale=locale)}
        yield _sse_event({"error": error})
    finally:
        await deltas.aclose()


@router.get(
    "/status",
    summary="Report whether the chat LLM is configured",
    description="The chat UI enables file upload only while this reports `configured: true`.",
)
async def chat_status_endpoint() -> ChatStatusResponse:
    return ChatStatusResponse(
        configured=intelligence_settings.is_configured,
        model=intelligence_settings.model,
    )


@router.post(
    "/stream",
    summary="Stream a chat completion from the configured LLM",
    description=(
        "Proxy an OpenAI-compatible streaming chat completion. Responses are sent as "
        "server-sent events with `delta`, `done`, or `error` payloads. Messages may "
        "carry image parts for vision-capable models."
    ),
)
async def chat_stream_endpoint(
    payload: ChatStreamRequest,
    client: HttpClientDep,
    request_locale: LocaleDep,
) -> StreamingResponse:
    if payload.messages[-1].role != "user":
        raise BadRequestException(
            "Invalid message history: the last message must be from the user.",
            error_code="INVALID_MESSAGE_HISTORY",
        )

    image_count = sum(message.image_count for message in payload.messages)
    if image_count > MAX_IMAGES_PER_REQUEST:
        raise BadRequestException(
            f"A request may carry at most {MAX_IMAGES_PER_REQUEST} images.",
            error_code="TOO_MANY_IMAGES",
        )

    effective_locale = (
        payload.locale if "locale" in payload.model_fields_set else request_locale
    )
    messages = [message.to_openai() for message in payload.messages]
    deltas = chat_service.stream_chat_completion(
        client,
        messages=messages,
        temperature=payload.temperature,
        locale=effective_locale,
    )
    # Pull the first delta before responding so configuration and upstream errors
    # (bad key, unreachable host) still surface as regular HTTP errors.
    try:
        first = await anext(deltas, None)
    except httpx.HTTPError as exc:
        raise AppException(
            message=_connection_error(exc, locale=effective_locale),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_code="LLM_UPSTREAM_ERROR",
        ) from exc

    return StreamingResponse(
        _to_sse_stream(deltas, first, locale=effective_locale),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )
