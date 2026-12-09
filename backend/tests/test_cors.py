import pytest
from httpx import ASGITransport, AsyncClient

from src.config import GlobalSettings, settings
from src.main import create_app


def test_cors_origin_list_parsing() -> None:
    cfg = GlobalSettings(
        CORS_ORIGINS=" https://a.pages.dev , https://app.example.com, "
    )
    assert cfg.cors_origin_list == [
        "https://a.pages.dev",
        "https://app.example.com",
    ]


async def test_cors_middleware_allows_configured_origin_and_blocks_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://pharmradar.pages.dev")
    cors_app = create_app()
    transport = ASGITransport(app=cors_app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        allowed_resp = await client.options(
            "/api/v1/drugs",
            headers={
                "Origin": "https://pharmradar.pages.dev",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert allowed_resp.status_code == 200
        assert (
            allowed_resp.headers.get("access-control-allow-origin")
            == "https://pharmradar.pages.dev"
        )

        blocked_resp = await client.options(
            "/api/v1/drugs",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in blocked_resp.headers
