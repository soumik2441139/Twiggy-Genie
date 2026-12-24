import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import Settings
from app.db import Database
from app.ingest import Dataset, ingest
from app.main import create_app
from app.models import Base

FIXTURE = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "development.json"


@dataclass
class FakeClock:
    value: datetime = datetime(2026, 12, 20, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


@pytest.fixture(scope="session")
def settings():
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip(
            "TEST_DATABASE_URL missing. PostgreSQL integration suite requires a test database."
        )
    backend = Path(__file__).resolve().parents[1]
    schema = "twiggy_test_" + uuid4().hex
    base = Database(Settings(database_url=dsn, environment="test"))
    with base.engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(dsn).update_query_dict({"options": f"-csearch_path={schema}"})
    isolated = url.render_as_string(hide_password=False)
    cfg = Config(str(backend / "alembic.ini"))
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = isolated
    try:
        command.upgrade(cfg, "head")
        command.check(cfg)
        yield Settings(
            database_url=isolated,
            environment="test",
            eval_enabled=True,
            simulator_enabled=False,
            eval_per_minute=100,
            database_pool_size=8,
        )
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        with base.engine.begin() as connection:
            connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        base.engine.dispose()


@pytest.fixture()
def db(settings):
    database = Database(settings)
    with database.engine.begin() as connection:
        tables = ", ".join(f'"{name}"' for name in Base.metadata.tables)
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
    ingest(database, Dataset.model_validate_json(FIXTURE.read_bytes()))
    yield database
    database.engine.dispose()


@pytest.fixture()
def clock():
    return FakeClock()


@pytest.fixture()
def app(settings, clock, db):
    return create_app(settings, clock)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def eval_user(client):
    def new_user(**kwargs):
        data = {
            "diet": "veg",
            "allergens": ["peanuts"],
            "city": "Bangalore",
            "budget": 500,
            **kwargs,
        }
        response = client.post("/api/eval/token", json=data)
        assert response.status_code == 200, response.text
        assert set(response.json()) == {"token"}
        return {"Authorization": "Bearer " + response.json()["token"]}

    return new_user


@pytest.fixture()
def order_helpers(client):
    def mutate(headers, **command):
        return client.post("/api/cart/items", headers=headers, json=command)

    def preview(headers, dish_id="dev-rice", quantity=1):
        result = mutate(headers, dish_id=dish_id, quantity=quantity)
        assert result.status_code == 200, result.text
        result = client.post("/api/orders/preview", headers=headers)
        assert result.status_code == 200, result.text
        return result.json()

    def place(headers, confirmation_id, **kwargs):
        return client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": confirmation_id, **kwargs},
        )

    return mutate, preview, place
