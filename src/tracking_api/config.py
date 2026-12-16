"""
Milestone: M4 - Configuration and Security
Author: Ashish Srivastava
Date: 2026-12-13

Loads and validates runtime configuration (`API_KEYS`, `COURIER_TIMEOUT_SECONDS`,
`WEBHOOK_SECRET`) from `.env` and OS environment variables. Centralizing settings
here avoids scattered `os.getenv()` calls and catches invalid config at startup.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from `.env` and OS environment variables.

    Read by `deps.py` (`parsed_api_keys`), `couriers.py` (`COURIER_TIMEOUT_SECONDS`),
    and `webhooks.py` (`WEBHOOK_SECRET`).
    """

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
        """Split comma-separated `API_KEYS` into a stripped list of valid keys.

        Called by `deps.py verify_api_key` on protected `/v1/*` requests so multiple
        rotated keys can be configured in one environment variable.
        """
        return [key.strip() for key in self.API_KEYS.split(",") if key.strip()]


# Single shared settings instance imported by deps.py, couriers.py, and webhooks.py
settings = Settings()
