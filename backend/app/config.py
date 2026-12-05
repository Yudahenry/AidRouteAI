from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    groq_fallback_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_timeout_seconds: float = 20.0

    database_url: str = "postgresql://postgres:postgres@localhost:5432/aidroute"

    rate_limit_requests: int = 30
    rate_limit_window_seconds: int = 60

    dedup_similarity_threshold: float = 0.35
    p0_suggestion_similarity_threshold: float = 0.25

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
