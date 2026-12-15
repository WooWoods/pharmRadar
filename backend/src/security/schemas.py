import ipaddress
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from src.models import CustomModel


class IpBlacklistOut(CustomModel):
    """Serialized IP blacklist entry."""

    id: int
    ip_address: str
    reason: str
    ban_source: str
    ban_count: int
    is_active: bool
    banned_at: datetime
    expires_at: datetime | None = None
    unbanned_at: datetime | None = None
    last_path: str | None = None
    last_user_agent: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class IpBlacklistListResponse(CustomModel):
    """Paginated IP blacklist response."""

    total: int
    items: list[IpBlacklistOut]


class IpBanCreateRequest(CustomModel):
    """Request payload to manually ban an IP address."""

    ip_address: str = Field(min_length=3, max_length=64)
    reason: str = Field(min_length=1, max_length=255)
    duration_seconds: int | None = Field(default=3600, ge=60, le=31536000)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("ip_address")
    @classmethod
    def _validate_ip_address(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            return str(ipaddress.ip_address(cleaned))
        except ValueError as exc:
            raise ValueError("Invalid IPv4 or IPv6 address") from exc


class IpUnbanResponse(CustomModel):
    """Result of unbanning an IP address."""

    ip_address: str
    unbanned: bool


class SecurityEventOut(CustomModel):
    """Serialized security audit event."""

    id: int
    ip_address: str
    event_type: str
    action: str
    path: str
    method: str
    user_agent: str | None = None
    detail: str | None = None
    created_at: datetime


class SecurityEventListResponse(CustomModel):
    """Paginated security audit event response."""

    total: int
    items: list[SecurityEventOut]


class SecurityConfigSummary(CustomModel):
    """Current runtime anti-scraping and rate-limiting settings."""

    enabled: bool
    rate_limit_window_seconds: int
    rate_limit_max_requests: int
    sensitive_rate_limit_max_requests: int
    burst_window_seconds: int
    burst_max_requests: int
    violation_window_seconds: int
    auto_ban_violation_threshold: int
    auto_ban_duration_seconds: int
    max_ban_duration_seconds: int
    max_offset_without_filter: int
    honeypot_enabled: bool
    block_bad_user_agents: bool
    block_missing_user_agent: bool


class SecurityEventTypeCount(CustomModel):
    """Count of security events grouped by type."""

    event_type: str
    count: int


class TopOffenderIp(CustomModel):
    """IP address with high recent security event volume."""

    ip_address: str
    event_count: int
    is_banned: bool


class SecurityOverviewResponse(CustomModel):
    """Security dashboard summary for admin monitoring."""

    config: SecurityConfigSummary
    active_blacklist_count: int
    events_last_24h: int
    event_breakdown: list[SecurityEventTypeCount]
    top_offenders: list[TopOffenderIp]


class AdminLoginRequest(CustomModel):
    """Credentials payload for administrator sign-in."""

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class AdminAuthStatusResponse(CustomModel):
    """Current administrator authentication state."""

    authenticated: bool
    username: str | None = None
    role: Literal["admin"] | None = None
    configured: bool
