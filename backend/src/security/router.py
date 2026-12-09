from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import PlainTextResponse

from src.database import DbDep
from src.exceptions import AppException
from src.security import service as security_service
from src.security.config import security_settings
from src.security.guard import security_guard
from src.security.schemas import (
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


def _verify_admin_token(
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    expected = security_settings.ADMIN_TOKEN.strip()
    if expected and x_admin_token != expected:
        raise AppException(
            message="Valid X-Admin-Token header is required for security administration.",
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="ADMIN_AUTH_REQUIRED",
        )


public_router = APIRouter(tags=["security"])
router = APIRouter(
    prefix="/api/v1/admin/security",
    tags=["security"],
    dependencies=[Depends(_verify_admin_token)],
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
