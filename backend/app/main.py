import logging
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import routes
from app.auth import Auth
from app.carts import Carts
from app.catalogue import Catalogue
from app.config import Settings
from app.db import Clock, Database, utcnow
from app.errors import DomainError
from app.groups import Groups
from app.http_boundary import Boundary
from app.orders import Orders
from app.schemas import Problem
from app.telemetry import reject


def problem_response(problem: Problem, status: int) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse(
        problem.model_dump(mode="json"), status_code=status, headers=headers
    )


def create_app(settings: Settings | None = None, clock: Clock = utcnow) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    app_logger = logging.getLogger("twiggy")
    app_logger.setLevel(logging.INFO)
    db = Database(settings)
    auth = Auth(db, settings, clock)
    catalogue = Catalogue(db, settings, clock)
    carts = Carts(db, settings, clock)
    orders = Orders(db, settings, clock, carts)
    groups = Groups(db, settings, clock, carts, orders)

    async def simulator() -> None:
        while True:
            try:
                await run_in_threadpool(orders.tick)
            except Exception as exc:
                app_logger.error(
                    '{"operation":"order.simulator","status":"error","error_type":"%s"}',
                    type(exc).__name__,
                )
            await anyio.sleep(settings.simulator_poll_seconds)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            async with anyio.create_task_group() as tasks:
                if settings.simulator_enabled:
                    tasks.start_soon(simulator)
                yield
                tasks.cancel_scope.cancel()
        finally:
            await run_in_threadpool(db.engine.dispose)

    app = FastAPI(
        title="Twiggy Commerce",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
    )
    app.state.database = db
    app.state.orders = orders
    app.state.auth = auth
    app.state.catalogue = catalogue
    app.state.carts = carts
    app.state.groups = groups
    app.add_middleware(Boundary, settings=settings, clock=clock)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
    if settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "MCP-Protocol-Version"],
        )

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError) -> JSONResponse:
        reject(exc)
        return problem_response(exc.problem, exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return problem_response(
            Problem(
                code="INVALID_REQUEST", message="The request does not match its schema."
            ),
            422,
        )

    @app.get("/health/live", tags=["health"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    def ready() -> dict[str, str]:
        with db.transaction() as session:
            session.execute(
                text(
                    "SELECT 1 FROM alembic_version WHERE version_num IN ('0003', '0004', '0005')"
                )
            ).scalar_one()
        return {"status": "ready"}

    app.include_router(routes(auth, catalogue, carts, orders, groups))

    return app
