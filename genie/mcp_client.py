"""Authenticated MCP-only client for Twiggy Genie (strict 8-tool boundary).

Supports shared httpx.AsyncBaseTransport TCP/TLS connection pooling with strict per-user
Bearer isolation (never placing credentials in shared mutable headers) and bounded TTL
caching of the static 8-tool MCP schema definitions.
"""

import asyncio
from time import monotonic, perf_counter
from typing import Any

import httpx
import jsonschema  # type: ignore[import-untyped]
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from genie.resilience import sanitize_untrusted_text, sanitize_untrusted_value
from genie.schemas import ToolCall, ToolResult, ToolSpec, ToolTrace

ALLOWED_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
)
READ_ONLY_TOOLS = frozenset(
    {"search_restaurants", "get_menu", "view_cart", "track_order"}
)
MUTATING_TOOLS = frozenset(
    {"add_to_cart", "preview_order", "place_order", "cancel_order"}
)

TOOL_OPERATION_LABELS: dict[str, str] = {
    "search_restaurants": "Searching eligible restaurants & dishes",
    "get_menu": "Fetching eligible restaurant menu",
    "add_to_cart": "Updating authenticated cart",
    "view_cart": "Reading current cart",
    "preview_order": "Validating cart & generating order preview",
    "place_order": "Placing confirmed order",
    "track_order": "Checking live order status",
    "cancel_order": "Cancelling order",
}


class ToolSchemaCache:
    """Bounded TTL cache for static MCP tool schemas keyed by normalized MCP URL."""

    def __init__(self, *, ttl_seconds: float = 300.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._entries: dict[str, tuple[float, list[ToolSpec]]] = {}

    def get(self, mcp_url: str) -> list[ToolSpec] | None:
        entry = self._entries.get(mcp_url)
        if entry is None:
            return None
        if (monotonic() - entry[0]) >= self.ttl_seconds:
            self._entries.pop(mcp_url, None)
            return None
        return list(entry[1])

    def set(self, mcp_url: str, tools: list[ToolSpec]) -> None:
        if len(self._entries) >= 16:
            self._entries.clear()
        self._entries[mcp_url] = (monotonic(), list(tools))

    def invalidate(self, mcp_url: str) -> None:
        self._entries.pop(mcp_url, None)


def sanitize_tool_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Sanitize untrusted strings in MCP output while preserving pagination and all eligible rows."""
    if "error" in payload and payload["error"] is not None:
        err = payload["error"]
        return {
            "error": {
                "code": err.get("code"),
                "message": sanitize_untrusted_text(
                    str(err.get("message", "")), max_chars=240
                ),
                "retryable": bool(err.get("retryable", False)),
            }
        }
    if "data" in payload and payload["data"] is not None:
        return {"data": sanitize_untrusted_value(payload["data"], max_chars=300)}
    return sanitize_untrusted_value(payload, max_chars=300)


class GenieMCPClient:
    """Per-user authenticated client to Twiggy's Streamable HTTP MCP server."""

    def __init__(
        self,
        mcp_url: str,
        bearer_token: str,
        *,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        tool_cache: ToolSchemaCache | None = None,
    ) -> None:
        self.mcp_url = mcp_url.rstrip("/")
        self._bearer = bearer_token
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self._tool_cache = tool_cache
        self._tools: list[ToolSpec] = []
        self._schemas: dict[str, dict[str, Any]] = {}

    def _make_http_client(self) -> httpx.AsyncClient:
        """Create a user-scoped client reusing the shared connection pool without sharing auth headers."""
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            headers={"Authorization": f"Bearer {self._bearer}"},
            transport=self._transport,
        )

    async def discover_tools(self) -> list[ToolSpec]:
        if self._tools:
            return list(self._tools)
        if self._tool_cache is not None:
            cached = self._tool_cache.get(self.mcp_url)
            if cached is not None:
                self._tools = cached
                self._schemas = {t.name: t.input_schema for t in cached}
                return list(cached)
        async with (
            self._make_http_client() as http,
            streamable_http_client(self.mcp_url, http_client=http) as (
                read,
                write,
                _,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            resp = await session.list_tools()
            discovered: list[ToolSpec] = []
            for t in resp.tools:
                if t.name not in ALLOWED_TOOLS:
                    continue
                schema = dict(t.inputSchema or {})
                spec = ToolSpec(
                    name=t.name,
                    description=t.description or "",
                    input_schema=schema,
                    read_only=t.name in READ_ONLY_TOOLS,
                )
                discovered.append(spec)
                self._schemas[t.name] = schema
            self._tools = discovered
            if self._tool_cache is not None and discovered:
                self._tool_cache.set(self.mcp_url, discovered)
        return list(self._tools)

    def _validate_arguments(self, name: str, arguments: dict[str, Any]) -> str | None:
        schema = self._schemas.get(name)
        if not schema:
            return None
        try:
            jsonschema.validate(instance=arguments, schema=schema)
            return None
        except jsonschema.ValidationError as exc:
            return sanitize_untrusted_text(exc.message, max_chars=200)

    def _precheck_call(self, call: ToolCall) -> tuple[ToolResult, ToolTrace] | None:
        label = TOOL_OPERATION_LABELS.get(call.name, f"Running {call.name}")
        if call.name not in ALLOWED_TOOLS:
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=True,
                    payload={
                        "error": {
                            "code": "UNKNOWN_TOOL",
                            "message": "Tool is outside the authorized 8-tool MCP allowlist.",
                            "retryable": False,
                        }
                    },
                ),
                ToolTrace(
                    tool=call.name,
                    operation_label=label,
                    latency_ms=0.0,
                    is_error=True,
                    error_code="UNKNOWN_TOOL",
                ),
            )
        schema_err = self._validate_arguments(call.name, call.arguments)
        if schema_err is not None:
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=True,
                    payload={
                        "error": {
                            "code": "INVALID_ARGUMENTS",
                            "message": f"Arguments failed MCP schema validation: {schema_err}",
                            "retryable": False,
                        }
                    },
                ),
                ToolTrace(
                    tool=call.name,
                    operation_label=label,
                    latency_ms=0.0,
                    is_error=True,
                    error_code="INVALID_ARGUMENTS",
                ),
            )
        return None

    async def execute_batch(
        self, calls: list[ToolCall]
    ) -> tuple[list[ToolResult], list[ToolTrace]]:
        """Execute independent read-only calls concurrently; reuse one initialized session for sequential batches."""
        if not self._tools:
            await self.discover_tools()
        if all(c.name in READ_ONLY_TOOLS for c in calls) and len(calls) > 1:
            pairs = await asyncio.gather(*(self.execute_one(c) for c in calls))
            return [p[0] for p in pairs], [p[1] for p in pairs]

        results: list[ToolResult] = []
        traces: list[ToolTrace] = []
        if len(calls) <= 1:
            for call in calls:
                res, tr = await self.execute_one(call)
                results.append(res)
                traces.append(tr)
            return results, traces

        # Reuse one user-scoped ClientSession across sequential calls in a batch.
        try:
            async with (
                self._make_http_client() as http,
                streamable_http_client(self.mcp_url, http_client=http) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                for call in calls:
                    pre = self._precheck_call(call)
                    if pre is not None:
                        results.append(pre[0])
                        traces.append(pre[1])
                        continue
                    res, tr = await self._call_in_session(session, call)
                    results.append(res)
                    traces.append(tr)
                return results, traces
        except Exception:  # noqa: BLE001
            # Fall back to isolated per-call execution only for calls not yet executed.
            for call in calls[len(results) :]:
                res, tr = await self.execute_one(call)
                results.append(res)
                traces.append(tr)
            return results, traces

    async def _call_in_session(
        self, session: ClientSession, call: ToolCall
    ) -> tuple[ToolResult, ToolTrace]:
        label = TOOL_OPERATION_LABELS.get(call.name, f"Running {call.name}")
        t0 = perf_counter()
        try:
            outcome = await session.call_tool(call.name, call.arguments)
            ms = round((perf_counter() - t0) * 1000, 2)
            sanitized = sanitize_tool_payload(dict(outcome.structuredContent or {}))
            err_code = (
                sanitized.get("error", {}).get("code") if outcome.isError else None
            )
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=bool(outcome.isError),
                    payload=sanitized,
                ),
                ToolTrace(
                    tool=call.name,
                    operation_label=label,
                    latency_ms=ms,
                    is_error=bool(outcome.isError),
                    error_code=err_code,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            return await self._handle_transport_failure(call, exc, perf_counter() - t0)

    async def _reconcile_after_uncertain_mutation(
        self, call: ToolCall
    ) -> dict[str, Any] | None:
        """Probe authoritative read-only state after an ambiguous mutation failure."""
        try:
            async with (
                self._make_http_client() as http,
                streamable_http_client(self.mcp_url, http_client=http) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                if call.name == "cancel_order" and call.arguments.get("order_id"):
                    outcome = await session.call_tool(
                        "track_order", {"order_id": str(call.arguments["order_id"])}
                    )
                    raw = dict(outcome.structuredContent or {})
                    if not outcome.isError and "data" in raw:
                        return {"order": sanitize_untrusted_value(raw["data"])}
                outcome = await session.call_tool("view_cart", {})
                raw = dict(outcome.structuredContent or {})
                if not outcome.isError and "data" in raw:
                    return {"cart": sanitize_untrusted_value(raw["data"])}
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _handle_transport_failure(
        self, call: ToolCall, exc: Exception, elapsed_seconds: float
    ) -> tuple[ToolResult, ToolTrace]:
        label = TOOL_OPERATION_LABELS.get(call.name, f"Running {call.name}")
        ms = round(elapsed_seconds * 1000, 2)
        is_mut = call.name in MUTATING_TOOLS
        code = "MUTATION_TIMEOUT_RECONCILE" if is_mut else "MCP_TRANSPORT_ERROR"
        reconciled = (
            await self._reconcile_after_uncertain_mutation(call) if is_mut else None
        )
        error_payload: dict[str, Any] = {
            "error": {
                "code": code,
                "message": f"MCP transport failed ({type(exc).__name__})."
                + (
                    " Do not blindly replay the mutation; check reconciled_state first."
                    if is_mut
                    else ""
                ),
                "retryable": not is_mut,
            }
        }
        if reconciled is not None:
            error_payload["reconciled_state"] = reconciled
        return (
            ToolResult(
                call_id=call.call_id,
                name=call.name,
                is_error=True,
                payload=error_payload,
            ),
            ToolTrace(
                tool=call.name,
                operation_label=label,
                latency_ms=ms,
                is_error=True,
                error_code=code,
            ),
        )

    async def execute_one(self, call: ToolCall) -> tuple[ToolResult, ToolTrace]:
        pre = self._precheck_call(call)
        if pre is not None:
            return pre
        t0 = perf_counter()
        try:
            async with (
                self._make_http_client() as http,
                streamable_http_client(self.mcp_url, http_client=http) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                return await self._call_in_session(session, call)
        except Exception as exc:  # noqa: BLE001
            return await self._handle_transport_failure(call, exc, perf_counter() - t0)

    async def read_cart(self) -> dict[str, Any] | None:
        """Fetch authoritative MCP cart state so UI and evaluator never diverge."""
        res, _ = await self.execute_one(
            ToolCall(call_id="sync_view_cart", name="view_cart", arguments={})
        )
        if res.is_error:
            return None
        data = res.payload.get("data")
        return dict(data) if isinstance(data, dict) else None

    async def read_order(self, order_id: str) -> dict[str, Any] | None:
        """Fetch authoritative MCP order state."""
        res, _ = await self.execute_one(
            ToolCall(
                call_id="sync_track_order",
                name="track_order",
                arguments={"order_id": order_id},
            )
        )
        if res.is_error:
            return None
        data = res.payload.get("data")
        return dict(data) if isinstance(data, dict) else None
