"""Stable frontend integration contracts for future Twiggy Genie web/voice UI."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from genie.context_recs import ContextualRecommendationHint
from genie.schemas import AgentState, Schema
from genie.voice import VoiceLifecycleState, VoiceModelId


class ChatRequest(Schema):
    session_id: str
    message: str = Field(min_length=1, max_length=1000)
    approved_confirmation_id: str | None = None


class ChatStreamEvent(Schema):
    event: Literal[
        "text_delta",
        "tool_start",
        "tool_end",
        "cart_sync",
        "checkout_confirmation",
        "done",
        "error",
    ]
    session_id: str
    state: AgentState
    text: str = ""
    tool_name: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class VoiceClientEvent(Schema):
    event: Literal[
        "audio_chunk", "end_of_speech", "interrupt", "fallback_text", "close"
    ]
    session_id: str
    audio_b64: str | None = None
    text: str | None = None


class VoiceServerEvent(Schema):
    event: Literal[
        "voice_state",
        "input_transcript",
        "output_transcript",
        "audio_chunk",
        "tool_indicator",
        "cart_sync",
        "checkout_confirmation",
        "error",
    ]
    session_id: str
    voice_state: VoiceLifecycleState
    model_id: VoiceModelId
    transcript: str | None = None
    audio_b64: str | None = None
    tool_name: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class GroupInviteResponse(Schema):
    group_id: str
    invite_url_path: str
    expires_at: datetime
    version: int
    budget_minor: int | None = None


class FrontendBootstrapPayload(Schema):
    session_id: str
    text_models: list[str]
    voice_model: VoiceModelId
    contextual_hint: ContextualRecommendationHint | None = None
    active_group_id: str | None = None
