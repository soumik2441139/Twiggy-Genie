"""Provider-independent schemas for Twiggy Genie multi-model orchestration."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelRole(StrEnum):
    FAST = "fast"  # Gemini 3.8 Flash
    REASONING = "reasoning"  # Kimi K3.1 Pro
    FALLBACK = "fallback"  # GPT-6 Luna


class ProviderKind(StrEnum):
    VERTEX_GEMINI = "vertex_gemini"
    GEMINI_API = "gemini_api"
    BEDROCK = "bedrock"
    OPENROUTER = "openrouter"
    MOONSHOT = "moonshot"
    OPENAI = "openai"
    MOCK = "mock"


class ReasoningEffort(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AgentState(StrEnum):
    IDLE = "IDLE"
    DISCOVERING = "DISCOVERING"
    CART_BUILDING = "CART_BUILDING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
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
    BUDGET_EXCEEDED = "budget_exceeded"
    UNKNOWN = "unknown"


class ProviderError(Exception):
    """Normalized, classified provider error that drives safe retry/fallback."""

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
        # Security, auth, policy, and budget errors NEVER trigger model fallback.
        if kind in {
            ErrorKind.AUTH_ERROR,
            ErrorKind.POLICY_REJECTED,
            ErrorKind.BUDGET_EXCEEDED,
        }:
            self.retryable = False
            self.allow_fallback = False
        else:
            self.retryable = retryable
            self.allow_fallback = allow_fallback


class ToolSpec(Schema):
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool = False


class ToolCall(Schema):
    call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    # Provider-scoped continuation metadata (e.g. Gemini thought_signature).
    # MUST NOT be forwarded to a different provider during cross-model fallback.
    origin_provider: ProviderKind | None = None
    continuation_meta: dict[str, Any] = Field(default_factory=dict)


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
    origin_provider: ProviderKind | None = None


class TokenUsage(Schema):
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class GenerationConfig(Schema):
    max_output_tokens: int = Field(default=512, ge=32, le=4096)
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    reasoning_effort: ReasoningEffort = ReasoningEffort.LOW
    thinking_budget_tokens: int | None = Field(default=None, ge=0, le=8192)
    enable_prompt_cache: bool = True
    timeout_seconds: float = Field(default=20.0, gt=1.0, le=60.0)


class ProviderResponse(Schema):
    provider: ProviderKind
    model_id: str
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    finish_reason: str = "stop"
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0


class StreamEvent(Schema):
    kind: Literal["text_delta", "tool_call", "usage", "done", "error"]
    text: str = ""
    tool_call: ToolCall | None = None
    usage: TokenUsage | None = None
    error: str | None = None


class ToolTrace(Schema):
    tool: str
    latency_ms: float
    is_error: bool
    error_code: str | None = None


class ModelCallTrace(Schema):
    role: ModelRole
    provider: ProviderKind
    model_id: str
    reasoning_effort: ReasoningEffort
    latency_ms: float
    usage: TokenUsage
    cost_usd: float
    fallback_used: bool = False
    error_kind: ErrorKind | None = None


class TurnTrace(Schema):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    route_role: ModelRole
    route_reason: str
    states: list[AgentState] = Field(default_factory=list)
    model_calls: list[ModelCallTrace] = Field(default_factory=list)
    tool_calls: list[ToolTrace] = Field(default_factory=list)
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    clarification_requested: bool = False
    checkout_confirmation_pending: bool = False


class AgentReply(Schema):
    text: str
    state: AgentState
    pending_confirmation_id: str | None = None
    requires_high_value_approval: bool = False
    trace: TurnTrace
