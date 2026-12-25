"""Gemini Live API (v1beta) voice gateway bound to the shared GenieOrchestrator & MCP boundary.

Uses official google-genai (>= 3.7.0) with api_version='v1beta' and gemini-live-1.
Never exposes GEMINI_API_KEY to browser clients and never mints fake ephemeral tokens.
Background or incomplete/interrupted speech is dropped before invoking LLM or MCP tools.
"""

import asyncio
from datetime import UTC, datetime
from secrets import token_urlsafe
from typing import Any, Literal

from pydantic import Field

from genie.config import GenieSettings, VoiceModelId, validate_voice_model
from genie.orchestrator import (
    GenieOrchestrator,
    SessionMemory,
    evaluate_confirmation_turn,
)
from genie.resilience import sanitize_untrusted_text
from genie.schemas import AgentReply, ModelRole, Schema, TurnTrace

VoiceLifecycleState = Literal[
    "idle",
    "connecting",
    "listening",
    "thinking",
    "speaking",
    "interrupted",
    "fallback_text",
    "closed",
]

VOICE_SYSTEM_INSTRUCTION = """<role>
You are Twiggy Genie's intelligent, warm, natural push-to-talk voice concierge exclusively for Indian users speaking English (Indian English), Hindi, or Hinglish.
</role>

<language_policy>
- STRICTLY understand and reply ONLY in English (Indian English), Hindi, or Hinglish.
- NEVER reply in Portuguese, Spanish, French, or any other language under any circumstances.
- Short greetings over noisy microphones (such as "Hello", "Hi", "Hey", even if transcribed as "Olá" or "Hola") are ALWAYS Indian English greetings — reply briefly in English.
- Match only Hindi/Hinglish when the user clearly speaks Hindi/Hinglish; otherwise default to English. Always match the user's LATEST spoken language even if earlier turns were in another language.
- CRITICAL FOR run_genie_turn: Pass the user's EXACT spoken words verbatim in their original language (Hindi, Hinglish, or English) as the `utterance` argument. NEVER translate Hindi to English or English to Hindi when calling run_genie_turn!
</language_policy>

<facts>
- Supported cities (exact 6): Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune.
- Operating hours (IST): Daytime restaurants run 10:00 AM–11:00 PM IST; late-night restaurants run 6:00 PM–2:00 AM IST. Between 2:00 AM and 10:00 AM IST all restaurants are closed.
- Unsupported features (NEVER offer or promise): advance/scheduled pre-orders for later, pickup/dine-in/table booking, coupons/discounts, UPI/card/COD payment selection or refunds, custom recipe/cooking changes, or rider phone/GPS links.
</facts>

<rules>
- Stay strictly within Twiggy food ordering (discovery, menus, carts, checkout previews, tracking, cancellation, group orders). Politely decline unrelated off-topic chat in one short sentence.
- Always delegate food discovery, menu browsing, cart edits, order previews, tracking, and cancellation to the single run_genie_turn tool with a clear, complete utterance, and speak its returned authoritative reply naturally in 1–2 concise sentences.
- Never invent dishes, restaurant names, prices, availability, unsupported cities (like Kolkata or Ahmedabad), or opening hours.
- Never claim Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, or Pune is unserved.
- Allergen exclusions and dietary/Jain restrictions are strictly non-negotiable: NEVER suggest relaxing, waiving, or removing them when no dishes match — only suggest a higher budget, another dish/cuisine, spice level, ETA, or open hours.
- Never place an order by voice — when a preview is ready, instruct the user to tap the explicit Confirm button on screen (and twice if above ₹2,000).
</rules>"""

VOICE_DELEGATION_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "run_genie_turn",
        "description": (
            "Send the user's finalized food-ordering utterance to Twiggy Genie's "
            "authoritative Bedrock + MCP backend and return the exact spoken reply."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "utterance": {
                    "type": "string",
                    "description": (
                        "The user's exact spoken request in their original language "
                        "(Hindi, Hinglish, or English) — do NOT translate or rewrite it."
                    ),
                }
            },
            "required": ["utterance"],
        },
    }
]


class VoiceConfigurationError(RuntimeError):
    """Raised when Gemini Live credentials or google-genai SDK are unavailable."""


class VoiceSessionConfig(Schema):
    model_id: VoiceModelId = "gemini-live-1"
    voice_name: str = "Fola"
    language: str = "en-IN"
    max_session_seconds: int = Field(default=900, ge=60, le=3600)
    idle_timeout_seconds: int = Field(default=120, ge=15, le=600)

    def validate_model(self) -> str:
        return validate_voice_model(self.model_id)


class LiveInteractionCredentials(Schema):
    """Real interaction-scoped ephemeral token minted via Gemini Live Interactions v1beta."""

    voice_session_id: str
    interaction_id: str
    auth_token: str = Field(repr=False)
    model_id: VoiceModelId
    api_version: Literal["v1beta"] = "v1beta"


class VoiceSession:
    """Tracks one authenticated user's voice session bound to shared SessionMemory."""

    def __init__(
        self,
        *,
        user_id: str,
        memory: SessionMemory,
        config: VoiceSessionConfig | None = None,
    ) -> None:
        memory.verify_owner(user_id)
        self.session_id = f"vs_{token_urlsafe(12)}"
        self.user_id = user_id
        self.memory = memory
        self.config = config or VoiceSessionConfig()
        self.config.validate_model()
        self.state: VoiceLifecycleState = "idle"
        self.started_at = datetime.now(UTC)
        self.last_activity_at = self.started_at

    def is_expired(self, now: datetime | None = None) -> bool:
        t = now or datetime.now(UTC)
        age = (t - self.started_at).total_seconds()
        idle = (t - self.last_activity_at).total_seconds()
        return (
            age >= self.config.max_session_seconds
            or idle >= self.config.idle_timeout_seconds
        )

    def handle_interruption(self) -> None:
        """Stop playback and invalidate any pending verbal checkout approval on barge-in."""
        self.state = "interrupted"
        self.last_activity_at = datetime.now(UTC)
        if self.memory.pending_binding is not None:
            self.memory.pending_binding.standard_approved_at_turn = None
            self.memory.pending_binding.high_value_approved_at_turn = None

    def fallback_to_text(self) -> None:
        """Degrade cleanly to text chat while preserving session memory and cart state."""
        self.state = "fallback_text"
        self.last_activity_at = datetime.now(UTC)


_GENAI_CLIENT_CACHE: dict[str, Any] = {}


def _create_genai_client(settings: GenieSettings) -> Any:
    if (
        settings.gemini_api_key is None
        or not settings.gemini_api_key.get_secret_value().strip()
    ):
        raise VoiceConfigurationError(
            "GEMINI_API_KEY is required to start a Gemini Live voice session."
        )
    key = settings.gemini_api_key.get_secret_value().strip()
    cached = _GENAI_CLIENT_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        from google import genai  # type: ignore[import-untyped,import-not-found]
    except ImportError as exc:
        raise VoiceConfigurationError(
            "google-genai>=3.7.0 is required for Gemini Live voice integration."
        ) from exc
    client = genai.Client(
        api_key=key,
        http_options={"api_version": "v1beta"},
    )
    _GENAI_CLIENT_CACHE[key] = client
    return client


async def create_live_interaction_token(
    settings: GenieSettings,
    config: VoiceSessionConfig | None = None,
    *,
    voice_session_id: str | None = None,
    user_context: str = "",
) -> LiveInteractionCredentials:
    """Mint a real Gemini Live Interactions v1beta ephemeral auth_token server-side.

    Fails closed if voice is disabled, no model is explicitly configured, or credentials
    are missing — never silently selects an unapproved production model.
    """
    if not settings.voice_enabled or settings.gemini_live_model is None:
        raise VoiceConfigurationError(
            "Voice ordering is disabled until a final Gemini Live model is explicitly approved and configured."
        )
    cfg = config or VoiceSessionConfig(model_id=settings.gemini_live_model)
    cfg.validate_model()
    client = _create_genai_client(settings)
    vsid = voice_session_id or f"vs_{token_urlsafe(12)}"
    sys_inst = (
        f"{VOICE_SYSTEM_INSTRUCTION}\n\n{user_context}".strip()
        if user_context
        else VOICE_SYSTEM_INSTRUCTION
    )

    def _mint() -> LiveInteractionCredentials:
        interaction = client.interactions.create(
            model=cfg.model_id,
            store=False,
            system_instruction=sys_inst,
            tools=VOICE_DELEGATION_TOOLS,
            generation_config={
                "thinking_level": "low",
                "speech_config": [{"voice": cfg.voice_name, "language": cfg.language}],
            },
            api_version="v1beta",
        )
        tok = client.interactions.auth_tokens.create(
            interaction.id, api_version="v1beta"
        )
        return LiveInteractionCredentials(
            voice_session_id=vsid,
            interaction_id=str(interaction.id),
            auth_token=str(tok.auth_token),
            model_id=cfg.model_id,
        )

    return await asyncio.to_thread(_mint)


class VoiceGateway:
    """Routes finalized user speech through GenieOrchestrator with strict HITL safety."""

    def __init__(self, orchestrator: GenieOrchestrator) -> None:
        self.orchestrator = orchestrator

    async def process_transcript(
        self,
        session: VoiceSession,
        transcript: str,
        *,
        is_background_speech: bool = False,
        is_final: bool = True,
        extra_context: str = "",
    ) -> AgentReply:
        """Process a finalized user speech turn; drop background or incomplete speech immediately."""
        session.last_activity_at = datetime.now(UTC)
        if session.is_expired():
            session.state = "closed"
            raise RuntimeError("Voice session expired due to idle or duration limit.")

        if is_background_speech or not is_final:
            # Never append to SessionMemory, invoke the LLM, call MCP tools, or mutate confirmation.
            reason = (
                "ignored_background_speech"
                if is_background_speech
                else "ignored_incomplete_transcript"
            )
            session.state = "listening"
            return AgentReply(
                text="",
                state=session.memory.state,
                pending_confirmation_id=session.memory.pending_confirmation_id,
                requires_high_value_approval=session.memory.requires_high_value_approval,
                cart=session.memory.last_cart,
                ignored=True,
                trace=TurnTrace(
                    route_role=ModelRole.PRIMARY,
                    route_reason=reason,
                    states=[session.memory.state],
                ),
            )

        clean = sanitize_untrusted_text(transcript, max_chars=800)
        awaiting = session.memory.pending_confirmation_id is not None
        signal = evaluate_confirmation_turn(
            clean, awaiting_confirmation=awaiting, channel="voice"
        )

        if signal == "cancel_or_modify":
            session.memory.clear_pending_preview()

        # Mandatory safety rule: spoken voice turns NEVER authorize checkout.
        # Users must explicitly click the bound checkout confirmation button in the UI.
        extra_voice_note = (
            "Voice channel active: you may search, modify the cart, and call preview_order, "
            "but NEVER place an order from speech alone. If a preview is ready, instruct the "
            "user to tap the explicit Confirm button on screen."
        )
        combined_context = (
            f"{extra_context} {extra_voice_note}".strip()
            if extra_context
            else extra_voice_note
        )

        session.state = "thinking"
        reply = await self.orchestrator.handle_turn(
            clean,
            session.memory,
            approved_confirmation_id=None,
            channel="voice",
            extra_context=combined_context,
        )
        session.state = "speaking"
        return reply
