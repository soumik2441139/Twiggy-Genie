import json
import logging
from contextvars import ContextVar
from datetime import datetime

from sqlalchemy.orm import Session

from app.errors import DomainError

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
cold_start_var: ContextVar[bool | None] = ContextVar("cold_start", default=None)
db_duration_ms_var: ContextVar[float] = ContextVar("db_duration_ms", default=0.0)
serialization_duration_ms_var: ContextVar[float] = ContextVar(
    "serialization_duration_ms", default=0.0
)
mcp_tool_var: ContextVar[str | None] = ContextVar("mcp_tool", default=None)
error_code_var: ContextVar[str | None] = ContextVar("error_code", default=None)

logger = logging.getLogger("twiggy")


def add_db_duration(duration_ms: float) -> None:
    db_duration_ms_var.set(db_duration_ms_var.get() + duration_ms)


def add_serialization_duration(duration_ms: float) -> None:
    serialization_duration_ms_var.set(serialization_duration_ms_var.get() + duration_ms)


def reject(error: DomainError) -> None:
    error_code_var.set(error.problem.code)


def emit(
    environment: str,
    timestamp: str,
    action: str,
    status: int,
    duration_ms: float,
    error_type: str | None,
) -> None:
    record: dict[str, object] = {
        "timestamp": timestamp,
        "severity": "WARNING" if status >= 400 else "INFO",
        "service": "twiggy-commerce",
        "environment": environment,
        "request_id": request_id.get(),
        "operation": action,
        "status": status,
        "duration_ms": round(duration_ms, 2),
        "db_duration_ms": round(db_duration_ms_var.get(), 2),
        "serialization_duration_ms": round(serialization_duration_ms_var.get(), 2),
        "error_type": error_type,
    }
    code = error_code_var.get()
    if code is not None:
        record["error_code"] = code
    tool = mcp_tool_var.get()
    if tool is not None:
        record["mcp_tool"] = tool
    cold = cold_start_var.get()
    if cold is not None:
        record["cold_start"] = cold
    logger.info(json.dumps(record, separators=(",", ":")))


def event(
    session: Session,
    user_id: str,
    resource: str,
    kind: str,
    at: datetime,
    payload: dict[str, int | str | bool],
) -> None:
    from app.models import Event

    session.add(
        Event(
            user_id=user_id,
            resource_id=resource,
            kind=kind,
            at=at,
            correlation_id=request_id.get(),
            payload=payload,
        )
    )
