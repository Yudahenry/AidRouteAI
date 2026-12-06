from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    openrouter_fallback_model: str = ""
    allowed_origins: str = "http://localhost:5173"
    dedup_threshold: float = 0.35  # tuned on data/calibration_set.json only, see eval/calibration_sweep.txt
    log_level: str = "INFO"
    rate_limit_per_min: int = 30
    data_dir: Path = REPO_ROOT / "data"
    migrations_dir: Path = REPO_ROOT / "database" / "migrations"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def llm_configured(self) -> bool:
        return bool(self.openrouter_api_key and self.openrouter_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
