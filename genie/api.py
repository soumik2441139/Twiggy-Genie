"""Local FastAPI HTTP & genuine SSE streaming gateway for Twiggy Genie.

Connects exclusively to Twiggy's Commerce REST/MCP endpoints using the caller's
Bearer token. Enforces per-user session isolation, authoritative cart synchronization,
G1 incremental SSE streaming, G2 past-order preferences, G3 outbox order event streaming,
MCP-grounded contextual recommendations, and Gemini Live v1beta ephemeral token minting.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from genie.config import GenieSettings
from genie.context_recs import OpenMeteoWeatherClient, recommend_contextual_dishes
from genie.mcp_client import GenieMCPClient
from genie.orchestrator import GenieOrchestrator, SessionMemory
from genie.providers import ModelAdapter, bedrock_text_adapters
from genie.resilience import CircuitBreakerRegistry
from genie.schemas import ModelRole, Schema
from genie.voice import (
    LiveInteractionCredentials,
    VoiceConfigurationError,
    VoiceSessionConfig,
    create_live_interaction_token,
)

bearer = HTTPBearer(auto_error=False)
TERMINAL_ORDER_STATES = frozenset({"DELIVERED", "CANCELLED"})


class ChatTurnRequest(Schema):
    message: str = Field(min_length=1, max_length=1000)
    approved_confirmation_id: str | None = None
    high_value_confirmed: bool = False


class GenieRuntime:
    """Holds per-user isolated SessionMemory and shared provider circuit breakers."""

    def __init__(
        self,
        settings: GenieSettings | None = None,
        *,
        adapters: dict[ModelRole, ModelAdapter] | None = None,
    ) -> None:
        self.settings = settings or GenieSettings()
        self.breakers = CircuitBreakerRegistry()
        self.adapters = adapters or bedrock_text_adapters(
            region=self.settings.bedrock_region,
            primary_model_id=self.settings.bedrock_primary_model,
            secondary_model_id=self.settings.bedrock_secondary_model,
        )
        self.weather = OpenMeteoWeatherClient()
        self._sessions: dict[str, SessionMemory] = {}

    def get_session(self, user_id: str, profile_version: int) -> SessionMemory:
        mem = self._sessions.get(user_id)
        if mem is None:
            mem = SessionMemory(user_id=user_id, profile_version=profile_version)
            self._sessions[user_id] = mem
        else:
            mem.verify_owner(user_id, profile_version=profile_version)
        return mem


async def _fetch_authenticated_profile(base_url: str, token: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as http:
        resp = await http.get(
            base_url.rstrip("/") + "/api/profile",
            headers={"Authorization": f"Bearer {token}"},
        )
    if resp.status_code == 401:
        raise HTTPException(status_code=401, detail="Invalid or expired bearer token.")
    if resp.status_code != 200:
        raise HTTPException(
            status_code=502, detail="Unable to load authenticated user profile."
        )
    return dict(resp.json())


async def _fetch_preferences(base_url: str, token: str) -> dict[str, Any] | None:
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.get(
                base_url.rstrip("/") + "/api/profile/preferences",
                headers={"Authorization": f"Bearer {token}"},
            )
        if resp.status_code == 200:
            return dict(resp.json())
    except httpx.HTTPError:
        return None
    return None


def _sse_frame(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def create_genie_app(
    settings: GenieSettings | None = None,
    *,
    adapters: dict[ModelRole, ModelAdapter] | None = None,
) -> FastAPI:
    runtime = GenieRuntime(settings, adapters=adapters)
    app = FastAPI(title="Twiggy Genie Agent Gateway", version="0.1.0")
    app.state.runtime = runtime

    def require_bearer(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Bearer token required.")
        return credentials.credentials

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/genie/context")
    async def get_context(token: str = Depends(require_bearer)) -> dict[str, Any]:
        """Bootstrap authenticated profile, authoritative MCP cart, G2 preferences & contextual recs."""
        profile = await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token
        )
        mcp = GenieMCPClient(runtime.settings.mcp_url, token)
        coords = (
            (float(profile["latitude"]), float(profile["longitude"]))
            if profile.get("latitude") is not None
            and profile.get("longitude") is not None
            else None
        )
        cart, prefs, recs = await asyncio.gather(
            mcp.read_cart(),
            _fetch_preferences(runtime.settings.commerce_base_url, token),
            recommend_contextual_dishes(
                mcp,
                city=str(profile.get("city") or "Bengaluru"),
                weather_client=runtime.weather,
                coords=coords,
            ),
        )
        return {
            "profile": profile,
            "cart": cart,
            "preferences": prefs,
            "contextual_recommendations": recs.model_dump(mode="json"),
        }

    @app.post("/api/genie/chat/stream")
    async def chat_stream(
        body: ChatTurnRequest,
        token: str = Depends(require_bearer),
    ) -> StreamingResponse:
        """Stream genuine Bedrock ConverseStream text deltas, live MCP tool activity & cart sync."""
        profile = await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token
        )
        user_id = str(profile["id"])
        profile_version = int(profile.get("version") or 1)
        memory = runtime.get_session(user_id, profile_version)

        mcp = GenieMCPClient(runtime.settings.mcp_url, token)
        orchestrator = GenieOrchestrator(
            adapters=runtime.adapters,
            tools=mcp,
            settings=runtime.settings,
            breakers=runtime.breakers,
        )

        extra_parts: list[str] = [
            (
                f"Authenticated profile: city={profile.get('city')}, diet={profile.get('diet')}, "
                f"allergens={profile.get('allergens')}, budget={profile.get('budget')}."
            )
        ]
        prefs = await _fetch_preferences(runtime.settings.commerce_base_url, token)
        if prefs and int(prefs.get("sample_orders") or 0) > 0:
            extra_parts.append(
                f"Past delivered-order preference summary (G2, soft preference only): "
                f"frequent_dishes={prefs.get('frequent_dishes')}, "
                f"frequent_restaurants={prefs.get('frequent_restaurants')}."
            )
        extra_context = " ".join(extra_parts)

        async def event_generator() -> AsyncIterator[str]:
            async for ev in orchestrator.handle_turn_stream(
                body.message,
                memory,
                approved_confirmation_id=body.approved_confirmation_id,
                high_value_confirmed=body.high_value_confirmed,
                channel="text",
                extra_context=extra_context,
            ):
                yield _sse_frame(ev.event, ev.data)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/genie/orders/{order_id}/stream")
    async def order_events_stream(
        order_id: UUID,
        request: Request,
        after: int = 0,
        token: str = Depends(require_bearer),
    ) -> StreamingResponse:
        """G3 live order tracking SSE stream backed by transactional outbox_events."""
        await _fetch_authenticated_profile(runtime.settings.commerce_base_url, token)
        base = runtime.settings.commerce_base_url.rstrip("/")

        async def stream_events() -> AsyncIterator[str]:
            cursor = max(0, after)
            async with httpx.AsyncClient(
                timeout=10.0, headers={"Authorization": f"Bearer {token}"}
            ) as http:
                for _ in range(120):
                    if await request.is_disconnected():
                        break
                    resp = await http.get(
                        f"{base}/api/orders/{order_id}/events",
                        params={"after": cursor},
                    )
                    if resp.status_code == 404:
                        yield _sse_frame(
                            "order_error",
                            {"code": "NOT_FOUND", "message": "Order was not found."},
                        )
                        return
                    if resp.status_code != 200:
                        yield _sse_frame(
                            "order_error",
                            {
                                "code": "UPSTREAM_ERROR",
                                "message": "Unable to read order events.",
                            },
                        )
                        return
                    rows: list[dict[str, Any]] = resp.json()
                    terminal = False
                    for row in rows:
                        cursor = max(cursor, int(row.get("sequence") or cursor))
                        yield _sse_frame("order_event", row)
                        status = (row.get("payload") or {}).get("status")
                        if status in TERMINAL_ORDER_STATES:
                            terminal = True
                    if terminal:
                        return
                    await asyncio.sleep(2.0)

        return StreamingResponse(
            stream_events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/genie/voice/session")
    async def create_voice_session(
        token: str = Depends(require_bearer),
    ) -> LiveInteractionCredentials:
        """Mint a real Gemini Live v1beta interaction-scoped ephemeral token server-side."""
        await _fetch_authenticated_profile(runtime.settings.commerce_base_url, token)
        try:
            cfg = VoiceSessionConfig(
                model_id=runtime.settings.gemini_live_primary_model
            )
            return await create_live_interaction_token(runtime.settings, cfg)
        except VoiceConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

    return app
