"""Deterministic model router: Gemini 3.8 Flash (fast), Kimi K3.1 Pro (reasoning), GPT-6 Luna (fallback)."""

import re
from dataclasses import dataclass

from genie.resilience import CircuitBreakerRegistry
from genie.schemas import (
    AgentState,
    ErrorKind,
    ModelRole,
    ProviderError,
    ProviderKind,
    ReasoningEffort,
)

COMPLEX_KEYWORDS = re.compile(
    r"\b(compare|versus|vs\.?|cheapest\s+and|conflict|instead\s+of|alternative|"
    r"substitute|group\s+order|split|half\s+.*half|both\s+.*and|"
    r"plan\s+a\s+meal|combo|multiple\s+restaurants|under\s+.*\s+and\s+.*\s+minutes)\b",
    re.IGNORECASE,
)
CONSTRAINT_SIGNALS = re.compile(
    r"\b(veg|vegetarian|jain|egg|eggetarian|non-?veg|peanut|nut|dairy|milk|gluten|soy|"
    r"allerg|mild|medium|spicy|hot|under\s*[₹rs.]*\s*\d+|budget|\d+\s*min|eta|rating)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteDecision:
    role: ModelRole
    reasoning_effort: ReasoningEffort
    thinking_budget_tokens: int | None
    reason: str


class ModelRouter:
    """Routes requests deterministically based on complexity, state, and circuit health."""

    def __init__(
        self,
        breakers: CircuitBreakerRegistry,
        role_providers: dict[ModelRole, ProviderKind],
    ) -> None:
        self.breakers = breakers
        self.role_providers = role_providers

    def select_primary(
        self,
        user_text: str,
        *,
        state: AgentState,
        prior_tool_errors: int = 0,
        ambiguous_candidates: bool = False,
    ) -> RouteDecision:
        constraint_hits = len(CONSTRAINT_SIGNALS.findall(user_text))
        is_complex = (
            bool(COMPLEX_KEYWORDS.search(user_text))
            or constraint_hits >= 3
            or prior_tool_errors >= 1
            or ambiguous_candidates
            or len(user_text) > 220
        )

        if is_complex:
            desired = ModelRole.REASONING
            # Start Kimi K3.1 Pro at low reasoning effort; raise only on prior errors/ambiguity.
            effort = (
                ReasoningEffort.MEDIUM
                if (prior_tool_errors >= 1 or ambiguous_candidates)
                else ReasoningEffort.LOW
            )
            reason = (
                "complex_multi_constraint_or_recovery"
                if constraint_hits >= 3 or prior_tool_errors >= 1
                else "complex_comparison_or_ambiguity"
            )
            thinking = None
        else:
            desired = ModelRole.FAST
            effort = ReasoningEffort.LOW
            thinking = 256 if state in {AgentState.IDLE, AgentState.DISCOVERING} else 0
            reason = "ordinary_commerce_request"

        desired_provider = self.role_providers.get(desired)
        if desired_provider and self.breakers.is_available(desired_provider):
            return RouteDecision(
                role=desired,
                reasoning_effort=effort,
                thinking_budget_tokens=thinking,
                reason=reason,
            )

        # If primary provider circuit is open, fail over to GPT-6 Luna (fallback).
        fallback_provider = self.role_providers.get(ModelRole.FALLBACK)
        if fallback_provider and self.breakers.is_available(fallback_provider):
            return RouteDecision(
                role=ModelRole.FALLBACK,
                reasoning_effort=ReasoningEffort.LOW,
                thinking_budget_tokens=None,
                reason=f"circuit_open_for_{desired.value}",
            )

        return RouteDecision(
            role=desired,
            reasoning_effort=effort,
            thinking_budget_tokens=thinking,
            reason=f"{reason}_no_healthy_fallback",
        )

    def can_fallback(self, error: ProviderError, current_role: ModelRole) -> bool:
        """Only allow GPT-6 Luna fallback for recoverable provider/output failures."""
        if current_role == ModelRole.FALLBACK:
            return False
        if not error.allow_fallback:
            return False
        if error.kind in {
            ErrorKind.AUTH_ERROR,
            ErrorKind.POLICY_REJECTED,
            ErrorKind.BUDGET_EXCEEDED,
        }:
            return False
        fallback_provider = self.role_providers.get(ModelRole.FALLBACK)
        return fallback_provider is not None and self.breakers.is_available(
            fallback_provider
        )
