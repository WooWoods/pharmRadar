from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import utc_now
from src.security.config import security_settings
from src.security.models import IpBlacklist, SecurityEvent


async def get_security_overview(db: AsyncSession) -> dict[str, Any]:
    """Aggregate security metrics, event breakdown, and top offender IPs."""
    now = utc_now()
    since_24h = now - timedelta(hours=24)

    active_blacklist_count = (
        await db.scalar(
            select(func.count())
            .select_from(IpBlacklist)
            .where(
                IpBlacklist.is_active.is_(True),
                (IpBlacklist.expires_at.is_(None)) | (IpBlacklist.expires_at > now),
            )
        )
    ) or 0

    events_last_24h = (
        await db.scalar(
            select(func.count())
            .select_from(SecurityEvent)
            .where(SecurityEvent.created_at >= since_24h)
        )
    ) or 0

    breakdown_rows = (
        await db.execute(
            select(SecurityEvent.event_type, func.count().label("cnt"))
            .where(SecurityEvent.created_at >= since_24h)
            .group_by(SecurityEvent.event_type)
            .order_by(func.count().desc())
        )
    ).all()
    event_breakdown = [
        {"event_type": event_type, "count": int(cnt)}
        for event_type, cnt in breakdown_rows
    ]

    top_rows = (
        await db.execute(
            select(SecurityEvent.ip_address, func.count().label("cnt"))
            .where(SecurityEvent.created_at >= since_24h)
            .group_by(SecurityEvent.ip_address)
            .order_by(func.count().desc())
            .limit(10)
        )
    ).all()

    top_ips = [ip for ip, _ in top_rows]
    banned_set: set[str] = set()
    if top_ips:
        banned_rows = (
            await db.scalars(
                select(IpBlacklist.ip_address).where(
                    IpBlacklist.ip_address.in_(top_ips),
                    IpBlacklist.is_active.is_(True),
                )
            )
        ).all()
        banned_set = set(banned_rows)

    top_offenders = [
        {
            "ip_address": ip,
            "event_count": int(cnt),
            "is_banned": ip in banned_set,
        }
        for ip, cnt in top_rows
    ]

    return {
        "config": {
            "enabled": security_settings.ENABLED,
            "rate_limit_window_seconds": security_settings.RATE_LIMIT_WINDOW_SECONDS,
            "rate_limit_max_requests": security_settings.RATE_LIMIT_MAX_REQUESTS,
            "sensitive_rate_limit_max_requests": (
                security_settings.SENSITIVE_RATE_LIMIT_MAX_REQUESTS
            ),
            "burst_window_seconds": security_settings.BURST_WINDOW_SECONDS,
            "burst_max_requests": security_settings.BURST_MAX_REQUESTS,
            "violation_window_seconds": security_settings.VIOLATION_WINDOW_SECONDS,
            "auto_ban_violation_threshold": security_settings.AUTO_BAN_VIOLATION_THRESHOLD,
            "auto_ban_duration_seconds": security_settings.AUTO_BAN_DURATION_SECONDS,
            "max_ban_duration_seconds": security_settings.MAX_BAN_DURATION_SECONDS,
            "max_offset_without_filter": security_settings.MAX_OFFSET_WITHOUT_FILTER,
            "honeypot_enabled": security_settings.HONEYPOT_ENABLED,
            "block_bad_user_agents": security_settings.BLOCK_BAD_USER_AGENTS,
            "block_missing_user_agent": security_settings.BLOCK_MISSING_USER_AGENT,
        },
        "active_blacklist_count": int(active_blacklist_count),
        "events_last_24h": int(events_last_24h),
        "event_breakdown": event_breakdown,
        "top_offenders": top_offenders,
    }


async def list_blacklist(
    db: AsyncSession,
    *,
    active_only: bool = True,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[IpBlacklist]]:
    """List IP blacklist entries with optional active and substring filters."""
    stmt = select(IpBlacklist)
    count_stmt = select(func.count()).select_from(IpBlacklist)

    if active_only:
        stmt = stmt.where(IpBlacklist.is_active.is_(True))
        count_stmt = count_stmt.where(IpBlacklist.is_active.is_(True))

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        cond = IpBlacklist.ip_address.ilike(pattern) | IpBlacklist.reason.ilike(pattern)
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = (await db.scalar(count_stmt)) or 0
    rows = (
        await db.scalars(
            stmt.order_by(IpBlacklist.banned_at.desc(), IpBlacklist.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return int(total), list(rows)


async def list_security_events(
    db: AsyncSession,
    *,
    ip_address: str | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[SecurityEvent]]:
    """List security audit events with optional IP and event_type filters."""
    stmt = select(SecurityEvent)
    count_stmt = select(func.count()).select_from(SecurityEvent)

    if ip_address and ip_address.strip():
        ip_clean = ip_address.strip()
        stmt = stmt.where(SecurityEvent.ip_address == ip_clean)
        count_stmt = count_stmt.where(SecurityEvent.ip_address == ip_clean)

    if event_type and event_type.strip():
        et_clean = event_type.strip()
        stmt = stmt.where(SecurityEvent.event_type == et_clean)
        count_stmt = count_stmt.where(SecurityEvent.event_type == et_clean)

    total = (await db.scalar(count_stmt)) or 0
    rows = (
        await db.scalars(
            stmt.order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return int(total), list(rows)
