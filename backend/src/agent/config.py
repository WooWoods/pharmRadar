from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Guardrails for the table-building agent, loaded from .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    agent_max_steps: int = 12
    agent_wall_clock_seconds: float = 120.0
    agent_max_rework: int = 2
    agent_max_rows: int = 200
    agent_max_artifacts: int = 6
    agent_temperature: float = 0.2


agent_settings = AgentSettings()
