"""Configurable multi-provider token pricing and hard application-level cost caps."""

from datetime import UTC, date, datetime

from pydantic import Field

from genie.schemas import ErrorKind, ProviderError, ProviderKind, Schema, TokenUsage


class ModelPricing(Schema):
    """Per-1M-token USD pricing with optional post-introductory schedule."""

    model_id: str
    provider: ProviderKind
    input_per_1m: float = Field(ge=0.0)
    output_per_1m: float = Field(ge=0.0)
    reasoning_per_1m: float | None = Field(default=None, ge=0.0)
    cache_read_per_1m: float = Field(default=0.0, ge=0.0)
    cache_write_per_1m: float = Field(default=0.0, ge=0.0)
    # Gemini 3.8 Flash introductory pricing expires 2026-12-31.
    intro_expires_on: date | None = None
    post_intro_input_per_1m: float | None = Field(default=None, ge=0.0)
    post_intro_output_per_1m: float | None = Field(default=None, ge=0.0)
    post_intro_cache_read_per_1m: float | None = Field(default=None, ge=0.0)

    def effective_rates(
        self, today: date | None = None
    ) -> tuple[float, float, float, float, float]:
        current = today or datetime.now(UTC).date()
        expired = self.intro_expires_on is not None and current > self.intro_expires_on
        in_rate = (
            self.post_intro_input_per_1m
            if expired and self.post_intro_input_per_1m is not None
            else self.input_per_1m
        )
        out_rate = (
            self.post_intro_output_per_1m
            if expired and self.post_intro_output_per_1m is not None
            else self.output_per_1m
        )
        reason_rate = (
            self.reasoning_per_1m if self.reasoning_per_1m is not None else out_rate
        )
        cache_read = (
            self.post_intro_cache_read_per_1m
            if expired and self.post_intro_cache_read_per_1m is not None
            else self.cache_read_per_1m
        )
        return in_rate, out_rate, reason_rate, cache_read, self.cache_write_per_1m

    def estimate_usd(self, usage: TokenUsage, today: date | None = None) -> float:
        in_r, out_r, reason_r, cr_r, cw_r = self.effective_rates(today)
        cost = (
            (usage.input_tokens * in_r)
            + (usage.output_tokens * out_r)
            + (usage.reasoning_tokens * reason_r)
            + (usage.cache_read_tokens * cr_r)
            + (usage.cache_write_tokens * cw_r)
        ) / 1_000_000.0
        return round(cost, 8)


def default_pricing_table() -> dict[str, ModelPricing]:
    """Verified December 2026 rates (configurable via overrides)."""
    entries = [
        # Text primary: Amazon Nova 2 Lite (Bedrock us-east-1, verified AVAILABLE)
        ModelPricing(
            model_id="us.amazon.nova-2-lite-v1:0",
            provider=ProviderKind.BEDROCK,
            input_per_1m=0.33,
            output_per_1m=2.75,
            reasoning_per_1m=2.75,
            cache_read_per_1m=0.0825,
            cache_write_per_1m=0.0,
        ),
        ModelPricing(
            model_id="global.amazon.nova-2-lite-v1:0",
            provider=ProviderKind.BEDROCK,
            input_per_1m=0.30,
            output_per_1m=2.50,
            reasoning_per_1m=2.50,
            cache_read_per_1m=0.075,
            cache_write_per_1m=0.0,
        ),
        # Text secondary/recovery: Anthropic Claude Haiku 4.5 (Bedrock Global / US Geo)
        ModelPricing(
            model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0",
            provider=ProviderKind.BEDROCK,
            input_per_1m=1.00,
            output_per_1m=5.00,
            reasoning_per_1m=5.00,
            cache_read_per_1m=0.10,
            cache_write_per_1m=1.25,
        ),
        ModelPricing(
            model_id="us.anthropic.claude-haiku-4-5-20251001-v1:0",
            provider=ProviderKind.BEDROCK,
            input_per_1m=1.10,
            output_per_1m=5.50,
            reasoning_per_1m=5.50,
            cache_read_per_1m=0.11,
            cache_write_per_1m=1.375,
        ),
        # Voice candidates: Gemini Live API (configurable; subject to GCP credit verification)
        ModelPricing(
            model_id="gemini-live-1",
            provider=ProviderKind.GEMINI_API,
            input_per_1m=0.75,
            output_per_1m=3.75,
            reasoning_per_1m=3.75,
            cache_read_per_1m=0.075,
        ),
        ModelPricing(
            model_id="gemini-4-live",
            provider=ProviderKind.GEMINI_API,
            input_per_1m=0.75,
            output_per_1m=3.75,
            reasoning_per_1m=3.75,
            cache_read_per_1m=0.075,
        ),
        ModelPricing(
            model_id="gemini-live-duplex-1",
            provider=ProviderKind.GEMINI_API,
            input_per_1m=1.00,
            output_per_1m=5.00,
            reasoning_per_1m=5.00,
            cache_read_per_1m=0.10,
        ),
        # Gemini 3.8 Flash — Vertex AI / Gemini API (intro rate valid through 2026-12-31)
        ModelPricing(
            model_id="gemini-3.8-flash",
            provider=ProviderKind.VERTEX_GEMINI,
            input_per_1m=0.75,
            output_per_1m=3.75,
            reasoning_per_1m=3.75,
            cache_read_per_1m=0.075,
            cache_write_per_1m=0.0,
            intro_expires_on=date(2026, 12, 31),
            post_intro_input_per_1m=1.50,
            post_intro_output_per_1m=7.50,
            post_intro_cache_read_per_1m=0.15,
        ),
        # Kimi K3.1 Pro — Moonshot / Bedrock list rates
        ModelPricing(
            model_id="us.moonshotai.kimi-k3.1",
            provider=ProviderKind.BEDROCK,
            input_per_1m=2.00,
            output_per_1m=10.00,
            reasoning_per_1m=10.00,
            cache_read_per_1m=0.20,
            cache_write_per_1m=2.00,
        ),
        ModelPricing(
            model_id="kimi-k3.1-pro",
            provider=ProviderKind.MOONSHOT,
            input_per_1m=2.00,
            output_per_1m=10.00,
            reasoning_per_1m=10.00,
            cache_read_per_1m=0.20,
            cache_write_per_1m=2.00,
        ),
        ModelPricing(
            model_id="moonshotai/kimi-k3.1-pro",
            provider=ProviderKind.OPENROUTER,
            input_per_1m=0.60,
            output_per_1m=8.99,
            reasoning_per_1m=8.99,
            cache_read_per_1m=0.18,
            cache_write_per_1m=0.0,
        ),
        # GPT-6 Luna — OpenAI / Bedrock fallback
        ModelPricing(
            model_id="gpt-6-luna",
            provider=ProviderKind.OPENAI,
            input_per_1m=0.10,
            output_per_1m=0.50,
            reasoning_per_1m=0.50,
            cache_read_per_1m=0.01,
            cache_write_per_1m=0.0,
        ),
        ModelPricing(
            model_id="global.openai.gpt-6-luna",
            provider=ProviderKind.BEDROCK,
            input_per_1m=0.10,
            output_per_1m=0.50,
            reasoning_per_1m=0.50,
            cache_read_per_1m=0.01,
            cache_write_per_1m=0.0,
        ),
    ]
    return {e.model_id: e for e in entries}


class CostGuard:
    """Hard application-level spend caps (AWS Budgets are alerts, not hard stops)."""

    def __init__(
        self,
        *,
        max_conversation_usd: float = 0.05,
        max_daily_usd: float = 1.50,
        pricing: dict[str, ModelPricing] | None = None,
    ) -> None:
        self.max_conversation_usd = max_conversation_usd
        self.max_daily_usd = max_daily_usd
        self.pricing = pricing if pricing is not None else default_pricing_table()
        self._daily_date: date = datetime.now(UTC).date()
        self._daily_spend_usd: float = 0.0

    def _rollover(self) -> None:
        today = datetime.now(UTC).date()
        if today != self._daily_date:
            self._daily_date = today
            self._daily_spend_usd = 0.0

    @property
    def daily_spend_usd(self) -> float:
        self._rollover()
        return round(self._daily_spend_usd, 6)

    def estimate(self, model_id: str, usage: TokenUsage) -> float:
        entry = self.pricing.get(model_id)
        if entry is None:
            return 0.0
        return entry.estimate_usd(usage)

    def check_before_call(
        self,
        conversation_spend_usd: float,
        *,
        provider: ProviderKind,
        model_id: str,
    ) -> None:
        self._rollover()
        if conversation_spend_usd >= self.max_conversation_usd:
            raise ProviderError(
                ErrorKind.BUDGET_EXCEEDED,
                f"Conversation budget cap (${self.max_conversation_usd:.4f}) reached.",
                provider=provider,
                model_id=model_id,
            )
        if self._daily_spend_usd >= self.max_daily_usd:
            raise ProviderError(
                ErrorKind.BUDGET_EXCEEDED,
                f"Daily inference budget cap (${self.max_daily_usd:.2f}) reached.",
                provider=provider,
                model_id=model_id,
            )

    def record(self, cost_usd: float) -> None:
        self._rollover()
        self._daily_spend_usd += max(0.0, cost_usd)
