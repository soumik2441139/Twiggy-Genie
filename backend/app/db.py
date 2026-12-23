from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter

from opentelemetry import trace
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.telemetry import add_db_duration

Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(UTC)


class Database:
    def __init__(self, settings: Settings):
        self.engine = create_engine(
            settings.database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            max_overflow=0,
            pool_timeout=5,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={"prepare_threshold": None, "connect_timeout": 5},
        )
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        tracer = trace.get_tracer("twiggy")
        start = perf_counter()
        try:
            with (
                tracer.start_as_current_span(
                    "db.transaction",
                    record_exception=False,
                    set_status_on_exception=False,
                ),
                self.sessions.begin() as session,
            ):
                yield session
        finally:
            add_db_duration((perf_counter() - start) * 1000)
