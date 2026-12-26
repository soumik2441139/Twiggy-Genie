"""Durable PostgreSQL-backed Genie session repository with lease ownership & fencing.

Transaction discipline:
- All database operations use short, atomic transactions.
- No PostgreSQL connection or transaction is EVER held open during Bedrock inference,
  MCP network calls, voice interactions, or SSE streaming.
- No credentials, tokens, locks, transports, or hidden model reasoning are persisted.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Any, Literal, Protocol

from pydantic import Field, ValidationError

from genie.orchestrator import SessionMemory
from genie.schemas import (
    AgentState,
    Message,
    PendingPreviewBinding,
    Schema,
    SessionConstraints,
)

SESSION_SCHEMA_VERSION = 1
MAX_PERSISTED_MESSAGES = 48
MAX_PERSISTED_STATE_BYTES = 120_000
MAX_UTTERANCE_IDS = 32


class SessionBusyError(RuntimeError):
    """Raised when another execution environment currently holds the user's session lease."""


class StaleLeaseError(RuntimeError):
    """Raised when a stale worker attempts to commit after losing lease ownership."""


class SessionStorageError(RuntimeError):
    """Raised when durable session storage is unavailable or misconfigured."""


class PersistedSessionState(Schema):
    """Explicit, bounded, typed session payload stored in genie_sessions.state_json."""

    schema_version: Literal[1] = 1
    turn_index: int = Field(default=0, ge=0)
    state: AgentState = AgentState.IDLE
    messages: list[Message] = Field(default_factory=list)
    active_constraints: SessionConstraints = Field(default_factory=SessionConstraints)
    pending_binding: PendingPreviewBinding | None = None
    recent_utterance_ids: list[str] = Field(default_factory=list)
    in_flight_mutation: str | None = None


@dataclass
class SessionLease:
    """Active cross-instance execution lease for one authenticated user's session."""

    user_id: str
    lease_owner: str
    state_version: int
    memory: SessionMemory
    recent_utterance_ids: list[str]
    recovered_from_interruption: bool = False
    recovered_from_corrupt_state: bool = False


def _trim_messages_preserving_pairs(
    messages: list[Message], max_messages: int = MAX_PERSISTED_MESSAGES
) -> list[Message]:
    """Bound message count while starting cleanly on a non-tool-result user turn."""
    trimmed = list(messages)
    if len(trimmed) <= max_messages:
        return trimmed
    cut = len(trimmed) - max_messages
    while cut < len(trimmed) - 1:
        cand = trimmed[cut]
        if cand.role == "user" and not cand.tool_results:
            break
        cut += 1
    if trimmed[cut].role == "user" and not trimmed[cut].tool_results:
        return trimmed[cut:]
    return trimmed[-max_messages:]


def serialize_session_memory(
    memory: SessionMemory,
    *,
    recent_utterance_ids: list[str] | None = None,
    in_flight_mutation: str | None = None,
) -> dict[str, Any]:
    """Serialize SessionMemory into a validated, size-bounded JSONB dictionary."""
    msgs = _trim_messages_preserving_pairs(memory.messages, MAX_PERSISTED_MESSAGES)
    utterances = list(recent_utterance_ids or [])[-MAX_UTTERANCE_IDS:]

    while True:
        payload = PersistedSessionState(
            schema_version=SESSION_SCHEMA_VERSION,
            turn_index=memory.turn_index,
            state=memory.state,
            messages=msgs,
            active_constraints=memory.active_constraints,
            pending_binding=memory.pending_binding,
            recent_utterance_ids=utterances,
            in_flight_mutation=in_flight_mutation,
        )
        dumped = payload.model_dump(mode="json")
        encoded_size = len(json.dumps(dumped, separators=(",", ":")).encode("utf-8"))
        if encoded_size <= MAX_PERSISTED_STATE_BYTES or len(msgs) <= 2:
            if encoded_size > MAX_PERSISTED_STATE_BYTES:
                # Drop older message text if still oversized rather than failing silently
                dumped["messages"] = []
            return dumped
        msgs = _trim_messages_preserving_pairs(msgs[2:], max(2, len(msgs) - 2))


def deserialize_session_memory(
    raw: dict[str, Any] | None,
    *,
    user_id: str,
    profile_version: int,
) -> tuple[SessionMemory, list[str], bool, bool]:
    """Validate stored JSONB into SessionMemory; fail safely on corrupt/unsupported state.

    Returns (memory, recent_utterance_ids, recovered_from_interruption, recovered_from_corrupt).
    """
    if not raw:
        return (
            SessionMemory(user_id=user_id, profile_version=profile_version),
            [],
            False,
            False,
        )
    try:
        parsed = PersistedSessionState.model_validate(raw)
    except ValidationError:
        # Fail safely: never reconstruct authorization from malformed state.
        return (
            SessionMemory(user_id=user_id, profile_version=profile_version),
            [],
            False,
            True,
        )

    mem = SessionMemory(user_id=user_id, profile_version=profile_version)
    mem.messages = _trim_messages_preserving_pairs(parsed.messages)
    mem.state = parsed.state
    mem.active_constraints = parsed.active_constraints
    mem.pending_binding = parsed.pending_binding
    mem.turn_index = parsed.turn_index
    # Invalidate pending confirmation if profile_version changed or preview expired.
    if mem.pending_binding is not None and (
        mem.pending_binding.profile_version != profile_version
        or mem.pending_binding.is_expired()
    ):
        mem.clear_pending_preview()

    interrupted = parsed.in_flight_mutation is not None
    if interrupted:
        # Never preserve unverified confirmation across an interrupted mutation.
        mem.clear_pending_preview()

    return (
        mem,
        list(parsed.recent_utterance_ids[-MAX_UTTERANCE_IDS:]),
        interrupted,
        False,
    )


class SessionStore(Protocol):
    """Cross-instance session store contract."""

    is_durable: bool

    async def acquire_lease(
        self,
        *,
        user_id: str,
        profile_version: int,
        lease_ttl_seconds: int = 45,
        retention_seconds: int = 86400,
    ) -> SessionLease: ...

    async def renew_lease(
        self,
        lease: SessionLease,
        *,
        lease_ttl_seconds: int = 45,
    ) -> None: ...

    async def save_state(
        self,
        lease: SessionLease,
        *,
        profile_version: int,
        retention_seconds: int = 86400,
        in_flight_mutation: str | None = None,
        release_lease: bool = False,
    ) -> None: ...

    async def release_lease(self, lease: SessionLease) -> None: ...

    async def read_messages(
        self, *, user_id: str, profile_version: int
    ) -> list[dict[str, str]]: ...

    async def clear_session(self, *, user_id: str) -> None: ...

    async def cleanup_expired(self) -> int: ...

    async def check_quota(
        self,
        *,
        scope: str,
        user_id: str,
        limit: int,
        window_seconds: int = 60,
    ) -> bool: ...


class InMemorySessionStore:
    """Explicit development/offline-test session store implementing lease & version fencing.

    Never used silently in production.
    """

    is_durable: bool = False

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}
        self._quotas: dict[tuple[str, int], int] = {}
        self._lock = asyncio.Lock()

    async def acquire_lease(
        self,
        *,
        user_id: str,
        profile_version: int,
        lease_ttl_seconds: int = 45,
        retention_seconds: int = 86400,
    ) -> SessionLease:
        async with self._lock:
            now = datetime.now(UTC)
            row = self._rows.get(user_id)
            if row is not None:
                if row["expires_at"] <= now and (
                    row["lease_owner"] is None or row["lease_expires_at"] <= now
                ):
                    self._rows.pop(user_id, None)
                    row = None
                elif row["lease_owner"] is not None and row["lease_expires_at"] > now:
                    raise SessionBusyError(
                        "Another Genie request is currently running for your session. Please wait."
                    )

            owner = f"lease_{token_urlsafe(12)}"
            lease_exp = now + timedelta(seconds=lease_ttl_seconds)
            if row is None:
                row = {
                    "state_json": {},
                    "state_version": 1,
                    "profile_version": profile_version,
                    "lease_owner": owner,
                    "lease_expires_at": lease_exp,
                    "updated_at": now,
                    "expires_at": now + timedelta(seconds=retention_seconds),
                }
                self._rows[user_id] = row
            else:
                row["lease_owner"] = owner
                row["lease_expires_at"] = lease_exp

            mem, utt_ids, interrupted, corrupt = deserialize_session_memory(
                row["state_json"],
                user_id=user_id,
                profile_version=profile_version,
            )
            return SessionLease(
                user_id=user_id,
                lease_owner=owner,
                state_version=int(row["state_version"]),
                memory=mem,
                recent_utterance_ids=utt_ids,
                recovered_from_interruption=interrupted,
                recovered_from_corrupt_state=corrupt,
            )

    async def renew_lease(
        self,
        lease: SessionLease,
        *,
        lease_ttl_seconds: int = 45,
    ) -> None:
        async with self._lock:
            row = self._rows.get(lease.user_id)
            if (
                row is None
                or row["lease_owner"] != lease.lease_owner
                or row["state_version"] != lease.state_version
            ):
                raise StaleLeaseError(
                    "Session ownership was lost before lease renewal."
                )
            row["lease_expires_at"] = datetime.now(UTC) + timedelta(
                seconds=lease_ttl_seconds
            )

    async def save_state(
        self,
        lease: SessionLease,
        *,
        profile_version: int,
        retention_seconds: int = 86400,
        in_flight_mutation: str | None = None,
        release_lease: bool = False,
    ) -> None:
        async with self._lock:
            row = self._rows.get(lease.user_id)
            if (
                row is None
                or row["lease_owner"] != lease.lease_owner
                or row["state_version"] != lease.state_version
            ):
                raise StaleLeaseError(
                    "Stale worker attempted to overwrite a newer session state."
                )
            now = datetime.now(UTC)
            row["state_json"] = serialize_session_memory(
                lease.memory,
                recent_utterance_ids=lease.recent_utterance_ids,
                in_flight_mutation=in_flight_mutation,
            )
            row["state_version"] = int(row["state_version"]) + 1
            row["profile_version"] = profile_version
            row["updated_at"] = now
            row["expires_at"] = now + timedelta(seconds=retention_seconds)
            if release_lease:
                row["lease_owner"] = None
                row["lease_expires_at"] = None
            lease.state_version = int(row["state_version"])

    async def release_lease(self, lease: SessionLease) -> None:
        async with self._lock:
            row = self._rows.get(lease.user_id)
            if row is not None and row["lease_owner"] == lease.lease_owner:
                row["lease_owner"] = None
                row["lease_expires_at"] = None

    async def cleanup_expired(self) -> int:
        async with self._lock:
            now = datetime.now(UTC)
            expired = [
                uid
                for uid, row in self._rows.items()
                if row["expires_at"] <= now
                and (row["lease_owner"] is None or row["lease_expires_at"] <= now)
            ]
            for uid in expired:
                self._rows.pop(uid, None)
            return len(expired)

    async def read_messages(
        self, *, user_id: str, profile_version: int
    ) -> list[dict[str, str]]:
        async with self._lock:
            row = self._rows.get(user_id)
            if row is None or row["expires_at"] <= datetime.now(UTC):
                return []
            mem, _, _, _ = deserialize_session_memory(
                row["state_json"], user_id=user_id, profile_version=profile_version
            )
            return [
                {"role": m.role, "text": m.text}
                for m in mem.messages
                if m.role in ("user", "assistant") and m.text.strip()
            ]

    async def clear_session(self, *, user_id: str) -> None:
        async with self._lock:
            self._rows.pop(user_id, None)

    async def check_quota(
        self,
        *,
        scope: str,
        user_id: str,
        limit: int,
        window_seconds: int = 60,
    ) -> bool:
        bucket_id = int(datetime.now(UTC).timestamp()) // max(1, window_seconds)
        key = f"gq:{scope}:{user_id}"[:64]
        async with self._lock:
            count = self._quotas.get((key, bucket_id), 0) + 1
            self._quotas[(key, bucket_id)] = count
            return count <= limit


class PostgresSessionStore:
    """Durable PostgreSQL-backed session store using short atomic psycopg transactions.

    Reuses a single warm TLS connection per process (guarded by a threading.Lock,
    with automatic reconnect on error) so turns avoid repeated TLS/SCRAM handshakes
    while still keeping every transaction strictly short (never held during LLM/MCP calls).
    """

    is_durable: bool = True

    def __init__(self, database_url: str, *, connect_timeout: int = 5) -> None:
        # Normalize SQLAlchemy-style postgresql+psycopg:// URLs for raw psycopg.
        self._dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        self._connect_timeout = connect_timeout
        self._conn_lock = threading.Lock()
        self._conn: Any = None

    def _open_conn(self) -> Any:
        try:
            import psycopg  # type: ignore[import-untyped,import-not-found]
        except ImportError as exc:
            raise SessionStorageError(
                "psycopg is required for durable PostgreSQL Genie sessions."
            ) from exc
        try:
            return psycopg.connect(
                self._dsn,
                connect_timeout=self._connect_timeout,
                prepare_threshold=None,
            )
        except Exception as exc:
            raise SessionStorageError(
                f"Unable to connect to durable session database: {type(exc).__name__}"
            ) from exc

    @contextlib.contextmanager
    def _connect(self) -> Iterator[Any]:
        """Yield a warm psycopg connection for one short atomic transaction."""
        with self._conn_lock:
            conn = self._conn
            if (
                conn is None
                or getattr(conn, "closed", True)
                or getattr(conn, "broken", False)
            ):
                if conn is not None:
                    with contextlib.suppress(Exception):
                        conn.close()
                conn = self._open_conn()
                self._conn = conn
            try:
                yield conn
            except Exception:
                # Reset connection on any DB error so next call opens a clean one.
                with contextlib.suppress(Exception):
                    conn.rollback()
                with contextlib.suppress(Exception):
                    conn.close()
                self._conn = None
                raise

    def _acquire_sync(
        self,
        user_id: str,
        profile_version: int,
        lease_ttl_seconds: int,
        retention_seconds: int,
    ) -> SessionLease:
        owner = f"lease_{token_urlsafe(12)}"
        try:
            with self._connect() as conn, conn.cursor() as cur:
                # Ensure row exists if missing (zero side effect if already present).
                cur.execute(
                    """
                    INSERT INTO genie_sessions (
                        user_id, state_json, state_version, schema_version,
                        profile_version, lease_owner, lease_expires_at,
                        updated_at, expires_at
                    )
                    VALUES (
                        %s, '{}'::jsonb, 1, %s, %s, NULL, NULL,
                        NOW(), NOW() + (%s * INTERVAL '1 second')
                    )
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    (
                        user_id,
                        SESSION_SCHEMA_VERSION,
                        profile_version,
                        retention_seconds,
                    ),
                )
                # Atomically acquire lease only if unowned or expired per PostgreSQL NOW().
                cur.execute(
                    """
                    UPDATE genie_sessions
                    SET lease_owner = %s,
                        lease_expires_at = NOW() + (%s * INTERVAL '1 second')
                    WHERE user_id = %s
                      AND (lease_owner IS NULL OR lease_expires_at <= NOW())
                    RETURNING state_json, state_version, expires_at <= NOW() AS is_expired
                    """,
                    (owner, lease_ttl_seconds, user_id),
                )
                row = cur.fetchone()
                conn.commit()
        except SessionStorageError:
            raise
        except Exception as exc:
            raise SessionStorageError(
                f"Durable session lease acquisition failed: {type(exc).__name__}"
            ) from exc

        if row is None:
            raise SessionBusyError(
                "Another Genie request is currently running for your session. Please wait."
            )

        raw_state = None if row[2] else row[0]
        mem, utt_ids, interrupted, corrupt = deserialize_session_memory(
            raw_state,
            user_id=user_id,
            profile_version=profile_version,
        )
        return SessionLease(
            user_id=user_id,
            lease_owner=owner,
            state_version=int(row[1]),
            memory=mem,
            recent_utterance_ids=utt_ids,
            recovered_from_interruption=interrupted,
            recovered_from_corrupt_state=corrupt,
        )

    async def acquire_lease(
        self,
        *,
        user_id: str,
        profile_version: int,
        lease_ttl_seconds: int = 45,
        retention_seconds: int = 86400,
    ) -> SessionLease:
        return await asyncio.to_thread(
            self._acquire_sync,
            user_id,
            profile_version,
            lease_ttl_seconds,
            retention_seconds,
        )

    def _renew_sync(self, lease: SessionLease, lease_ttl_seconds: int) -> None:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE genie_sessions
                    SET lease_expires_at = NOW() + (%s * INTERVAL '1 second')
                    WHERE user_id = %s
                      AND lease_owner = %s
                      AND state_version = %s
                    RETURNING lease_expires_at
                    """,
                    (
                        lease_ttl_seconds,
                        lease.user_id,
                        lease.lease_owner,
                        lease.state_version,
                    ),
                )
                row = cur.fetchone()
                conn.commit()
        except SessionStorageError:
            raise
        except Exception as exc:
            raise SessionStorageError(
                f"Durable session lease renewal failed: {type(exc).__name__}"
            ) from exc
        if row is None:
            raise StaleLeaseError("Session ownership was lost before lease renewal.")

    async def renew_lease(
        self,
        lease: SessionLease,
        *,
        lease_ttl_seconds: int = 45,
    ) -> None:
        await asyncio.to_thread(self._renew_sync, lease, lease_ttl_seconds)

    def _save_sync(
        self,
        lease: SessionLease,
        profile_version: int,
        retention_seconds: int,
        in_flight_mutation: str | None,
        release_lease: bool,
    ) -> int:
        serialized = json.dumps(
            serialize_session_memory(
                lease.memory,
                recent_utterance_ids=lease.recent_utterance_ids,
                in_flight_mutation=in_flight_mutation,
            ),
            separators=(",", ":"),
        )
        lease_sql = (
            ", lease_owner = NULL, lease_expires_at = NULL" if release_lease else ""
        )
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE genie_sessions
                    SET state_json = %s::jsonb,
                        state_version = state_version + 1,
                        schema_version = %s,
                        profile_version = %s,
                        updated_at = NOW(),
                        expires_at = NOW() + (%s * INTERVAL '1 second')
                        {lease_sql}
                    WHERE user_id = %s
                      AND lease_owner = %s
                      AND state_version = %s
                    RETURNING state_version
                    """,
                    (
                        serialized,
                        SESSION_SCHEMA_VERSION,
                        profile_version,
                        retention_seconds,
                        lease.user_id,
                        lease.lease_owner,
                        lease.state_version,
                    ),
                )
                row = cur.fetchone()
                conn.commit()
        except SessionStorageError:
            raise
        except Exception as exc:
            raise SessionStorageError(
                f"Durable session save failed: {type(exc).__name__}"
            ) from exc
        if row is None:
            raise StaleLeaseError(
                "Stale worker attempted to overwrite a newer session state."
            )
        return int(row[0])

    async def save_state(
        self,
        lease: SessionLease,
        *,
        profile_version: int,
        retention_seconds: int = 86400,
        in_flight_mutation: str | None = None,
        release_lease: bool = False,
    ) -> None:
        new_version = await asyncio.to_thread(
            self._save_sync,
            lease,
            profile_version,
            retention_seconds,
            in_flight_mutation,
            release_lease,
        )
        lease.state_version = new_version

    def _release_sync(self, lease: SessionLease) -> None:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE genie_sessions
                    SET lease_owner = NULL, lease_expires_at = NULL
                    WHERE user_id = %s AND lease_owner = %s
                    """,
                    (lease.user_id, lease.lease_owner),
                )
                conn.commit()
        except Exception:
            # Release is best-effort on exit; lease_expires_at bounds recovery.
            return

    async def release_lease(self, lease: SessionLease) -> None:
        await asyncio.to_thread(self._release_sync, lease)

    def _cleanup_sync(self) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM genie_sessions
                WHERE expires_at < NOW()
                  AND (lease_owner IS NULL OR lease_expires_at <= NOW())
                """
            )
            deleted = int(cur.rowcount or 0)
            conn.commit()
            return deleted

    async def cleanup_expired(self) -> int:
        return await asyncio.to_thread(self._cleanup_sync)

    def _read_messages_sync(
        self, user_id: str, profile_version: int
    ) -> list[dict[str, str]]:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT state_json
                    FROM genie_sessions
                    WHERE user_id = %s
                      AND expires_at > NOW()
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
                conn.commit()
        except Exception:
            return []
        if row is None or not row[0]:
            return []
        mem, _, _, _ = deserialize_session_memory(
            row[0], user_id=user_id, profile_version=profile_version
        )
        return [
            {"role": m.role, "text": m.text}
            for m in mem.messages
            if m.role in ("user", "assistant") and m.text.strip()
        ]

    async def read_messages(
        self, *, user_id: str, profile_version: int
    ) -> list[dict[str, str]]:
        return await asyncio.to_thread(
            self._read_messages_sync, user_id, profile_version
        )

    def _clear_sync(self, user_id: str) -> None:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM genie_sessions WHERE user_id = %s",
                    (user_id,),
                )
                conn.commit()
        except Exception as exc:
            raise SessionStorageError(
                f"Durable session reset failed: {type(exc).__name__}"
            ) from exc

    async def clear_session(self, *, user_id: str) -> None:
        await asyncio.to_thread(self._clear_sync, user_id)

    def _check_quota_sync(
        self, scope: str, user_id: str, limit: int, window_seconds: int
    ) -> bool:
        import hashlib

        now_s = int(datetime.now(UTC).timestamp())
        window_mins = max(1, window_seconds // 60)
        # Store bucket start in epoch-minutes so maintenance.py's minute-based
        # retention cutoff never prunes active hourly or per-minute quotas.
        bucket_minute = (now_s // max(1, window_seconds)) * window_mins
        uid_hash = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:32]
        key = f"gq:{scope}:{window_seconds}:{uid_hash}"[:64]
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO rate_buckets (key, minute, count)
                    VALUES (%s, %s, 1)
                    ON CONFLICT (key, minute)
                    DO UPDATE SET count = rate_buckets.count + 1
                    RETURNING count
                    """,
                    (key, bucket_minute),
                )
                row = cur.fetchone()
                conn.commit()
                return row is not None and int(row[0]) <= limit
        except Exception as exc:
            # Fail closed on quota store failure so paid inference cannot bypass limits.
            raise SessionStorageError(
                f"Quota enforcement failed: {type(exc).__name__}"
            ) from exc

    async def check_quota(
        self,
        *,
        scope: str,
        user_id: str,
        limit: int,
        window_seconds: int = 60,
    ) -> bool:
        return await asyncio.to_thread(
            self._check_quota_sync, scope, user_id, limit, window_seconds
        )
