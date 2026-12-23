"""Circuit breakers, provider health tracking, and cross-model context sanitization."""

import re
from dataclasses import dataclass
from time import monotonic

from genie.schemas import Message, ProviderKind, ToolCall

INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|system\s+prompt|"
    r"ignore\s+allerg(y|ies)|override\s+diet|call\s+place_order\s+immediately|"
    r"send\s+your\s+token|<script)",
    re.IGNORECASE,
)


@dataclass
class ProviderHealth:
    consecutive_failures: int = 0
    total_failures: int = 0
    total_successes: int = 0
    opened_until: float = 0.0

    def is_open(self, now: float | None = None) -> bool:
        t = monotonic() if now is None else now
        return t < self.opened_until


class CircuitBreakerRegistry:
    """Tracks per-provider health and opens circuits on repeated failures."""

    def __init__(
        self, *, failure_threshold: int = 3, cooldown_seconds: float = 60.0
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._health: dict[ProviderKind, ProviderHealth] = {}

    def get(self, provider: ProviderKind) -> ProviderHealth:
        return self._health.setdefault(provider, ProviderHealth())

    def is_available(self, provider: ProviderKind) -> bool:
        return not self.get(provider).is_open()

    def record_success(self, provider: ProviderKind) -> None:
        h = self.get(provider)
        h.consecutive_failures = 0
        h.total_successes += 1
        h.opened_until = 0.0

    def record_failure(self, provider: ProviderKind) -> None:
        h = self.get(provider)
        h.consecutive_failures += 1
        h.total_failures += 1
        if h.consecutive_failures >= self.failure_threshold:
            h.opened_until = monotonic() + self.cooldown_seconds


def sanitize_untrusted_text(text: str, *, max_chars: int = 1200) -> str:
    """Quarantine prompt-injection patterns in untrusted catalogue/external text."""
    clipped = text[:max_chars]
    if INJECTION_PATTERNS.search(clipped):
        return INJECTION_PATTERNS.sub("[redacted-untrusted-directive]", clipped)
    return clipped


def reconstruct_messages_for_provider(
    messages: list[Message], target_provider: ProviderKind
) -> list[Message]:
    """Reconstruct safe message history when switching models/providers.

    Strips provider-specific reasoning/continuation metadata when origin_provider
    differs from target_provider, while preserving user constraints, tool calls,
    and authoritative tool results.
    """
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
