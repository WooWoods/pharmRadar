import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import status

from src.exceptions import AppException, BadRequestException
from src.i18n import DEFAULT_LOCALE, Locale
from src.intelligence.config import IntelligenceSettings, intelligence_settings

_DONE_SENTINEL = "[DONE]"
_MAX_UPSTREAM_ERROR_CHARS = 300


def error_detail(body: str) -> str:
    """Pull the human-readable message out of an upstream error body."""
    detail = body.strip()
    try:
        parsed = json.loads(detail)
        if isinstance(parsed, dict):
            error = parsed.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                detail = error["message"]
            elif isinstance(error, str):
                detail = error
    except ValueError:
        pass
    return detail[:_MAX_UPSTREAM_ERROR_CHARS] or "no response body"


def upstream_error(message: str) -> AppException:
    """Build a 502 error that surfaces the upstream message without leaking the key."""
    return AppException(
        message=message,
        status_code=status.HTTP_502_BAD_GATEWAY,
        error_code="LLM_UPSTREAM_ERROR",
    )


def connection_error_message(exc: httpx.HTTPError, *, locale: Locale = DEFAULT_LOCALE) -> str:
    """User-facing message for a failed upstream connection; the exception text is often empty."""
    detail = str(exc).strip()
    if locale == "en":
        return (
            f"Unable to connect to LLM upstream ({type(exc).__name__}): "
            "check openai_baseurl and network" + (f", {detail}" if detail else "")
        )
    return (
        f"无法连接 LLM 上游服务（{type(exc).__name__}）：请检查 openai_baseurl 和网络"
        + (f"，{detail}" if detail else "")
    )


def _parse_sse_line(line: str) -> str | None:
    """Extract the text delta from one OpenAI-style SSE line, if any."""
    stripped = line.strip()
    if not stripped.startswith("data:"):
        return None
    data = stripped[len("data:") :].strip()
    if not data or data == _DONE_SENTINEL:
        return None

    try:
        chunk: Any = json.loads(data)
    except ValueError:
        return None
    if not isinstance(chunk, dict):
        return None
    if chunk.get("error"):
        raise upstream_error(f"LLM 上游返回错误：{error_detail(data)}")

    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    delta = first.get("delta")
    content = delta.get("content") if isinstance(delta, dict) else None
    if not isinstance(content, str):
        # Non-streaming providers may answer a stream request with a full message.
        message = first.get("message")
        content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, str) and content else None


def _apply_locale_instruction(
    messages: list[dict[str, Any]],
    locale: Locale,
) -> list[dict[str, Any]]:
    if locale != "en":
        return messages
    directive = (
        "Language requirement: Respond in clear, professional English "
        "for oncology R&D intelligence."
    )
    if messages and messages[0].get("role") == "system":
        sys_content = messages[0].get("content")
        if isinstance(sys_content, str):
            updated = dict(messages[0])
            updated["content"] = f"{sys_content.rstrip()}\n\n{directive}"
            return [updated, *messages[1:]]
        return [*messages, {"role": "system", "content": directive}]
    return [{"role": "system", "content": directive}, *messages]


async def stream_chat_completion(
    client: httpx.AsyncClient,
    *,
    messages: list[dict[str, Any]],
    temperature: float,
    locale: Locale = DEFAULT_LOCALE,
    settings_override: IntelligenceSettings | None = None,
) -> AsyncIterator[str]:
    """Yield assistant text deltas from the configured OpenAI-compatible endpoint."""
    cfg = settings_override or intelligence_settings
    if not cfg.is_configured:
        raise BadRequestException(
            "LLM is not configured: set openai_apikey in .env first.",
            error_code="LLM_NOT_CONFIGURED",
        )

    endpoint_url = f"{cfg.openai_baseurl.rstrip('/')}/chat/completions"
    payload = {
        "model": cfg.model,
        "temperature": temperature,
        "stream": True,
        "messages": _apply_locale_instruction(messages, locale),
    }
    headers = {
        "Authorization": f"Bearer {cfg.openai_apikey}",
        "Content-Type": "application/json",
    }
    timeout = httpx.Timeout(cfg.llm_timeout_seconds, connect=10.0)

    async with client.stream(
        "POST",
        endpoint_url,
        json=payload,
        headers=headers,
        timeout=timeout,
    ) as response:
        if response.status_code >= 400:
            body = (await response.aread()).decode("utf-8", errors="replace")
            raise upstream_error(
                f"LLM 上游返回 HTTP {response.status_code}：{error_detail(body)}"
            )

        async for line in response.aiter_lines():
            delta = _parse_sse_line(line)
            if delta:
                yield delta
