"""AWS Lambda Function URL (v2.0) ASGI entrypoint for Twiggy Genie."""

import asyncio
import base64
from typing import Any
from urllib.parse import unquote

from fastapi import FastAPI
from starlette.types import Message

from app.mcp_app import create_app
from app.telemetry import cold_start_var


class _LambdaRuntime:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.app: FastAPI = create_app()
        self._shutdown_event = asyncio.Event()
        self._lifespan_task: asyncio.Task[None] | None = None
        self.loop.run_until_complete(self._startup())

    async def _startup(self) -> None:
        started = asyncio.Event()
        startup_error: list[str] = []

        async def receive() -> Message:
            if not started.is_set():
                return {"type": "lifespan.startup"}
            await self._shutdown_event.wait()
            return {"type": "lifespan.shutdown"}

        async def send(message: Message) -> None:
            kind = message["type"]
            if kind == "lifespan.startup.complete":
                started.set()
            elif kind == "lifespan.startup.failed":
                startup_error.append(str(message.get("message", "startup failed")))
                started.set()

        self._lifespan_task = asyncio.create_task(
            self.app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)
        )
        await started.wait()
        if startup_error:
            raise RuntimeError(startup_error[0])

    async def handle_http(self, event: dict[str, Any]) -> dict[str, Any]:
        req_ctx = event.get("requestContext") or {}
        http_ctx = req_ctx.get("http") or {}
        method = str(http_ctx.get("method", "GET")).upper()
        raw_path = str(event.get("rawPath") or http_ctx.get("path") or "/")
        raw_query = str(event.get("rawQueryString") or "")
        source_ip = str(http_ctx.get("sourceIp") or "127.0.0.1")

        raw_headers: dict[str, Any] = event.get("headers") or {}
        asgi_headers: list[tuple[bytes, bytes]] = []
        has_cookie = False
        host = str(req_ctx.get("domainName") or "localhost")
        for key, value in raw_headers.items():
            lower = str(key).lower()
            text = str(value)
            if lower == "host" and text:
                host = text
            if lower == "cookie":
                has_cookie = True
            asgi_headers.append((lower.encode("latin-1"), text.encode("latin-1")))
        cookies = event.get("cookies")
        if cookies and not has_cookie:
            asgi_headers.append(
                (b"cookie", "; ".join(str(c) for c in cookies).encode("latin-1"))
            )

        body_str = event.get("body") or ""
        if event.get("isBase64Encoded"):
            body_bytes = base64.b64decode(body_str)
        elif isinstance(body_str, str):
            body_bytes = body_str.encode("utf-8")
        else:
            body_bytes = bytes(body_str)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": unquote(raw_path),
            "raw_path": raw_path.encode("ascii", errors="ignore"),
            "query_string": raw_query.encode("ascii", errors="ignore"),
            "root_path": "",
            "headers": asgi_headers,
            "client": (source_ip, 0),
            "server": (host, 443),
        }

        body_sent = False

        async def receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {
                    "type": "http.request",
                    "body": body_bytes,
                    "more_body": False,
                }
            return {"type": "http.disconnect"}

        status_code = 500
        response_headers: dict[str, str] = {}
        response_cookies: list[str] = []
        chunks: list[bytes] = []

        async def send(message: Message) -> None:
            nonlocal status_code
            kind = message["type"]
            if kind == "http.response.start":
                status_code = int(message["status"])
                for raw_name, raw_val in message.get("headers", []):
                    name = raw_name.decode("latin-1").lower()
                    val = raw_val.decode("latin-1")
                    if name == "set-cookie":
                        response_cookies.append(val)
                    elif name in response_headers:
                        response_headers[name] = f"{response_headers[name]}, {val}"
                    else:
                        response_headers[name] = val
            elif kind == "http.response.body":
                part = message.get("body", b"")
                if part:
                    chunks.append(part)

        await self.app(scope, receive, send)
        raw_response = b"".join(chunks)
        try:
            body_out = raw_response.decode("utf-8")
            is_base64 = False
        except UnicodeDecodeError:
            body_out = base64.b64encode(raw_response).decode("ascii")
            is_base64 = True

        result: dict[str, Any] = {
            "statusCode": status_code,
            "headers": response_headers,
            "body": body_out,
            "isBase64Encoded": is_base64,
        }
        if response_cookies:
            result["cookies"] = response_cookies
        return result


_runtime: _LambdaRuntime | None = None
_invocations = 0


def _get_runtime() -> _LambdaRuntime:
    global _runtime
    if _runtime is None:
        _runtime = _LambdaRuntime()
    return _runtime


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    global _invocations
    is_cold = _invocations == 0
    _invocations += 1
    token = cold_start_var.set(is_cold)
    try:
        runtime = _get_runtime()
        if event.get("source") == "aws.events" or event.get("twiggy_action") == "tick":
            advanced = runtime.app.state.orders.tick()
            return {"statusCode": 200, "advanced": advanced}
        return runtime.loop.run_until_complete(runtime.handle_http(event))
    finally:
        cold_start_var.reset(token)
