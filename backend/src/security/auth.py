import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request, Response, status

from src.config import Environment, settings
from src.exceptions import AppException
from src.security.config import security_settings

_EPHEMERAL_FALLBACK_KEY = secrets.token_bytes(32)


@dataclass(slots=True)
class AdminPrincipal:
    """Authenticated administrator identity."""

    username: str
    auth_method: str


def is_admin_password_configured() -> bool:
    """Return True when an admin password has been configured."""
    return bool(security_settings.ADMIN_PASSWORD.strip())


def is_cookie_secure() -> bool:
    """Return whether the admin session cookie should set the Secure attribute."""
    if security_settings.ADMIN_COOKIE_SECURE is not None:
        return security_settings.ADMIN_COOKIE_SECURE
    return settings.ENVIRONMENT == Environment.PRODUCTION


def _get_signing_key() -> bytes:
    secret = security_settings.ADMIN_SESSION_SECRET.strip()
    if secret:
        return secret.encode("utf-8")
    password = security_settings.ADMIN_PASSWORD.strip()
    token = security_settings.ADMIN_TOKEN.strip()
    if password or token:
        material = f"pharmradar-admin-session:{password}:{token}".encode()
        return hashlib.sha256(material).digest()
    return _EPHEMERAL_FALLBACK_KEY


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes | None:
    try:
        padding = "=" * (-len(raw) % 4)
        return base64.urlsafe_b64decode(f"{raw}{padding}".encode("ascii"))
    except Exception:
        return None


def verify_admin_credentials(username: str, password: str) -> bool:
    """Verify username and password in constant time; fail-closed if unconfigured."""
    if not is_admin_password_configured():
        return False
    expected_user = security_settings.ADMIN_USERNAME.strip()
    expected_pass = security_settings.ADMIN_PASSWORD
    user_ok = hmac.compare_digest(username.strip().encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = hmac.compare_digest(password.encode("utf-8"), expected_pass.encode("utf-8"))
    return user_ok and pass_ok


def create_admin_session_token(username: str) -> str:
    """Issue an HMAC-SHA256 signed session token for an authenticated admin."""
    payload = {
        "sub": username,
        "role": "admin",
        "exp": int(time.time()) + security_settings.ADMIN_SESSION_TTL_SECONDS,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(_get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = _b64url_encode(sig)
    return f"{payload_b64}.{sig_b64}"


def verify_admin_session_token(token: str) -> str | None:
    """Validate a signed admin session token and return the username if valid."""
    if not is_admin_password_configured():
        return None
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        _get_signing_key(),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)
    if not hmac.compare_digest(sig_b64.encode("ascii"), expected_sig_b64.encode("ascii")):
        return None

    payload_bytes = _b64url_decode(payload_b64)
    if payload_bytes is None:
        return None
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None

    sub = payload.get("sub")
    role = payload.get("role")
    exp = payload.get("exp")
    if role != "admin" or not isinstance(sub, str) or not isinstance(exp, int):
        return None
    if sub != security_settings.ADMIN_USERNAME.strip():
        return None
    if exp <= int(time.time()):
        return None
    return sub


def set_admin_session_cookie(response: Response, token: str) -> None:
    """Attach the signed HttpOnly admin session cookie to the response."""
    response.set_cookie(
        key=security_settings.ADMIN_COOKIE_NAME,
        value=token,
        max_age=security_settings.ADMIN_SESSION_TTL_SECONDS,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
    )


def clear_admin_session_cookie(response: Response) -> None:
    """Remove the admin session cookie from the client."""
    response.delete_cookie(
        key=security_settings.ADMIN_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
    )


def get_optional_admin(
    request: Request,
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> AdminPrincipal | None:
    """Return the authenticated AdminPrincipal if valid token or session cookie is present."""
    expected_token = security_settings.ADMIN_TOKEN.strip()
    if expected_token and x_admin_token is not None:
        if hmac.compare_digest(x_admin_token.encode("utf-8"), expected_token.encode("utf-8")):
            return AdminPrincipal(
                username=security_settings.ADMIN_USERNAME.strip(),
                auth_method="token",
            )

    raw_cookie = request.cookies.get(security_settings.ADMIN_COOKIE_NAME)
    if raw_cookie:
        sub = verify_admin_session_token(raw_cookie)
        if sub is not None:
            return AdminPrincipal(username=sub, auth_method="session")

    return None


def require_admin(
    principal: Annotated[AdminPrincipal | None, Depends(get_optional_admin)],
) -> AdminPrincipal:
    """FastAPI dependency enforcing fail-closed admin authentication."""
    if principal is None:
        raise AppException(
            message="需要管理员权限才能访问此功能。",
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_code="ADMIN_AUTH_REQUIRED",
        )
    return principal


AdminDep = Annotated[AdminPrincipal, Depends(require_admin)]
