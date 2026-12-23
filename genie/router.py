"""Deterministic Bedrock text router: Amazon Nova 2 Lite (primary) + Claude Haiku 4.5 (secondary)."""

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


@dataclass(frozen=True)
class RouteDecision:
    role: ModelRole
    reasoning_effort: ReasoningEffort
    reason: str


class ModelRouter:
    """Routes normal turns to Nova 2 Lite and difficult tool-recovery/failures to Claude Haiku 4.5."""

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
        _ = (user_text, state)
        # Escalate to secondary (Claude Haiku 4.5) only for difficult tool-calling recovery.
        needs_secondary = prior_tool_errors >= 2 or (
            prior_tool_errors >= 1 and ambiguous_candidates
        )
        if needs_secondary and ModelRole.SECONDARY in self.role_providers:
            sec_provider = self.role_providers[ModelRole.SECONDARY]
            if self.breakers.is_available(sec_provider):
                return RouteDecision(
                    role=ModelRole.SECONDARY,
                    reasoning_effort=ReasoningEffort.MEDIUM,
                    reason="difficult_tool_calling_recovery",
                )

        primary_provider = self.role_providers.get(ModelRole.PRIMARY)
        if primary_provider and self.breakers.is_available(primary_provider):
            return RouteDecision(
                role=ModelRole.PRIMARY,
                reasoning_effort=ReasoningEffort.LOW,
                reason="standard_bedrock_nova_2_lite",
            )

        if ModelRole.SECONDARY in self.role_providers:
            return RouteDecision(
                role=ModelRole.SECONDARY,
                reasoning_effort=ReasoningEffort.LOW,
                reason="primary_circuit_open",
            )

        return RouteDecision(
            role=ModelRole.PRIMARY,
            reasoning_effort=ReasoningEffort.LOW,
            reason="primary_only_configured",
        )

    def can_fallback(self, error: ProviderError, current_role: ModelRole) -> bool:
        """Allow secondary fallback only for recoverable provider/output failures."""
        if current_role == ModelRole.SECONDARY:
            return False
        if not error.allow_fallback:
            return False
        if error.kind in {ErrorKind.AUTH_ERROR, ErrorKind.POLICY_REJECTED}:
            return False
        sec_provider = self.role_providers.get(ModelRole.SECONDARY)
        return sec_provider is not None and self.breakers.is_available(sec_provider)
