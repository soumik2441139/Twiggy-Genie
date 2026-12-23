"""Authenticated MCP-only client for Twiggy Genie (strict 8-tool boundary)."""

import asyncio
from time import perf_counter
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from genie.resilience import sanitize_untrusted_text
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


def compress_tool_payload(tool_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Project compact, sanitized tool data to prevent context bloat and injection."""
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
    data = payload.get("data")
    if not isinstance(data, dict):
        return payload

    if tool_name == "search_restaurants":
        restaurants = []
        for r in (data.get("restaurants") or [])[:5]:
            restaurants.append(
                {
                    "restaurant_id": r.get("restaurant_id"),
                    "name": sanitize_untrusted_text(
                        str(r.get("name", "")), max_chars=120
                    ),
                    "city": r.get("city"),
                    "cuisine": r.get("cuisine"),
                    "rating": r.get("rating"),
                    "available": r.get("available"),
                    "matching_dishes": [
                        {
                            "dish_id": d.get("dish_id"),
                            "name": sanitize_untrusted_text(
                                str(d.get("name", "")), max_chars=120
                            ),
                            "price_minor": d.get("price_minor"),
                            "diet": d.get("diet"),
                            "jain": d.get("jain"),
                            "allergens": d.get("allergens"),
                            "spice": d.get("spice"),
                            "spice_level": d.get("spice_level"),
                            "eta_minutes": d.get("eta_minutes"),
                        }
                        for d in (r.get("matching_dishes") or [])[:3]
                    ],
                }
            )
        return {
            "data": {
                "restaurants": restaurants,
                "restaurant_resolution": data.get("restaurant_resolution"),
                "dish_resolution": data.get("dish_resolution"),
                "alternatives": data.get("alternatives"),
            }
        }
    return {"data": data}


class GenieMCPClient:
    """Connects Genie exclusively to Twiggy's Streamable HTTP MCP server."""

    def __init__(
        self,
        mcp_url: str,
        bearer_token: str,
        *,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.mcp_url = mcp_url.rstrip("/")
        self._bearer = bearer_token
        self.timeout_seconds = timeout_seconds
        self._http: httpx.AsyncClient | None = None
        self._tools: list[ToolSpec] = []

    async def discover_tools(self) -> list[ToolSpec]:
        if self._tools:
            return list(self._tools)
        async with (
            httpx.AsyncClient(
                timeout=self.timeout_seconds,
                headers={"Authorization": f"Bearer {self._bearer}"},
            ) as http,
            streamable_http_client(self.mcp_url, http_client=http) as (
                read,
                write,
                _,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            resp = await session.list_tools()
            self._tools = [
                ToolSpec(
                    name=t.name,
                    description=t.description or "",
                    input_schema=dict(t.inputSchema or {}),
                    read_only=t.name in READ_ONLY_TOOLS,
                )
                for t in resp.tools
                if t.name in ALLOWED_TOOLS
            ]
        return list(self._tools)

    async def execute_batch(
        self, calls: list[ToolCall]
    ) -> tuple[list[ToolResult], list[ToolTrace]]:
        """Execute independent read-only calls in parallel; mutations sequentially."""
        if all(c.name in READ_ONLY_TOOLS for c in calls) and len(calls) > 1:
            pairs = await asyncio.gather(*(self._execute_one(c) for c in calls))
            return [p[0] for p in pairs], [p[1] for p in pairs]
        results: list[ToolResult] = []
        traces: list[ToolTrace] = []
        for call in calls:
            res, tr = await self._execute_one(call)
            results.append(res)
            traces.append(tr)
        return results, traces

    async def _execute_one(self, call: ToolCall) -> tuple[ToolResult, ToolTrace]:
        if call.name not in ALLOWED_TOOLS:
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=True,
                    payload={
                        "error": {
                            "code": "UNKNOWN_TOOL",
                            "message": "Tool is outside the authorized MCP allowlist.",
                            "retryable": False,
                        }
                    },
                ),
                ToolTrace(
                    tool=call.name,
                    latency_ms=0.0,
                    is_error=True,
                    error_code="UNKNOWN_TOOL",
                ),
            )
        t0 = perf_counter()
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.timeout_seconds,
                    headers={"Authorization": f"Bearer {self._bearer}"},
                ) as http,
                streamable_http_client(self.mcp_url, http_client=http) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                outcome = await session.call_tool(call.name, call.arguments)
            ms = round((perf_counter() - t0) * 1000, 2)
            raw = dict(outcome.structuredContent or {})
            compressed = compress_tool_payload(call.name, raw)
            err_code = (
                compressed.get("error", {}).get("code") if outcome.isError else None
            )
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=bool(outcome.isError),
                    payload=compressed,
                ),
                ToolTrace(
                    tool=call.name,
                    latency_ms=ms,
                    is_error=bool(outcome.isError),
                    error_code=err_code,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            ms = round((perf_counter() - t0) * 1000, 2)
            # Never auto-replay a timed-out mutation; instruct orchestrator to reconcile state first.
            is_mut = call.name in MUTATING_TOOLS
            code = "MUTATION_TIMEOUT_RECONCILE" if is_mut else "MCP_TRANSPORT_ERROR"
            return (
                ToolResult(
                    call_id=call.call_id,
                    name=call.name,
                    is_error=True,
                    payload={
                        "error": {
                            "code": code,
                            "message": f"MCP transport failed ({type(exc).__name__})."
                            + (
                                " Reconcile state via view_cart/track_order before retrying."
                                if is_mut
                                else ""
                            ),
                            "retryable": not is_mut,
                        }
                    },
                ),
                ToolTrace(
                    tool=call.name, latency_ms=ms, is_error=True, error_code=code
                ),
            )
