"""Gemini Live API real-time multimodal voice gateway bound to the shared Genie harness."""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Literal

from pydantic import Field

from genie.config import VoiceModelId, validate_voice_model
from genie.hinglish import classify_checkout_signal, extract_hard_constraints
from genie.orchestrator import GenieOrchestrator, SessionMemory
from genie.resilience import sanitize_untrusted_text
from genie.schemas import AgentReply, Schema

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


class VoiceSessionConfig(Schema):
    model_id: VoiceModelId = "gemini-live-1"
    endpoint_mode: Literal["gemini_developer_api"] = "gemini_developer_api"
    languages: list[str] = Field(default_factory=lambda: ["en-IN", "hi-IN"])
    vad_enabled: bool = True
    input_transcription: bool = True
    output_transcription: bool = True
    max_session_seconds: int = Field(default=900, ge=60, le=3600)
    idle_timeout_seconds: int = Field(default=120, ge=15, le=600)

    def validate_model(self) -> str:
        return validate_voice_model(self.model_id)


class VoiceLatencyMetrics(Schema):
    """Separate voice-specific latency breakdown (measured, never fabricated)."""

    end_of_speech_ms: float = 0.0
    time_to_first_audio_ms: float = 0.0
    model_reasoning_ms: float = 0.0
    tool_execution_ms: float = 0.0
    network_overhead_ms: float = 0.0
    interruption_recovery_ms: float = 0.0
    total_task_ms: float = 0.0
    audio_input_seconds: float = 0.0
    audio_output_seconds: float = 0.0


class EphemeralTokenLease(Schema):
    """Short-lived scoped token issued server-side so permanent Gemini keys never reach browsers."""

    session_id: str
    model_id: VoiceModelId
    expires_at: datetime
    ws_path: str
    # Token value is only populated when minted by an authorized live broker.
    ephemeral_token: str | None = Field(default=None, repr=False)


class VoiceSession:
    """Tracks one user's real-time voice session bound to shared SessionMemory."""

    def __init__(
        self,
        *,
        user_id: str,
        memory: SessionMemory,
        config: VoiceSessionConfig | None = None,
    ) -> None:
        self.session_id = f"vs_{token_urlsafe(12)}"
        self.user_id = user_id
        self.memory = memory
        self.config = config or VoiceSessionConfig()
        self.state: VoiceLifecycleState = "idle"
        self.started_at = datetime.now(UTC)
        self.last_activity_at = self.started_at
        self.metrics = VoiceLatencyMetrics()
        self.resumption_handle: str | None = None

    def is_expired(self, now: datetime | None = None) -> bool:
        t = now or datetime.now(UTC)
        age = (t - self.started_at).total_seconds()
        idle = (t - self.last_activity_at).total_seconds()
        return (
            age >= self.config.max_session_seconds
            or idle >= self.config.idle_timeout_seconds
        )

    def handle_interruption(self) -> None:
        """Stop playback immediately and invalidate any unconfirmed voice checkout intent."""
        self.state = "interrupted"
        self.last_activity_at = datetime.now(UTC)
        # An interruption during checkout review invalidates prior verbal approval.
        self.memory.user_approved_confirmation_id = None

    def fallback_to_text(self) -> None:
        """Gracefully degrade to text chat while preserving session memory & cart state."""
        self.state = "fallback_text"
        self.last_activity_at = datetime.now(UTC)


class VoiceGateway:
    """Bridges Gemini Live voice transcripts/tool requests into the central GenieOrchestrator.

    Enforces identical MCP guardrails, Hinglish understanding, and strict HITL
    checkout confirmation across voice and text channels.
    """

    def __init__(self, orchestrator: GenieOrchestrator) -> None:
        self.orchestrator = orchestrator

    def prepare_ephemeral_lease(
        self, session: VoiceSession, *, ttl_seconds: int = 300
    ) -> EphemeralTokenLease:
        return EphemeralTokenLease(
            session_id=session.session_id,
            model_id=session.config.model_id,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            ws_path=f"/api/genie/voice/{session.session_id}/stream",
        )

    async def process_transcript(
        self,
        session: VoiceSession,
        transcript: str,
        *,
        is_background_speech: bool = False,
    ) -> AgentReply:
        """Route a transcribed voice utterance through the shared Genie harness."""
        session.last_activity_at = datetime.now(UTC)
        if session.is_expired():
            session.state = "closed"
            raise RuntimeError("Voice session expired due to idle or duration limit.")

        clean = sanitize_untrusted_text(transcript, max_chars=800)
        # Extract Hinglish/English hard constraints deterministically.
        _ = extract_hard_constraints(clean)
        signal = classify_checkout_signal(clean)

        approved_cid: str | None = None
        if signal.kind == "cancel_or_modify":
            # Any modification invalidates the prior checkout preview confirmation.
            session.memory.pending_confirmation_id = None
            session.memory.user_approved_confirmation_id = None
        elif (
            signal.kind == "explicit_confirm"
            and not is_background_speech
            and session.state != "interrupted"
            and session.memory.pending_confirmation_id is not None
        ):
            approved_cid = session.memory.pending_confirmation_id

        session.state = "thinking"
        reply = await self.orchestrator.handle_turn(
            clean,
            session.memory,
            approved_confirmation_id=approved_cid,
        )
        session.state = "speaking"
        return reply
