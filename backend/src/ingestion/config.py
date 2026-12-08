from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestionSettings(BaseSettings):
    """Ingestion HTTP client & rate-limiting configuration."""

    model_config = SettingsConfigDict(env_prefix="INGESTION_", env_file=".env", extra="ignore")

    USER_AGENT: str = "PharmIntelligence/0.1 (oncology-research-platform)"
    HTTP_TIMEOUT_SECONDS: float = 30.0
    MAX_CONCURRENT_REQUESTS: int = 4
    NCBI_API_KEY: str | None = None
    CRAWL_MIN_DELAY_SECONDS: float = 3.0
    CRAWL_MAX_DELAY_SECONDS: float = 6.0
    CRAWL_SITE_COOLDOWN_SECONDS: float = 5.0
    CRAWL_MAX_ARTICLES_PER_SITE: int = 5
    CRAWL_PAGE_TIMEOUT_MS: int = 35000
    CRAWL_CHROME_CHANNEL: str = "chrome"


ingestion_settings = IngestionSettings()
