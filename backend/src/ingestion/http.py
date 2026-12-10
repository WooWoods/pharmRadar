import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class AsyncRateLimiter:
    """Serialize request dispatches so consecutive calls keep a minimum interval."""

    def __init__(self, min_interval: float) -> None:
        self._min_interval = max(0.0, min_interval)
        self._lock = asyncio.Lock()
        self._last_request_at: float | None = None

    async def acquire(self) -> None:
        if self._min_interval <= 0:
            return
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            if self._last_request_at is not None:
                wait = self._min_interval - (now - self._last_request_at)
                if wait > 0:
                    await asyncio.sleep(wait)
            self._last_request_at = loop.time()


def _parse_retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if value >= 0 else None


async def request_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    semaphore: asyncio.Semaphore | None = None,
    rate_limiter: Callable[[], Awaitable[None]] | None = None,
    max_retries: int = 4,
    backoff_base: float = 1.0,
) -> Any:
    """GET a JSON document with bounded concurrency and exponential backoff.

    Retries on transport errors, HTTP 429 and 5xx. Other 4xx responses raise
    immediately because retrying a bad request can never succeed.
    """
    gate = semaphore or asyncio.Semaphore(1)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            async with gate:
                if rate_limiter is not None:
                    await rate_limiter()
                response = await client.get(url, params=params, headers=headers)
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in RETRYABLE_STATUS_CODES:
                raise
            last_error = exc
        except httpx.TransportError as exc:
            last_error = exc

        if attempt < max_retries:
            exp_delay = backoff_base * (2**attempt)
            retry_after = (
                _parse_retry_after(last_error.response)
                if isinstance(last_error, httpx.HTTPStatusError)
                else None
            )
            delay = (
                max(exp_delay, retry_after)
                if retry_after is not None
                else exp_delay
            )
            if delay > 0 and backoff_base > 0:
                delay += random.uniform(0.0, min(0.5, delay * 0.25))
            logger.warning(
                "Request failed (%s); retry %d in %.1fs", last_error, attempt + 1, delay
            )
            await asyncio.sleep(delay)

    assert last_error is not None
    raise last_error
