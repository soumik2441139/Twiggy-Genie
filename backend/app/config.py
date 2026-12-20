from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: Literal["development", "test", "staging", "production"] = "development"
    database_url: SecretStr
    database_pool_size: int = Field(default=5, ge=1, le=20)
    trusted_hosts: list[str] = ["localhost", "127.0.0.1", "testserver"]
    allowed_origins: list[str] = []
    eval_enabled: bool = False
    eval_per_minute: int = Field(default=30, ge=1, le=1000)
    eval_global_per_minute: int = Field(default=120, ge=1, le=1000)
    eval_token_seconds: int = Field(default=3600, ge=300, le=86400)
    access_token_seconds: int = Field(default=900, ge=60, le=3600)
    refresh_token_seconds: int = Field(default=2_592_000, ge=300, le=7_776_000)
    confirmation_seconds: int = Field(default=300, ge=30, le=900)
    simulator_enabled: bool = True
    simulator_poll_seconds: float = Field(default=2, ge=0.1, le=120)
    simulator_step_seconds: int = Field(default=30, ge=1, le=3600)
    delivery_kmh: float = Field(default=20, gt=0, le=100)
    otlp_endpoint: str | None = None

    @model_validator(mode="after")
    def validate_boundary(self) -> "Settings":
        url = self.database_url.get_secret_value()
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError("A postgresql+psycopg DSN is required")
        if self.environment in {"staging", "production"}:
            if "sslmode=verify-full" not in url.split("?", 1)[-1].split("&"):
                raise ValueError("Hosted PostgreSQL requires sslmode=verify-full")
            if not self.trusted_hosts or any(
                "*" in host for host in self.trusted_hosts
            ):
                raise ValueError("Hosted service requires explicit trusted hosts")
        return self
