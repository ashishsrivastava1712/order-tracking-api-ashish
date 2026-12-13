"""
Milestone: M4 - Configuration and Security
Author: Ashish Srivastava
Date: 2026-12-13

Loads and validates runtime configuration from `.env` and environment variables
using Pydantic `BaseSettings` (`API_KEYS`, `COURIER_TIMEOUT_SECONDS`, `WEBHOOK_SECRET`).
Keeping configuration here avoids scattered `os.getenv()` calls across modules.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from `.env` and OS environment variables."""

    API_KEYS: str = "key-123"
    COURIER_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0)
    WEBHOOK_SECRET: str = "development-secret"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def parsed_api_keys(self) -> list[str]:
        """Split comma-separated `API_KEYS` into a clean list for `verify_api_key`."""
        return [key.strip() for key in self.API_KEYS.split(",") if key.strip()]


# Single shared settings instance imported by deps.py, couriers.py, and webhooks.py.
settings = Settings()
