import asyncio
import ipaddress
import logging
import time
from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.database import SessionFactory
from src.models import utc_now
from src.security.config import security_settings
from src.security.models import IpBlacklist, SecurityEvent

logger = logging.getLogger(__name__)

SKIP_EXACT_PATHS: frozenset[str] = frozenset({"/health", "/robots.txt", "/favicon.ico"})
SKIP_PREFIXES: tuple[str, ...] = ("/static/",)

HONEYPOT_PATHS: frozenset[str] = frozenset(
    {
        "/.env",
        "/.git/config",
        "/wp-login.php",
        "/wp-admin",
        "/phpmyadmin",
        "/xmlrpc.php",
        "/admin.php",
        "/api/v1/internal/dump",
        "/api/v1/drugs/export-all",
    }
)

PAGINATED_LIST_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/drugs",
        "/api/v1/trials",
        "/api/v1/approvals",
        "/api/v1/evidence",
        "/api/v1/intelligence/events",
    }
)

BAD_USER_AGENT_SUBSTRINGS: tuple[str, ...] = (
    "scrapy",
    "curl/",
    "wget/",
    "python-requests",
    "python-httpx",
    "aiohttp",
    "go-http-client",
    "java/",
    "httpclient",
    "libwww-perl",
    "selenium",
    "playwright",
    "puppeteer",
    "headlesschrome",
    "phantomjs",
    "sqlmap",
    "nikto",
    "nmap",
    "masscan",
    "zgrab",
    "bytespider",
    "gptbot",
    "claudebot",
    "ccbot",
    "ahrefsbot",
    "semrushbot",
    "mj12bot",
    "dotbot",
    "petalbot",
    "dataforseobot",
)

_FILTER_EXEMPT_PARAMS: frozenset[str] = frozenset({"offset", "limit", "sort", "order"})
_MAX_TRACKED_IPS = 10_000


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _normalize_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError:
        return None


@dataclass(slots=True)
class CachedBan:
    """In-memory representation of an active IP ban."""

    ip_address: str
    reason: str
    ban_source: str
    ban_count: int
    expires_at: datetime | None


@dataclass(slots=True)
class GuardDecision:
    """Result of evaluating an incoming HTTP request."""

    allowed: bool
    status_code: int = 200
    error_code: str = ""
    message: str = ""
    retry_after: int | None = None
    rate_limit_limit: int | None = None
    rate_limit_remaining: int | None = None


class SecurityGuard:
    """Anti-scraping, sliding-window rate limiter, and auto-ban engine."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._default_session_factory = session_factory or SessionFactory
        self._session_factory = self._default_session_factory
        self._ban_cache: dict[str, CachedBan] = {}
        self._bans_loaded: bool = False
        self._sync_lock = asyncio.Lock()

        self._regular_hits: dict[str, deque[float]] = defaultdict(deque)
        self._burst_hits: dict[str, deque[float]] = defaultdict(deque)
        self._sensitive_hits: dict[str, deque[float]] = defaultdict(deque)
        self._violations: dict[str, deque[float]] = defaultdict(deque)

    def set_session_factory(self, factory: async_sessionmaker[AsyncSession]) -> None:
        """Override the async session factory (primarily for isolated tests)."""
        self._session_factory = factory

    def reset_session_factory(self) -> None:
        """Restore the default application session factory."""
        self._session_factory = self._default_session_factory

    def reset_memory_state(self) -> None:
        """Clear all in-memory rate-limit windows, violations, and ban cache."""
        self._ban_cache.clear()
        self._bans_loaded = False
        self._regular_hits.clear()
        self._burst_hits.clear()
        self._sensitive_hits.clear()
        self._violations.clear()

    def extract_client_ip(
        self,
        scope: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> str:
        """Resolve client IP from socket peer or trusted proxy headers."""
        client = scope.get("client")
        direct_raw = client[0] if isinstance(client, (tuple, list)) and client else None
        direct_ip = _normalize_ip(direct_raw)

        if security_settings.TRUST_PROXY_HEADERS and direct_ip:
            trusted = security_settings.trusted_proxies_set()
            if direct_ip in trusted:
                xff = headers.get("x-forwarded-for", "")
                if xff:
                    parts = [part.strip() for part in xff.split(",") if part.strip()]
                    for candidate in reversed(parts):
                        norm = _normalize_ip(candidate)
                        if norm and norm not in trusted:
                            return norm
                x_real = _normalize_ip(headers.get("x-real-ip"))
                if x_real:
                    return x_real

        return direct_ip or (str(direct_raw) if direct_raw else "unknown")

    def is_whitelisted(self, ip: str) -> bool:
        """Return True if the IP belongs to a configured whitelist network."""
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(addr in net for net in security_settings.whitelist_networks())

    async def sync_active_bans_from_db(self) -> None:
        """Lazily load active IP bans from the database into memory."""
        if self._bans_loaded:
            return
        async with self._sync_lock:
            if self._bans_loaded:
                return
            try:
                now = utc_now()
                async with self._session_factory() as session:
                    stmt = select(IpBlacklist).where(IpBlacklist.is_active.is_(True))
                    rows = (await session.scalars(stmt)).all()
                    for row in rows:
                        expires_at = _ensure_utc(row.expires_at) if row.expires_at else None
                        if expires_at is not None and expires_at <= now:
                            row.is_active = False
                            row.unbanned_at = now
                            continue
                        self._ban_cache[row.ip_address] = CachedBan(
                            ip_address=row.ip_address,
                            reason=row.reason,
                            ban_source=row.ban_source,
                            ban_count=row.ban_count,
                            expires_at=expires_at,
                        )
                    await session.commit()
            except Exception as exc:
                logger.warning("Failed to sync active bans from database: %s", exc)
            finally:
                self._bans_loaded = True

    async def _expire_ban_in_db(self, ip: str) -> None:
        try:
            async with self._session_factory() as session:
                row = await session.scalar(
                    select(IpBlacklist).where(IpBlacklist.ip_address == ip)
                )
                if row and row.is_active:
                    row.is_active = False
                    row.unbanned_at = utc_now()
                    await session.commit()
        except Exception as exc:
            logger.warning("Failed to expire ban in DB for %s: %s", ip, exc)

    async def _check_active_ban(self, ip: str) -> CachedBan | None:
        await self.sync_active_bans_from_db()
        cached = self._ban_cache.get(ip)
        if cached is None:
            return None
        if cached.expires_at is not None:
            now = utc_now()
            if _ensure_utc(cached.expires_at) <= now:
                self._ban_cache.pop(ip, None)
                await self._expire_ban_in_db(ip)
                return None
        return cached

    def _prune_memory_if_needed(self) -> None:
        if len(self._regular_hits) <= _MAX_TRACKED_IPS:
            return
        now = time.monotonic()
        cutoff = now - max(
            security_settings.RATE_LIMIT_WINDOW_SECONDS,
            security_settings.VIOLATION_WINDOW_SECONDS,
        )
        for bucket in (
            self._regular_hits,
            self._burst_hits,
            self._sensitive_hits,
            self._violations,
        ):
            stale_keys = [
                k for k, dq in bucket.items() if not dq or dq[-1] < cutoff
            ]
            for k in stale_keys:
                bucket.pop(k, None)

    @staticmethod
    def _record_hit(bucket: deque[float], now: float, window_seconds: int) -> int:
        cutoff = now - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        bucket.append(now)
        return len(bucket)

    @staticmethod
    def _detect_bad_user_agent(user_agent: str | None) -> str | None:
        if not user_agent or not user_agent.strip():
            if security_settings.BLOCK_MISSING_USER_AGENT:
                return "Missing User-Agent header"
            return None
        ua_stripped = user_agent.strip()
        if security_settings.BLOCK_BAD_USER_AGENTS:
            if len(ua_stripped) < 8:
                return f"Suspiciously short User-Agent: {ua_stripped}"
            ua_lower = ua_stripped.lower()
            for token in BAD_USER_AGENT_SUBSTRINGS:
                if token in ua_lower:
                    return f"Blocked automated User-Agent signature: {token}"
        return None

    @staticmethod
    def _detect_deep_pagination_scrape(path: str, query_string: str) -> str | None:
        if path not in PAGINATED_LIST_PATHS or not query_string:
            return None
        params = parse_qs(query_string, keep_blank_values=False)
        raw_offsets = params.get("offset")
        if not raw_offsets:
            return None
        try:
            offset_val = int(raw_offsets[0])
        except ValueError:
            return None
        if offset_val <= security_settings.MAX_OFFSET_WITHOUT_FILTER:
            return None
        has_filter = any(
            key not in _FILTER_EXEMPT_PARAMS and any(val.strip() for val in vals)
            for key, vals in params.items()
        )
        if not has_filter:
            return (
                f"Unfiltered deep pagination offset={offset_val} "
                f"exceeds limit {security_settings.MAX_OFFSET_WITHOUT_FILTER}"
            )
        return None

    @staticmethod
    def _is_sensitive_endpoint(path: str, query_string: str) -> bool:
        if path == "/api/v1/auth/admin/login":
            return True
        if "/export" in path:
            return True
        if not query_string:
            return False
        params = parse_qs(query_string, keep_blank_values=False)
        fmt_vals = [v.lower() for v in params.get("format", [])]
        if any(v in ("csv", "xlsx") for v in fmt_vals):
            return True
        q_vals = params.get("q", [])
        return any(v.strip() for v in q_vals)

    async def record_event(
        self,
        *,
        ip_address: str,
        event_type: str,
        action: str,
        path: str,
        method: str,
        user_agent: str | None,
        detail: str | None = None,
    ) -> None:
        """Persist a security event record without interrupting request handling."""
        try:
            async with self._session_factory() as session:
                session.add(
                    SecurityEvent(
                        ip_address=ip_address,
                        event_type=event_type,
                        action=action,
                        path=path[:512],
                        method=method[:16],
                        user_agent=user_agent[:512] if user_agent else None,
                        detail=detail,
                    )
                )
                await session.commit()
        except Exception as exc:
            logger.warning("Failed to persist security event: %s", exc)

    async def ban_ip(
        self,
        *,
        ip_address: str,
        reason: str,
        ban_source: str = "AUTO",
        duration_seconds: int | None = None,
        last_path: str | None = None,
        last_user_agent: str | None = None,
        notes: str | None = None,
    ) -> IpBlacklist:
        """Create or escalate an IP ban in both DB and memory cache."""
        now = utc_now()
        async with self._session_factory() as session:
            existing = await session.scalar(
                select(IpBlacklist).where(IpBlacklist.ip_address == ip_address)
            )
            if existing is not None:
                existing.ban_count += 1
                existing.reason = reason[:255]
                existing.ban_source = ban_source
                existing.is_active = True
                existing.banned_at = now
                existing.unbanned_at = None
                existing.last_path = last_path[:512] if last_path else existing.last_path
                existing.last_user_agent = (
                    last_user_agent[:512] if last_user_agent else existing.last_user_agent
                )
                if notes is not None:
                    existing.notes = notes
                entry = existing
            else:
                entry = IpBlacklist(
                    ip_address=ip_address,
                    reason=reason[:255],
                    ban_source=ban_source,
                    ban_count=1,
                    is_active=True,
                    banned_at=now,
                    last_path=last_path[:512] if last_path else None,
                    last_user_agent=last_user_agent[:512] if last_user_agent else None,
                    notes=notes,
                )
                session.add(entry)

            if duration_seconds is None and ban_source == "MANUAL":
                entry.expires_at = None
            else:
                effective_duration = duration_seconds
                if effective_duration is None:
                    base = security_settings.AUTO_BAN_DURATION_SECONDS
                    exponent = max(0, entry.ban_count - 1)
                    effective_duration = min(
                        base * (2**exponent),
                        security_settings.MAX_BAN_DURATION_SECONDS,
                    )
                entry.expires_at = now + timedelta(seconds=effective_duration)

            await session.commit()
            await session.refresh(entry)

        expires_utc = _ensure_utc(entry.expires_at) if entry.expires_at else None
        self._ban_cache[ip_address] = CachedBan(
            ip_address=ip_address,
            reason=entry.reason,
            ban_source=entry.ban_source,
            ban_count=entry.ban_count,
            expires_at=expires_utc,
        )
        return entry

    async def unban_ip(self, ip_address: str) -> bool:
        """Deactivate an IP ban in DB and remove it from memory cache."""
        norm = _normalize_ip(ip_address) or ip_address.strip()
        removed = self._ban_cache.pop(norm, None) is not None
        self._violations.pop(norm, None)

        async with self._session_factory() as session:
            entry = await session.scalar(
                select(IpBlacklist).where(IpBlacklist.ip_address == norm)
            )
            if entry is not None and entry.is_active:
                entry.is_active = False
                entry.unbanned_at = utc_now()
                await session.commit()
                return True
        return removed

    async def _record_violation_and_maybe_ban(
        self,
        *,
        ip: str,
        event_type: str,
        path: str,
        method: str,
        user_agent: str | None,
        detail: str,
        status_code: int,
        error_code: str,
        message: str,
        retry_after: int | None = None,
    ) -> GuardDecision:
        now = time.monotonic()
        v_count = self._record_hit(
            self._violations[ip],
            now,
            security_settings.VIOLATION_WINDOW_SECONDS,
        )
        await self.record_event(
            ip_address=ip,
            event_type=event_type,
            action="BLOCKED",
            path=path,
            method=method,
            user_agent=user_agent,
            detail=detail,
        )

        if v_count >= security_settings.AUTO_BAN_VIOLATION_THRESHOLD:
            self._violations.pop(ip, None)
            entry = await self.ban_ip(
                ip_address=ip,
                reason=f"Auto-banned after {v_count} violations ({event_type}): {detail}",
                ban_source="AUTO",
                duration_seconds=None,
                last_path=path,
                last_user_agent=user_agent,
            )
            await self.record_event(
                ip_address=ip,
                event_type="AUTO_BAN",
                action="BANNED",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=f"ban_count={entry.ban_count}, trigger={event_type}",
            )
            ban_retry = None
            if entry.expires_at is not None:
                ban_retry = max(
                    1,
                    int((_ensure_utc(entry.expires_at) - utc_now()).total_seconds()),
                )
            return GuardDecision(
                allowed=False,
                status_code=403,
                error_code="IP_BANNED",
                message="Your IP address has been temporarily blocked due to suspicious activity.",
                retry_after=ban_retry,
            )

        return GuardDecision(
            allowed=False,
            status_code=status_code,
            error_code=error_code,
            message=message,
            retry_after=retry_after,
        )

    async def evaluate_request(
        self,
        *,
        ip: str,
        method: str,
        path: str,
        query_string: str,
        headers: Mapping[str, str],
    ) -> GuardDecision:
        """Evaluate whether an incoming request is allowed or blocked."""
        if not security_settings.ENABLED:
            return GuardDecision(allowed=True)

        if path in SKIP_EXACT_PATHS or path.startswith(SKIP_PREFIXES):
            return GuardDecision(allowed=True)

        if self.is_whitelisted(ip):
            return GuardDecision(allowed=True)

        user_agent = headers.get("user-agent")

        # 1. Check active blacklist first
        active_ban = await self._check_active_ban(ip)
        if active_ban is not None:
            retry_after: int | None = None
            if active_ban.expires_at is not None:
                retry_after = max(
                    1,
                    int((_ensure_utc(active_ban.expires_at) - utc_now()).total_seconds()),
                )
            await self.record_event(
                ip_address=ip,
                event_type="BANNED_HIT",
                action="BLOCKED",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=active_ban.reason,
            )
            return GuardDecision(
                allowed=False,
                status_code=403,
                error_code="IP_BANNED",
                message="Your IP address is blocked from accessing this service.",
                retry_after=retry_after,
            )

        # 2. Honeypot trap -> immediate auto-ban
        if security_settings.HONEYPOT_ENABLED and path.lower() in HONEYPOT_PATHS:
            entry = await self.ban_ip(
                ip_address=ip,
                reason=f"Honeypot trap triggered on {path}",
                ban_source="HONEYPOT",
                duration_seconds=None,
                last_path=path,
                last_user_agent=user_agent,
            )
            await self.record_event(
                ip_address=ip,
                event_type="HONEYPOT",
                action="BANNED",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=f"Immediate auto-ban (ban_count={entry.ban_count})",
            )
            ban_retry = (
                max(1, int((_ensure_utc(entry.expires_at) - utc_now()).total_seconds()))
                if entry.expires_at
                else None
            )
            return GuardDecision(
                allowed=False,
                status_code=403,
                error_code="IP_BANNED",
                message="Access denied.",
                retry_after=ban_retry,
            )

        # 3. User-Agent anti-scrape inspection
        bad_ua_reason = self._detect_bad_user_agent(user_agent)
        if bad_ua_reason is not None:
            return await self._record_violation_and_maybe_ban(
                ip=ip,
                event_type="BAD_UA",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=bad_ua_reason,
                status_code=403,
                error_code="BOT_DETECTED",
                message="Automated scraping or disallowed client signature detected.",
            )

        # 4. Unfiltered deep pagination anti-dump check
        deep_page_reason = self._detect_deep_pagination_scrape(path, query_string)
        if deep_page_reason is not None:
            return await self._record_violation_and_maybe_ban(
                ip=ip,
                event_type="DEEP_PAGE",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=deep_page_reason,
                status_code=403,
                error_code="ANTI_SCRAPE_OFFSET_LIMIT",
                message="Deep pagination without search or filter criteria is not permitted.",
            )

        # 5. Sliding-window rate limiting (burst, regular, sensitive)
        self._prune_memory_if_needed()
        now = time.monotonic()

        burst_count = self._record_hit(
            self._burst_hits[ip],
            now,
            security_settings.BURST_WINDOW_SECONDS,
        )
        if burst_count > security_settings.BURST_MAX_REQUESTS:
            return await self._record_violation_and_maybe_ban(
                ip=ip,
                event_type="BURST_LIMITED",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=(
                    f"Burst limit exceeded: {burst_count} reqs in "
                    f"{security_settings.BURST_WINDOW_SECONDS}s"
                ),
                status_code=429,
                error_code="RATE_LIMIT_EXCEEDED",
                message="Too many requests in a short burst. Please slow down.",
                retry_after=security_settings.BURST_WINDOW_SECONDS,
            )

        regular_count = self._record_hit(
            self._regular_hits[ip],
            now,
            security_settings.RATE_LIMIT_WINDOW_SECONDS,
        )
        if regular_count > security_settings.RATE_LIMIT_MAX_REQUESTS:
            return await self._record_violation_and_maybe_ban(
                ip=ip,
                event_type="RATE_LIMITED",
                path=path,
                method=method,
                user_agent=user_agent,
                detail=(
                    f"Rate limit exceeded: {regular_count} reqs in "
                    f"{security_settings.RATE_LIMIT_WINDOW_SECONDS}s"
                ),
                status_code=429,
                error_code="RATE_LIMIT_EXCEEDED",
                message="Rate limit exceeded. Please retry later.",
                retry_after=security_settings.RATE_LIMIT_WINDOW_SECONDS,
            )

        effective_limit = security_settings.RATE_LIMIT_MAX_REQUESTS
        effective_remaining = max(0, effective_limit - regular_count)

        if self._is_sensitive_endpoint(path, query_string):
            sensitive_count = self._record_hit(
                self._sensitive_hits[ip],
                now,
                security_settings.RATE_LIMIT_WINDOW_SECONDS,
            )
            if sensitive_count > security_settings.SENSITIVE_RATE_LIMIT_MAX_REQUESTS:
                return await self._record_violation_and_maybe_ban(
                    ip=ip,
                    event_type="RATE_LIMITED",
                    path=path,
                    method=method,
                    user_agent=user_agent,
                    detail=(
                        f"Sensitive/export rate limit exceeded: {sensitive_count} reqs in "
                        f"{security_settings.RATE_LIMIT_WINDOW_SECONDS}s"
                    ),
                    status_code=429,
                    error_code="RATE_LIMIT_EXCEEDED",
                    message="Export or search rate limit exceeded. Please retry later.",
                    retry_after=security_settings.RATE_LIMIT_WINDOW_SECONDS,
                )
            effective_limit = security_settings.SENSITIVE_RATE_LIMIT_MAX_REQUESTS
            effective_remaining = max(0, effective_limit - sensitive_count)

        return GuardDecision(
            allowed=True,
            rate_limit_limit=effective_limit,
            rate_limit_remaining=effective_remaining,
        )


security_guard = SecurityGuard()
