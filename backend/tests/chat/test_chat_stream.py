import json
from collections.abc import AsyncIterator

import httpx
import pytest

from src.chat import service as chat_service
from src.chat.router import router as chat_router
from src.exceptions import AppException, BadRequestException
from src.intelligence.config import IntelligenceSettings, intelligence_settings
from src.main import app
from src.portal.router import get_http_client


def _cfg(apikey: str = "test-secret-key") -> IntelligenceSettings:
    return IntelligenceSettings(
        openai_baseurl="https://api.example.com/v1",
        openai_apikey=apikey,
        model="deepseek-chat",
    )


def _sse(payload: dict[str, object]) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


def _delta(content: str | None) -> bytes:
    return _sse({"choices": [{"delta": {"content": content}}]})


class FakeOpenAiStream:
    """Minimal OpenAI-compatible streaming endpoint backed by httpx.MockTransport."""

    def __init__(self, chunks: list[bytes] | None = None, status_code: int = 200) -> None:
        self.calls: list[dict] = []
        self.status_code = status_code
        self.chunks = chunks or [
            _sse({"choices": [{"delta": {"role": "assistant"}}]}),
            _delta("奥希替尼"),
            _delta("是 EGFR 抑制剂。"),
            b"data: [DONE]\n\n",
        ]

    async def _body(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(json.loads(request.content.decode("utf-8")))
        assert request.headers["authorization"] == "Bearer test-secret-key"
        if self.status_code >= 400:
            return httpx.Response(
                self.status_code,
                json={"error": {"message": "Incorrect API key provided"}},
            )
        return httpx.Response(self.status_code, content=self._body())

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


async def _collect(agen: AsyncIterator[str]) -> list[str]:
    return [delta async for delta in agen]


async def test_stream_requires_api_key() -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(BadRequestException) as exc_info:
            await _collect(
                chat_service.stream_chat_completion(
                    client,
                    messages=[{"role": "user", "content": "hi"}],
                    temperature=0.6,
                    settings_override=_cfg(apikey=""),
                )
            )
    assert exc_info.value.error_code == "LLM_NOT_CONFIGURED"


async def test_stream_yields_deltas_and_sends_openai_payload() -> None:
    fake = FakeOpenAiStream()
    async with fake.client() as client:
        deltas = await _collect(
            chat_service.stream_chat_completion(
                client,
                messages=[
                    {"role": "system", "content": "你是助手"},
                    {"role": "user", "content": "奥希替尼是什么？"},
                ],
                temperature=0.3,
                settings_override=_cfg(),
            )
        )

    assert deltas == ["奥希替尼", "是 EGFR 抑制剂。"]
    assert fake.calls[0]["model"] == "deepseek-chat"
    assert fake.calls[0]["stream"] is True
    assert fake.calls[0]["temperature"] == 0.3
    assert fake.calls[0]["messages"][-1] == {"role": "user", "content": "奥希替尼是什么？"}


async def test_stream_maps_upstream_http_error_to_bad_gateway() -> None:
    fake = FakeOpenAiStream(status_code=401)
    async with fake.client() as client:
        with pytest.raises(AppException) as exc_info:
            await _collect(
                chat_service.stream_chat_completion(
                    client,
                    messages=[{"role": "user", "content": "hi"}],
                    temperature=0.6,
                    settings_override=_cfg(),
                )
            )
    assert exc_info.value.status_code == 502
    assert exc_info.value.error_code == "LLM_UPSTREAM_ERROR"
    assert "Incorrect API key provided" in exc_info.value.message


async def test_stream_raises_on_mid_stream_error_frame() -> None:
    fake = FakeOpenAiStream(
        chunks=[
            _delta("部分内容"),
            _sse({"error": {"message": "rate limit reached"}}),
        ]
    )
    async with fake.client() as client:
        with pytest.raises(AppException) as exc_info:
            await _collect(
                chat_service.stream_chat_completion(
                    client,
                    messages=[{"role": "user", "content": "hi"}],
                    temperature=0.6,
                    settings_override=_cfg(),
                )
            )
    assert exc_info.value.error_code == "LLM_UPSTREAM_ERROR"
    assert "rate limit reached" in exc_info.value.message


def _override_http_client(fake: FakeOpenAiStream) -> None:
    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with fake.client() as client:
            yield client

    app.dependency_overrides[get_http_client] = _client


async def _post_chat(client: httpx.AsyncClient, body: dict[str, object]) -> httpx.Response:
    return await client.post("/api/v1/chat/stream", json=body)


async def test_endpoint_streams_sse_frames(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    monkeypatch.setattr(intelligence_settings, "openai_baseurl", "https://api.example.com/v1")
    monkeypatch.setattr(intelligence_settings, "model", "deepseek-chat")
    fake = FakeOpenAiStream()
    _override_http_client(fake)

    response = await _post_chat(
        client,
        {
            "messages": [
                {"role": "system", "content": "你是助手"},
                {"role": "user", "content": "奥希替尼是什么？"},
            ],
            "temperature": 0.6,
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    data_lines = [line for line in response.text.splitlines() if line.startswith("data:")]
    events = [json.loads(line[5:]) for line in data_lines]
    assert events == [
        {"delta": "奥希替尼"},
        {"delta": "是 EGFR 抑制剂。"},
        {"done": True},
    ]
    assert fake.calls[0]["messages"][0] == {"role": "system", "content": "你是助手"}


async def test_endpoint_rejects_history_not_ending_with_user(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    response = await _post_chat(
        client,
        {"messages": [{"role": "assistant", "content": "你好"}], "temperature": 0.6},
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID_MESSAGE_HISTORY"


async def test_endpoint_reports_missing_key_as_http_error(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "")
    response = await _post_chat(
        client,
        {"messages": [{"role": "user", "content": "hi"}], "temperature": 0.6},
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "LLM_NOT_CONFIGURED"


async def test_endpoint_reports_upstream_auth_failure_as_http_error(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    monkeypatch.setattr(intelligence_settings, "openai_baseurl", "https://api.example.com/v1")
    _override_http_client(FakeOpenAiStream(status_code=401))

    response = await _post_chat(
        client,
        {"messages": [{"role": "user", "content": "hi"}], "temperature": 0.6},
    )

    assert response.status_code == 502
    assert response.json()["error_code"] == "LLM_UPSTREAM_ERROR"


async def test_endpoint_reports_unreachable_upstream_with_a_readable_message(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    monkeypatch.setattr(intelligence_settings, "openai_baseurl", "https://api.example.com/v1")

    def _unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("", request=request)

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_unreachable)) as client:
            yield client

    app.dependency_overrides[get_http_client] = _client

    response = await _post_chat(
        client,
        {"messages": [{"role": "user", "content": "hi"}], "temperature": 0.6},
    )

    assert response.status_code == 502
    body = response.json()
    assert body["error_code"] == "LLM_UPSTREAM_ERROR"
    # The httpx exception text is empty here, so the message must stand on its own.
    assert "ConnectError" in body["message"]
    assert "openai_baseurl" in body["message"]


async def test_endpoint_rejects_empty_message_list(client: httpx.AsyncClient) -> None:
    response = await _post_chat(client, {"messages": [], "temperature": 0.6})
    assert response.status_code == 422


def test_router_is_mounted_under_chat_prefix() -> None:
    paths = {route.path for route in chat_router.routes}
    assert "/api/v1/chat/stream" in paths
    assert "/api/v1/chat/status" in paths


_PIXEL_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


async def test_status_reports_configuration(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "")
    monkeypatch.setattr(intelligence_settings, "model", "gpt-4o-mini")
    response = await client.get("/api/v1/chat/status")
    assert response.status_code == 200
    assert response.json() == {"configured": False, "model": "gpt-4o-mini"}

    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    response = await client.get("/api/v1/chat/status")
    assert response.json() == {"configured": True, "model": "gpt-4o-mini"}


async def test_endpoint_forwards_multimodal_content(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    monkeypatch.setattr(intelligence_settings, "openai_baseurl", "https://api.example.com/v1")
    fake = FakeOpenAiStream()
    _override_http_client(fake)

    response = await _post_chat(
        client,
        {
            "messages": [
                {"role": "user", "content": "之前的提问"},
                {"role": "assistant", "content": "之前的回答"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "【附件：report.pdf】\n内容"},
                        {"type": "image_url", "image_url": {"url": _PIXEL_PNG}},
                    ],
                },
            ],
            "temperature": 0.6,
        },
    )

    assert response.status_code == 200
    forwarded = fake.calls[0]["messages"]
    assert forwarded[0] == {"role": "user", "content": "之前的提问"}
    assert forwarded[2] == {
        "role": "user",
        "content": [
            {"type": "text", "text": "【附件：report.pdf】\n内容"},
            {"type": "image_url", "image_url": {"url": _PIXEL_PNG}},
        ],
    }


async def test_endpoint_rejects_too_many_images(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    part = {"type": "image_url", "image_url": {"url": _PIXEL_PNG}}
    response = await _post_chat(
        client,
        {
            "messages": [{"role": "user", "content": [part, part, part, part, part]}],
            "temperature": 0.6,
        },
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "TOO_MANY_IMAGES"


async def test_endpoint_rejects_non_image_data_url(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    response = await _post_chat(
        client,
        {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": "https://example.com/evil.png"},
                        }
                    ],
                }
            ],
            "temperature": 0.6,
        },
    )

    assert response.status_code == 422


async def test_endpoint_rejects_empty_text_part(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(intelligence_settings, "openai_apikey", "test-secret-key")
    response = await _post_chat(
        client,
        {
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": ""}]},
            ],
            "temperature": 0.6,
        },
    )

    assert response.status_code == 422
