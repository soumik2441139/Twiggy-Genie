from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.security.utils import get_authorization_scheme_param
from starlette.concurrency import run_in_threadpool
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.auth import Auth
from app.config import Settings
from app.db import Clock, utcnow
from app.errors import DomainError
from app.main import create_app as create_commerce_app
from app.main import problem_response
from app.mcp_oauth import register_mcp_oauth, request_origin
from app.mcp_server import contracts, make_mcp
from app.telemetry import reject


def create_app(settings: Settings | None = None, clock: Clock = utcnow) -> FastAPI:
    app = create_commerce_app(settings, clock)
    auth: Auth = app.state.auth
    register_mcp_oauth(app, auth=auth, settings=auth.settings, clock=clock)
    registry = contracts(app.state.catalogue, app.state.carts, app.state.orders)
    app.state.mcp_contracts = registry
    mcp = make_mcp(registry)
    commerce_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        async with commerce_lifespan(application), mcp.run():
            yield

    app.router.lifespan_context = lifespan

    class McpEndpoint:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            request = Request(scope)
            try:
                scheme, raw = get_authorization_scheme_param(
                    request.headers.get("authorization")
                )
                authenticated = await run_in_threadpool(
                    lambda: auth.resolve(
                        raw if scheme.lower() == "bearer" else None,
                        rate_operation="mcp-user",
                        rate_limit=90,
                    )
                )
                request.state.identity = authenticated
            except DomainError as exc:
                reject(exc)
                if exc.status == 401:
                    origin = request_origin(request, settings)
                    resp = JSONResponse(
                        exc.problem.model_dump(mode="json"),
                        status_code=401,
                        headers={
                            "WWW-Authenticate": (
                                f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource"'
                            )
                        },
                    )
                    await resp(scope, receive, send)
                    return
                await problem_response(exc.problem, exc.status)(scope, receive, send)
                return
            await mcp.handle_request(scope, receive, send)

    app.router.routes.append(Route("/mcp", endpoint=McpEndpoint(), name="mcp"))
    return app
