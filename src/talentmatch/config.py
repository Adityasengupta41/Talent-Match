"""Settings, read from environment variables or the `.env` file in the project root."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS = 384
# fastembed defaults to the system temp folder, which Windows may empty at any time.
EMBEDDING_CACHE_DIR = PROJECT_ROOT / ".cache" / "fastembed"


class SettingsError(Exception):
    """A setting is missing or invalid. The message names the variable, never its value."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    supabase_url: str
    supabase_anon_key: SecretStr
    supabase_service_role_key: SecretStr
    groq_api_key: SecretStr
    groq_model: str
    demo_recruiter_password: SecretStr | None = None
    demo_candidate_password: SecretStr | None = None

    @field_validator("supabase_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    """Load the settings once per process."""
    try:
        return Settings()
    except ValidationError as error:
        problems = [
            f"{str(item['loc'][0]).upper()} "
            f"({'missing' if item['type'] == 'missing' else item['msg']})"
            for item in error.errors(include_input=False)
        ]
        raise SettingsError(f"Check these settings in .env: {', '.join(problems)}") from None
