import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.main import app
from src.security.config import security_settings
from src.security.guard import security_guard
from src.security.models import IpBlacklist, SecurityEvent

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


async def test_robots_txt_and_security_headers(client: AsyncClient) -> None:
    robots_resp = await client.get("/robots.txt")
    assert robots_resp.status_code == 200
    assert "Disallow: /api/" in robots_resp.text

    api_resp = await client.get("/api/v1/drugs")
    assert api_resp.status_code == 200
    assert "noindex" in api_resp.headers.get("x-robots-tag", "").lower()
    assert api_resp.headers.get("x-content-type-options") == "nosniff"
    assert api_resp.headers.get("x-frame-options") == "DENY"
    assert "x-ratelimit-limit" in api_resp.headers
    assert "x-ratelimit-remaining" in api_resp.headers


async def test_bad_user_agent_blocked_and_auto_banned(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_settings, "AUTO_BAN_VIOLATION_THRESHOLD", 3)

    # First two bad UA requests return 403 BOT_DETECTED
    for _ in range(2):
        resp = await client.get("/api/v1/drugs", headers={"User-Agent": "Scrapy/2.11.0"})
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "BOT_DETECTED"

    # Third violation triggers automatic IP ban
    resp3 = await client.get("/api/v1/drugs", headers={"User-Agent": "python-requests/2.31.0"})
    assert resp3.status_code == 403
    assert resp3.json()["error_code"] == "IP_BANNED"
    assert "retry-after" in resp3.headers

    # Even with a valid browser UA, the IP remains banned
    follow_up = await client.get("/api/v1/drugs", headers={"User-Agent": BROWSER_UA})
    assert follow_up.status_code == 403
    assert follow_up.json()["error_code"] == "IP_BANNED"

    ban_row = await db_session.scalar(
        select(IpBlacklist).where(IpBlacklist.ip_address == "127.0.0.1")
    )
    assert ban_row is not None
    assert ban_row.is_active is True
    assert ban_row.ban_source == "AUTO"


async def test_missing_user_agent_blocked(client: AsyncClient) -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as raw_client:
        resp = await raw_client.get("/api/v1/drugs", headers={"User-Agent": ""})
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "BOT_DETECTED"


async def test_honeypot_triggers_immediate_ban(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    trap_resp = await client.get("/.env")
    assert trap_resp.status_code == 403
    assert trap_resp.json()["error_code"] == "IP_BANNED"

    # Subsequent legitimate API call is immediately blocked
    api_resp = await client.get("/api/v1/drugs")
    assert api_resp.status_code == 403
    assert api_resp.json()["error_code"] == "IP_BANNED"

    ban_row = await db_session.scalar(
        select(IpBlacklist).where(IpBlacklist.ip_address == "127.0.0.1")
    )
    assert ban_row is not None
    assert ban_row.ban_source == "HONEYPOT"
    assert ban_row.is_active is True


async def test_deep_pagination_without_filter_blocked(client: AsyncClient) -> None:
    # Unfiltered deep pagination should be blocked
    blocked_resp = await client.get("/api/v1/drugs?offset=1500&limit=20")
    assert blocked_resp.status_code == 403
    assert blocked_resp.json()["error_code"] == "ANTI_SCRAPE_OFFSET_LIMIT"

    # Filtered deep pagination should be allowed
    allowed_resp = await client.get("/api/v1/drugs?q=HER2&offset=1500&limit=20")
    assert allowed_resp.status_code == 200


async def test_rate_limit_and_auto_ban_on_burst(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_settings, "BURST_MAX_REQUESTS", 3)
    monkeypatch.setattr(security_settings, "AUTO_BAN_VIOLATION_THRESHOLD", 2)

    for _ in range(3):
        ok_resp = await client.get("/api/v1/drugs")
        assert ok_resp.status_code == 200

    # 4th request exceeds burst limit -> 429 RATE_LIMIT_EXCEEDED (1st violation)
    rl_resp = await client.get("/api/v1/drugs")
    assert rl_resp.status_code == 429
    assert rl_resp.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert "retry-after" in rl_resp.headers

    # 5th request exceeds burst limit again -> 2nd violation -> auto-ban -> 403 IP_BANNED
    ban_resp = await client.get("/api/v1/drugs")
    assert ban_resp.status_code == 403
    assert ban_resp.json()["error_code"] == "IP_BANNED"


async def test_escalating_ban_duration_after_unban(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_settings, "AUTO_BAN_DURATION_SECONDS", 600)
    monkeypatch.setattr(security_settings, "MAX_BAN_DURATION_SECONDS", 86400)

    # First ban via honeypot
    await client.get("/.env")
    first_ban = await db_session.scalar(
        select(IpBlacklist).where(IpBlacklist.ip_address == "127.0.0.1")
    )
    assert first_ban is not None
    assert first_ban.ban_count == 1
    first_duration = (first_ban.expires_at - first_ban.banned_at).total_seconds()
    assert 590 <= first_duration <= 610

    # Unban, then trigger second ban
    assert await security_guard.unban_ip("127.0.0.1") is True
    await client.get("/api/v1/internal/dump")

    await db_session.refresh(first_ban)
    assert first_ban.ban_count == 2
    second_duration = (first_ban.expires_at - first_ban.banned_at).total_seconds()
    assert 1190 <= second_duration <= 1210


async def test_whitelist_bypasses_anti_scrape_and_rate_limit(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_settings, "IP_WHITELIST", "127.0.0.0/8")
    monkeypatch.setattr(security_settings, "BURST_MAX_REQUESTS", 1)

    for _ in range(4):
        resp = await client.get("/api/v1/drugs", headers={"User-Agent": "curl/8.4.0"})
        assert resp.status_code == 200


async def test_proxy_header_trust_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = {"x-forwarded-for": "203.0.113.9, 10.0.0.2"}
    scope = {"client": ("127.0.0.1", 50000)}

    monkeypatch.setattr(security_settings, "TRUST_PROXY_HEADERS", False)
    assert security_guard.extract_client_ip(scope, headers) == "127.0.0.1"

    monkeypatch.setattr(security_settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(security_settings, "TRUSTED_PROXIES", "127.0.0.1,10.0.0.2")
    assert security_guard.extract_client_ip(scope, headers) == "203.0.113.9"


async def test_admin_security_endpoints_and_manual_ban_unban(
    admin_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Manually ban a remote IP
    ban_resp = await admin_client.post(
        "/api/v1/admin/security/blacklist",
        json={
            "ip_address": "198.51.100.42",
            "reason": "Manual block for aggressive scraping",
            "duration_seconds": 3600,
            "notes": "Observed high-volume automated downloads",
        },
    )
    assert ban_resp.status_code == 201
    ban_data = ban_resp.json()
    assert ban_data["ip_address"] == "198.51.100.42"
    assert ban_data["ban_source"] == "MANUAL"
    assert ban_data["is_active"] is True

    # List active blacklist
    list_resp = await admin_client.get("/api/v1/admin/security/blacklist?active_only=true")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert list_resp.json()["items"][0]["ip_address"] == "198.51.100.42"

    # Overview reflects active ban and event
    overview_resp = await admin_client.get("/api/v1/admin/security/overview")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()
    assert overview["active_blacklist_count"] == 1
    assert overview["events_last_24h"] >= 1

    # Events list includes MANUAL_BAN
    events_resp = await admin_client.get("/api/v1/admin/security/events?ip_address=198.51.100.42")
    assert events_resp.status_code == 200
    assert events_resp.json()["total"] >= 1
    assert events_resp.json()["items"][0]["event_type"] == "MANUAL_BAN"

    # Unban the IP
    unban_resp = await admin_client.delete("/api/v1/admin/security/blacklist/198.51.100.42")
    assert unban_resp.status_code == 200
    assert unban_resp.json() == {"ip_address": "198.51.100.42", "unbanned": True}

    # Verify DB state updated
    row = await db_session.scalar(
        select(IpBlacklist).where(IpBlacklist.ip_address == "198.51.100.42")
    )
    assert row is not None
    assert row.is_active is False

    events_count = (
        await db_session.scalars(
            select(SecurityEvent).where(SecurityEvent.ip_address == "198.51.100.42")
        )
    ).all()
    assert len(events_count) >= 2


async def test_admin_auth_fail_closed_when_unconfigured(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_settings, "ADMIN_PASSWORD", "")
    monkeypatch.setattr(security_settings, "ADMIN_TOKEN", "")

    me_resp = await client.get("/api/v1/auth/admin/me")
    assert me_resp.status_code == 200
    assert me_resp.json() == {
        "authenticated": False,
        "username": None,
        "role": None,
        "configured": False,
    }

    overview_resp = await client.get("/api/v1/admin/overview")
    assert overview_resp.status_code == 401
    assert overview_resp.json()["error_code"] == "ADMIN_AUTH_REQUIRED"

    login_resp = await client.post(
        "/api/v1/auth/admin/login",
        json={"username": "admin", "password": "anything"},
    )
    assert login_resp.status_code == 503
    assert login_resp.json()["error_code"] == "ADMIN_AUTH_NOT_CONFIGURED"


async def test_admin_routes_require_auth_and_cookie_login_flow(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Unauthenticated requests to all admin endpoints must fail with 401
    for method, url, kwargs in [
        ("GET", "/api/v1/admin/overview", {}),
        ("PATCH", "/api/v1/admin/reviews/drugs/1", {"json": {"review_status": "VERIFIED"}}),
        (
            "POST",
            "/api/v1/admin/import/article",
            {
                "json": {
                    "title": "Test Title",
                    "source_name": "Source",
                    "content": "Some oncology test content.",
                }
            },
        ),
        (
            "POST",
            "/api/v1/admin/import/rss",
            {"json": {"feed_url": "https://example.com/feed.xml"}},
        ),
        ("GET", "/api/v1/admin/security/overview", {}),
        ("GET", "/admin", {}),
    ]:
        resp = await client.request(method, url, **kwargs)
        assert resp.status_code == 401, f"Expected 401 for {method} {url}, got {resp.status_code}"
        assert resp.json()["error_code"] == "ADMIN_AUTH_REQUIRED"

    # Wrong X-Admin-Token fails
    bad_token_resp = await client.get(
        "/api/v1/admin/overview",
        headers={"X-Admin-Token": "wrong-token"},
    )
    assert bad_token_resp.status_code == 401

    # Wrong password fails and records ADMIN_LOGIN_FAILED
    bad_login = await client.post(
        "/api/v1/auth/admin/login",
        json={"username": "admin", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error_code"] == "INVALID_CREDENTIALS"

    failed_evt = await db_session.scalar(
        select(SecurityEvent).where(SecurityEvent.event_type == "ADMIN_LOGIN_FAILED")
    )
    assert failed_evt is not None
    assert failed_evt.action == "BLOCKED"

    # Valid login sets HttpOnly cookie and unlocks /api/v1/admin/* and /admin
    ok_login = await client.post(
        "/api/v1/auth/admin/login",
        json={"username": "admin", "password": "test-admin-password"},
    )
    assert ok_login.status_code == 200
    assert ok_login.json() == {
        "authenticated": True,
        "username": "admin",
        "role": "admin",
        "configured": True,
    }
    set_cookie = ok_login.headers.get("set-cookie", "")
    assert security_settings.ADMIN_COOKIE_NAME in set_cookie
    assert "httponly" in set_cookie.lower()

    me_resp = await client.get("/api/v1/auth/admin/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["authenticated"] is True
    assert me_resp.json()["role"] == "admin"

    assert (await client.get("/api/v1/admin/overview")).status_code == 200
    assert (await client.get("/api/v1/admin/security/overview")).status_code == 200
    assert (await client.get("/admin")).status_code == 200

    # Tampered cookie is rejected
    client.cookies.set(security_settings.ADMIN_COOKIE_NAME, "tampered.signature")
    assert (await client.get("/api/v1/admin/overview")).status_code == 401

    # Logout clears cookie
    logout_resp = await client.post("/api/v1/auth/admin/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json()["authenticated"] is False
    assert (await client.get("/api/v1/admin/overview")).status_code == 401
