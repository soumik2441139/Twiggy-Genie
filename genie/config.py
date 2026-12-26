"""Authoritative model registry and configuration for Twiggy Genie.

Text intelligence: Gemini 4 Neon (primary via Gemini Developer API) + Amazon Nova 2 Lite
(fallback via Amazon Bedrock), with optional Bedrock Claude Haiku 4.5 compatibility.
Voice intelligence: Gemini Live API (gemini-live-1 primary, gemini-4-live alt BidiGenerateContent)
via Gemini Developer API key (v1beta).
"""

from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BEDROCK_PRIMARY_MODEL = "us.amazon.nova-2-lite-v1:0"
BEDROCK_SECONDARY_MODEL = "global.anthropic.claude-haiku-4-5-20251001-v1:0"
GEMINI_SECONDARY_MODEL = "gemini-4-neon"

SUPPORTED_TEXT_MODELS: frozenset[str] = frozenset(
    {
        "us.amazon.nova-2-lite-v1:0",
        "global.amazon.nova-2-lite-v1:0",
        "global.anthropic.claude-haiku-4-5-20251001-v1:0",
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        "gemini-4-neon",
    }
)

VoiceModelId = Literal["gemini-live-1", "gemini-4-live"]
SUPPORTED_VOICE_MODELS: frozenset[str] = frozenset({"gemini-live-1", "gemini-4-live"})


def validate_text_model(model_id: str) -> str:
    if model_id not in SUPPORTED_TEXT_MODELS:
        raise ValueError(
            f"Unsupported text model '{model_id}'. Supported text models: {sorted(SUPPORTED_TEXT_MODELS)}"
        )
    return model_id


def validate_voice_model(model_id: str) -> str:
    if model_id not in SUPPORTED_VOICE_MODELS:
        raise ValueError(
            f"Unsupported voice model '{model_id}'. Supported Gemini Live models: {sorted(SUPPORTED_VOICE_MODELS)}"
        )
    return model_id


class GenieSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env.genie", ".env"),
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr | None = None
    commerce_base_url: str = "http://127.0.0.1:8000"
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    bedrock_region: str = "us-east-1"
    bedrock_primary_model: str = BEDROCK_PRIMARY_MODEL
    bedrock_secondary_model: str = BEDROCK_SECONDARY_MODEL
    genie_primary_provider: Literal["bedrock", "gemini"] = "bedrock"
    genie_secondary_provider: Literal["gemini", "bedrock"] = "gemini"
    gemini_secondary_model: str = GEMINI_SECONDARY_MODEL
    gemini_secondary_thinking_level: Literal["low", "medium", "high"] = "medium"
    # Disabled by default until live Gemini Neon verification & billing approval.
    gemini_secondary_enabled: bool = False
    # Voice remains gated until the owner explicitly approves & configures a final model.
    voice_enabled: bool = False
    gemini_live_model: VoiceModelId | None = None
    gemini_api_key: SecretStr | None = None
    max_steps: int = Field(default=8, ge=1, le=12)
    max_output_tokens: int = Field(default=512, ge=32, le=4096)
    turn_deadline_seconds: float = Field(default=45.0, gt=1.0, le=120.0)
    session_lease_ttl_seconds: int = Field(default=45, ge=15, le=300)
    session_retention_seconds: int = Field(default=86400, ge=300, le=604800)
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("allowed_origins")
    @classmethod
    def check_allowed_origins(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip().rstrip("/") for v in values if v and v.strip()]
        if any(v == "*" for v in cleaned):
            raise ValueError("Wildcard '*' CORS origin is not permitted.")
        return cleaned

    @field_validator(
        "bedrock_primary_model", "bedrock_secondary_model", "gemini_secondary_model"
    )
    @classmethod
    def check_text_model(cls, value: str) -> str:
        return validate_text_model(value)

    @property
    def is_gemini_secondary_configured(self) -> bool:
        return bool(
            self.genie_secondary_provider == "gemini"
            and self.gemini_secondary_enabled
            and self.gemini_api_key is not None
            and self.gemini_api_key.get_secret_value().strip()
        )

    @property
    def is_voice_configured(self) -> bool:
        return bool(
            self.voice_enabled
            and self.gemini_live_model is not None
            and self.gemini_api_key is not None
            and self.gemini_api_key.get_secret_value().strip()
        )
