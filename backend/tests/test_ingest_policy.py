from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.ingest import Dataset, ingest, profile
from app.models import Dish, Restaurant
from app.policy import estimate, open_now
from conftest import FIXTURE


@pytest.mark.parametrize(
    "change",
    [
        "unknown_fk",
        "negative_price",
        "boolean_price",
        "duplicate",
        "malformed_allergens",
    ],
)
def test_ingest_malformed_record_rejected(change):
    data = Dataset.model_validate_json(FIXTURE.read_bytes()).model_dump()
    record = data["dishes"][0]
    if change == "unknown_fk":
        record["restaurant_id"] = "absent"
    elif change == "negative_price":
        record["price_minor"] = -1
    elif change == "boolean_price":
        record["price_minor"] = False
    elif change == "duplicate":
        data["dishes"].append(record)
    else:
        record["allergens"] = "unknown"
    with pytest.raises(ValidationError):
        Dataset.model_validate(data)


def test_ingest_idempotency_provenance_and_fixture(db):
    data = Dataset.model_validate_json(FIXTURE.read_bytes())
    assert profile(data)["flagged_descriptions"] == 1
    assert profile(data)["unknown_allergens"] == 1
    assert ingest(db, data)["applied"] is False
    with db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Dish)) == 13
        assert session.get(Dish, "dev-rice").allergens == []
        assert session.get(Dish, "dev-unknown").allergens is None
    with pytest.raises(ValueError):
        ingest(db, data.model_copy(update={"source": "other-source"}))


@pytest.mark.parametrize(
    "hour,minute,expected",
    [(16, 29, False), (16, 30, True), (20, 29, True), (20, 30, False)],
)
def test_overnight_local_hours(hour, minute, expected):
    # 22:00 Saturday through 02:00 Sunday in Kolkata.
    restaurant = Restaurant(
        timezone="Asia/Kolkata",
        available=None,
        hours=[{"day": 5, "start": "22:00", "end": "02:00"}],
    )
    assert (
        open_now(restaurant, datetime(2026, 12, 19, hour, minute, tzinfo=UTC))
        is expected
    )
    restaurant.available = False
    assert not open_now(restaurant, datetime(2026, 12, 19, hour, minute, tzinfo=UTC))


def test_eta_unknown_and_haversine():
    assert estimate(12, None, (0.0, 0.0), 20) is None
    assert estimate(12, (0.0, 0.0), (0.0, 0.0), 20) == 12
    assert estimate(12, (0.0, 0.0), (0.0, 0.01), 20) == 16
