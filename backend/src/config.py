from enum import StrEnum
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    """Supported application runtime environments."""

    LOCAL = "local"
    STAGING = "staging"
    PRODUCTION = "production"


class GlobalSettings(BaseSettings):
    """Global application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "PharmRadar"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: Environment = Environment.LOCAL
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/pharm_intelligence.db"
    DATA_DIR: Path = Path("data")
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        """Return configured CORS origins as a stripped list."""
        return [
            origin.strip()
            for origin in self.CORS_ORIGINS.split(",")
            if origin.strip()
        ]


settings = GlobalSettings()
