"""Local FastAPI HTTP & genuine SSE streaming gateway for Twiggy Genie.

Process-local session memory (does not persist across process restarts or replicas).
Enforces per-user asyncio serialization, bounded idle-session eviction, shared TLS
connection pooling without shared auth headers, G1 incremental SSE streaming, G2
past-order preferences, G3 Last-Event-ID order tracking, and factual time/weather context.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import monotonic
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from genie.config import GenieSettings
from genie.context_recs import OpenMeteoWeatherClient, fetch_contextual_options
from genie.mcp_client import GenieMCPClient, ToolSchemaCache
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


@dataclass
class _SessionEntry:
    memory: SessionMemory
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_active: float = field(default_factory=monotonic)


class GenieRuntime:
    """Process-local runtime with per-user locks, bounded TTL eviction, and pooled HTTP transport."""

    def __init__(
        self,
        settings: GenieSettings | None = None,
        *,
        adapters: dict[ModelRole, ModelAdapter] | None = None,
        idle_ttl_seconds: float = 1800.0,
        max_sessions: int = 256,
    ) -> None:
        self.settings = settings or GenieSettings()
        self.idle_ttl_seconds = idle_ttl_seconds
        self.max_sessions = max(1, max_sessions)
        self.breakers = CircuitBreakerRegistry()
        self.adapters = adapters or bedrock_text_adapters(
            region=self.settings.bedrock_region,
            primary_model_id=self.settings.bedrock_primary_model,
            secondary_model_id=self.settings.bedrock_secondary_model,
        )
        self.weather = OpenMeteoWeatherClient()
        self.tool_cache = ToolSchemaCache(ttl_seconds=300.0)
        # Shared TCP/TLS connection pool with ZERO headers or credentials.
        self.transport = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16)
        )
        self._sessions: dict[str, _SessionEntry] = {}

    def evict_inactive_sessions(self, *, now: float | None = None) -> int:
        """Evict expired or excess inactive sessions without touching active locked turns."""
        t = monotonic() if now is None else now
        evicted = 0
        for uid, entry in list(self._sessions.items()):
            if (
                not entry.lock.locked()
                and (t - entry.last_active) >= self.idle_ttl_seconds
            ):
                self._sessions.pop(uid, None)
                evicted += 1
        if len(self._sessions) > self.max_sessions:
            inactive = sorted(
                (
                    (entry.last_active, uid)
                    for uid, entry in self._sessions.items()
                    if not entry.lock.locked()
                )
            )
            excess = len(self._sessions) - self.max_sessions
            for _, uid in inactive[:excess]:
                self._sessions.pop(uid, None)
                evicted += 1
        return evicted

    def get_session_entry(
        self, user_id: str, profile_version: int, *, now: float | None = None
    ) -> _SessionEntry:
        self.evict_inactive_sessions(now=now)
        t = monotonic() if now is None else now
        entry = self._sessions.get(user_id)
        if entry is None:
            entry = _SessionEntry(
                memory=SessionMemory(user_id=user_id, profile_version=profile_version),
                last_active=t,
            )
            self._sessions[user_id] = entry
        else:
            entry.memory.verify_owner(user_id, profile_version=profile_version)
            entry.last_active = t
        return entry

    def make_mcp_client(self, token: str) -> GenieMCPClient:
        return GenieMCPClient(
            self.settings.mcp_url,
            token,
            transport=self.transport,
            tool_cache=self.tool_cache,
        )

    async def aclose(self) -> None:
        await self.transport.aclose()


async def _fetch_authenticated_profile(
    base_url: str, token: str, transport: httpx.AsyncBaseTransport
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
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


async def _fetch_preferences(
    base_url: str, token: str, transport: httpx.AsyncBaseTransport
) -> dict[str, Any] | None:
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
            resp = await http.get(
                base_url.rstrip("/") + "/api/profile/preferences",
                headers={"Authorization": f"Bearer {token}"},
            )
        if resp.status_code == 200:
            return dict(resp.json())
    except httpx.HTTPError:
        return None
    return None


def _sse_frame(
    event_name: str, data: dict[str, Any], *, event_id: int | str | None = None
) -> str:
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {event_name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _resolve_sse_cursor(after: int, last_event_id: str | None) -> int:
    cursor = max(0, after)
    if last_event_id is not None:
        cleaned = last_event_id.strip()
        if cleaned.isascii() and cleaned.isdecimal():
            cursor = max(cursor, int(cleaned))
    return cursor


def create_genie_app(
    settings: GenieSettings | None = None,
    *,
    adapters: dict[ModelRole, ModelAdapter] | None = None,
) -> FastAPI:
    runtime = GenieRuntime(settings, adapters=adapters)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await runtime.aclose()

    app = FastAPI(
        title="Twiggy Genie Agent Gateway", version="0.1.0", lifespan=lifespan
    )
    app.state.runtime = runtime
    if runtime.settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=runtime.settings.allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
        )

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
        """Bootstrap authenticated profile, authoritative MCP cart, G2 prefs & factual time/weather context."""
        profile = await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token, runtime.transport
        )
        mcp = runtime.make_mcp_client(token)
        coords = (
            (float(profile["latitude"]), float(profile["longitude"]))
            if profile.get("latitude") is not None
            and profile.get("longitude") is not None
            else None
        )
        cart, prefs, ctx_opts = await asyncio.gather(
            mcp.read_cart(),
            _fetch_preferences(
                runtime.settings.commerce_base_url, token, runtime.transport
            ),
            fetch_contextual_options(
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
            "contextual_options": ctx_opts.model_dump(mode="json"),
        }

    @app.post("/api/genie/chat/stream")
    async def chat_stream(
        body: ChatTurnRequest,
        token: str = Depends(require_bearer),
    ) -> StreamingResponse:
        """Stream genuine Bedrock ConverseStream deltas serialized per-user via asyncio.Lock."""
        profile = await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token, runtime.transport
        )
        user_id = str(profile["id"])
        profile_version = int(profile.get("version") or 1)
        entry = runtime.get_session_entry(user_id, profile_version)

        mcp = runtime.make_mcp_client(token)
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
        prefs = await _fetch_preferences(
            runtime.settings.commerce_base_url, token, runtime.transport
        )
        if prefs and int(prefs.get("sample_orders") or 0) > 0:
            extra_parts.append(
                f"Past delivered-order preference summary (G2, soft preference only): "
                f"frequent_dishes={prefs.get('frequent_dishes')}, "
                f"frequent_restaurants={prefs.get('frequent_restaurants')}."
            )
        extra_context = " ".join(extra_parts)

        async def event_generator() -> AsyncIterator[str]:
            async with entry.lock:
                entry.last_active = monotonic()
                async for ev in orchestrator.handle_turn_stream(
                    body.message,
                    entry.memory,
                    approved_confirmation_id=body.approved_confirmation_id,
                    channel="text",
                    extra_context=extra_context,
                ):
                    yield _sse_frame(ev.event, ev.data)
                entry.last_active = monotonic()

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
        """G3 live order tracking SSE stream backed by outbox_events with Last-Event-ID resume."""
        await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token, runtime.transport
        )
        base = runtime.settings.commerce_base_url.rstrip("/")
        initial_cursor = _resolve_sse_cursor(
            after, request.headers.get("last-event-id")
        )

        async def stream_events() -> AsyncIterator[str]:
            cursor = initial_cursor
            seen_sequences: set[int] = set()
            async with httpx.AsyncClient(
                timeout=10.0,
                headers={"Authorization": f"Bearer {token}"},
                transport=runtime.transport,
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
                        seq = int(row.get("sequence") or 0)
                        if seq <= cursor or seq in seen_sequences:
                            continue
                        seen_sequences.add(seq)
                        cursor = seq
                        yield _sse_frame("order_event", row, event_id=seq)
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
        await _fetch_authenticated_profile(
            runtime.settings.commerce_base_url, token, runtime.transport
        )
        try:
            cfg = VoiceSessionConfig(
                model_id=runtime.settings.gemini_live_primary_model
            )
            return await create_live_interaction_token(runtime.settings, cfg)
        except VoiceConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

    return app
