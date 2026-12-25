"""Provider-independent schemas for Twiggy Genie orchestration and streaming."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelRole(StrEnum):
    PRIMARY = "primary"  # Amazon Nova 2 Lite (Amazon Bedrock)
    SECONDARY = "secondary"  # Gemini 4 Neon (Gemini Developer API; Haiku rollback only)


class ProviderKind(StrEnum):
    BEDROCK = "bedrock"
    GEMINI = "gemini"
    GEMINI_LIVE = "gemini_live"
    MOCK = "mock"


class AgentState(StrEnum):
    IDLE = "IDLE"
    DISCOVERING = "DISCOVERING"
    CART_BUILDING = "CART_BUILDING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    AWAITING_HIGH_VALUE_CONFIRMATION = "AWAITING_HIGH_VALUE_CONFIRMATION"
    PLACING = "PLACING"
    TRACKING = "TRACKING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ErrorKind(StrEnum):
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    OUTAGE = "outage"
    INVALID_OUTPUT = "invalid_output"
    AUTH_ERROR = "auth_error"
    POLICY_REJECTED = "policy_rejected"
    UNKNOWN = "unknown"


class ProviderError(Exception):
    """Normalized, classified provider error that drives safe retry and recovery."""

    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        provider: ProviderKind,
        model_id: str,
        status_code: int | None = None,
        retryable: bool = False,
        allow_fallback: bool = False,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.provider = provider
        self.model_id = model_id
        self.status_code = status_code
        # Security, auth, and policy errors NEVER trigger model fallback.
        if kind in {ErrorKind.AUTH_ERROR, ErrorKind.POLICY_REJECTED}:
            self.retryable = False
            self.allow_fallback = False
        else:
            self.retryable = retryable
            self.allow_fallback = allow_fallback


class SessionConstraints(Schema):
    """Structured conversational constraints captured from LLM tool arguments.

    Persisted into backend carts.constraints on add_to_cart so multi-turn edits
    cannot silently drop conversational restrictions.
    """

    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    allergens: list[str] = Field(default_factory=list)
    max_budget: float | None = Field(default=None, ge=0)
    max_eta_minutes: int | None = Field(default=None, ge=1, le=360)
    spice: Literal["mild", "medium", "hot"] | None = None
    max_spice_level: int | None = Field(default=None, ge=0, le=5)

    def to_mcp_constraints(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.diet is not None:
            out["diet"] = self.diet
        if self.allergens:
            out["allergens"] = list(self.allergens)
        if self.max_budget is not None:
            out["max_budget"] = self.max_budget
        if self.max_eta_minutes is not None:
            out["max_eta_minutes"] = self.max_eta_minutes
        if self.spice is not None:
            out["spice"] = self.spice
        if self.max_spice_level is not None:
            out["max_spice_level"] = self.max_spice_level
        return out


class ToolSpec(Schema):
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool = False


class ToolCall(Schema):
    call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    # Opaque base64-encoded Gemini thought signature (never fabricated, never logged, ignored by Bedrock).
    thought_signature: str | None = Field(default=None, repr=False)


class ToolResult(Schema):
    call_id: str
    name: str
    is_error: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class Message(Schema):
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)


class TokenUsage(Schema):
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class GenerationConfig(Schema):
    max_output_tokens: int = Field(default=512, ge=32, le=4096)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    timeout_seconds: float = Field(default=20.0, gt=0.5, le=60.0)


class ProviderResponse(Schema):
    provider: ProviderKind
    model_id: str
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    finish_reason: str = "end_turn"
    latency_ms: float = 0.0


class ProviderStreamChunk(Schema):
    kind: Literal["text_delta", "complete"]
    text_delta: str = ""
    response: ProviderResponse | None = None


class PendingPreviewBinding(Schema):
    """Deterministic checkout preview binding immune to LLM manipulation."""

    user_id: str
    confirmation_id: str = Field(repr=False)
    cart_id: str
    cart_version: int
    profile_version: int | None = None
    total_minor: int
    snapshot_digest: str
    expires_at: datetime
    requires_high_value_approval: bool
    preview_turn_index: int
    standard_approved_at_turn: int | None = None
    high_value_approved_at_turn: int | None = None

    def is_expired(self, now: datetime | None = None) -> bool:
        return (now or datetime.now(UTC)) >= self.expires_at

    @property
    def is_ready_to_place(self) -> bool:
        if self.standard_approved_at_turn is None:
            return False
        if self.requires_high_value_approval:
            return (
                self.high_value_approved_at_turn is not None
                and self.high_value_approved_at_turn > self.standard_approved_at_turn
            )
        return True


class ToolTrace(Schema):
    tool: str
    operation_label: str = ""
    latency_ms: float
    is_error: bool
    error_code: str | None = None


class ModelCallTrace(Schema):
    role: ModelRole
    provider: ProviderKind
    model_id: str
    latency_ms: float
    ttft_ms: float | None = None
    usage: TokenUsage
    fallback_used: bool = False
    fallback_reason: str | None = None
    error_kind: ErrorKind | None = None


class TurnTrace(Schema):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    route_role: ModelRole
    route_reason: str
    states: list[AgentState] = Field(default_factory=list)
    model_calls: list[ModelCallTrace] = Field(default_factory=list)
    tool_calls: list[ToolTrace] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_latency_ms: float = 0.0
    clarification_requested: bool = False
    checkout_confirmation_pending: bool = False
    high_value_confirmation_pending: bool = False


class AgentReply(Schema):
    text: str
    state: AgentState
    pending_confirmation_id: str | None = None
    requires_high_value_approval: bool = False
    placed_order_id: str | None = None
    cart: dict[str, Any] | None = None
    ignored: bool = False
    trace: TurnTrace


class AgentStreamEvent(Schema):
    """Incremental server-sent event emitted during real streaming Genie execution."""

    event: Literal[
        "turn_started",
        "text_delta",
        "tool_started",
        "tool_completed",
        "cart_updated",
        "confirmation_required",
        "turn_completed",
        "turn_error",
    ]
    data: dict[str, Any] = Field(default_factory=dict)
