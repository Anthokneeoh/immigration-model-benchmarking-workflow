from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Absolute path keeps backend config independent of the process working directory.
    # Pydantic settings gives process environment variables precedence over dotenv values.
    model_config = SettingsConfigDict(env_file=BACKEND_ENV_FILE, extra="ignore", hide_input_in_errors=True)
    app_name: str = "Immigration AI Evaluation Workbench API"
    environment: str = "development"
    api_token: str | None = None
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    openrouter_api_key: str | None = None
    novita_api_key: str | None = None
    request_timeout_seconds: float = Field(default=45, gt=0, le=180)
    provider_retries: int = Field(default=1, ge=0, le=2)
    max_input_chars: int = Field(default=20000, ge=100, le=100000)
    database_url: str | None = None
    supabase_url: str | None = None
    feedback_hmac_secret: str | None = None

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value)
        if parsed.scheme not in {"postgres", "postgresql", "postgresql+psycopg"} or not parsed.hostname:
            raise ValueError("DATABASE_URL must be a PostgreSQL connection URL")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
