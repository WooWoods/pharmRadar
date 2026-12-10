from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import PlainTextResponse

from src.database import DbDep
from src.exceptions import AppException
from src.security import service as security_service
from src.security.auth import (
    AdminPrincipal,
    clear_admin_session_cookie,
    create_admin_session_token,
    get_optional_admin,
    is_admin_password_configured,
    require_admin,
    set_admin_session_cookie,
    verify_admin_credentials,
)
from src.security.config import security_settings
from src.security.guard import security_guard
from src.security.schemas import (
    AdminAuthStatusResponse,
    AdminLoginRequest,
    IpBanCreateRequest,
    IpBlacklistListResponse,
    IpBlacklistOut,
    IpUnbanResponse,
    SecurityEventListResponse,
    SecurityEventOut,
    SecurityOverviewResponse,
)

ROBOTS_TXT_BODY = "\n".join(
    [
        "User-agent: *",
        "Disallow: /api/",
        "Disallow: /admin",
        "Disallow: /api/v1/internal/dump",
        "Disallow: /api/v1/drugs/export-all",
        "Crawl-delay: 10",
        "",
    ]
)


public_router = APIRouter(tags=["security"])
auth_router = APIRouter(prefix="/api/v1/auth/admin", tags=["auth"])
router = APIRouter(
    prefix="/api/v1/admin/security",
    tags=["security"],
    dependencies=[Depends(require_admin)],
)


@auth_router.get(
    "/me",
    summary="Get current administrator authentication status",
)
async def get_admin_auth_status(
    principal: Annotated[AdminPrincipal | None, Depends(get_optional_admin)],
) -> AdminAuthStatusResponse:
    """Return whether the caller currently holds a valid admin session or token."""
    return AdminAuthStatusResponse(
        authenticated=principal is not None,
        username=principal.username if principal else None,
        role="admin" if principal else None,
        configured=is_admin_password_configured(),
    )


@auth_router.post(
    "/login",
    summary="Sign in as administrator",
)
async def login_admin(
    request: Request,
    response: Response,
    payload: AdminLoginRequest,
) -> AdminAuthStatusResponse:
    """Verify administrator credentials and issue an HttpOnly signed session cookie."""
    if not is_admin_password_configured():
        raise AppException(
            message="服务端尚未配置管理员密码（SECURITY_ADMIN_PASSWORD）。",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="ADMIN_AUTH_NOT_CONFIGURED",
        )

    actor_ip = security_guard.extract_client_ip(
        request.scope,
        {k.lower(): v for k, v in request.headers.items()},
    )
    user_agent = request.headers.get("user-agent")

    if not verify_admin_credentials(payload.username, payload.password):
        await security_guard.record_event(
            ip_address=actor_ip,
            event_type="ADMIN_LOGIN_FAILED",
            action="BLOCKED",
            path=request.url.path,
            method=request.method,
            user_agent=user_agent,
            detail=f"Failed admin login attempt for username={payload.username.strip()}",
        )
        raise AppException(
            message="管理员账号或密码错误。",
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_code="INVALID_CREDENTIALS",
        )

    username = security_settings.ADMIN_USERNAME.strip()
    token = create_admin_session_token(username)
    set_admin_session_cookie(response, token)
    await security_guard.record_event(
        ip_address=actor_ip,
        event_type="ADMIN_LOGIN_SUCCESS",
        action="ALLOWED",
        path=request.url.path,
        method=request.method,
        user_agent=user_agent,
        detail=f"Admin login succeeded for username={username}",
    )
    return AdminAuthStatusResponse(
        authenticated=True,
        username=username,
        role="admin",
        configured=True,
    )


@auth_router.post(
    "/logout",
    summary="Sign out administrator",
)
async def logout_admin(response: Response) -> AdminAuthStatusResponse:
    """Clear the administrator session cookie."""
    clear_admin_session_cookie(response)
    return AdminAuthStatusResponse(
        authenticated=False,
        username=None,
        role=None,
        configured=is_admin_password_configured(),
    )


@public_router.get(
    "/robots.txt",
    response_class=PlainTextResponse,
    include_in_schema=False,
)
async def robots_txt() -> PlainTextResponse:
    """Serve restrictive robots.txt discouraging automated API crawling."""
    return PlainTextResponse(content=ROBOTS_TXT_BODY, media_type="text/plain; charset=utf-8")


@router.get(
    "/overview",
    summary="Get anti-scraping & IP blacklist overview",
)
async def get_security_overview_endpoint(db: DbDep) -> SecurityOverviewResponse:
    overview = await security_service.get_security_overview(db)
    return SecurityOverviewResponse.model_validate(overview)


@router.get(
    "/blacklist",
    summary="List blacklisted IP addresses",
)
async def list_blacklist_endpoint(
    db: DbDep,
    active_only: Annotated[bool, Query()] = True,
    q: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IpBlacklistListResponse:
    total, rows = await security_service.list_blacklist(
        db,
        active_only=active_only,
        q=q,
        limit=limit,
        offset=offset,
    )
    return IpBlacklistListResponse(
        total=total,
        items=[IpBlacklistOut.model_validate(row) for row in rows],
    )


@router.post(
    "/blacklist",
    status_code=status.HTTP_201_CREATED,
    summary="Manually ban an IP address",
)
async def create_blacklist_entry_endpoint(
    request: Request,
    payload: IpBanCreateRequest,
) -> IpBlacklistOut:
    entry = await security_guard.ban_ip(
        ip_address=payload.ip_address,
        reason=payload.reason,
        ban_source="MANUAL",
        duration_seconds=payload.duration_seconds,
        notes=payload.notes,
    )
    actor_ip = security_guard.extract_client_ip(
        request.scope,
        {k.lower(): v for k, v in request.headers.items()},
    )
    await security_guard.record_event(
        ip_address=payload.ip_address,
        event_type="MANUAL_BAN",
        action="BANNED",
        path=request.url.path,
        method=request.method,
        user_agent=request.headers.get("user-agent"),
        detail=f"Manual ban by {actor_ip}: {payload.reason}",
    )
    return IpBlacklistOut.model_validate(entry)


@router.delete(
    "/blacklist/{ip_address}",
    summary="Unban an IP address",
)
async def delete_blacklist_entry_endpoint(
    request: Request,
    ip_address: str,
) -> IpUnbanResponse:
    unbanned = await security_guard.unban_ip(ip_address)
    if unbanned:
        actor_ip = security_guard.extract_client_ip(
            request.scope,
            {k.lower(): v for k, v in request.headers.items()},
        )
        await security_guard.record_event(
            ip_address=ip_address,
            event_type="MANUAL_UNBAN",
            action="UNBANNED",
            path=request.url.path,
            method=request.method,
            user_agent=request.headers.get("user-agent"),
            detail=f"Manual unban by {actor_ip}",
        )
    return IpUnbanResponse(ip_address=ip_address, unbanned=unbanned)


@router.get(
    "/events",
    summary="List recent anti-scraping and IP ban audit events",
)
async def list_security_events_endpoint(
    db: DbDep,
    ip_address: Annotated[str | None, Query(max_length=64)] = None,
    event_type: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SecurityEventListResponse:
    total, rows = await security_service.list_security_events(
        db,
        ip_address=ip_address,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return SecurityEventListResponse(
        total=total,
        items=[SecurityEventOut.model_validate(row) for row in rows],
    )
