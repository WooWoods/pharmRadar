import ipaddress

from pydantic_settings import BaseSettings, SettingsConfigDict


class SecuritySettings(BaseSettings):
    """Anti-scraping, rate limiting, and IP blacklist configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SECURITY_",
        extra="ignore",
    )

    ENABLED: bool = True
    TRUST_PROXY_HEADERS: bool = False
    TRUSTED_PROXIES: str = "127.0.0.1,::1"
    IP_WHITELIST: str = ""

    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_MAX_REQUESTS: int = 120
    SENSITIVE_RATE_LIMIT_MAX_REQUESTS: int = 20
    BURST_WINDOW_SECONDS: int = 10
    BURST_MAX_REQUESTS: int = 40

    VIOLATION_WINDOW_SECONDS: int = 300
    AUTO_BAN_VIOLATION_THRESHOLD: int = 3
    AUTO_BAN_DURATION_SECONDS: int = 3600
    MAX_BAN_DURATION_SECONDS: int = 604800

    BLOCK_BAD_USER_AGENTS: bool = True
    BLOCK_MISSING_USER_AGENT: bool = True
    MAX_OFFSET_WITHOUT_FILTER: int = 1000
    HONEYPOT_ENABLED: bool = True

    ADMIN_TOKEN: str = ""
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = ""
    ADMIN_SESSION_SECRET: str = ""
    ADMIN_SESSION_TTL_SECONDS: int = 86400
    ADMIN_COOKIE_NAME: str = "pharmradar_admin_session"
    ADMIN_COOKIE_SECURE: bool | None = None

    def trusted_proxies_set(self) -> set[str]:
        """Return normalized trusted proxy IP strings."""
        result: set[str] = set()
        for raw in self.TRUSTED_PROXIES.split(","):
            item = raw.strip()
            if not item:
                continue
            try:
                result.add(str(ipaddress.ip_address(item)))
            except ValueError:
                continue
        return result

    def whitelist_networks(
        self,
    ) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        """Return parsed IP/CIDR whitelist networks."""
        networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for raw in self.IP_WHITELIST.split(","):
            item = raw.strip()
            if not item:
                continue
            try:
                networks.append(ipaddress.ip_network(item, strict=False))
            except ValueError:
                continue
        return networks


security_settings = SecuritySettings()
