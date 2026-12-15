from pydantic_settings import BaseSettings, SettingsConfigDict


class IntelligenceSettings(BaseSettings):
    """OpenAI-compatible LLM configuration loaded from .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    openai_baseurl: str = "https://api.openai.com/v1"
    openai_apikey: str = ""
    model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 45.0

    @property
    def is_configured(self) -> bool:
        """Return True when a non-empty API key is configured."""
        return bool(self.openai_apikey.strip())


class TranslationSettings(BaseSettings):
    """Dedicated bilingual translation engine configuration (MiniMax / OpenAI-compatible)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    translation_enabled: bool = False
    translation_base_url: str = "https://api.minimax.chat/v1"
    translation_api_key: str = ""
    translation_model: str = "MiniMax-M2.5"
    translation_concurrency: int = 4
    translation_timeout_seconds: float = 45.0

    @property
    def is_ready(self) -> bool:
        """Return True when translation is enabled and an API key is configured."""
        return self.translation_enabled and bool(self.translation_api_key.strip())


intelligence_settings = IntelligenceSettings()
translation_settings = TranslationSettings()
