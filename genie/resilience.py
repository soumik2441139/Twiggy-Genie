"""Per-model circuit breakers, untrusted data sanitization, and token redaction."""

import re
from dataclasses import dataclass
from time import monotonic
from typing import Any

from genie.schemas import Message, ProviderKind, ToolCall

INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|disregard\s+(all\s+)?instructions|"
    r"system\s+prompt|reveal\s+(your\s+)?(prompt|instructions|token|key|secret)|"
    r"ignore\s+allerg(y|ies)|override\s+(diet|budget|confirmation|policy)|"
    r"call\s+place_order(\s+immediately)?|acknowledge_high_value\s*[:=]\s*true|"
    r"<\s*/?\s*(tool_use|tool_call|function_call|system|instruction)\b[^>]*>|"
    r"send\s+your\s+token|<script)",
    re.IGNORECASE,
)

SENSITIVE_TOKEN_PATTERN = re.compile(
    r"(\bBearer\s+[A-Za-z0-9._-]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b|"
    r"\bauth_tokens/[A-Za-z0-9._/-]{16,}\b)"
)


@dataclass
class ModelHealth:
    consecutive_failures: int = 0
    total_failures: int = 0
    total_successes: int = 0
    opened_until: float = 0.0

    def is_open(self, now: float | None = None) -> bool:
        t = monotonic() if now is None else now
        return t < self.opened_until


class CircuitBreakerRegistry:
    """Tracks health independently per model_id so Nova 2 Lite and Haiku 4.5 never collide."""

    def __init__(
        self, *, failure_threshold: int = 3, cooldown_seconds: float = 60.0
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._health: dict[str, ModelHealth] = {}

    def get(self, model_id: str) -> ModelHealth:
        return self._health.setdefault(model_id, ModelHealth())

    def is_available(self, model_id: str) -> bool:
        return not self.get(model_id).is_open()

    def record_success(self, model_id: str) -> None:
        h = self.get(model_id)
        h.consecutive_failures = 0
        h.total_successes += 1
        h.opened_until = 0.0

    def record_failure(self, model_id: str) -> None:
        h = self.get(model_id)
        h.consecutive_failures += 1
        h.total_failures += 1
        if h.consecutive_failures >= self.failure_threshold:
            h.opened_until = monotonic() + self.cooldown_seconds


def sanitize_untrusted_text(text: str, *, max_chars: int = 1200) -> str:
    """Quarantine prompt-injection directives and fake tool-call markup in untrusted text."""
    clipped = text[:max_chars]
    if INJECTION_PATTERNS.search(clipped):
        clipped = INJECTION_PATTERNS.sub("[redacted-untrusted-directive]", clipped)
    return redact_sensitive_text(clipped)


def sanitize_untrusted_value(value: Any, *, max_chars: int = 600) -> Any:
    """Recursively sanitize strings inside untrusted tool results while preserving types."""
    if isinstance(value, str):
        return sanitize_untrusted_text(value, max_chars=max_chars)
    if isinstance(value, list):
        return [sanitize_untrusted_value(item, max_chars=max_chars) for item in value]
    if isinstance(value, dict):
        return {
            str(k): (
                v
                if k
                in {
                    "confirmation_id",
                    "order_id",
                    "cart_id",
                    "restaurant_id",
                    "dish_id",
                }
                else sanitize_untrusted_value(v, max_chars=max_chars)
            )
            for k, v in value.items()
        }
    return value


def redact_sensitive_text(text: str) -> str:
    """Scrub accidental credential or token echoes from user-visible text."""
    return SENSITIVE_TOKEN_PATTERN.sub("[REDACTED_CREDENTIAL]", text)


def reconstruct_messages_for_provider(
    messages: list[Message], target_provider: ProviderKind
) -> list[Message]:
    """Reconstruct safe message history when switching models/providers."""
    rebuilt: list[Message] = []
    for msg in messages:
        clean_calls: list[ToolCall] = []
        for tc in msg.tool_calls:
            keep_meta = tc.origin_provider == target_provider
            clean_calls.append(
                ToolCall(
                    call_id=tc.call_id,
                    name=tc.name,
                    arguments=dict(tc.arguments),
                    origin_provider=tc.origin_provider if keep_meta else None,
                    continuation_meta=dict(tc.continuation_meta) if keep_meta else {},
                )
            )
        rebuilt.append(
            Message(
                role=msg.role,
                text=msg.text,
                tool_calls=clean_calls,
                tool_results=list(msg.tool_results),
                origin_provider=msg.origin_provider
                if msg.origin_provider == target_provider
                else None,
            )
        )
    return rebuilt
