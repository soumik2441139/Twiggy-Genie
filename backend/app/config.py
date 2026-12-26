from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"), extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "staging", "production"] = "development"
    database_url: SecretStr
    database_pool_size: int = Field(default=5, ge=1, le=20)
    trusted_hosts: list[str] = ["localhost", "127.0.0.1", "testserver"]
    allowed_origins: list[str] = []
    public_base_url: str | None = None
    oauth_signing_secret: SecretStr | None = None
    eval_enabled: bool = False
    eval_per_minute: int = Field(default=30, ge=1, le=1000)
    eval_global_per_minute: int = Field(default=120, ge=1, le=1000)
    eval_token_seconds: int = Field(default=3600, ge=300, le=86400)
    access_token_seconds: int = Field(default=900, ge=60, le=3600)
    refresh_token_seconds: int = Field(default=2_592_000, ge=300, le=7_776_000)
    confirmation_seconds: int = Field(default=300, ge=30, le=900)
    simulator_enabled: bool = True
    simulator_on_demand: bool = False
    simulator_poll_seconds: float = Field(default=2, ge=0.1, le=120)
    simulator_step_seconds: int = Field(default=30, ge=1, le=3600)
    delivery_kmh: float = Field(default=20, gt=0, le=100)

    @model_validator(mode="after")
    def validate_boundary(self) -> "Settings":
        url = self.database_url.get_secret_value()
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError("A postgresql+psycopg DSN is required")
        try:
            query = make_url(url).normalized_query
        except (ArgumentError, ValueError):
            raise ValueError("Invalid PostgreSQL DSN") from None
        if any("*" in origin for origin in self.allowed_origins):
            raise ValueError("Configure exact allowed origins")
        if self.environment in {"staging", "production"}:
            if query.get("sslmode") != ("verify-full",):
                raise ValueError("Hosted PostgreSQL requires sslmode=verify-full")
            if not self.trusted_hosts or any(
                "*" in host for host in self.trusted_hosts
            ):
                raise ValueError("Hosted service requires explicit trusted hosts")
        return self
