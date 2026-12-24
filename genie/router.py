"""Deterministic Bedrock text router: Amazon Nova 2 Lite (primary) + Claude Haiku 4.5 (secondary)."""

from dataclasses import dataclass

from genie.resilience import CircuitBreakerRegistry
from genie.schemas import ErrorKind, ModelRole, ProviderError


@dataclass(frozen=True)
class RouteDecision:
    role: ModelRole
    reason: str


class ModelRouter:
    """Routes standard steps to Nova 2 Lite and multi-error/ambiguous recovery to Claude Haiku 4.5."""

    def __init__(
        self,
        breakers: CircuitBreakerRegistry,
        role_models: dict[ModelRole, str],
    ) -> None:
        self.breakers = breakers
        self.role_models = role_models

    def select_role(
        self,
        *,
        prior_tool_errors: int = 0,
        ambiguous_candidates: bool = False,
    ) -> RouteDecision:
        needs_secondary = prior_tool_errors >= 2 or (
            prior_tool_errors >= 1 and ambiguous_candidates
        )
        sec_model = self.role_models.get(ModelRole.SECONDARY)
        if needs_secondary and sec_model and self.breakers.is_available(sec_model):
            return RouteDecision(
                role=ModelRole.SECONDARY,
                reason="difficult_tool_calling_recovery",
            )

        primary_model = self.role_models.get(ModelRole.PRIMARY)
        if primary_model and self.breakers.is_available(primary_model):
            return RouteDecision(
                role=ModelRole.PRIMARY,
                reason="standard_bedrock_nova_2_lite",
            )

        if sec_model and self.breakers.is_available(sec_model):
            return RouteDecision(
                role=ModelRole.SECONDARY,
                reason="primary_circuit_open",
            )

        return RouteDecision(
            role=ModelRole.PRIMARY,
            reason="primary_default",
        )

    def can_fallback(self, error: ProviderError, current_role: ModelRole) -> bool:
        """Allow secondary fallback only for recoverable provider/output failures."""
        if current_role == ModelRole.SECONDARY:
            return False
        if not error.allow_fallback:
            return False
        if error.kind in {ErrorKind.AUTH_ERROR, ErrorKind.POLICY_REJECTED}:
            return False
        sec_model = self.role_models.get(ModelRole.SECONDARY)
        return sec_model is not None and self.breakers.is_available(sec_model)
