from time import perf_counter
from uuid import uuid4

from opentelemetry import trace
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.db import Clock
from app.telemetry import (
    db_duration_ms_var,
    emit,
    mcp_tool_var,
    operation,
    request_id,
    serialization_duration_ms_var,
)

MAX_BODY = 32768


class HostPolicy(TrustedHostMiddleware):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # ALB health probes address the target IP directly.
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and scope["path"] == "/health/ready"
        ):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


class Boundary:
    def __init__(self, app: ASGIApp, settings: Settings, clock: Clock):
        self.app, self.settings, self.clock = app, settings, clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        identifier = str(uuid4())
        token = request_id.set(identifier)
        db_token = db_duration_ms_var.set(0.0)
        ser_token = serialization_duration_ms_var.set(0.0)
        tool_token = mcp_tool_var.set(None)
        start = perf_counter()
        status = 500
        response_started = False
        trace_id = None
        error_type = None

        async def record(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["x-request-id"] = identifier
                headers["cache-control"] = "no-store"
                headers["x-content-type-options"] = "nosniff"
            await send(message)

        async def deny(code: str, status_code: int) -> None:
            await JSONResponse(
                {
                    "allowed": False,
                    "code": code,
                    "message": "The HTTP request was rejected.",
                    "retryable": False,
                },
                status_code,
            )(scope, receive, record)

        try:
            with operation("http"):
                context = trace.get_current_span().get_span_context()
                trace_id = (
                    format(context.trace_id, "032x") if context.is_valid else None
                )
                headers = Headers(scope=scope)
                origin = headers.get("origin")
                if (
                    scope["path"].rstrip("/") == "/mcp"
                    and origin is not None
                    and origin not in self.settings.allowed_origins
                ):
                    await deny("ORIGIN_FORBIDDEN", 403)
                    return
                if len(headers.getlist("authorization")) > 1:
                    await deny("INVALID_AUTH_HEADER", 400)
                    return
                if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
                    declared = headers.get("content-length")
                    if declared is not None and (
                        not declared.isascii()
                        or not declared.isdecimal()
                        or len(declared) > 10
                    ):
                        await deny("INVALID_CONTENT_LENGTH", 400)
                        return
                    if declared is not None and int(declared) > MAX_BODY:
                        await deny("PAYLOAD_TOO_LARGE", 413)
                        return
                    body = bytearray()
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        body.extend(message.get("body", b""))
                        if len(body) > MAX_BODY:
                            await deny("PAYLOAD_TOO_LARGE", 413)
                            return
                        if not message.get("more_body", False):
                            break
                    pending = True

                    async def buffered() -> Message:
                        nonlocal pending
                        if pending:
                            pending = False
                            return {
                                "type": "http.request",
                                "body": bytes(body),
                                "more_body": False,
                            }
                        return await receive()

                    await self.app(scope, buffered, record)
                else:
                    await self.app(scope, receive, record)
        except Exception as exc:
            error_type = type(exc).__name__
            if not response_started:
                await JSONResponse(
                    {
                        "allowed": False,
                        "code": "TEMPORARY_FAILURE",
                        "message": "The operation could not complete.",
                        "retryable": True,
                    },
                    503,
                )(scope, receive, record)
        finally:
            route = scope.get("route")
            label = getattr(
                route, "path", "/mcp" if scope["path"] == "/mcp" else "unmatched"
            )
            emit(
                self.settings.environment,
                self.clock().isoformat(),
                label,
                status,
                (perf_counter() - start) * 1000,
                trace_id,
                error_type,
            )
            request_id.reset(token)
            db_duration_ms_var.reset(db_token)
            serialization_duration_ms_var.reset(ser_token)
            mcp_tool_var.reset(tool_token)
