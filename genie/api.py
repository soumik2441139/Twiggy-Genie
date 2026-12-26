"""FastAPI HTTP & genuine SSE streaming gateway for Twiggy Genie.

Uses durable PostgreSQL-backed sessions (genie_sessions) with cross-instance lease
ownership, version fencing, and short transactions (never holding DB connections open
during Bedrock inference, MCP calls, or SSE streaming). Development-only in-memory
storage is never silently activated in production.
"""

import asyncio
import base64
import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from secrets import token_bytes, token_urlsafe
from time import monotonic
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from genie.config import GenieSettings
from genie.context_recs import (
    OpenMeteoWeatherClient,
    WeatherSnapshot,
    fetch_contextual_options,
)
from genie.mcp_client import GenieMCPClient, ToolSchemaCache
from genie.orchestrator import GenieOrchestrator, SessionMemory
from genie.providers import ModelAdapter, build_text_adapters
from genie.resilience import CircuitBreakerRegistry
from genie.schemas import AgentReply, ModelRole, Schema, TurnTrace
from genie.session_store import (
    InMemorySessionStore,
    PostgresSessionStore,
    SessionBusyError,
    SessionLease,
    SessionStorageError,
    SessionStore,
    StaleLeaseError,
)
from genie.voice import (
    LiveInteractionCredentials,
    VoiceConfigurationError,
    VoiceGateway,
    VoiceSession,
    VoiceSessionConfig,
    create_live_interaction_token,
)

bearer = HTTPBearer(auto_error=False)
TERMINAL_ORDER_STATES = frozenset({"DELIVERED", "CANCELLED"})


class ChatTurnRequest(Schema):
    message: str = Field(min_length=1, max_length=1000)
    approved_confirmation_id: str | None = None
    group_id: str | None = None


class VoiceTurnRequest(Schema):
    """Allowlisted push-to-talk voice request; checkout approval fields are forbidden."""

    voice_session_id: str = Field(min_length=4, max_length=64)
    utterance_id: str = Field(min_length=4, max_length=80)
    utterance: str = Field(min_length=1, max_length=800)
    is_final: bool = True
    is_background_speech: bool = False


@dataclass
class _SessionEntry:
    memory: SessionMemory
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_active: float = field(default_factory=monotonic)


@dataclass
class _VoiceSessionBinding:
    user_id: str
    expires_at: datetime


def _build_session_store(settings: GenieSettings) -> SessionStore:
    if (
        settings.database_url is not None
        and settings.database_url.get_secret_value().strip()
    ):
        return PostgresSessionStore(settings.database_url.get_secret_value().strip())
    if settings.environment == "production":
        raise SessionStorageError(
            "DATABASE_URL is required for durable Genie sessions in production."
        )
    return InMemorySessionStore()


class GenieRuntime:
    """Genie runtime with durable session store, local lock optimization, and pooled HTTP transport."""

    def __init__(
        self,
        settings: GenieSettings | None = None,
        *,
        adapters: dict[ModelRole, ModelAdapter] | None = None,
        session_store: SessionStore | None = None,
        idle_ttl_seconds: float = 1800.0,
        max_sessions: int = 256,
    ) -> None:
        self.settings = settings or GenieSettings()
        self.idle_ttl_seconds = idle_ttl_seconds
        self.max_sessions = max(1, max_sessions)
        self.session_store: SessionStore = session_store or _build_session_store(
            self.settings
        )
        self.breakers = CircuitBreakerRegistry()
        self.adapters = (
            adapters if adapters is not None else build_text_adapters(self.settings)
        )
        self.weather = OpenMeteoWeatherClient()
        self.tool_cache = ToolSchemaCache(ttl_seconds=300.0)
        # Shared TCP/TLS connection pool with ZERO headers or credentials.
        # Short keepalive_expiry avoids reusing half-closed sockets after Lambda freeze/thaw.
        self.transport = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
                keepalive_expiry=5.0,
            ),
            retries=2,
        )
        self._sessions: dict[str, _SessionEntry] = {}
        self._voice_bindings: dict[str, _VoiceSessionBinding] = {}
        self._voice_hmac_key = self._derive_voice_signing_key()
        self._profile_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._prefs_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}

    async def get_profile(
        self, token: str, *, force_refresh: bool = False
    ) -> dict[str, Any]:
        key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = monotonic()
        if not force_refresh:
            cached = self._profile_cache.get(key)
            if cached is not None and (now - cached[0]) < 20.0:
                return cached[1]
        prof = await _fetch_authenticated_profile(
            self.settings.commerce_base_url, token, self.transport
        )
        if len(self._profile_cache) >= 128:
            self._profile_cache.clear()
        self._profile_cache[key] = (now, prof)
        return prof

    async def get_preferences(self, token: str) -> dict[str, Any] | None:
        key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = monotonic()
        cached = self._prefs_cache.get(key)
        if cached is not None and (now - cached[0]) < 60.0:
            return cached[1]
        prefs = await _fetch_preferences(
            self.settings.commerce_base_url, token, self.transport
        )
        if len(self._prefs_cache) >= 128:
            self._prefs_cache.clear()
        self._prefs_cache[key] = (now, prefs)
        return prefs

    def _derive_voice_signing_key(self) -> bytes:
        parts: list[str] = []
        if self.settings.database_url is not None:
            v = self.settings.database_url.get_secret_value().strip()
            if v:
                parts.append(v)
        if self.settings.gemini_api_key is not None:
            v = self.settings.gemini_api_key.get_secret_value().strip()
            if v:
                parts.append(v)
        if parts:
            material = "|twiggy-genie-voice-v1|".join(parts).encode("utf-8")
            return hashlib.sha256(material).digest()
        return token_bytes(32)

    def issue_voice_session_id(self, user_id: str, *, ttl_seconds: int = 1800) -> str:
        """Mint a stateless HMAC-signed voice_session_id valid across all Lambda instances."""
        exp = int(datetime.now(UTC).timestamp()) + max(60, ttl_seconds)
        u12 = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:12]
        nonce = token_urlsafe(6)
        payload = f"{exp}.{u12}.{nonce}"
        sig = (
            base64.urlsafe_b64encode(
                hmac.new(
                    self._voice_hmac_key, payload.encode("ascii"), hashlib.sha256
                ).digest()[:16]
            )
            .decode("ascii")
            .rstrip("=")
        )
        return f"vs_{payload}.{sig}"

    def register_voice_session(
        self, voice_session_id: str, user_id: str, *, ttl_seconds: int = 1800
    ) -> None:
        now = datetime.now(UTC)
        expired = [k for k, v in self._voice_bindings.items() if v.expires_at <= now]
        for k in expired:
            self._voice_bindings.pop(k, None)
        self._voice_bindings[voice_session_id] = _VoiceSessionBinding(
            user_id=user_id,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )

    def verify_voice_session(self, voice_session_id: str, user_id: str) -> None:
        if voice_session_id.startswith("vs_"):
            body = voice_session_id[3:]
            segments = body.split(".")
            if len(segments) == 4 and segments[0].isdigit():
                exp_s, u12, nonce, sig = segments
                payload = f"{exp_s}.{u12}.{nonce}"
                expected_sig = (
                    base64.urlsafe_b64encode(
                        hmac.new(
                            self._voice_hmac_key,
                            payload.encode("ascii"),
                            hashlib.sha256,
                        ).digest()[:16]
                    )
                    .decode("ascii")
                    .rstrip("=")
                )
                if hmac.compare_digest(sig, expected_sig):
                    if int(exp_s) <= int(datetime.now(UTC).timestamp()):
                        raise HTTPException(
                            status_code=401, detail="Voice session has expired."
                        )
                    expected_u12 = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[
                        :12
                    ]
                    if not hmac.compare_digest(u12, expected_u12):
                        raise HTTPException(
                            status_code=403,
                            detail="Voice session does not belong to the authenticated user.",
                        )
                    return

        binding = self._voice_bindings.get(voice_session_id)
        if binding is None:
            raise HTTPException(
                status_code=401, detail="Unknown or expired voice session."
            )
        if binding.expires_at <= datetime.now(UTC):
            self._voice_bindings.pop(voice_session_id, None)
            raise HTTPException(status_code=401, detail="Voice session has expired.")
        if binding.user_id != user_id:
            raise HTTPException(
                status_code=403,
                detail="Voice session does not belong to the authenticated user.",
            )

    def evict_inactive_sessions(self, *, now: float | None = None) -> int:
        """Evict expired or excess local lock entries without touching active locked turns."""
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
    url = base_url.rstrip("/") + "/api/profile"
    headers = {"Authorization": f"Bearer {token}"}
    resp: httpx.Response | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
                resp = await http.get(url, headers=headers)
            break
        except (httpx.ReadError, httpx.RemoteProtocolError, httpx.ConnectError):
            if attempt == 0:
                continue
            raise HTTPException(
                status_code=502,
                detail="Temporary connection error loading user profile.",
            ) from None
        except httpx.HTTPError:
            raise HTTPException(
                status_code=502,
                detail="Unable to reach commerce service for user profile.",
            ) from None
    assert resp is not None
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


def _are_kitchens_in_closed_window() -> bool:
    """Official dataset kitchens run 10:00-23:00 IST and 18:00-02:00 IST (all closed 02:00-09:59 IST)."""
    ist_hour = datetime.now(ZoneInfo("Asia/Kolkata")).hour
    return 2 <= ist_hour < 10


def _profile_coords(profile: dict[str, Any]) -> tuple[float, float] | None:
    if profile.get("latitude") is not None and profile.get("longitude") is not None:
        return (float(profile["latitude"]), float(profile["longitude"]))
    return None


def _build_user_context(
    profile: dict[str, Any],
    prefs: dict[str, Any] | None = None,
    weather: WeatherSnapshot | None = None,
) -> str:
    """Build grounded per-user identity, delivery location, dietary, weather, and preference context."""
    parts = [
        (
            f"Authenticated user profile: city={profile.get('city')}, "
            f"address={profile.get('address') or 'not specified'}, "
            f"diet={profile.get('diet')}, "
            f"allergens={profile.get('allergens')}, "
            f"default_budget_inr={profile.get('budget')}."
        )
    ]
    if weather is not None:
        hum = (
            f", humidity={weather.humidity_pct}%"
            if weather.humidity_pct is not None
            else ""
        )
        parts.append(
            f"Live weather in {profile.get('city')}: "
            f"{weather.temperature_c:.0f}°C, {weather.condition}, "
            f"precipitation={weather.precipitation_mm:.1f}mm{hum} "
            f"(source={weather.source})."
        )
    if prefs and int(prefs.get("sample_orders") or 0) > 0:
        parts.append(
            f"Past delivered-order preference summary (soft preference only): "
            f"frequent_dishes={prefs.get('frequent_dishes')}, "
            f"frequent_restaurants={prefs.get('frequent_restaurants')}."
        )
    return " ".join(parts)


async def _reconcile_lease_with_cart(lease: SessionLease, mcp: GenieMCPClient) -> None:
    """Reconcile pending confirmation against authoritative MCP cart after lease load."""
    needs_check = (
        lease.recovered_from_interruption
        or lease.recovered_from_corrupt_state
        or lease.memory.pending_binding is not None
    )
    if not needs_check:
        return
    try:
        current_cart = await mcp.read_cart()
    except Exception:
        # Fail closed on pending confirmation if authoritative cart cannot be verified.
        lease.memory.clear_pending_preview()
        return
    lease.memory.last_cart = current_cart
    b = lease.memory.pending_binding
    if b is not None and (
        current_cart is None
        or int(current_cart.get("version") or 0) != b.cart_version
        or int(current_cart.get("total_minor") or 0) != b.total_minor
    ):
        lease.memory.clear_pending_preview()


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
    session_store: SessionStore | None = None,
) -> FastAPI:
    runtime = GenieRuntime(settings, adapters=adapters, session_store=session_store)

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

    @app.get("/health/ready")
    def ready() -> dict[str, Any]:
        primary = runtime.adapters.get(ModelRole.PRIMARY)
        secondary = runtime.adapters.get(ModelRole.SECONDARY)
        return {
            "status": "ready",
            "session_durable": runtime.session_store.is_durable,
            "voice_available": runtime.settings.is_voice_configured,
            "primary_provider": runtime.settings.genie_primary_provider,
            "primary_model": primary.model_id if primary is not None else None,
            "secondary_provider": runtime.settings.genie_secondary_provider,
            "secondary_model": secondary.model_id if secondary is not None else None,
            "secondary_enabled": secondary is not None,
        }

    @app.get("/api/genie/context")
    async def get_context(token: str = Depends(require_bearer)) -> dict[str, Any]:
        """Bootstrap authenticated profile, authoritative MCP cart, G2 prefs & factual context."""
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
        cart, prefs, ctx_opts, history = await asyncio.gather(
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
            runtime.session_store.read_messages(
                user_id=str(profile["id"]),
                profile_version=int(profile.get("version") or 1),
            ),
        )
        closed_now = _are_kitchens_in_closed_window() and not (ctx_opts.eligible_dishes)
        return {
            "profile": profile,
            "cart": cart,
            "preferences": prefs,
            "contextual_options": ctx_opts.model_dump(mode="json"),
            "messages": history,
            "kitchens_open": not closed_now,
            "voice_available": runtime.settings.is_voice_configured and not closed_now,
            "session_durable": runtime.session_store.is_durable,
        }

    @app.post("/api/genie/session/reset")
    async def reset_session(
        token: str = Depends(require_bearer),
    ) -> dict[str, str]:
        """Reset active Genie chat context for New Chat without touching orders or preferences."""
        profile = await runtime.get_profile(token)
        try:
            await runtime.session_store.clear_session(user_id=str(profile["id"]))
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        return {"status": "reset"}

    async def _enforce_genie_quota(
        user_id: str, *, scope: str, per_min: int, per_hour: int
    ) -> None:
        try:
            ok_min, ok_hr = await asyncio.gather(
                runtime.session_store.check_quota(
                    scope=scope, user_id=user_id, limit=per_min, window_seconds=60
                ),
                runtime.session_store.check_quota(
                    scope=scope, user_id=user_id, limit=per_hour, window_seconds=3600
                ),
            )
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        if not ok_min or not ok_hr:
            retry_after = "60" if not ok_min else "3600"
            raise HTTPException(
                status_code=429,
                detail="Genie usage rate limit reached. Please wait a moment before trying again.",
                headers={"Retry-After": retry_after},
            )

    @app.post("/api/genie/chat/stream")
    async def chat_stream(
        body: ChatTurnRequest,
        token: str = Depends(require_bearer),
    ) -> StreamingResponse:
        """Stream genuine Bedrock ConverseStream deltas protected by cross-instance DB leases."""
        profile = await runtime.get_profile(token)
        user_id = str(profile["id"])
        profile_version = int(profile.get("version") or 1)
        await _enforce_genie_quota(user_id, scope="chat", per_min=20, per_hour=200)

        try:
            lease, prefs, weather = await asyncio.gather(
                runtime.session_store.acquire_lease(
                    user_id=user_id,
                    profile_version=profile_version,
                    lease_ttl_seconds=runtime.settings.session_lease_ttl_seconds,
                    retention_seconds=runtime.settings.session_retention_seconds,
                ),
                runtime.get_preferences(token),
                runtime.weather.get_weather(
                    str(profile.get("city") or "Bengaluru"),
                    coords=_profile_coords(profile),
                ),
            )
        except SessionBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

        mcp = runtime.make_mcp_client(token)
        orchestrator = GenieOrchestrator(
            adapters=runtime.adapters,
            tools=mcp,
            settings=runtime.settings,
            breakers=runtime.breakers,
        )

        extra_parts: list[str] = [_build_user_context(profile, prefs, weather)]
        if lease.recovered_from_interruption:
            extra_parts.append(
                "Previous turn was interrupted; authoritative cart has been refreshed. "
                "Do not blindly replay earlier mutations."
            )
        if body.group_id:
            try:
                async with httpx.AsyncClient(
                    timeout=5.0, transport=runtime.transport
                ) as http:
                    gresp = await http.get(
                        f"{runtime.settings.commerce_base_url.rstrip('/')}/api/groups/{body.group_id}",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                if gresp.status_code == 200:
                    g = gresp.json()
                    extra_parts.append(
                        f"Active group order context: group_id={g.get('group_id')}, "
                        f"status={g.get('status')}, is_host={g.get('is_host')}, "
                        f"restaurant={(g.get('restaurant') or {}).get('name')}, "
                        f"members={len(g.get('members') or [])}, "
                        f"total_minor={g.get('total_minor')}, budget_minor={g.get('budget_minor')}."
                    )
            except httpx.HTTPError:
                pass
        extra_context = " ".join(extra_parts)

        async def event_generator() -> AsyncIterator[str]:
            released = False
            try:
                await _reconcile_lease_with_cart(lease, mcp)
                async for ev in orchestrator.handle_turn_stream(
                    body.message,
                    lease.memory,
                    approved_confirmation_id=body.approved_confirmation_id,
                    channel="text",
                    extra_context=extra_context,
                ):
                    yield _sse_frame(ev.event, ev.data)
                try:
                    await runtime.session_store.save_state(
                        lease,
                        profile_version=profile_version,
                        retention_seconds=runtime.settings.session_retention_seconds,
                        release_lease=True,
                    )
                    released = True
                except (StaleLeaseError, SessionStorageError) as exc:
                    yield _sse_frame(
                        "turn_error",
                        {
                            "code": "SESSION_SAVE_CONFLICT",
                            "message": str(exc),
                            "partial_output_discarded": False,
                        },
                    )
            finally:
                if not released:
                    await runtime.session_store.release_lease(lease)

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
        """G3 live order tracking SSE stream (independent of conversational session lease)."""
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
        """Mint a Gemini Live v1beta interaction-scoped ephemeral token bound to the user."""
        profile, prefs = await asyncio.gather(
            runtime.get_profile(token),
            runtime.get_preferences(token),
        )
        user_id = str(profile["id"])
        profile_version = int(profile.get("version") or 1)
        if not runtime.settings.is_voice_configured:
            raise HTTPException(
                status_code=503,
                detail="Voice ordering is disabled until a final Gemini Live model is configured.",
            )
        if _are_kitchens_in_closed_window():
            raise HTTPException(
                status_code=503,
                detail="All Twiggy kitchens are closed right now (2:00 AM–10:00 AM IST). Voice ordering resumes at 10:00 AM IST.",
            )
        await _enforce_genie_quota(user_id, scope="voice_sess", per_min=5, per_hour=30)
        assert runtime.settings.gemini_live_model is not None
        mcp = runtime.make_mcp_client(token)
        cart, recent_msgs, weather = await asyncio.gather(
            mcp.read_cart(),
            runtime.session_store.read_messages(
                user_id=user_id, profile_version=profile_version
            ),
            runtime.weather.get_weather(
                str(profile.get("city") or "Bengaluru"),
                coords=_profile_coords(profile),
            ),
        )
        ist_now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%I:%M %p IST")
        ctx_parts = [
            "<user_context>",
            f"current_time_ist={ist_now}",
            _build_user_context(profile, prefs, weather),
        ]
        if isinstance(cart, dict) and (cart.get("items") or []):
            items_brief = ", ".join(
                f"{it.get('quantity', 1)}x {it.get('name', 'item')}"
                for it in (cart.get("items") or [])[:6]
            )
            total_inr = int(cart.get("total_minor") or 0) / 100
            ctx_parts.append(f"current_cart={items_brief} (total ₹{total_inr:.2f})")
        if recent_msgs:
            tail = " | ".join(
                f"{m['role']}: {m['text'][:120]}" for m in recent_msgs[-4:]
            )
            ctx_parts.append(f"recent_chat_context={tail}")
        ctx_parts.append("</user_context>")
        vsid = runtime.issue_voice_session_id(user_id)
        try:
            cfg = VoiceSessionConfig(model_id=runtime.settings.gemini_live_model)
            creds = await create_live_interaction_token(
                runtime.settings,
                cfg,
                voice_session_id=vsid,
                user_context="\n".join(ctx_parts),
            )
        except VoiceConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        return creds

    @app.post("/api/genie/voice/turn")
    async def voice_turn(
        body: VoiceTurnRequest,
        token: str = Depends(require_bearer),
    ) -> AgentReply:
        """Process one push-to-talk voice utterance through VoiceGateway & shared durable session.

        Voice turns can NEVER authorize order placement; checkout requires explicit UI confirmation.
        """
        profile = await runtime.get_profile(token)
        user_id = str(profile["id"])
        profile_version = int(profile.get("version") or 1)
        runtime.verify_voice_session(body.voice_session_id, user_id)
        await _enforce_genie_quota(
            user_id, scope="voice_turn", per_min=20, per_hour=200
        )

        try:
            lease, prefs, weather = await asyncio.gather(
                runtime.session_store.acquire_lease(
                    user_id=user_id,
                    profile_version=profile_version,
                    lease_ttl_seconds=runtime.settings.session_lease_ttl_seconds,
                    retention_seconds=runtime.settings.session_retention_seconds,
                ),
                runtime.get_preferences(token),
                runtime.weather.get_weather(
                    str(profile.get("city") or "Bengaluru"),
                    coords=_profile_coords(profile),
                ),
            )
        except SessionBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

        released = False
        try:
            # Deduplicate repeated voice utterance deliveries (reconnect / duplicate tool call).
            if body.utterance_id in lease.recent_utterance_ids:
                return AgentReply(
                    text="",
                    state=lease.memory.state,
                    pending_confirmation_id=lease.memory.pending_confirmation_id,
                    requires_high_value_approval=lease.memory.requires_high_value_approval,
                    cart=lease.memory.last_cart,
                    ignored=True,
                    trace=TurnTrace(
                        route_role=ModelRole.PRIMARY,
                        route_reason="duplicate_voice_utterance_ignored",
                        states=[lease.memory.state],
                    ),
                )

            mcp = runtime.make_mcp_client(token)
            await _reconcile_lease_with_cart(lease, mcp)
            orchestrator = GenieOrchestrator(
                adapters=runtime.adapters,
                tools=mcp,
                settings=runtime.settings,
                breakers=runtime.breakers,
            )
            gateway = VoiceGateway(orchestrator)
            vsession = VoiceSession(
                user_id=user_id,
                memory=lease.memory,
                config=VoiceSessionConfig(
                    model_id=runtime.settings.gemini_live_model or "gemini-live-1"
                ),
            )
            reply = await gateway.process_transcript(
                vsession,
                body.utterance,
                is_background_speech=body.is_background_speech,
                is_final=body.is_final,
                extra_context=_build_user_context(profile, prefs, weather),
            )
            if not reply.ignored:
                lease.recent_utterance_ids.append(body.utterance_id)
                await runtime.session_store.save_state(
                    lease,
                    profile_version=profile_version,
                    retention_seconds=runtime.settings.session_retention_seconds,
                    release_lease=True,
                )
                released = True
            return reply
        except StaleLeaseError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        finally:
            if not released:
                await runtime.session_store.release_lease(lease)

    return app


app = create_genie_app()
