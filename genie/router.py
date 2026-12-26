"""Minimal cross-provider model routing: Amazon Nova 2 Lite (primary) + Gemini 4 Neon (secondary)."""

from genie.resilience import CircuitBreakerRegistry
from genie.schemas import ErrorKind, ModelRole, ProviderError


def select_model_role(
    *,
    breakers: CircuitBreakerRegistry,
    role_models: dict[ModelRole, str],
    prior_tool_errors: int = 0,
    ambiguous_candidates: bool = False,
) -> tuple[ModelRole, str]:
    """Select primary Nova 2 Lite, escalating to configured secondary only on recovery or open circuit."""
    sec_model = role_models.get(ModelRole.SECONDARY)
    needs_secondary = prior_tool_errors >= 2 or (
        prior_tool_errors >= 1 and ambiguous_candidates
    )
    if needs_secondary and sec_model and breakers.is_available(sec_model):
        return ModelRole.SECONDARY, "tool_recovery"

    primary_model = role_models.get(ModelRole.PRIMARY)
    if primary_model and breakers.is_available(primary_model):
        return ModelRole.PRIMARY, f"primary_{primary_model}"

    if sec_model and breakers.is_available(sec_model):
        return ModelRole.SECONDARY, "primary_circuit_open"

    return ModelRole.PRIMARY, "primary_degraded_no_secondary"


def can_fallback_to_secondary(
    *,
    error: ProviderError,
    current_role: ModelRole,
    breakers: CircuitBreakerRegistry,
    role_models: dict[ModelRole, str],
) -> bool:
    """Allow bounded fallback to secondary only for recoverable errors when secondary is healthy."""
    if current_role == ModelRole.SECONDARY or not error.allow_fallback:
        return False
    if error.kind in {ErrorKind.AUTH_ERROR, ErrorKind.POLICY_REJECTED}:
        return False
    sec_model = role_models.get(ModelRole.SECONDARY)
    return sec_model is not None and breakers.is_available(sec_model)
