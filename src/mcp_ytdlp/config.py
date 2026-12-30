"""Configuration loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # yt-dlp output
    output_directory: str = "/data"
    cleanup_retention_days: int = 7
    video_filename_format: str | None = None
    # Hard cap per yt-dlp subprocess (metadata and download each).
    download_timeout_seconds: int = 1800
    # Server-wide cookies (Netscape format), kept outside the backed-up output dir.
    # Used for every download when the file exists; empty string disables it.
    ytdlp_cookies_file: str = "/run/secrets/yt-cookies.txt"

    # Where clients reach this server directly, e.g. http://10.0.0.5:8718. Results then carry
    # a `fetch_url` to the file; empty = no link.
    files_base_url: str = ""

    # Server transport
    transport: Literal["stdio", "http"] = "http"
    host: str = "127.0.0.1"
    port: int = 8000

    # Bearer token auth for MCP Portal
    mcp_api_key: SecretStr = SecretStr("")

    model_config = {"env_prefix": "", "case_sensitive": False}

    @field_validator("cleanup_retention_days")
    @classmethod
    def validate_retention(cls, v: int) -> int:
        if v < 1:
            raise ValueError("CLEANUP_RETENTION_DAYS must be >= 1")
        return v

    @model_validator(mode="after")
    def require_api_key_for_http(self) -> Settings:
        if self.transport == "http" and not self.mcp_api_key.get_secret_value():
            raise ValueError(
                "MCP_API_KEY is required when TRANSPORT=http. "
                "Refusing to start an unauthenticated server."
            )
        return self


settings = Settings()
